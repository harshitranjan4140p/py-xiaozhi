using System.Media;
using System.Text.Json;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Ren.Shell.Avatar;
using Ren.Shell.Audio;
using Ren.Shell.Core;
using Ren.Shell.Interop;
using Ren.Shell.Overlay;

namespace Ren.Shell;

public partial class MainWindow : Window
{
    private const double AvatarWidth = 520;
    private const double AvatarHeight = 680;
    private readonly CoreClient _core;
    private readonly OverlayWindow _overlay;
    private readonly AudioBridge _audio;
    private readonly SemaphoreSlim _voiceLock = new(1, 1);
    private readonly DispatcherTimer _voiceWatchdog;
    private int _speakingDrainedCount;
    private ControlPanelWindow? _panel;
    private bool _listening;
    private bool _voiceWanted = true;
    private bool _presenceSpeaking;
    private bool _closed;
    private bool _hotkeyRegistered;
    private bool _visibilityHotkeyRegistered;
    private bool _escapeHotkeyRegistered;
    private bool _operatorWorking;
    private bool _gestureActive;
    private bool _avatarHidden;
    private int _voiceRecoveryRunning;
    private int _bubbleGeneration;
    private int _speechGeneration;
    private double _cursorHeadTilt;
    private double _cursorHeadPitch;
    private double _cursorEyeX;
    private double _cursorEyeY;
    private MouthViseme _mouthViseme = MouthViseme.Neutral;
    private double _visemeIntensity;
    private double _mouthOpenness;
    private double _mouthWidth = 1;
    private double _mouthPucker;
    private double _blinkAmount;
    private double _blinkStartedSeconds = double.NegativeInfinity;
    private double _nextBlinkSeconds = 2.8;
    private int _blinkSequenceRemaining;
    private DateTimeOffset _gazeOverrideUntilUtc = DateTimeOffset.MinValue;
    private PortraitMeshRenderer? _portraitMesh;
    private string _activeGesture = "idle";
    private string _currentEmotion = "neutral";
    private DateTimeOffset _gestureUntil = DateTimeOffset.MinValue;
    private DateTimeOffset _nextSpeechGesture = DateTimeOffset.MinValue;
    private double _lastPhysicsSeconds = double.NaN;
    private int _speechGestureVariant;

    public MainWindow(CoreClient core, OverlayWindow overlay)
    {
        InitializeComponent();
        _core = core;
        _overlay = overlay;
        _audio = new AudioBridge(core.BaseUri);
        LoadHalfBodyRig();
        PositionBottomRight();
        _core.EventReceived += CoreEventReceived;
        _audio.PlaybackLevelChanged += PlaybackLevelChanged;
        _audio.PlaybackVisemeChanged += PlaybackVisemeChanged;
        _audio.ConnectionFaulted += AudioConnectionFaulted;
        Loaded += async (_, _) => await RefreshStatusAsync();
        SourceInitialized += (_, _) => ConfigureWindow();
        SystemParameters.StaticPropertyChanged += SystemParametersChanged;
        CompositionTarget.Rendering += UpdateRigPhysics;
        _voiceWatchdog = new DispatcherTimer(
            TimeSpan.FromSeconds(2.5),
            DispatcherPriority.Background,
            async (_, _) => await CheckVoiceHealthAsync(),
            Dispatcher);
        _voiceWatchdog.Start();
    }

    public void TogglePanel()
    {
        _panel ??= CreateControlPanel();
        if (_panel.IsVisible) _panel.Hide(); else ShowControlPanel();
    }

    public void ShowControlPanel()
    {
        _panel ??= CreateControlPanel();
        var work = System.Windows.Forms.Screen.PrimaryScreen?.WorkingArea;
        if (work is not null)
        {
            _panel.Left = work.Value.Left + Math.Max(12, (work.Value.Width - _panel.Width) / 2);
            _panel.Top = work.Value.Top + Math.Max(12, (work.Value.Height - _panel.Height) / 2);
        }
        _panel.Show();
        if (_panel.WindowState == WindowState.Minimized)
            _panel.WindowState = WindowState.Normal;
        _panel.Activate();
        _panel.Topmost = true;
        _ = _panel.RefreshAsync();
    }

    public void RevealCompanion()
    {
        _avatarHidden = false;
        PositionBottomRight();
        HalfBodyStage.Visibility = Visibility.Visible;
        Opacity = 1;
        Show();
        Topmost = true;
        _lastPhysicsSeconds = double.NaN;
        SetGesture("happy", 1.5);
    }

    public Task HideCompanionAsync()
    {
        if (!Dispatcher.CheckAccess())
            return Dispatcher.InvokeAsync(HideCompanionAsync).Task.Unwrap();
        _avatarHidden = true;
        Hide();
        return Task.CompletedTask;
    }

    public async Task ToggleListeningAsync()
    {
        await _voiceLock.WaitAsync();
        try
        {
            if (_presenceSpeaking)
            {
                _audio.ClearPlayback();
                await _core.InterruptAsync("presence");
                _voiceWanted = true;
                _listening = true;
                _audio.SetCaptureEnabled(true);
                SetPresenceSpeaking(false);
                ShowBubble("I'm listening — go ahead.", 3);
                return;
            }

            if (!_voiceWanted || !_listening || !_audio.Running)
            {
                _voiceWanted = true;
                await _audio.StartAsync();
                try
                {
                    await _core.SetListeningAsync(
                        "presence", true, _audio.SupportsRealtimeInterruption);
                }
                catch
                {
                    await _audio.StopAsync();
                    throw;
                }
                _listening = true;
                _audio.SetCaptureEnabled(true);
                ShowBubble(_audio.SupportsRealtimeInterruption
                    ? "Listening. You can interrupt me naturally."
                    : "Listening. Press Win+Shift+R to interrupt a reply.", 4);
            }
            else
            {
                _voiceWanted = false;
                await _audio.StopAsync();
                await _core.SetListeningAsync("presence", false);
                _listening = false;
                SetPresenceSpeaking(false);
                ShowBubble("Voice paused.", 2);
            }
        }
        catch (Exception exc)
        {
            _listening = false;
            SetPresenceSpeaking(false);
            ShowBubble($"Presence unavailable: {exc.Message}", 6);
        }
        finally
        {
            _voiceLock.Release();
        }
    }

    private async Task HandleVoiceHotkeyAsync()
    {
        if (_voiceWanted && _listening && _audio.Running
            && !_presenceSpeaking && _audio.Status.WakeGateEnabled)
        {
            _audio.AuthorizeNextUtterance();
            ShowBubble("Listening for one request.", 2);
            return;
        }
        await ToggleListeningAsync();
    }

    public async Task ApplyAudioDevicesAsync(string inputName, string outputName)
    {
        await _voiceLock.WaitAsync();
        try
        {
            _audio.SavePreferredDevices(inputName, outputName);
            if (!_voiceWanted)
                return;
            try
            {
                if (_listening)
                    await _core.SetListeningAsync("presence", false);
            }
            catch { }
            await _audio.StopAsync();
            _listening = false;
            await _audio.StartAsync();
            await _core.SetListeningAsync(
                "presence", true, _audio.SupportsRealtimeInterruption);
            _listening = true;
            _audio.SetCaptureEnabled(true);
            ShowBubble($"Voice moved to {_audio.Status.InputDevice} / {_audio.Status.OutputDevice}.", 5);
        }
        finally
        {
            _voiceLock.Release();
        }
    }

    private ControlPanelWindow CreateControlPanel() => new(
        _core,
        _audio,
        ToggleListeningAsync,
        ApplyAudioDevicesAsync,
        () => _listening && _audio.Running);

    public Task<object> MoveToAsync(double x, double y, double durationSeconds, string? message)
    {
        if (!Dispatcher.CheckAccess())
            return Dispatcher.InvokeAsync(() => MoveToAsync(x, y, durationSeconds, message)).Task.Unwrap();
        if (!string.IsNullOrWhiteSpace(message))
            ShowBubble(message!, 4);
        return Task.FromResult<object>(new
        {
            ok = true,
            fixed_position = true,
            state = "fixed-half-body",
            message = "Ren stays fixed at the bottom-right; use annotations and gaze for spatial guidance.",
        });
    }

    public Task<object> PointAtAsync(
        double x, double y, double width, double height, string? label, int ttlSeconds)
    {
        if (!Dispatcher.CheckAccess())
            return Dispatcher.InvokeAsync(
                () => PointAtAsync(x, y, width, height, label, ttlSeconds)).Task.Unwrap();
        var holdSeconds = Math.Clamp(ttlSeconds, 1, 20);
        HoldGazeAtDesktopPoint(
            x + Math.Max(0, width) / 2,
            y + Math.Max(0, height) / 2,
            holdSeconds);
        SetGesture("explain", Math.Clamp(ttlSeconds, 1, 20));
        if (!string.IsNullOrWhiteSpace(label))
            ShowBubble(label!, ttlSeconds);
        return Task.FromResult<object>(new
        {
            ok = true,
            fixed_position = true,
            target = new { x, y, width, height },
            guidance = "annotation-and-gaze",
        });
    }

    public Task<object> LookAtAsync(double x, double y)
    {
        if (!Dispatcher.CheckAccess())
            return Dispatcher.InvokeAsync(() => LookAtAsync(x, y)).Task.Unwrap();
        const double holdSeconds = 2.2;
        HoldGazeAtDesktopPoint(x, y, holdSeconds);
        return Task.FromResult<object>(new { ok = true, x, y, hold_seconds = holdSeconds });
    }

    public Task<object> ActAsync(string action, double? x = null, double? y = null, string? message = null)
    {
        if (!Dispatcher.CheckAccess())
            return Dispatcher.InvokeAsync(() => ActAsync(action, x, y, message)).Task.Unwrap();
        return ActCoreAsync(action, x, y, message);
    }

    public void ResetPosition()
    {
        if (!Dispatcher.CheckAccess())
        {
            Dispatcher.Invoke(ResetPosition);
            return;
        }
        PositionBottomRight();
        ResetExpression();
        ShowBubble("Back at my fixed corner.", 2);
    }

    public void ShowBubble(string text, int ttlSeconds = 4)
    {
        if (!Dispatcher.CheckAccess())
        {
            Dispatcher.Invoke(() => ShowBubble(text, ttlSeconds));
            return;
        }
        var generation = ++_bubbleGeneration;
        SpeechText.Text = TrimDisplayText(text, 220);
        SpeechBubble.Visibility = Visibility.Visible;
        _ = HideBubbleLaterAsync(generation, Math.Clamp(ttlSeconds, 1, 30));
    }

    private Task<object> ActCoreAsync(string action, double? x, double? y, string? message)
    {
        var normalized = string.IsNullOrWhiteSpace(action)
            ? "idle"
            : action.Trim().ToLowerInvariant().Replace('_', '-');
        if (normalized is "hide" or "leave" or "go-away")
            return HideAndReportAsync();
        if (normalized is "return" or "come-back" or "appear")
        {
            RevealCompanion();
            return Task.FromResult<object>(new { ok = true, action = "return", visible = true });
        }

        if (x is not null && y is not null)
            HoldGazeAtDesktopPoint(x.Value, y.Value, 2.8);
        if (!string.IsNullOrWhiteSpace(message))
            ShowBubble(message!, 4);

        var gesture = normalized switch
        {
            "walk" or "move" => "explain",
            "jump" or "celebrate" => "happy",
            "wave" => "happy",
            _ => normalized,
        };
        SetGesture(gesture, gesture switch
        {
            "think" => 3.2,
            "explain" => 3.0,
            "shy" or "frustrated" or "confused" => 2.8,
            "surprised" or "happy" => 2.2,
            _ => 1.8,
        });
        return Task.FromResult<object>(new
        {
            ok = true,
            action = gesture,
            fixed_position = true,
        });
    }

    private async Task<object> HideAndReportAsync()
    {
        await HideCompanionAsync();
        return new { ok = true, action = "hide", visible = false };
    }

    private void SetGesture(string gesture, double seconds)
    {
        _activeGesture = string.IsNullOrWhiteSpace(gesture) ? "idle" : gesture;
        _gestureActive = _activeGesture != "idle";
        _gestureUntil = DateTimeOffset.Now.AddSeconds(seconds);
    }

    private async Task HideBubbleLaterAsync(int generation, int seconds)
    {
        await Task.Delay(TimeSpan.FromSeconds(seconds));
        if (generation == _bubbleGeneration)
            SpeechBubble.Visibility = Visibility.Collapsed;
    }

    private async Task RefreshStatusAsync()
    {
        try
        {
            var agents = await _core.GetAgentsAsync() ?? [];
            var presence = agents.FirstOrDefault(value => value.Role == "presence");
            if (presence?.Connected != true)
            {
                ShowBubble("Open Ren controls to connect Presence.", 5);
                return;
            }
            if (_voiceWanted)
                await EnsureVoiceListeningAsync(presence);
        }
        catch (Exception exc)
        {
            ShowBubble($"Ren Core is reconnecting… {exc.Message}", 5);
        }
    }

    private async Task EnsureVoiceListeningAsync(AgentStatus presence)
    {
        await _voiceLock.WaitAsync();
        try
        {
            if (!_voiceWanted || _closed)
                return;
            if (!_audio.Running)
                await _audio.StartAsync();
            if (!_listening || (!presence.Listening && !presence.Speaking))
            {
                await _core.SetListeningAsync(
                    "presence", true, _audio.SupportsRealtimeInterruption);
                _listening = true;
            }
            _audio.SetCaptureEnabled(
                !_presenceSpeaking || _audio.SupportsRealtimeInterruption);
        }
        catch (Exception exc)
        {
            _listening = false;
            ShowBubble($"Voice could not start: {exc.Message}", 7);
        }
        finally
        {
            _voiceLock.Release();
        }
    }

    private void AudioConnectionFaulted(object? sender, string message) =>
        Dispatcher.InvokeAsync(() =>
        {
            _listening = false;
            ShowBubble($"Voice link interrupted: {message}. Retrying…", 6);
            _ = RecoverVoiceAsync();
        });

    private async Task CheckVoiceHealthAsync()
    {
        if (!_voiceWanted || _closed)
            return;

        if (!_audio.Running)
        {
            _ = RecoverVoiceAsync();
            return;
        }

        if (!_audio.CheckCaptureHealth())
            return;

        if (_presenceSpeaking && _audio.BufferedPlaybackDuration <= TimeSpan.FromMilliseconds(35))
        {
            if (++_speakingDrainedCount >= 2)
            {
                SetPresenceSpeaking(false);
                _speakingDrainedCount = 0;
            }
        }
        else
        {
            _speakingDrainedCount = 0;
        }

        if (!_presenceSpeaking && Interlocked.CompareExchange(ref _voiceRecoveryRunning, 0, 0) == 0)
        {
            try
            {
                var agents = await _core.GetAgentsAsync();
                var presence = agents?.FirstOrDefault(a => a.Role == "presence");
                if (presence is not null && presence.Connected && !presence.Speaking)
                {
                    await EnsureVoiceListeningAsync(presence);
                }
            }
            catch
            {
            }
        }
    }

    private async Task RecoverVoiceAsync()
    {
        if (Interlocked.Exchange(ref _voiceRecoveryRunning, 1) != 0)
            return;
        try
        {
            var delaySeconds = 1;
            while (_voiceWanted && !_closed)
            {
                await Task.Delay(TimeSpan.FromSeconds(delaySeconds));
                await _voiceLock.WaitAsync();
                try
                {
                    if (!_voiceWanted || _closed)
                        return;
                    await _audio.StopAsync();
                    await _audio.StartAsync();
                    await _core.SetListeningAsync(
                        "presence", true, _audio.SupportsRealtimeInterruption);
                    _listening = true;
                    _audio.SetCaptureEnabled(true);
                    ShowBubble($"Voice restored on {_audio.Status.InputDevice}.", 4);
                    return;
                }
                catch
                {
                    _listening = false;
                }
                finally
                {
                    _voiceLock.Release();
                }
                delaySeconds = Math.Min(delaySeconds * 2, 30);
            }
        }
        finally
        {
            Interlocked.Exchange(ref _voiceRecoveryRunning, 0);
        }
    }

    private void CoreEventReceived(object? sender, CoreEvent message) => Dispatcher.InvokeAsync(() =>
    {
        if (message.Type == "job.updated")
        {
            var job = message.Payload.Deserialize<JobStatus>(new JsonSerializerOptions(JsonSerializerDefaults.Web));
            if (job is not null)
            {
                _operatorWorking = job.State is not ("completed" or "failed" or "cancelled");
                if (_operatorWorking)
                    SetGesture("think", 4);
                else if (job.State == "completed")
                    SetGesture("happy", 1.8);
                else
                    SetGesture(job.State == "failed" ? "concerned" : "idle", 1.8);

                var update = job.State switch
                {
                    "completed" => $"Done — {job.Progress}{JobResultPreview(job.Result)}",
                    "failed" => $"Operator stopped — {job.Error ?? job.Progress}",
                    "cancelled" => $"Cancelled — {job.Progress}",
                    _ => string.IsNullOrWhiteSpace(job.Progress)
                        ? "Operator is working in the background."
                        : job.Progress,
                };
                ShowBubble(update, job.State is "completed" or "failed" ? 12 : 5);
                if (job.State is "completed" or "failed")
                    SystemSounds.Asterisk.Play();
            }
        }
        else if (message.Type == "timer.fired")
        {
            var timer = message.Payload.Deserialize<TimerStatus>(new JsonSerializerOptions(JsonSerializerDefaults.Web));
            if (timer is not null)
            {
                SystemSounds.Exclamation.Play();
                RevealCompanion();
                ShowBubble($"Timer finished — {timer.Label}", 30);
                SetGesture("happy", 3);
            }
        }
        else if (message.Type == "approval.requested")
        {
            ShowBubble("I need your approval before I continue.", 6);
            ShowControlPanel();
        }
        else if (message.Type == "memory.proposed")
        {
            ShowBubble("I have a memory suggestion for you to review.", 8);
            ShowControlPanel();
        }
        else if (message.Type == "xiaozhi.event")
            HandleXiaoZhiEvent(message.Payload);
        else if (message.Type == "xiaozhi.state")
            _ = RefreshStatusAsync();
        else if (message.Type == "core.connection"
                 && message.Payload.TryGetProperty("connected", out var connected))
        {
            if (connected.ValueKind == JsonValueKind.False)
                ShowBubble("Ren Core is reconnecting…", 4);
            else
                _ = RefreshStatusAsync();
        }
    });

    private static string JobResultPreview(JsonElement? result)
    {
        if (result is null || result.Value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined)
            return "";
        var text = result.Value.ValueKind == JsonValueKind.String
            ? result.Value.GetString() ?? ""
            : result.Value.GetRawText();
        if (string.IsNullOrWhiteSpace(text) || text == "{}")
            return "";
        text = string.Join(" ", text.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        return $" — {TrimDisplayText(text, 240)}";
    }

    private void HandleXiaoZhiEvent(JsonElement payload)
    {
        if (!payload.TryGetProperty("role", out var role) || role.GetString() != "presence"
            || !payload.TryGetProperty("event", out var agentEvent)
            || !agentEvent.TryGetProperty("type", out var type))
            return;

        if (type.GetString() == "tts" && agentEvent.TryGetProperty("state", out var state))
        {
            if (state.GetString() is "start" or "sentence_start")
            {
                Interlocked.Increment(ref _speechGeneration);
                SetPresenceSpeaking(true);
                if (agentEvent.TryGetProperty("text", out var sentence))
                    DirectSpeechGesture(sentence.GetString() ?? "");
            }
            else if (state.GetString() == "stop")
            {
                var generation = Volatile.Read(ref _speechGeneration);
                _ = FinishPresenceSpeechAsync(generation);
            }
        }
        else if (type.GetString() is "abort" or "connection_error" or "connection_closed")
        {
            Interlocked.Increment(ref _speechGeneration);
            SetPresenceSpeaking(false);
        }
        else if (type.GetString() == "stt" && agentEvent.TryGetProperty("text", out var text))
        {
            var heard = text.GetString();
            if (!string.IsNullOrWhiteSpace(heard))
                ShowBubble($"Heard: {heard}", 2);
        }
        else if (type.GetString() == "llm"
                 && agentEvent.TryGetProperty("emotion", out var emotion))
        {
            ApplyCloudEmotion(emotion.GetString() ?? "neutral");
        }
    }

    private void DirectSpeechGesture(string text)
    {
        var lower = text.ToLowerInvariant();
        var gesture = lower.Contains('?') || lower.Contains("maybe") || lower.Contains("which")
            ? "confused"
            : lower.Contains("sorry") || lower.Contains("unfortunately") || lower.Contains("failed")
                ? "concerned"
                : lower.Contains("great") || lower.Contains("done") || lower.Contains("wonderful")
                    ? "happy"
                    : lower.Contains("first") || lower.Contains("second") || lower.Contains("because")
                        ? "explain"
                        : "talk";
        SetGesture(gesture, 2.8);
        _nextSpeechGesture = DateTimeOffset.Now.AddSeconds(1.4);
    }

    private void ApplyCloudEmotion(string emotion)
    {
        _currentEmotion = emotion.Trim().ToLowerInvariant().Replace('_', '-');
        var gesture = _currentEmotion switch
        {
            "happy" or "laughing" or "funny" or "loving" or "kiss" => "happy",
            "surprised" or "shocked" => "surprised",
            "angry" or "frustrated" => "frustrated",
            "sad" or "crying" => "sad",
            "embarrassed" or "shy" => "shy",
            "thinking" or "confused" => "confused",
            "sleepy" => "sleepy",
            "excited" or "confident" or "cool" => "happy",
            _ => "talk",
        };
        SetGesture(gesture, 3.2);
    }

    private void SetPresenceSpeaking(bool speaking)
    {
        _presenceSpeaking = speaking;
        if (speaking)
        {
            _audio.SetCaptureEnabled(_listening && _audio.SupportsRealtimeInterruption);
            _nextSpeechGesture = DateTimeOffset.Now;
        }
        else
        {
            Interlocked.Increment(ref _speechGeneration);
            _mouthViseme = MouthViseme.Neutral;
            _visemeIntensity = 0;
            _mouthOpenness = 0;
            _mouthWidth = 1;
            _mouthPucker = 0;
            if (_activeGesture == "talk")
                ResetExpression();
            _audio.SetCaptureEnabled(_listening);
        }
    }

    private async Task FinishPresenceSpeechAsync(int generation)
    {
        // XiaoZhi's TTS stop marks the end of network delivery, not necessarily
        // the end of WaveOut playback. Clearing here used to clip the last words.
        // Wait for the local audio buffer to remain drained before closing the
        // talking state; a new sentence or interruption invalidates this wait.
        await Task.Delay(100);
        var drainedChecks = 0;
        for (var check = 0; check < 50; check++)
        {
            if (_closed || generation != Volatile.Read(ref _speechGeneration))
                return;
            if (_audio.BufferedPlaybackDuration <= TimeSpan.FromMilliseconds(35))
                drainedChecks++;
            else
                drainedChecks = 0;
            if (drainedChecks >= 3)
                break;
            await Task.Delay(50);
        }
        if (!_closed && (generation == Volatile.Read(ref _speechGeneration) || _audio.BufferedPlaybackDuration <= TimeSpan.FromMilliseconds(35)))
            SetPresenceSpeaking(false);
    }

    private void PlaybackLevelChanged(object? sender, double level) =>
        Dispatcher.InvokeAsync(() =>
        {
            if (_presenceSpeaking)
                _visemeIntensity = Damp(_visemeIntensity, Math.Clamp(level, 0, 1), 24, 1.0 / 60.0);
        }, DispatcherPriority.Render);

    private void PlaybackVisemeChanged(object? sender, PlaybackVisemeEventArgs e) =>
        Dispatcher.InvokeAsync(() =>
        {
            if (!_presenceSpeaking)
                return;
            _mouthViseme = e.Viseme;
            _visemeIntensity = e.Intensity;
            _mouthOpenness = e.Openness;
            _mouthWidth = e.Width;
            _mouthPucker = e.Pucker;
        }, DispatcherPriority.Render);

    private void LoadHalfBodyRig()
    {
        var portrait = LoadHalfBodyPart("base-mouthless.png");
        _portraitMesh = new PortraitMeshRenderer(portrait);
        PortraitViewport.Children.Clear();
        PortraitViewport.Children.Add(_portraitMesh.Visual);
        var mouth = LoadHalfBodyPart("mouth-neutral.png");
        MouthUpperImage.Source = mouth;
        MouthLowerImage.Source = mouth;
        ResetExpression();
    }

    private static ImageSource LoadHalfBodyPart(string name)
    {
        var bitmap = new BitmapImage();
        bitmap.BeginInit();
        bitmap.UriSource = new Uri($"pack://application:,,,/Assets/AvatarHalfBody/Mouth/{name}");
        bitmap.CacheOption = BitmapCacheOption.OnLoad;
        bitmap.EndInit();
        bitmap.Freeze();
        return bitmap;
    }

    private void ResetExpression()
    {
        _activeGesture = "idle";
        _currentEmotion = "neutral";
        _gestureActive = false;
        ViewerLeftCheek.Opacity = 0;
        ViewerRightCheek.Opacity = 0;
    }

    private void ConfigureWindow()
    {
        var source = HwndSource.FromHwnd(new WindowInteropHelper(this).Handle);
        source.AddHook(WindowMessage);
        var style = NativeMethods.GetWindowLong(source.Handle, NativeMethods.GwlExStyle);
        NativeMethods.SetWindowLong(source.Handle, NativeMethods.GwlExStyle,
            style | NativeMethods.WsExToolWindow | NativeMethods.WsExNoActivate);
        _hotkeyRegistered = NativeMethods.RegisterHotKey(source.Handle, NativeMethods.HotkeyId,
            NativeMethods.ModWin | NativeMethods.ModShift, NativeMethods.VkR);
        // The user-selected global F10 toggle hides only the portrait; Core,
        // Telegram, timers, voice, Research, and the tray keep running.
        _visibilityHotkeyRegistered = NativeMethods.RegisterHotKey(
            source.Handle,
            NativeMethods.VisibilityHotkeyId,
            NativeMethods.ModNoRepeat,
            NativeMethods.VkF10);
        // Escape only notifies Ren that overlays should clear; the key itself
        // still reaches the focused application.
        _escapeHotkeyRegistered = NativeMethods.RegisterHotKey(
            source.Handle,
            NativeMethods.OverlayClearHotkeyId,
            NativeMethods.ModNoRepeat,
            NativeMethods.VkEscape);
        NativeMethods.SetWindowDisplayAffinity(source.Handle, NativeMethods.WdaNone);
        if (!_hotkeyRegistered)
            ShowBubble("Win+Shift+R is already in use. Use the tray or Voice controls.", 7);
        else if (!_visibilityHotkeyRegistered)
            ShowBubble("F10 is already in use. Use the Ren tray menu to hide or show me.", 7);
        if (!_escapeHotkeyRegistered)
            ShowBubble("Escape overlay clearing is unavailable because Escape is registered by another app.", 7);
    }

    private nint WindowMessage(nint hwnd, int message, nint wParam, nint lParam, ref bool handled)
    {
        const int wmHotkey = 0x0312;
        if (message == wmHotkey && wParam.ToInt32() == NativeMethods.HotkeyId)
        {
            handled = true;
            _ = HandleVoiceHotkeyAsync();
        }
        else if (message == wmHotkey && wParam.ToInt32() == NativeMethods.VisibilityHotkeyId)
        {
            handled = true;
            if (_avatarHidden)
                RevealCompanion();
            else
                _ = HideCompanionAsync();
        }
        else if (message == wmHotkey && wParam.ToInt32() == NativeMethods.OverlayClearHotkeyId)
        {
            handled = true;
            _overlay.Dispatcher.Invoke(_overlay.Clear);
        }
        return 0;
    }

    private void SetGazeFromDesktopPoint(double x, double y)
    {
        var centerX = Left + Width * 0.50;
        var centerY = Top + Height * 0.355;
        var horizontal = x - centerX;
        var vertical = y - centerY;
        _cursorHeadTilt = NormalizeGazeAxis(horizontal, 34, 1180) * 0.58;
        _cursorHeadPitch = NormalizeGazeAxis(vertical, 24, 860);
        _cursorEyeX = NormalizeGazeAxis(horizontal, 12, 690);
        _cursorEyeY = NormalizeGazeAxis(vertical, 10, 560);
    }

    private void HoldGazeAtDesktopPoint(double x, double y, double seconds)
    {
        SetGazeFromDesktopPoint(x, y);
        _gazeOverrideUntilUtc = DateTimeOffset.UtcNow.AddSeconds(Math.Clamp(seconds, 0.2, 20));
    }

    private void UpdateRigPhysics(object? sender, EventArgs args)
    {
        if (_avatarHidden)
            return;
        var time = args is RenderingEventArgs rendering
            ? rendering.RenderingTime.TotalSeconds
            : Environment.TickCount64 / 1000.0;
        var delta = double.IsNaN(_lastPhysicsSeconds)
            ? 1.0 / 60.0
            : Math.Clamp(time - _lastPhysicsSeconds, 1.0 / 240.0, 0.05);
        _lastPhysicsSeconds = time;

        if (DateTimeOffset.UtcNow >= _gazeOverrideUntilUtc)
        {
            var cursor = System.Windows.Forms.Cursor.Position;
            SetGazeFromDesktopPoint(cursor.X, cursor.Y);
        }

        if (_gestureActive && DateTimeOffset.Now >= _gestureUntil)
            ResetExpression();
        if (_operatorWorking && !_gestureActive)
            SetGesture("think", 1.0);

        var gesture = _activeGesture;
        var cheekTarget = 0.0;
        var headTiltTarget = _cursorHeadTilt;
        var emotionScaleX = 1.0;
        var emotionScaleY = 1.0;
        var expressionMouth = MouthViseme.Neutral;
        var expressionSquint = 0.0;
        var browLift = 0.0;
        var browPinch = 0.0;

        switch (gesture)
        {
            case "happy":
            case "petted":
                cheekTarget = 0.34;
                expressionMouth = MouthViseme.Ee;
                expressionSquint = 0.13;
                browLift = 0.12;
                emotionScaleY = 1.003;
                headTiltTarget += Math.Sin(time * 2.2) * 0.35;
                break;
            case "shy":
                cheekTarget = 0.58;
                expressionMouth = MouthViseme.Closed;
                expressionSquint = 0.16;
                browLift = 0.08;
                headTiltTarget -= 0.85;
                break;
            case "surprised":
                expressionMouth = MouthViseme.Oh;
                browLift = 0.92;
                emotionScaleX = 0.998;
                emotionScaleY = 1.006;
                break;
            case "frustrated":
                browLift = -0.42;
                browPinch = 0.78;
                expressionMouth = MouthViseme.Oo;
                emotionScaleX = 1.006;
                emotionScaleY = 0.998;
                headTiltTarget += Math.Sin(time * 6.0) * 0.18;
                break;
            case "concerned":
                expressionMouth = MouthViseme.Oo;
                browLift = 0.18;
                browPinch = 0.34;
                emotionScaleX = 1.006;
                emotionScaleY = 0.998;
                headTiltTarget += Math.Sin(time * 6.0) * 0.18;
                break;
            case "confused":
                expressionMouth = MouthViseme.Closed;
                browLift = 0.34;
                browPinch = 0.15;
                headTiltTarget += 0.95;
                break;
            case "sad":
                expressionMouth = MouthViseme.Closed;
                expressionSquint = 0.08;
                browLift = 0.25;
                browPinch = 0.22;
                headTiltTarget -= 0.72;
                break;
            case "sleepy":
                expressionMouth = MouthViseme.Closed;
                expressionSquint = 0.52;
                browLift = -0.20;
                headTiltTarget -= 0.55;
                break;
            case "think":
                expressionMouth = MouthViseme.Closed;
                browLift = 0.22;
                browPinch = 0.12;
                headTiltTarget += 0.65;
                break;
            case "talk":
            case "explain":
                headTiltTarget += Math.Sin(time * 1.8) * 0.22;
                break;
            case "nod":
                emotionScaleY = 1 + Math.Sin(time * 5.0) * 0.0025;
                break;
        }

        var blink = Math.Max(UpdateBlink(time), expressionSquint);
        if (_listening && !_presenceSpeaking)
        {
            browLift += 0.06;
            headTiltTarget += Math.Sin(time * 0.72) * 0.10;
        }
        _portraitMesh?.Update(
            time,
            _cursorEyeX,
            _cursorEyeY,
            blink,
            browLift,
            browPinch,
            1.0,
            headTiltTarget,
            _presenceSpeaking,
            _listening,
            _mouthOpenness,
            _visemeIntensity);

        ViewerLeftCheek.Opacity = Damp(ViewerLeftCheek.Opacity, cheekTarget, 10, delta);
        ViewerRightCheek.Opacity = Damp(ViewerRightCheek.Opacity, cheekTarget, 10, delta);
        PortraitTilt.Angle = Damp(PortraitTilt.Angle, headTiltTarget, 8, delta);
        PortraitEmotionScale.ScaleX = Damp(PortraitEmotionScale.ScaleX, emotionScaleX, 9, delta);
        PortraitEmotionScale.ScaleY = Damp(PortraitEmotionScale.ScaleY, emotionScaleY, 9, delta);
        var speechBob = _presenceSpeaking
            ? Math.Sin(time * 6.2) * (0.16 + _visemeIntensity * 0.56)
            : 0;
        PortraitAttentionShift.X = Damp(
            PortraitAttentionShift.X,
            _cursorHeadTilt * 4.2,
            5.2,
            delta);
        PortraitAttentionShift.Y = Damp(
            PortraitAttentionShift.Y,
            _cursorHeadPitch * 2.3 + speechBob,
            6.0,
            delta);

        var desiredMouth = _presenceSpeaking ? _mouthViseme : expressionMouth;
        var (openTarget, widthTarget, puckerTarget) = MouthDeformation(desiredMouth);
        if (_presenceSpeaking)
        {
            // The analyzer emits a continuous coarticulated pose. Keeping the
            // discrete viseme only for semantic shading avoids profile snaps
            // while retaining dependable motion at low TTS playback levels.
            openTarget = _mouthOpenness;
            widthTarget = _mouthWidth;
            puckerTarget = _mouthPucker;
        }

        var mouthSpeed = _presenceSpeaking ? 32 : 14;
        var openingPixels = Math.Clamp(openTarget, 0, 1) * 14.5;
        MouthUpperShift.Y = Damp(MouthUpperShift.Y, -openingPixels * 0.36, mouthSpeed, delta);
        MouthLowerShift.Y = Damp(MouthLowerShift.Y, openingPixels * 0.64, mouthSpeed, delta);
        MouthShapeScale.ScaleX = Damp(
            MouthShapeScale.ScaleX,
            widthTarget * (1 - puckerTarget * 0.08),
            mouthSpeed,
            delta);
        MouthShapeScale.ScaleY = Damp(
            MouthShapeScale.ScaleY,
            1 + openTarget * 0.08 + puckerTarget * 0.12,
            mouthSpeed,
            delta);
        MouthCavityScale.ScaleX = Damp(
            MouthCavityScale.ScaleX,
            Math.Clamp(widthTarget - puckerTarget * 0.18, 0.56, 1.12),
            mouthSpeed,
            delta);
        MouthCavityScale.ScaleY = Damp(
            MouthCavityScale.ScaleY,
            0.08 + openTarget * 1.18,
            mouthSpeed,
            delta);
        MouthCavity.Opacity = Damp(
            MouthCavity.Opacity,
            Math.Clamp((openTarget - 0.035) * 2.7, 0, 0.96),
            mouthSpeed,
            delta);
        var teethTarget = desiredMouth is MouthViseme.Ee or MouthViseme.Fv
            ? Math.Clamp(openTarget * 1.8, 0, 0.58)
            : Math.Clamp((widthTarget - 0.96) * openTarget * 3.2, 0, 0.28);
        var tongueTarget = desiredMouth is MouthViseme.Ah or MouthViseme.Oh
            ? Math.Clamp(openTarget * (1 - puckerTarget * 0.45) * 0.62, 0, 0.52)
            : 0;
        MouthTeeth.Opacity = Damp(MouthTeeth.Opacity, teethTarget, mouthSpeed, delta);
        MouthTongue.Opacity = Damp(MouthTongue.Opacity, tongueTarget, mouthSpeed, delta);

        if (_presenceSpeaking && DateTimeOffset.Now >= _nextSpeechGesture && !_operatorWorking)
        {
            _speechGestureVariant = (_speechGestureVariant + 1) % 3;
            _nextSpeechGesture = DateTimeOffset.Now.AddSeconds(1.6 + Random.Shared.NextDouble() * 1.8);
            if (_activeGesture == "idle")
                SetGesture(_speechGestureVariant == 2 ? "explain" : "talk", 2.4);
        }
    }

    private double UpdateBlink(double timeSeconds)
    {
        if (double.IsNegativeInfinity(_blinkStartedSeconds)
            && timeSeconds >= _nextBlinkSeconds)
        {
            _blinkSequenceRemaining = Random.Shared.NextDouble() < 0.16 ? 2 : 1;
            _blinkStartedSeconds = timeSeconds;
        }

        if (double.IsNegativeInfinity(_blinkStartedSeconds))
            return _blinkAmount = 0;

        var elapsed = timeSeconds - _blinkStartedSeconds;
        if (elapsed < 0.052)
            _blinkAmount = SmoothStep(0, 0.052, elapsed);
        else if (elapsed < 0.082)
            _blinkAmount = 1;
        else if (elapsed < 0.205)
            _blinkAmount = 1 - SmoothStep(0.082, 0.205, elapsed);
        else
        {
            _blinkAmount = 0;
            _blinkSequenceRemaining--;
            _blinkStartedSeconds = double.NegativeInfinity;
            if (_blinkSequenceRemaining > 0)
                _nextBlinkSeconds = timeSeconds + 0.105;
            else
                _nextBlinkSeconds = timeSeconds + 2.4 + Random.Shared.NextDouble() * 3.9;
        }
        return _blinkAmount;
    }

    private static double NormalizeGazeAxis(
        double deltaPixels,
        double deadZonePixels,
        double reachPixels)
    {
        var magnitude = Math.Abs(deltaPixels);
        if (magnitude <= deadZonePixels)
            return 0;
        var normalized = (magnitude - deadZonePixels) / Math.Max(1, reachPixels);
        return Math.CopySign(Math.Tanh(normalized * 1.35), deltaPixels);
    }

    private static double SmoothStep(double edge0, double edge1, double value)
    {
        var normalized = Math.Clamp((value - edge0) / (edge1 - edge0), 0, 1);
        return normalized * normalized * (3 - 2 * normalized);
    }

    private static (double Open, double Width, double Pucker) MouthDeformation(
        MouthViseme viseme) => viseme switch
        {
            MouthViseme.Closed => (0.02, 0.96, 0.04),
            MouthViseme.Ee => (0.20, 1.12, 0.00),
            MouthViseme.Fv => (0.10, 0.98, 0.05),
            MouthViseme.Ah => (0.88, 1.00, 0.00),
            MouthViseme.Oh => (0.72, 0.82, 0.38),
            MouthViseme.Oo => (0.36, 0.70, 0.82),
            _ => (0.00, 1.00, 0.00),
        };

    private void PositionBottomRight()
    {
        var bounds = System.Windows.Forms.Screen.PrimaryScreen?.Bounds
            ?? new System.Drawing.Rectangle(
                (int)SystemParameters.VirtualScreenLeft,
                (int)SystemParameters.VirtualScreenTop,
                (int)SystemParameters.PrimaryScreenWidth,
                (int)SystemParameters.PrimaryScreenHeight);
        Width = AvatarWidth;
        Height = AvatarHeight;
        Left = bounds.Right - AvatarWidth - 10;
        Top = bounds.Bottom - AvatarHeight;
    }

    private void SystemParametersChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName is nameof(SystemParameters.WorkArea)
            or nameof(SystemParameters.VirtualScreenWidth)
            or nameof(SystemParameters.VirtualScreenHeight))
            Dispatcher.Invoke(PositionBottomRight);
    }

    private static double Damp(double current, double target, double sharpness, double deltaSeconds) =>
        current + (target - current) * (1 - Math.Exp(-sharpness * deltaSeconds));

    private static string TrimDisplayText(string text, int max) =>
        text.Length <= max ? text : text[..(max - 1)] + "…";

    protected override async void OnClosed(EventArgs e)
    {
        _closed = true;
        _voiceWanted = false;
        _voiceWatchdog.Stop();
        SystemParameters.StaticPropertyChanged -= SystemParametersChanged;
        _core.EventReceived -= CoreEventReceived;
        _audio.PlaybackLevelChanged -= PlaybackLevelChanged;
        _audio.PlaybackVisemeChanged -= PlaybackVisemeChanged;
        _audio.ConnectionFaulted -= AudioConnectionFaulted;
        CompositionTarget.Rendering -= UpdateRigPhysics;
        await _audio.DisposeAsync();
        var hwnd = new WindowInteropHelper(this).Handle;
        if (hwnd != 0 && _hotkeyRegistered)
            NativeMethods.UnregisterHotKey(hwnd, NativeMethods.HotkeyId);
        if (hwnd != 0 && _visibilityHotkeyRegistered)
            NativeMethods.UnregisterHotKey(hwnd, NativeMethods.VisibilityHotkeyId);
        if (hwnd != 0 && _escapeHotkeyRegistered)
            NativeMethods.UnregisterHotKey(hwnd, NativeMethods.OverlayClearHotkeyId);
        base.OnClosed(e);
    }
}
