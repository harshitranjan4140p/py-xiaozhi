using System.IO;
using System.Media;
using System.Text.Json;
using System.Windows;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Ren.Shell.Audio;
using Ren.Shell.Core;
using Ren.Shell.Interop;
using Ren.Shell.Overlay;

namespace Ren.Shell;

public partial class MainWindow : Window
{
    private const double RestWidth = 430;
    private const double RestHeight = 370;
    private const double ActionWidth = 470;
    private const double ActionHeight = 780;
    private readonly CoreClient _core;
    private readonly OverlayWindow _overlay;
    private readonly AudioBridge _audio;
    private readonly SemaphoreSlim _voiceLock = new(1, 1);
    private readonly DispatcherTimer _cursorTimer;
    private readonly DispatcherTimer _blinkTimer;
    private readonly DispatcherTimer _autonomyTimer;
    private readonly DispatcherTimer _physicsTimer;
    private ImageSource? _idleFrame;
    private ImageSource? _talkSoftFrame;
    private ImageSource? _talkWideFrame;
    private ImageSource? _blinkFrame;
    private ImageSource? _pointLeftFrame;
    private ImageSource? _pointRightFrame;
    private ImageSource? _fullBodyFrame;
    private ImageSource? _fullBodyPointLeftFrame;
    private ImageSource? _fullBodyPointRightFrame;
    private ControlPanelWindow? _panel;
    private bool _listening;
    private bool _voiceWanted = true;
    private bool _presenceSpeaking;
    private bool _closed;
    private bool _hotkeyRegistered;
    private int _voiceRecoveryRunning;
    private bool _gestureActive;
    private double _speechLevel;
    private double _anchorLeft;
    private double _anchorTop;
    private int _bubbleGeneration;
    private int _motionGeneration;
    private DateTimeOffset _autonomyPausedUntil = DateTimeOffset.MinValue;
    private DateTimeOffset _lastAutonomousMove = DateTimeOffset.MinValue;
    private double _physicsPreviousLeft;
    private double _physicsAngle;
    private double _physicsAngularVelocity;
    private double _ponytailAngle;
    private double _ponytailVelocity;
    private double _bangAngle;
    private double _bangVelocity;
    private bool _actionForm;
    private bool _operatorWorking;
    private int _formGeneration;

    public MainWindow(CoreClient core, OverlayWindow overlay)
    {
        InitializeComponent();
        _core = core;
        _overlay = overlay;
        _audio = new AudioBridge(core.BaseUri);
        LoadCharacterFrames();
        RestorePosition();
        _core.EventReceived += CoreEventReceived;
        _audio.PlaybackLevelChanged += PlaybackLevelChanged;
        _audio.ConnectionFaulted += AudioConnectionFaulted;
        Loaded += async (_, _) => await RefreshStatusAsync();
        SourceInitialized += (_, _) => ConfigureWindow();
        SystemParameters.StaticPropertyChanged += SystemParametersChanged;

        _cursorTimer = new DispatcherTimer(
            TimeSpan.FromMilliseconds(60), DispatcherPriority.Background, FollowCursor, Dispatcher);
        _blinkTimer = new DispatcherTimer(
            TimeSpan.FromSeconds(4.2), DispatcherPriority.Background, Blink, Dispatcher);
        _autonomyTimer = new DispatcherTimer(
            TimeSpan.FromSeconds(12), DispatcherPriority.Background, AutonomousReposition, Dispatcher);
        _physicsPreviousLeft = Left;
        _physicsTimer = new DispatcherTimer(
            TimeSpan.FromMilliseconds(33), DispatcherPriority.Render, UpdateRigPhysics, Dispatcher);
        _cursorTimer.Start();
        _blinkTimer.Start();
        _autonomyTimer.Start();
        _physicsTimer.Start();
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
        ClampToVirtualScreen();
        if (_actionForm)
            FullBodyStage.Visibility = Visibility.Visible;
        else
            RestStage.Visibility = Visibility.Visible;
        Show();
        Topmost = true;
        Opacity = 1;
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
        return MoveToCoreAsync(x, y, durationSeconds, message);
    }

    public Task<object> PointAtAsync(
        double x, double y, double width, double height, string? label, int ttlSeconds)
    {
        if (!Dispatcher.CheckAccess())
            return Dispatcher.InvokeAsync(
                () => PointAtAsync(x, y, width, height, label, ttlSeconds)).Task.Unwrap();
        return PointAtCoreAsync(x, y, width, height, label, ttlSeconds);
    }

    public Task<object> LookAtAsync(double x, double y)
    {
        if (!Dispatcher.CheckAccess())
            return Dispatcher.InvokeAsync(() => LookAtAsync(x, y)).Task.Unwrap();
        var centerX = Left + Width / 2;
        var centerY = Top + Height / 2;
        CharacterShift.X = Math.Clamp((x - centerX) / 90.0, -7, 7);
        CharacterTilt.Angle = Math.Clamp((x - centerX) / 300.0, -3.5, 3.5);
        CharacterScale.ScaleY = 1 + Math.Clamp((y - centerY) / 6000.0, -0.01, 0.01);
        return Task.FromResult<object>(new { ok = true, x, y });
    }

    public void ResetPosition()
    {
        if (!Dispatcher.CheckAccess())
        {
            Dispatcher.Invoke(ResetPosition);
            return;
        }
        _motionGeneration++;
        _operatorWorking = false;
        _gestureActive = false;
        ShowFullBodyNeutralPose();
        if (_actionForm)
        {
            FullBodyStage.Visibility = Visibility.Collapsed;
            FullBodyStage.Opacity = 0;
            RestStage.Visibility = Visibility.Visible;
            Width = RestWidth;
            Height = RestHeight;
            _actionForm = false;
        }
        ClearWindowAnimations();
        PositionAboveTaskbar();
        SavePosition();
        ShowBubble("Back at my home position.", 2);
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

    private async Task<object> MoveToCoreAsync(
        double x, double y, double durationSeconds, string? message)
    {
        _gestureActive = false;
        ShowFullBodyNeutralPose();
        ShowActionForm();
        var generation = ++_motionGeneration;
        var (left, top) = ClampPosition(x, y);
        var duration = Math.Clamp(durationSeconds, 0.1, 3);
        await AnimateWindowAsync(left, top, duration, generation);
        if (!string.IsNullOrWhiteSpace(message))
            ShowBubble(message!, 4);
        _ = SettleToRestLaterAsync(2.2);
        return new { ok = true, left, top };
    }

    private async Task<object> PointAtCoreAsync(
        double x, double y, double width, double height, string? label, int ttlSeconds)
    {
        _gestureActive = false;
        ShowFullBodyNeutralPose();
        ShowActionForm();
        var generation = ++_motionGeneration;
        var returnLeft = _anchorLeft + (RestWidth - ActionWidth) / 2;
        var returnTop = _anchorTop + RestHeight - ActionHeight;
        var centerX = x + Math.Max(0, width) / 2;
        var centerY = y + Math.Max(0, height) / 2;
        var virtualLeft = SystemParameters.VirtualScreenLeft;
        var virtualRight = virtualLeft + SystemParameters.VirtualScreenWidth;
        var roomOnLeft = centerX - virtualLeft;
        var roomOnRight = virtualRight - centerX;
        var standOnLeft = roomOnLeft >= Width + 46 || roomOnLeft >= roomOnRight;
        var desiredLeft = standOnLeft ? centerX - Width - 38 : centerX + 38;
        var desiredTop = centerY - Height * 0.58;
        var (left, top) = ClampPosition(desiredLeft, desiredTop);

        await AnimateWindowAsync(left, top, 0.42, generation);
        if (generation != _motionGeneration)
            return new { ok = false, state = "superseded" };

        _gestureActive = true;
        ShowFullBodyPointPose(standOnLeft ? _fullBodyPointRightFrame : _fullBodyPointLeftFrame);
        SetFrame(standOnLeft ? _pointRightFrame : _pointLeftFrame);
        if (!string.IsNullOrWhiteSpace(label))
            ShowBubble(label!, ttlSeconds);
        await Task.Delay(TimeSpan.FromSeconds(Math.Clamp(ttlSeconds, 1, 20)));

        if (generation == _motionGeneration)
        {
            _gestureActive = false;
            ShowFullBodyNeutralPose();
            SetRestingFrame();
            await AnimateWindowAsync(returnLeft, returnTop, 0.42, generation);
            _ = SettleToRestLaterAsync(0.25);
        }
        return new { ok = true, target = new { x, y, width, height }, side = standOnLeft ? "left" : "right" };
    }

    private async Task AnimateWindowAsync(double left, double top, double seconds, int generation)
    {
        var easing = new QuadraticEase { EasingMode = EasingMode.EaseInOut };
        var horizontalDistance = left - Left;
        var lean = Math.Clamp(horizontalDistance / 85.0, -5.5, 5.5);
        var leanAnimation = new DoubleAnimationUsingKeyFrames();
        leanAnimation.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(0)));
        leanAnimation.KeyFrames.Add(new EasingDoubleKeyFrame(
            lean, KeyTime.FromPercent(0.32), new QuadraticEase { EasingMode = EasingMode.EaseOut }));
        leanAnimation.KeyFrames.Add(new EasingDoubleKeyFrame(
            0, KeyTime.FromPercent(1), new ElasticEase { EasingMode = EasingMode.EaseOut, Oscillations = 1, Springiness = 5 }));
        leanAnimation.Duration = TimeSpan.FromSeconds(seconds);
        MotionLean.BeginAnimation(RotateTransform.AngleProperty, leanAnimation);
        BeginAnimation(LeftProperty, new DoubleAnimation(Left, left, TimeSpan.FromSeconds(seconds)) { EasingFunction = easing });
        BeginAnimation(TopProperty, new DoubleAnimation(Top, top, TimeSpan.FromSeconds(seconds)) { EasingFunction = easing });
        await Task.Delay(TimeSpan.FromSeconds(seconds));
        if (generation != _motionGeneration)
            return;
        ClearWindowAnimations();
        Left = left;
        Top = top;
    }

    private void ClearWindowAnimations()
    {
        BeginAnimation(LeftProperty, null);
        BeginAnimation(TopProperty, null);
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
                    ShowActionForm();
                else
                    _ = SettleToRestLaterAsync(2.5);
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
            if (state.GetString() == "start")
                SetPresenceSpeaking(true);
            else if (state.GetString() == "stop")
            {
                _audio.ClearPlayback();
                SetPresenceSpeaking(false);
            }
        }
        else if (type.GetString() == "stt" && agentEvent.TryGetProperty("text", out var text))
        {
            var heard = text.GetString();
            if (!string.IsNullOrWhiteSpace(heard))
                ShowBubble($"Heard: {heard}", 2);
        }
    }

    private void SetPresenceSpeaking(bool speaking)
    {
        _presenceSpeaking = speaking;
        if (speaking)
        {
            _audio.SetCaptureEnabled(_listening && _audio.SupportsRealtimeInterruption);
            CharacterScale.ScaleX = 1.012;
            CharacterScale.ScaleY = 1.012;
        }
        else
        {
            _speechLevel = 0;
            SetRestingFrame();
            CharacterScale.ScaleX = 1;
            CharacterScale.ScaleY = 1;
            FullBodyMouthScale.ScaleX = 1;
            FullBodyMouthScale.ScaleY = 1;
            _audio.SetCaptureEnabled(_listening);
        }
    }

    private void PlaybackLevelChanged(object? sender, double level) =>
        Dispatcher.InvokeAsync(() => ApplySpeechLevel(level), DispatcherPriority.Render);

    private void ApplySpeechLevel(double level)
    {
        if (!_presenceSpeaking || _gestureActive)
            return;
        _speechLevel = _speechLevel * 0.52 + level * 0.48;
        SetFrame(_speechLevel switch
        {
            > 0.58 => _talkWideFrame,
            > 0.14 => _talkSoftFrame,
            _ => _idleFrame,
        });
        FullBodyMouthScale.ScaleX = 1 + Math.Clamp(_speechLevel * 0.08, 0, 0.08);
        FullBodyMouthScale.ScaleY = 1 + Math.Clamp(_speechLevel * 0.72, 0, 0.72);
        CharacterTilt.Angle = Math.Clamp(CharacterTilt.Angle + (_speechLevel - 0.25) * 0.12, -2.5, 2.5);
    }

    private void LoadCharacterFrames()
    {
        _idleFrame = LoadFrame("idle.png");
        _talkSoftFrame = LoadFrame("talk-soft.png");
        _talkWideFrame = LoadFrame("talk-wide.png");
        _blinkFrame = LoadFrame("blink.png");
        _pointLeftFrame = LoadFrame("point-left.png");
        _pointRightFrame = LoadFrame("point-right.png");
        _fullBodyFrame = LoadFrame("ren-fullbody-action-v1.png", 900);
        _fullBodyPointLeftFrame = LoadFrame("ren-fullbody-point-left-v1.png", 900);
        _fullBodyPointRightFrame = LoadFrame("ren-fullbody-point-right-v1.png", 900);
        FullBodyBaseImage.Source = _fullBodyFrame;
        FullBodyPonytailImage.Source = _fullBodyFrame;
        FullBodyLeftEyeImage.Source = _fullBodyFrame;
        FullBodyRightEyeImage.Source = _fullBodyFrame;
        FullBodyMouthImage.Source = _fullBodyFrame;
        ShowFullBodyNeutralPose();
        SetFrame(_idleFrame);
    }

    private void ShowFullBodyNeutralPose()
    {
        FullBodyPoseImage.Visibility = Visibility.Collapsed;
        FullBodyNeutralRig.Visibility = Visibility.Visible;
    }

    private void ShowFullBodyPointPose(ImageSource? source)
    {
        if (source is null)
        {
            ShowFullBodyNeutralPose();
            return;
        }
        FullBodyPoseImage.Source = source;
        FullBodyNeutralRig.Visibility = Visibility.Collapsed;
        FullBodyPoseImage.Visibility = Visibility.Visible;
    }

    private static ImageSource LoadFrame(string name, int decodeWidth = 640)
    {
        var bitmap = new BitmapImage();
        bitmap.BeginInit();
        bitmap.UriSource = new Uri($"pack://application:,,,/Assets/Avatar/{name}");
        bitmap.CacheOption = BitmapCacheOption.OnLoad;
        // Decode near the actual desktop display width to preserve sharpness
        // without retaining every source master at full resolution.
        bitmap.DecodePixelWidth = decodeWidth;
        bitmap.EndInit();
        bitmap.Freeze();
        return bitmap;
    }

    private async void Blink(object? sender, EventArgs args)
    {
        _blinkTimer.Interval = TimeSpan.FromSeconds(3.4 + Random.Shared.NextDouble() * 2.8);
        if (_presenceSpeaking || _gestureActive)
            return;
        if (_actionForm)
        {
            FullBodyLeftEyeBlink.ScaleY = 0.08;
            FullBodyRightEyeBlink.ScaleY = 0.08;
            await Task.Delay(135);
            FullBodyLeftEyeBlink.ScaleY = 1;
            FullBodyRightEyeBlink.ScaleY = 1;
            return;
        }
        SetFrame(_blinkFrame, layered: false);
        await Task.Delay(135);
        SetRestingFrame();
    }

    private void SetRestingFrame()
    {
        if (!_gestureActive)
            SetFrame(_idleFrame);
    }

    private void SetFrame(ImageSource? source, bool layered = true)
    {
        if (source is null)
            return;
        CharacterImage.Source = source;
        PonytailImage.Source = source;
        LeftEyeImage.Source = source;
        RightEyeImage.Source = source;
        LeftSideHairImage.Source = source;
        RightSideHairImage.Source = source;
        LeftBangImage.Source = source;
        RightBangImage.Source = source;
        FullFrameImage.Source = source;
        LayeredRigCanvas.Visibility = layered ? Visibility.Visible : Visibility.Collapsed;
        FullFrameImage.Visibility = layered ? Visibility.Collapsed : Visibility.Visible;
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
        // Keep the companion visible in OBS, Game Bar, Teams, and ordinary
        // desktop recordings. The controls/annotation windows remain excluded.
        NativeMethods.SetWindowDisplayAffinity(source.Handle, NativeMethods.WdaNone);
        if (!_hotkeyRegistered)
            ShowBubble("Win+Shift+R is already in use. Use the tray or Voice controls.", 7);
    }

    private nint WindowMessage(nint hwnd, int message, nint wParam, nint lParam, ref bool handled)
    {
        const int wmHotkey = 0x0312;
        if (message == wmHotkey && wParam.ToInt32() == NativeMethods.HotkeyId)
        {
            handled = true;
            _ = ToggleListeningAsync();
        }
        return 0;
    }

    private void FollowCursor(object? sender, EventArgs args)
    {
        if (_gestureActive)
            return;
        var cursor = System.Windows.Forms.Cursor.Position;
        var centerX = Left + Width / 2;
        var centerY = Top + Height * 0.39;
        var dx = Math.Clamp((cursor.X - centerX) / 130.0, -5.5, 5.5);
        var eyeX = Math.Clamp((cursor.X - centerX) / 34.0, -10.5, 10.5);
        var eyeY = Math.Clamp((cursor.Y - centerY) / 42.0, -6.5, 6.5);
        if (_actionForm)
        {
            FullBodyShift.X += (dx * 0.75 - FullBodyShift.X) * 0.22;
            FullBodyShift.Y += (Math.Clamp((cursor.Y - centerY) / 420.0, -2.5, 2.5)
                - FullBodyShift.Y) * 0.18;
            FullBodyTilt.Angle += (Math.Clamp(dx * 0.24, -1.7, 1.7)
                - FullBodyTilt.Angle) * 0.20;
            var actionEyeX = Math.Clamp((cursor.X - centerX) / 95.0, -4.2, 4.2);
            var actionEyeY = Math.Clamp((cursor.Y - centerY) / 135.0, -2.8, 2.8);
            FullBodyLeftEyeShift.X += (actionEyeX - FullBodyLeftEyeShift.X) * 0.28;
            FullBodyLeftEyeShift.Y += (actionEyeY - FullBodyLeftEyeShift.Y) * 0.28;
            FullBodyRightEyeShift.X += (actionEyeX - FullBodyRightEyeShift.X) * 0.28;
            FullBodyRightEyeShift.Y += (actionEyeY - FullBodyRightEyeShift.Y) * 0.28;
            return;
        }
        CharacterShift.X = dx;
        LeftEyeShift.X += (eyeX - LeftEyeShift.X) * 0.28;
        LeftEyeShift.Y += (eyeY - LeftEyeShift.Y) * 0.28;
        RightEyeShift.X += (eyeX - RightEyeShift.X) * 0.28;
        RightEyeShift.Y += (eyeY - RightEyeShift.Y) * 0.28;
        if (!_presenceSpeaking)
            CharacterTilt.Angle = Math.Clamp(dx * 0.34, -1.8, 1.8);
    }

    private void UpdateRigPhysics(object? sender, EventArgs args)
    {
        var horizontalMotion = Left - _physicsPreviousLeft;
        _physicsPreviousLeft = Left;
        var targetAngle = Math.Clamp(-horizontalMotion * 0.16, -4.2, 4.2);
        _physicsAngularVelocity += (targetAngle - _physicsAngle) * 0.22;
        _physicsAngularVelocity *= 0.70;
        _physicsAngle += _physicsAngularVelocity;
        if (Math.Abs(_physicsAngle) < 0.002 && Math.Abs(_physicsAngularVelocity) < 0.002)
        {
            _physicsAngle = 0;
            _physicsAngularVelocity = 0;
        }
        PhysicsSway.Angle = _physicsAngle;

        var cursor = System.Windows.Forms.Cursor.Position;
        var cursorPull = Math.Clamp((cursor.X - (Left + Width / 2)) / 240.0, -1.0, 1.0);
        var ponytailTarget = Math.Clamp(-horizontalMotion * 0.75 + cursorPull * 1.4, -7.5, 7.5);
        _ponytailVelocity += (ponytailTarget - _ponytailAngle) * 0.12;
        _ponytailVelocity *= 0.82;
        _ponytailAngle += _ponytailVelocity;
        PonytailPhysics.Angle = _ponytailAngle;
        PonytailShift.Y = Math.Abs(_ponytailAngle) * 0.42;

        var bangTarget = Math.Clamp(-horizontalMotion * 0.22 + cursorPull * 0.35, -2.2, 2.2);
        _bangVelocity += (bangTarget - _bangAngle) * 0.18;
        _bangVelocity *= 0.72;
        _bangAngle += _bangVelocity;
        LeftBangPhysics.Angle = _bangAngle;
        RightBangPhysics.Angle = -_bangAngle * 0.72;
        LeftSideHairPhysics.Angle = _ponytailAngle * 0.22;
        RightSideHairPhysics.Angle = -_ponytailAngle * 0.18;
        FullBodyPhysicsSway.Angle = _physicsAngle * 0.72;
        FullBodyPonytailPhysics.Angle = _ponytailAngle * 0.72;
        FullBodyPonytailShift.Y = Math.Abs(_ponytailAngle) * 0.28;
        FullBodyBreath.ScaleX = 1 + Math.Sin(DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 950.0) * 0.0018;
        FullBodyBreath.ScaleY = 1 + Math.Sin(DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 950.0) * 0.0045;
    }

    private void ShowActionForm()
    {
        if (!_gestureActive)
            ShowFullBodyNeutralPose();
        if (_actionForm)
            return;
        _formGeneration++;
        var bottom = Top + Height;
        var center = Left + Width / 2;
        _actionForm = true;
        Width = ActionWidth;
        Height = ActionHeight;
        Left = center - Width / 2;
        Top = bottom - Height;
        var clamped = ClampPosition(Left, Top);
        Left = clamped.Left;
        Top = clamped.Top;
        RestStage.Visibility = Visibility.Collapsed;
        FullBodyStage.Visibility = Visibility.Visible;
        FullBodyStage.BeginAnimation(OpacityProperty, new DoubleAnimation(
            0, 1, TimeSpan.FromMilliseconds(180)));
        FullBodyStage.Opacity = 1;
        _physicsPreviousLeft = Left;
    }

    private async Task SettleToRestLaterAsync(double delaySeconds)
    {
        var generation = ++_formGeneration;
        await Task.Delay(TimeSpan.FromSeconds(Math.Max(0, delaySeconds)));
        if (generation != _formGeneration || _operatorWorking || _gestureActive || !_actionForm)
            return;
        await Dispatcher.InvokeAsync(() =>
        {
            ShowFullBodyNeutralPose();
            FullBodyStage.BeginAnimation(OpacityProperty, null);
            FullBodyStage.Opacity = 0;
            FullBodyStage.Visibility = Visibility.Collapsed;
            Width = RestWidth;
            Height = RestHeight;
            Left = _anchorLeft;
            Top = _anchorTop;
            RestStage.Visibility = Visibility.Visible;
            _actionForm = false;
            _physicsPreviousLeft = Left;
            ClampToVirtualScreen();
        });
    }

    private async void AutonomousReposition(object? sender, EventArgs args)
    {
        var now = DateTimeOffset.Now;
        if (_closed || !_listening || _presenceSpeaking || _gestureActive
            || _panel?.IsVisible == true || now < _autonomyPausedUntil
            || now - _lastAutonomousMove < TimeSpan.FromSeconds(45))
            return;

        var cursor = System.Windows.Forms.Cursor.Position;
        var activeScreen = System.Windows.Forms.Screen.FromPoint(cursor);
        var avatarCenter = new System.Drawing.Point(
            (int)Math.Round(Left + Width / 2),
            (int)Math.Round(Top + Height / 2));
        var avatarScreen = System.Windows.Forms.Screen.FromPoint(avatarCenter);
        if (string.Equals(activeScreen.DeviceName, avatarScreen.DeviceName, StringComparison.OrdinalIgnoreCase))
            return;

        var work = activeScreen.WorkingArea;
        var placeOnRight = cursor.X < work.Left + work.Width / 2;
        var targetLeft = placeOnRight ? work.Right - Width - 18 : work.Left + 18;
        var targetTop = work.Bottom - Height - 8;
        _lastAutonomousMove = now;
        await MoveToCoreAsync(targetLeft, targetTop, 0.78, null);
    }

    private void CharacterMouseDown(object sender, MouseButtonEventArgs e)
    {
        if (e.ClickCount == 2)
        {
            TogglePanel();
            e.Handled = true;
            return;
        }
        if (e.LeftButton != MouseButtonState.Pressed)
            return;
        _motionGeneration++;
        _gestureActive = false;
        ClearWindowAnimations();
        try
        {
            DragMove();
            ClampToVirtualScreen();
            SavePosition();
            _autonomyPausedUntil = DateTimeOffset.Now.AddMinutes(2);
        }
        catch (InvalidOperationException) { }
        e.Handled = true;
    }

    private void RestorePosition()
    {
        try
        {
            if (File.Exists(PositionPath))
            {
                var position = JsonSerializer.Deserialize<SavedPosition>(File.ReadAllText(PositionPath));
                if (position is not null && double.IsFinite(position.Left) && double.IsFinite(position.Top))
                {
                    var clamped = ClampPosition(position.Left, position.Top);
                    Left = _anchorLeft = clamped.Left;
                    Top = _anchorTop = clamped.Top;
                    return;
                }
            }
        }
        catch { }
        PositionAboveTaskbar();
    }

    private void SavePosition()
    {
        if (_actionForm)
        {
            _anchorLeft = Left + (Width - RestWidth) / 2;
            _anchorTop = Top + Height - RestHeight;
        }
        else
        {
            _anchorLeft = Left;
            _anchorTop = Top;
        }
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(PositionPath)!);
            File.WriteAllText(PositionPath, JsonSerializer.Serialize(
                new SavedPosition(_anchorLeft, _anchorTop)));
        }
        catch { }
    }

    private void PositionAboveTaskbar()
    {
        var work = SystemParameters.WorkArea;
        Left = _anchorLeft = work.Right - Width - 18;
        Top = _anchorTop = work.Bottom - Height - 8;
    }

    private void ClampToVirtualScreen()
    {
        var position = ClampPosition(Left, Top);
        Left = position.Left;
        Top = position.Top;
        if (!_actionForm)
        {
            _anchorLeft = Left;
            _anchorTop = Top;
        }
    }

    private (double Left, double Top) ClampPosition(double left, double top)
    {
        var minLeft = SystemParameters.VirtualScreenLeft - Width * 0.18;
        var maxLeft = SystemParameters.VirtualScreenLeft + SystemParameters.VirtualScreenWidth - Width * 0.38;
        var minTop = SystemParameters.VirtualScreenTop - Height * 0.08;
        var maxTop = SystemParameters.VirtualScreenTop + SystemParameters.VirtualScreenHeight - Height * 0.42;
        return (Math.Clamp(left, minLeft, maxLeft), Math.Clamp(top, minTop, maxTop));
    }

    private void SystemParametersChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName is nameof(SystemParameters.WorkArea) or nameof(SystemParameters.VirtualScreenWidth)
            or nameof(SystemParameters.VirtualScreenHeight))
            Dispatcher.Invoke(ClampToVirtualScreen);
    }

    private static string TrimDisplayText(string text, int max) =>
        text.Length <= max ? text : text[..(max - 1)] + "…";

    private static string PositionPath => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Ren", "avatar-position.json");

    protected override async void OnClosed(EventArgs e)
    {
        _closed = true;
        _voiceWanted = false;
        SystemParameters.StaticPropertyChanged -= SystemParametersChanged;
        _core.EventReceived -= CoreEventReceived;
        _audio.PlaybackLevelChanged -= PlaybackLevelChanged;
        _audio.ConnectionFaulted -= AudioConnectionFaulted;
        _cursorTimer.Stop();
        _blinkTimer.Stop();
        _autonomyTimer.Stop();
        _physicsTimer.Stop();
        await _audio.DisposeAsync();
        var hwnd = new WindowInteropHelper(this).Handle;
        if (hwnd != 0 && _hotkeyRegistered)
            NativeMethods.UnregisterHotKey(hwnd, NativeMethods.HotkeyId);
        base.OnClosed(e);
    }

    private sealed record SavedPosition(double Left, double Top);
}
