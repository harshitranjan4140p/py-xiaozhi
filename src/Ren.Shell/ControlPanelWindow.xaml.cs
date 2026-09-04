using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Threading;
using Ren.Shell.Audio;
using Ren.Shell.Core;
using Ren.Shell.Interop;
using MediaBrushes = System.Windows.Media.Brushes;
using MediaColor = System.Windows.Media.Color;
using WpfButton = System.Windows.Controls.Button;
using WpfClipboard = System.Windows.Clipboard;

namespace Ren.Shell;

public partial class ControlPanelWindow : Window
{
    private readonly CoreClient _core;
    private readonly AudioBridge _audio;
    private readonly Func<Task> _toggleVoice;
    private readonly Func<string, string, Task> _applyAudioDevices;
    private readonly Func<bool> _isVoiceListening;
    private readonly DispatcherTimer _statusTimer;
    private readonly SemaphoreSlim _refreshLock = new(1, 1);
    private readonly Dictionary<string, AgentStatus> _agents = new(StringComparer.OrdinalIgnoreCase);
    private string _consoleUrl = "https://xiaozhi.me/console/agents";

    public ControlPanelWindow(
        CoreClient core,
        AudioBridge audio,
        Func<Task> toggleVoice,
        Func<string, string, Task> applyAudioDevices,
        Func<bool> isVoiceListening)
    {
        InitializeComponent();
        _core = core;
        _audio = audio;
        _toggleVoice = toggleVoice;
        _applyAudioDevices = applyAudioDevices;
        _isVoiceListening = isVoiceListening;
        _core.EventReceived += CoreEventReceived;
        _audio.CaptureLevelChanged += CaptureLevelChanged;
        _audio.DiagnosticsChanged += AudioDiagnosticsChanged;
        RefreshAudioDeviceList();
        UpdateAudioDiagnostics();
        _statusTimer = new DispatcherTimer(TimeSpan.FromSeconds(2), DispatcherPriority.Background,
            async (_, _) => { if (IsVisible) await RefreshAgentsAsync(); }, Dispatcher);
        _statusTimer.Start();
        SourceInitialized += (_, _) =>
        {
            var handle = new WindowInteropHelper(this).Handle;
            NativeMethods.SetWindowDisplayAffinity(handle, NativeMethods.WdaExcludeFromCapture);
        };
        ApprovalsList.SelectionChanged += (_, _) => ShowApproval();
        IsVisibleChanged += (_, _) =>
        {
            if (IsVisible)
                _ = RefreshAsync();
        };
        Closing += (_, args) =>
        {
            // Only cancel closing for a hide. During a real application
            // shutdown the panel must let the window close, otherwise WPF
            // aborts the shutdown and leaves a broken zombie process.
            if (System.Windows.Application.Current is App app && app.IsShuttingDown)
                return;
            args.Cancel = true;
            Hide();
        };
    }

    public async Task RefreshAsync()
    {
        if (!await _refreshLock.WaitAsync(0))
            return;
        try
        {
            await LoadAgentsAsync();
            JobsList.ItemsSource = await _core.GetJobsAsync() ?? [];
            TimersList.ItemsSource = await _core.GetTimersAsync() ?? [];
            ApprovalsList.ItemsSource = await _core.GetApprovalsAsync() ?? [];
            MemoriesList.ItemsSource = await _core.GetMemoriesAsync(MemoryQuery.Text) ?? [];
            ShowPreferences(await _core.GetPreferencesAsync());
            UpdateAudioDiagnostics();
            FooterStatus.Text = $"Live status updated {DateTime.Now:T}";
        }
        catch (Exception exc)
        {
            FooterStatus.Text = $"Core unavailable: {exc.Message}";
            ShowUnavailable();
        }
        finally { _refreshLock.Release(); }
    }

    private async Task RefreshAgentsAsync()
    {
        if (!await _refreshLock.WaitAsync(0))
            return;
        try
        {
            await LoadAgentsAsync();
            UpdateAudioDiagnostics();
            FooterStatus.Text = $"Connection status updated {DateTime.Now:T}";
        }
        catch (Exception exc)
        {
            FooterStatus.Text = $"Core unavailable: {exc.Message}";
            ShowUnavailable();
        }
        finally { _refreshLock.Release(); }
    }

    private async Task LoadAgentsAsync()
    {
        var agents = await _core.GetAgentsAsync() ?? [];
        foreach (var agent in agents)
        {
            _agents[agent.Role] = agent;
            ShowAgent(agent);
        }
    }

    private void ShowAgent(AgentStatus agent)
    {
        var (status, color) = agent switch
        {
            { State: "error" } => ("[ERROR] Pairing or connection needs attention", MediaColor.FromRgb(255, 128, 112)),
            { Role: "operator", Connected: true, ToolsReady: true } => ("[READY] Operator connected; background tools ready", MediaColor.FromRgb(91, 232, 175)),
            { Role: "memory", Connected: true, ToolsReady: true } => ("[READY] Memory connected; curation tools ready", MediaColor.FromRgb(91, 232, 175)),
            { Role: "research", Connected: true, ToolsReady: true } => ("[READY] Research connected; continuous missions ready", MediaColor.FromRgb(91, 232, 175)),
            { Connected: true, ToolsReady: true } => ("[ONLINE] Presence connected; conversation tools ready", MediaColor.FromRgb(91, 232, 175)),
            { Connected: true } => ("[ONLINE] Connected; waiting for tool handshake", MediaColor.FromRgb(123, 220, 255)),
            { Paired: true, DesiredConnected: true } => ("[RECONNECTING] Paired; retrying connection", MediaColor.FromRgb(255, 215, 112)),
            { Paired: true } => ("[OFFLINE] Paired; connection stopped", MediaColor.FromRgb(165, 184, 197)),
            { Code: not null } => ("[PAIRING] Enter this code in the console", MediaColor.FromRgb(255, 215, 112)),
            _ => ("[SETUP] Not paired", MediaColor.FromRgb(255, 151, 128)),
        };
        var code = agent.Code is null ? (agent.Paired ? "Pairing complete" : "Code: ------") : $"Code: {agent.Code}";
        var device = agent.Role is "operator" or "memory" or "research"
            ? $"Device {agent.DeviceId} | Vision {(agent.VisionReady ? "ready" : "metadata only")} | Tool calls {agent.McpToolCalls}"
            : $"Device {agent.DeviceId} | Vision {(agent.VisionReady ? "ready" : "metadata only")} | Heard {agent.SttMessages}";
        _consoleUrl = agent.AuthorizationUrl;
        var (stateText, messageText, codeText, deviceText, pairButton, connectButton) = agent.Role switch
        {
            "presence" => (PresenceState, PresenceMessage, PresenceCode, PresenceDevice, PresencePairButton, PresenceConnectButton),
            "memory" => (MemoryState, MemoryMessage, MemoryCode, MemoryDevice, MemoryPairButton, MemoryConnectButton),
            "research" => (ResearchState, ResearchMessage, ResearchCode, ResearchDevice, ResearchPairButton, ResearchConnectButton),
            _ => (OperatorState, OperatorMessage, OperatorCode, OperatorDevice, OperatorPairButton, OperatorConnectButton),
        };
        stateText.Text = status;
        stateText.Foreground = new SolidColorBrush(color);
        var diagnostic = agent.Message;
        if (string.IsNullOrWhiteSpace(diagnostic) && agent.Role == "operator" && agent.ToolsReady)
            diagnostic = string.IsNullOrWhiteSpace(agent.LastToolName)
                ? "Ready; waiting for the first verified Operator tool call."
                : $"Last verified tool call: {agent.LastToolName}";
        if (string.IsNullOrWhiteSpace(diagnostic) && agent.Role == "memory" && agent.ToolsReady)
            diagnostic = string.IsNullOrWhiteSpace(agent.LastToolName)
                ? "Ready; waiting for durable memory inbox work."
                : $"Last curation tool call: {agent.LastToolName}";
        if (string.IsNullOrWhiteSpace(diagnostic) && agent.Role == "research" && agent.ToolsReady)
            diagnostic = string.IsNullOrWhiteSpace(agent.LastToolName)
                ? "Ready; waiting for a bounded watch-topic mission."
                : $"Last research tool call: {agent.LastToolName}";
        messageText.Text = diagnostic;
        messageText.Visibility = string.IsNullOrWhiteSpace(diagnostic) ? Visibility.Collapsed : Visibility.Visible;
        codeText.Text = code;
        deviceText.Text = device;
        pairButton.Content = agent.Paired ? "Paired" : agent.Code is null ? "Get pairing code" : "Code active";
        pairButton.IsEnabled = !agent.Paired && agent.Code is null;
        connectButton.Content = agent.Connected || agent.DesiredConnected ? "Disconnect" : "Connect";
        connectButton.IsEnabled = agent.Paired;
    }

    private void ShowUnavailable()
    {
        PresenceState.Text = "[OFFLINE] Ren Core is not responding";
        OperatorState.Text = "[OFFLINE] Ren Core is not responding";
        MemoryState.Text = "[OFFLINE] Ren Core is not responding";
        ResearchState.Text = "[OFFLINE] Ren Core is not responding";
        PresenceState.Foreground = MediaBrushes.OrangeRed;
        OperatorState.Foreground = MediaBrushes.OrangeRed;
        MemoryState.Foreground = MediaBrushes.OrangeRed;
        ResearchState.Foreground = MediaBrushes.OrangeRed;
    }

    private void ShowPreferences(PreferenceStatus? preferences)
    {
        if (preferences is null)
        {
            AdultModeState.Text = "Adult-mode status is unavailable.";
            return;
        }
        AdultModeToggle.IsChecked = preferences.AdultMode.Enabled;
        AgeAttestationToggle.IsChecked = preferences.AdultMode.AgeAttested18Plus;
        AdultConsentToggle.IsChecked = preferences.AdultMode.ConsentAccepted;
        StatedAgeBox.Text = preferences.AdultMode.StatedAge.ToString();
        AdultModeState.Text = preferences.AdultMode.Enabled
            ? $"[ON] Adult conversation mode; age {preferences.AdultMode.StatedAge} self-attested."
            : "[OFF] Standard conversation mode.";
        AdultModeState.Foreground = preferences.AdultMode.Enabled
            ? MediaBrushes.LightGreen
            : MediaBrushes.Gold;
    }

    private void RefreshAudioDeviceList()
    {
        try
        {
            var currentInput = (InputDeviceBox.SelectedItem as AudioDeviceOption)?.Name
                ?? _audio.PreferredInputName;
            var currentOutput = (OutputDeviceBox.SelectedItem as AudioDeviceOption)?.Name
                ?? _audio.PreferredOutputName;
            var inputs = AudioBridge.EnumerateInputDevices();
            var outputs = AudioBridge.EnumerateOutputDevices();
            InputDeviceBox.ItemsSource = inputs;
            OutputDeviceBox.ItemsSource = outputs;
            InputDeviceBox.SelectedItem = FindPreferred(inputs, currentInput);
            OutputDeviceBox.SelectedItem = FindPreferred(outputs, currentOutput);
        }
        catch (Exception exc)
        {
            FooterStatus.Text = $"Could not enumerate Windows audio devices: {exc.Message}";
        }
    }

    private static AudioDeviceOption? FindPreferred(
        IReadOnlyList<AudioDeviceOption> devices, string preferred)
    {
        return devices.FirstOrDefault(device =>
                   string.Equals(device.Name, preferred, StringComparison.OrdinalIgnoreCase))
               ?? devices.FirstOrDefault(device =>
                   device.Name.Contains(preferred, StringComparison.OrdinalIgnoreCase)
                   || preferred.Contains(device.Name, StringComparison.OrdinalIgnoreCase))
               ?? devices.FirstOrDefault();
    }

    private void UpdateAudioDiagnostics()
    {
        var status = _audio.Status;
        SelectedInputText.Text = $"Active: {status.InputDevice}";
        SelectedOutputText.Text = $"Active: {status.OutputDevice}";
        AudioConnectionState.Text = status.Connected
            ? "[ONLINE] Local audio bridge connected"
            : "[OFFLINE] Local audio bridge stopped";
        AudioConnectionState.Foreground = status.Connected
            ? MediaBrushes.LightGreen
            : MediaBrushes.OrangeRed;
        VoiceListeningState.Text = _isVoiceListening()
            ? "[LISTENING] Presence accepts microphone audio"
            : "[PAUSED] Presence is not accepting audio";
        VoiceListeningState.Foreground = _isVoiceListening()
            ? MediaBrushes.LightGreen
            : MediaBrushes.Gold;
        AecState.Text = status.AecActive
            ? "Echo cancellation: active; natural interruption available"
            : "Echo cancellation: unavailable; hotkey interruption required";
        AudioCounters.Text = $"Opus frames — captured {status.FramesCaptured}, sent {status.FramesSent}, received {status.FramesReceived}";
        if (status.WakeGateEnabled)
        {
            AudioCounters.Text += status.WakeDetectorReady
                ? $" | Wake ready — {(status.WakeActive ? "open" : "private idle")}, detections {status.WakeDetections}, held {status.WakeFramesHeld}"
                : $" | Wake unavailable — {status.WakeError}";
        }
        _agents.TryGetValue("presence", out var presence);
        CloudAudioCounters.Text = presence is null
            ? "XiaoZhi forwarding — waiting for Presence status"
            : $"XiaoZhi forwarding — received {presence.AudioFramesReceived}, forwarded {presence.AudioFramesForwarded}, dropped {presence.AudioFramesDropped}"
              + $" | Wake-filtered transcripts {presence.IgnoredSttMessages}"
              + $" | ASR {presence.AsrProvider} [{string.Join(", ", presence.AsrLanguages ?? [])}]"
              + (string.IsNullOrWhiteSpace(presence.LastAsrLanguage)
                  ? ""
                  : $" | Last {presence.LastAsrLanguage}"
                    + (presence.LastAsrConfidence is null
                        ? ""
                        : $" {presence.LastAsrConfidence:P0}")
                    + (presence.LastAsrLatencyMs is null
                        ? ""
                        : $" in {presence.LastAsrLatencyMs:F0} ms"));
        AudioError.Text = status.LastError;
        AudioError.Visibility = string.IsNullOrWhiteSpace(status.LastError)
            ? Visibility.Collapsed
            : Visibility.Visible;
    }

    private void CaptureLevelChanged(object? sender, double level) =>
        Dispatcher.InvokeAsync(() => MicrophoneLevel.Value = Math.Clamp(level * 100, 0, 100));

    private void AudioDiagnosticsChanged(object? sender, AudioBridgeStatus status) =>
        Dispatcher.InvokeAsync(UpdateAudioDiagnostics);

    private async void ApplyAudioClicked(object sender, RoutedEventArgs e)
    {
        if (InputDeviceBox.SelectedItem is not AudioDeviceOption input
            || OutputDeviceBox.SelectedItem is not AudioDeviceOption output)
        {
            FooterStatus.Text = "Select both an input and an output device first.";
            return;
        }
        try
        {
            FooterStatus.Text = $"Switching voice to {input.Name} / {output.Name}...";
            await _applyAudioDevices(input.Name, output.Name);
            UpdateAudioDiagnostics();
            FooterStatus.Text = "Voice devices applied and saved.";
        }
        catch (Exception exc)
        {
            FooterStatus.Text = $"Could not apply voice devices: {exc.Message}";
            UpdateAudioDiagnostics();
        }
    }

    private async void ToggleVoiceClicked(object sender, RoutedEventArgs e)
    {
        await _toggleVoice();
        UpdateAudioDiagnostics();
    }

    private void RefreshAudioClicked(object sender, RoutedEventArgs e)
    {
        RefreshAudioDeviceList();
        UpdateAudioDiagnostics();
        FooterStatus.Text = "Windows audio device list refreshed.";
    }

    private void OpenMicSettingsClicked(object sender, RoutedEventArgs e) =>
        Open("ms-settings:privacy-microphone");

    private async void SaveAdultModeClicked(object sender, RoutedEventArgs e)
    {
        if (!int.TryParse(StatedAgeBox.Text, out var age) || age is < 18 or > 120)
        {
            FooterStatus.Text = "Enter an age from 18 to 120.";
            return;
        }
        var enabled = AdultModeToggle.IsChecked == true;
        var ageAttested = AgeAttestationToggle.IsChecked == true;
        var consentAccepted = AdultConsentToggle.IsChecked == true;
        if (enabled && (!ageAttested || !consentAccepted))
        {
            FooterStatus.Text = "Adult mode requires both the 18+ attestation and consent acknowledgement.";
            return;
        }
        try
        {
            var preferences = await _core.UpdateAdultModeAsync(
                enabled, ageAttested, age, consentAccepted);
            ShowPreferences(preferences);
            FooterStatus.Text = enabled
                ? "Adult conversation mode saved locally and enabled."
                : "Adult conversation mode saved locally and disabled.";
        }
        catch (Exception exc)
        {
            FooterStatus.Text = $"Could not save adult mode: {exc.Message}";
        }
    }

    private async void PairClicked(object sender, RoutedEventArgs e)
    {
        var role = (sender as WpfButton)?.Tag?.ToString() ?? "presence";
        try
        {
            FooterStatus.Text = $"Requesting {role} pairing code...";
            var agent = await _core.PairAsync(role);
            if (agent is not null) { _agents[role] = agent; ShowAgent(agent); }
        }
        catch (Exception exc) { FooterStatus.Text = $"Pairing failed: {exc.Message}"; }
    }

    private async void ConnectClicked(object sender, RoutedEventArgs e)
    {
        var role = (sender as WpfButton)?.Tag?.ToString() ?? "presence";
        try
        {
            _agents.TryGetValue(role, out var current);
            var shouldDisconnect = current is { Connected: true } or { DesiredConnected: true };
            FooterStatus.Text = shouldDisconnect ? $"Disconnecting {role}..." : $"Connecting {role}...";
            var agent = shouldDisconnect
                ? await _core.DisconnectAgentAsync(role)
                : await _core.ConnectAgentAsync(role);
            if (agent is not null) { _agents[role] = agent; ShowAgent(agent); }
        }
        catch (Exception exc) { FooterStatus.Text = $"Connection failed: {exc.Message}"; await RefreshAgentsAsync(); }
    }

    private void CopyPromptClicked(object sender, RoutedEventArgs e)
    {
        var role = (sender as WpfButton)?.Tag?.ToString() ?? "presence";
        var path = Path.Combine(AppContext.BaseDirectory, "personas", $"{role}.md");
        try
        {
            WpfClipboard.SetText(File.ReadAllText(path));
            FooterStatus.Text = $"{role} role introduction copied. Paste it into that XiaoZhi agent.";
        }
        catch (Exception exc) { FooterStatus.Text = $"Could not copy prompt: {exc.Message}"; }
    }

    private void CoreEventReceived(object? sender, CoreEvent message)
    {
        if (!IsVisible)
            return;
        if (message.Type is "xiaozhi.state" or "approval.requested" or "approval.decided" or "job.updated" or "timer.updated" or "timer.fired" or "memory.proposed" or "memory.curated" or "research.mission" or "research.finding" or "preferences.updated" or "core.connection")
            Dispatcher.InvokeAsync(RefreshAsync);
    }

    private void OpenConsoleClicked(object sender, RoutedEventArgs e) => Open(_consoleUrl);
    private void OpenGuideClicked(object sender, RoutedEventArgs e) => Open(FindWorkspaceFile("docs", "XIAOZHI_SETUP.md") ?? _consoleUrl);
    private void OpenDataClicked(object sender, RoutedEventArgs e) => Open(PortablePaths.DataDir);
    private async void RefreshClicked(object sender, RoutedEventArgs e) => await RefreshAsync();
    private async void MemorySearchClicked(object sender, RoutedEventArgs e) => MemoriesList.ItemsSource = await _core.GetMemoriesAsync(MemoryQuery.Text) ?? [];
    private async void ConfirmMemoryClicked(object sender, RoutedEventArgs e)
    {
        if (MemoriesList.SelectedItem is not MemoryStatus memory)
        {
            FooterStatus.Text = "Select a memory first";
            return;
        }
        try
        {
            await _core.ConfirmMemoryAsync(memory.Id);
            FooterStatus.Text = $"Confirmed memory: {memory.Title}";
            await RefreshAsync();
        }
        catch (Exception exc) { FooterStatus.Text = $"Could not confirm memory: {exc.Message}"; }
    }

    private async void ForgetMemoryClicked(object sender, RoutedEventArgs e)
    {
        if (MemoriesList.SelectedItem is not MemoryStatus memory)
        {
            FooterStatus.Text = "Select a memory first";
            return;
        }
        try
        {
            await _core.ForgetMemoryAsync(memory.Id);
            FooterStatus.Text = $"Forgot memory: {memory.Title}";
            await RefreshAsync();
        }
        catch (Exception exc) { FooterStatus.Text = $"Could not forget memory: {exc.Message}"; }
    }
    private async void ApproveClicked(object sender, RoutedEventArgs e) => await DecideAsync(true);
    private async void DenyClicked(object sender, RoutedEventArgs e) => await DecideAsync(false);

    private async void CancelTimerClicked(object sender, RoutedEventArgs e)
    {
        if (TimersList.SelectedItem is not TimerStatus timer)
        {
            FooterStatus.Text = "Select an active timer first";
            return;
        }
        try
        {
            await _core.CancelTimerAsync(timer.Id);
            FooterStatus.Text = $"Cancelled timer: {timer.Label}";
            await RefreshAsync();
        }
        catch (Exception exc) { FooterStatus.Text = $"Could not cancel timer: {exc.Message}"; }
    }

    private async Task DecideAsync(bool approved)
    {
        if (ApprovalsList.SelectedItem is not ApprovalStatus approval) { FooterStatus.Text = "Select an approval first"; return; }
        try { await _core.DecideApprovalAsync(approval.Id, approved); FooterStatus.Text = approved ? "Approved exact action" : "Denied"; await RefreshAsync(); }
        catch (Exception exc) { FooterStatus.Text = exc.Message; }
    }

    private void ShowApproval()
    {
        if (ApprovalsList.SelectedItem is ApprovalStatus approval)
            ApprovalDetail.Text = $"{approval.ToolName}\n{approval.TargetProcess} {approval.TargetWindow}\nExpires {approval.ExpiresAt.LocalDateTime:t}";
    }

    private static string? FindWorkspaceFile(params string[] parts)
    {
        var cursor = new DirectoryInfo(AppContext.BaseDirectory);
        while (cursor is not null)
        {
            var candidate = Path.Combine([cursor.FullName, .. parts]);
            if (File.Exists(candidate)) return candidate;
            cursor = cursor.Parent;
        }
        return null;
    }

    private static void Open(string target)
    {
        try { Process.Start(new ProcessStartInfo(target) { UseShellExecute = true }); }
        catch { }
    }
}
