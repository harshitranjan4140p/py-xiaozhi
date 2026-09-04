using System.IO;
using System.Net.Http;
using System.Net.Http.Json;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using Ren.Shell.Tools;

namespace Ren.Shell.Core;

public sealed class CoreClient : IAsyncDisposable
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        PropertyNameCaseInsensitive = true,
    };

    private readonly HttpClient _http;
    private readonly ShellToolDispatcher _tools;
    private readonly CancellationTokenSource _shutdown = new();
    private readonly SemaphoreSlim _eventSendLock = new(1, 1);
    private readonly SemaphoreSlim _toolDispatchLock = new(1, 1);
    private readonly object _toolTasksLock = new();
    private readonly HashSet<Task> _toolTasks = [];
    private ClientWebSocket? _events;
    private Task? _eventLoop;
    private Task? _desktopActivityLoop;

    public event EventHandler<CoreEvent>? EventReceived;

    public Uri BaseUri { get; }

    public CoreClient(ShellToolDispatcher tools)
    {
        _tools = tools;
        var configured = Environment.GetEnvironmentVariable("REN_CORE_URL")
            ?? "http://127.0.0.1:8765";
        BaseUri = new Uri(configured.TrimEnd('/') + "/");
        if (!BaseUri.IsLoopback
            || (BaseUri.Scheme != Uri.UriSchemeHttp && BaseUri.Scheme != Uri.UriSchemeHttps))
        {
            throw new InvalidOperationException(
                "REN_CORE_URL must be a loopback-only HTTP(S) URL. "
                + "The Shell tool bridge must never connect to a remote Core.");
        }
        _http = new HttpClient { BaseAddress = BaseUri, Timeout = TimeSpan.FromSeconds(20) };
    }

    public async Task<bool> IsHealthyAsync()
    {
        try
        {
            using var response = await _http.GetAsync("health", _shutdown.Token);
            return response.IsSuccessStatusCode;
        }
        catch
        {
            return false;
        }
    }

    public async Task WaitUntilHealthyAsync(TimeSpan timeout)
    {
        var deadline = DateTime.UtcNow + timeout;
        while (DateTime.UtcNow < deadline)
        {
            if (await IsHealthyAsync())
                return;
            await Task.Delay(400, _shutdown.Token);
        }
        throw new InvalidOperationException("Ren Core did not become healthy. Start services/ren-core manually and retry.");
    }

    public async Task EnsureRuntimeActiveAsync()
    {
        using var response = await _http.PostAsync(
            "api/v1/runtime/ensure-active", null, _shutdown.Token);
        response.EnsureSuccessStatusCode();
    }

    public async Task ConnectEventsAsync()
    {
        if (_eventLoop is { IsCompleted: false })
            return;
        await ConnectEventSocketWithRetryAsync(_shutdown.Token);
        _eventLoop = Task.Run(() => MaintainEventsAsync(_shutdown.Token));
        _desktopActivityLoop ??= Task.Run(() => MaintainDesktopActivityAsync(_shutdown.Token));
    }

    private async Task ConnectEventSocketWithRetryAsync(CancellationToken cancellationToken)
    {
        Exception? lastError = null;
        for (var attempt = 0; attempt < 5; attempt++)
        {
            try
            {
                await ConnectEventSocketAsync(cancellationToken);
                return;
            }
            catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
            {
                throw;
            }
            catch (Exception exc)
            {
                lastError = exc;
            }
            try { await Task.Delay(TimeSpan.FromSeconds(1), cancellationToken); }
            catch (OperationCanceledException) { throw; }
        }
        throw new InvalidOperationException(
            "Ren Core event socket could not connect after several attempts", lastError);
    }

    public Task<List<AgentStatus>?> GetAgentsAsync() =>
        _http.GetFromJsonAsync<List<AgentStatus>>("api/v1/agents", Json, _shutdown.Token);

    public async Task<AgentStatus?> PairAsync(string role)
    {
        using var response = await _http.PostAsync($"api/v1/agents/{role}/pair", null, _shutdown.Token);
        response.EnsureSuccessStatusCode();
        return await response.Content.ReadFromJsonAsync<AgentStatus>(Json, _shutdown.Token);
    }

    public async Task<AgentStatus?> ConnectAgentAsync(string role)
    {
        using var response = await _http.PostAsync($"api/v1/agents/{role}/connect", null, _shutdown.Token);
        response.EnsureSuccessStatusCode();
        return await response.Content.ReadFromJsonAsync<AgentStatus>(Json, _shutdown.Token);
    }

    public async Task<AgentStatus?> DisconnectAgentAsync(string role)
    {
        using var response = await _http.PostAsync($"api/v1/agents/{role}/disconnect", null, _shutdown.Token);
        response.EnsureSuccessStatusCode();
        return await response.Content.ReadFromJsonAsync<AgentStatus>(Json, _shutdown.Token);
    }

    public Task<List<JobStatus>?> GetJobsAsync() =>
        _http.GetFromJsonAsync<List<JobStatus>>("api/v1/jobs", Json, _shutdown.Token);

    public Task<List<TimerStatus>?> GetTimersAsync(bool includeInactive = false) =>
        _http.GetFromJsonAsync<List<TimerStatus>>(
            $"api/v1/timers?include_inactive={includeInactive.ToString().ToLowerInvariant()}",
            Json,
            _shutdown.Token);

    public async Task CancelTimerAsync(string timerId)
    {
        using var response = await _http.PostAsync(
            $"api/v1/timers/{Uri.EscapeDataString(timerId)}/cancel", null, _shutdown.Token);
        response.EnsureSuccessStatusCode();
    }

    public Task<List<MemoryStatus>?> GetMemoriesAsync(string query = "") =>
        _http.GetFromJsonAsync<List<MemoryStatus>>(
            $"api/v1/memories?q={Uri.EscapeDataString(query)}", Json, _shutdown.Token);

    public async Task ConfirmMemoryAsync(string memoryId)
    {
        using var request = new HttpRequestMessage(
            HttpMethod.Patch, $"api/v1/memories/{Uri.EscapeDataString(memoryId)}")
        {
            Content = JsonContent.Create(new { confirmed = true }, options: Json),
        };
        using var response = await _http.SendAsync(request, _shutdown.Token);
        response.EnsureSuccessStatusCode();
    }

    public async Task ForgetMemoryAsync(string memoryId)
    {
        using var response = await _http.DeleteAsync(
            $"api/v1/memories/{Uri.EscapeDataString(memoryId)}", _shutdown.Token);
        response.EnsureSuccessStatusCode();
    }

    public Task<List<ApprovalStatus>?> GetApprovalsAsync() =>
        _http.GetFromJsonAsync<List<ApprovalStatus>>("api/v1/approvals", Json, _shutdown.Token);

    public Task<PreferenceStatus?> GetPreferencesAsync() =>
        _http.GetFromJsonAsync<PreferenceStatus>(
            "api/v1/preferences", Json, _shutdown.Token);

    public async Task<PreferenceStatus?> UpdateAdultModeAsync(
        bool enabled,
        bool ageAttested18Plus,
        int statedAge,
        bool consentAccepted)
    {
        using var response = await _http.PutAsJsonAsync(
            "api/v1/preferences/adult-mode",
            new
            {
                enabled,
                age_attested_18_plus = ageAttested18Plus,
                stated_age = statedAge,
                consent_accepted = consentAccepted,
            },
            Json,
            _shutdown.Token);
        response.EnsureSuccessStatusCode();
        return await response.Content.ReadFromJsonAsync<PreferenceStatus>(Json, _shutdown.Token);
    }

    public async Task DecideApprovalAsync(string approvalId, bool approved)
    {
        using var response = await _http.PostAsJsonAsync(
            $"api/v1/approvals/{approvalId}",
            new { approved, decided_by = "windows-user" },
            Json,
            _shutdown.Token);
        response.EnsureSuccessStatusCode();
    }

    public async Task SetListeningAsync(string role, bool listening, bool realtime = false)
    {
        var action = listening ? "start" : "stop";
        var mode = listening && realtime ? "?realtime=true" : "";
        using var response = await _http.PostAsync(
            $"api/v1/agents/{role}/listen/{action}{mode}", null, _shutdown.Token);
        response.EnsureSuccessStatusCode();
    }

    public async Task InterruptAsync(string role)
    {
        using var response = await _http.PostAsync(
            $"api/v1/agents/{role}/interrupt", null, _shutdown.Token);
        response.EnsureSuccessStatusCode();
    }

    public async Task PrepareShutdownAsync()
    {
        using var response = await _http.PostAsync(
            "api/v1/runtime/prepare-shutdown", null, _shutdown.Token);
        response.EnsureSuccessStatusCode();
    }

    private async Task MaintainEventsAsync(CancellationToken cancellationToken)
    {
        while (!cancellationToken.IsCancellationRequested)
        {
            try
            {
                if (_events?.State != WebSocketState.Open)
                    await ConnectEventSocketAsync(cancellationToken);
                EventReceived?.Invoke(this, new CoreEvent(
                    "core.connection", null,
                    JsonSerializer.SerializeToElement(new { connected = true })));
                await ReceiveEventsSessionAsync(cancellationToken);
            }
            catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
            {
                return;
            }
            catch (Exception)
            {
                EventReceived?.Invoke(this, new CoreEvent(
                    "core.connection", null,
                    JsonSerializer.SerializeToElement(new { connected = false })));
            }
            finally
            {
                _events?.Dispose();
                _events = null;
            }

            try { await Task.Delay(TimeSpan.FromSeconds(1), cancellationToken); }
            catch (OperationCanceledException) { return; }
        }
    }

    private async Task ConnectEventSocketAsync(CancellationToken cancellationToken)
    {
        _events?.Dispose();
        var socket = new ClientWebSocket();
        var builder = new UriBuilder(BaseUri)
        {
            Scheme = BaseUri.Scheme == "https" ? "wss" : "ws",
            Path = "/ws/shell",
        };
        await socket.ConnectAsync(builder.Uri, cancellationToken);
        _events = socket;
        await SendEventAsync(new
        {
            type = "shell.hello",
            capabilities = new { tools = true },
        }, cancellationToken);
    }

    private async Task ReceiveEventsSessionAsync(CancellationToken cancellationToken)
    {
        var buffer = new byte[128 * 1024];
        var socket = _events ?? throw new InvalidOperationException("Ren event socket is unavailable");
        while (!cancellationToken.IsCancellationRequested && socket.State == WebSocketState.Open)
        {
            using var stream = new MemoryStream();
            WebSocketReceiveResult result;
            do
            {
                result = await socket.ReceiveAsync(buffer, cancellationToken);
                if (result.MessageType == WebSocketMessageType.Close)
                    return;
                stream.Write(buffer, 0, result.Count);
            } while (!result.EndOfMessage);

            var message = JsonSerializer.Deserialize<CoreEvent>(stream.ToArray(), Json);
            if (message is null)
                continue;
            if (message.Type == "tool.request" && message.RequestId is not null)
            {
                // Dispatch on a background task. Long tools (machine speech,
                // browser work) must never block this receive loop: while it
                // is blocked, WebSocket pings go unanswered and Ren Core
                // closes the shell connection, which drops the tool bridge
                // mid-job. Tool executions stay serialized among themselves.
                var requestId = message.RequestId;
                var requestPayload = message.Payload;
                TrackToolRequest(Task.Run(
                    () => ExecuteToolRequestAsync(requestId, requestPayload)));
            }
            else
            {
                EventReceived?.Invoke(this, message);
            }
        }
    }

    private async Task ExecuteToolRequestAsync(string requestId, JsonElement payload)
    {
        object reply;
        try
        {
            await _toolDispatchLock.WaitAsync(_shutdown.Token);
        }
        catch (OperationCanceledException) when (_shutdown.IsCancellationRequested)
        {
            return;
        }
        try
        {
            try
            {
                var request = payload.Deserialize<ToolRequestPayload>(Json);
                reply = request is null
                    ? new { ok = false, error = "Malformed tool request" }
                    : await _tools.DispatchAsync(request.Name, request.Arguments);
            }
            catch (Exception exc)
            {
                reply = new { ok = false, error = $"Tool request failed: {exc.Message}" };
            }
        }
        finally
        {
            _toolDispatchLock.Release();
        }
        try
        {
            // The result must be delivered even if the socket reconnects while
            // the tool runs; Ren Core matches results by request id.
            await SendEventAsync(new
            {
                type = "tool.result",
                request_id = requestId,
                payload = reply,
            }, CancellationToken.None);
        }
        catch
        {
            // A closed socket is reported through the normal reconnect path;
            // Ren Core times out the pending request and retries the job.
        }
    }

    private void TrackToolRequest(Task task)
    {
        lock (_toolTasksLock)
            _toolTasks.Add(task);
        _ = task.ContinueWith(
            completed =>
            {
                lock (_toolTasksLock)
                    _toolTasks.Remove(completed);
            },
            CancellationToken.None,
            TaskContinuationOptions.ExecuteSynchronously,
            TaskScheduler.Default);
    }

    private async Task SendEventAsync(object value, CancellationToken cancellationToken)
    {
        var socket = _events;
        if (socket?.State != WebSocketState.Open)
            return;
        var bytes = JsonSerializer.SerializeToUtf8Bytes(value, Json);
        await _eventSendLock.WaitAsync(cancellationToken);
        try
        {
            await socket.SendAsync(bytes, WebSocketMessageType.Text, true, cancellationToken);
        }
        finally { _eventSendLock.Release(); }
    }

    private async Task MaintainDesktopActivityAsync(CancellationToken cancellationToken)
    {
        string previousIdentity = string.Empty;
        var lastSent = DateTimeOffset.MinValue;
        while (!cancellationToken.IsCancellationRequested)
        {
            try
            {
                var payload = _tools.DesktopActivity();
                var element = JsonSerializer.SerializeToElement(payload, Json);
                var processId = element.GetProperty("process_id").GetInt32();
                var window = element.GetProperty("window").GetString() ?? string.Empty;
                var focus = element.GetProperty("focus");
                var identity = string.Join("\u001f",
                    processId,
                    window,
                    focus.GetProperty("name").GetString(),
                    focus.GetProperty("control_type").GetString(),
                    focus.GetProperty("automation_id").GetString());
                var now = DateTimeOffset.UtcNow;
                if (identity != previousIdentity || now - lastSent >= TimeSpan.FromSeconds(15))
                {
                    await SendEventAsync(new { type = "desktop.activity", payload }, cancellationToken);
                    previousIdentity = identity;
                    lastSent = now;
                }
            }
            catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
            {
                return;
            }
            catch
            {
                // Accessibility can be temporarily unavailable for elevated,
                // secure, or closing windows. The next sample retries locally.
            }
            // Keep local awareness close to conversational speed. Payloads are
            // still deduplicated and only cross the socket on focus changes or
            // the 15-second heartbeat, so this does not create network churn.
            try { await Task.Delay(TimeSpan.FromMilliseconds(400), cancellationToken); }
            catch (OperationCanceledException) { return; }
        }
    }

    public async ValueTask DisposeAsync()
    {
        _shutdown.Cancel();
        if (_events?.State == WebSocketState.Open)
        {
            try
            {
                await _events.CloseAsync(
                    WebSocketCloseStatus.NormalClosure,
                    "Ren closing",
                    CancellationToken.None);
            }
            catch
            {
                // A peer may disappear between the state check and close frame.
                // Local cleanup and in-flight tool draining must still continue.
            }
        }
        if (_eventLoop is not null)
        {
            try { await _eventLoop; } catch (OperationCanceledException) { }
        }
        if (_desktopActivityLoop is not null)
        {
            try { await _desktopActivityLoop; } catch (OperationCanceledException) { }
        }
        Task[] activeToolTasks;
        lock (_toolTasksLock)
            activeToolTasks = [.. _toolTasks];
        if (activeToolTasks.Length > 0)
        {
            try { await Task.WhenAll(activeToolTasks); }
            catch { /* Tool failures are converted to tool.result payloads. */ }
        }
        _events?.Dispose();
        _eventSendLock.Dispose();
        _toolDispatchLock.Dispose();
        _http.Dispose();
        _shutdown.Dispose();
    }
}
