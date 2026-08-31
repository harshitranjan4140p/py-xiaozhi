using System.IO;
using System.Net.WebSockets;
using System.Text.Json;
using System.Threading.Channels;
using Concentus;
using Concentus.Enums;
using NAudio;
using NAudio.Wave;

namespace Ren.Shell.Audio;

public sealed record AudioDeviceOption(int DeviceNumber, string Name)
{
    public override string ToString() => Name;
}

public sealed record AudioBridgeStatus(
    bool Connected,
    bool CaptureEnabled,
    bool AecActive,
    string InputDevice,
    string OutputDevice,
    long FramesCaptured,
    long FramesSent,
    long FramesReceived,
    string LastError);

public sealed class AudioBridge : IAsyncDisposable
{
    private const int InputRate = 16000;
    private const int OutputRate = 16000;
    private const int FrameMilliseconds = 60;
    private const int InputSamples = InputRate * FrameMilliseconds / 1000;
    private const string DefaultPreferredDevice = "PD100X";

    private readonly Uri _baseUri;
    private readonly CancellationTokenSource _shutdown = new();
    private readonly SemaphoreSlim _lifecycleLock = new(1, 1);
    private readonly object _captureLock = new();
    private readonly List<byte> _capture = new(InputSamples * 4);
    private Channel<byte[]>? _frames;
    private CancellationTokenSource? _session;
    private ClientWebSocket? _socket;
    private WaveInEvent? _input;
    private WaveOutEvent? _output;
    private BufferedWaveProvider? _playback;
    private IOpusEncoder? _encoder;
    private IOpusDecoder? _decoder;
    private EchoCancellationProcessor? _aec;
    private Task? _sendLoop;
    private Task? _receiveLoop;
    private volatile bool _captureEnabled;
    private volatile bool _stopping;
    private int _faultSignaled;
    private string _preferredInputName;
    private string _preferredOutputName;
    private string _selectedInputName = "Not started";
    private string _selectedOutputName = "Not started";
    private string _lastError = "";
    private long _framesCaptured;
    private long _framesSent;
    private long _framesReceived;
    private readonly PlaybackVisemeAnalyzer _visemeAnalyzer = new();
    private readonly object _playbackAnalysisLock = new();

    public event EventHandler<double>? PlaybackLevelChanged;
    public event EventHandler<PlaybackVisemeEventArgs>? PlaybackVisemeChanged;
    public event EventHandler<double>? CaptureLevelChanged;
    public event EventHandler<AudioBridgeStatus>? DiagnosticsChanged;
    public event EventHandler<string>? ConnectionFaulted;

    public bool Running => _socket?.State == WebSocketState.Open;
    public bool SupportsRealtimeInterruption => Running && _aec?.Active == true;
    public TimeSpan BufferedPlaybackDuration => _playback?.BufferedDuration ?? TimeSpan.Zero;
    public string PreferredInputName => _preferredInputName;
    public string PreferredOutputName => _preferredOutputName;

    public AudioBridgeStatus Status => new(
        Running,
        _captureEnabled,
        _aec?.Active == true,
        _selectedInputName,
        _selectedOutputName,
        Interlocked.Read(ref _framesCaptured),
        Interlocked.Read(ref _framesSent),
        Interlocked.Read(ref _framesReceived),
        _lastError);

    public AudioBridge(Uri baseUri)
    {
        _baseUri = baseUri;
        var preferences = LoadPreferences();
        _preferredInputName = Environment.GetEnvironmentVariable("REN_AUDIO_INPUT_DEVICE")
            ?? preferences.InputName;
        _preferredOutputName = Environment.GetEnvironmentVariable("REN_AUDIO_OUTPUT_DEVICE")
            ?? preferences.OutputName;
    }

    public static IReadOnlyList<AudioDeviceOption> EnumerateInputDevices()
    {
        var devices = new List<AudioDeviceOption>();
        for (var index = 0; index < WaveIn.DeviceCount; index++)
        {
            var capabilities = WaveIn.GetCapabilities(index);
            devices.Add(new AudioDeviceOption(index, capabilities.ProductName));
        }
        return devices;
    }

    public static IReadOnlyList<AudioDeviceOption> EnumerateOutputDevices()
    {
        var devices = new List<AudioDeviceOption>();
        for (var index = 0; index < WaveOut.DeviceCount; index++)
        {
            var capabilities = WaveOut.GetCapabilities(index);
            devices.Add(new AudioDeviceOption(index, capabilities.ProductName));
        }
        return devices;
    }

    public void SavePreferredDevices(string inputName, string outputName)
    {
        _preferredInputName = string.IsNullOrWhiteSpace(inputName)
            ? DefaultPreferredDevice
            : inputName.Trim();
        _preferredOutputName = string.IsNullOrWhiteSpace(outputName)
            ? DefaultPreferredDevice
            : outputName.Trim();
        Directory.CreateDirectory(Path.GetDirectoryName(PreferencesPath)!);
        File.WriteAllText(
            PreferencesPath,
            JsonSerializer.Serialize(
                new AudioPreferences(_preferredInputName, _preferredOutputName),
                new JsonSerializerOptions { WriteIndented = true }));
    }

    public void SetCaptureEnabled(bool enabled)
    {
        _captureEnabled = enabled;
        if (!enabled)
        {
            lock (_captureLock)
                _capture.Clear();
            if (_frames is not null)
                while (_frames.Reader.TryRead(out _)) { }
            CaptureLevelChanged?.Invoke(this, 0);
        }
        NotifyDiagnostics();
    }

    public void ClearPlayback()
    {
        _playback?.ClearBuffer();
        PlaybackLevelChanged?.Invoke(this, 0);
        PlaybackVisemeEventArgs reset;
        lock (_playbackAnalysisLock)
            reset = _visemeAnalyzer.Reset();
        PlaybackVisemeChanged?.Invoke(this, reset);
    }

    /// <summary>Queue locally synthesized 16 kHz mono PCM for speaker playback.
    /// The same WaveOut tap and viseme analyzer that animate the mouth for
    /// XiaoZhi TTS observe this audio, so locally synthesized speech moves Ren's
    /// mouth too. No-op while the bridge is stopped.</summary>
    public void PlayLocalSamples(short[] samples)
    {
        if (samples.Length == 0)
            return;
        var bytes = new byte[samples.Length * 2];
        Buffer.BlockCopy(samples, 0, bytes, 0, bytes.Length);
        _playback?.AddSamples(bytes, 0, bytes.Length);
    }

    public async Task StartAsync()
    {
        await _lifecycleLock.WaitAsync(_shutdown.Token);
        try
        {
            if (Running)
                return;
            if (_socket is not null || _input is not null || _output is not null)
                await StopCoreAsync();

            _stopping = false;
            Interlocked.Exchange(ref _faultSignaled, 0);
            Interlocked.Exchange(ref _framesCaptured, 0);
            Interlocked.Exchange(ref _framesSent, 0);
            Interlocked.Exchange(ref _framesReceived, 0);
            _lastError = "";
            _session = CancellationTokenSource.CreateLinkedTokenSource(_shutdown.Token);
            _frames = Channel.CreateBounded<byte[]>(new BoundedChannelOptions(120)
            {
                FullMode = BoundedChannelFullMode.DropOldest,
                SingleReader = true,
                SingleWriter = true,
            });

            try
            {
                var endpoint = new UriBuilder(_baseUri)
                {
                    Scheme = _baseUri.Scheme == "https" ? "wss" : "ws",
                    Path = "/ws/audio/presence",
                }.Uri;
                _socket = new ClientWebSocket();
                await _socket.ConnectAsync(endpoint, _session.Token);

                var inputDevice = SelectDevice(EnumerateInputDevices(), _preferredInputName, "microphone");
                var outputDevice = SelectDevice(EnumerateOutputDevices(), _preferredOutputName, "speaker");
                _selectedInputName = inputDevice.Name;
                _selectedOutputName = outputDevice.Name;

                _aec = new EchoCancellationProcessor();
                _encoder = OpusCodecFactory.CreateEncoder(
                    InputRate, 1, OpusApplication.OPUS_APPLICATION_VOIP, null);
                _encoder.Bitrate = 24000;
                _decoder = OpusCodecFactory.CreateDecoder(OutputRate, 1, null);

                _playback = new BufferedWaveProvider(new WaveFormat(OutputRate, 16, 1))
                {
                    BufferDuration = TimeSpan.FromSeconds(20),
                    DiscardOnBufferOverflow = false,
                };
                _output = new WaveOutEvent
                {
                    DeviceNumber = outputDevice.DeviceNumber,
                    DesiredLatency = 100,
                    NumberOfBuffers = 4,
                };
                _output.Init(new PlaybackTapWaveProvider(_playback, AnalyzeRenderedAudio));
                _output.Play();

                _input = new WaveInEvent
                {
                    DeviceNumber = inputDevice.DeviceNumber,
                    WaveFormat = new WaveFormat(InputRate, 16, 1),
                    BufferMilliseconds = 20,
                    NumberOfBuffers = 3,
                };
                _input.DataAvailable += CaptureData;
                _input.RecordingStopped += InputRecordingStopped;
                SetCaptureEnabled(true);
                _input.StartRecording();
                _sendLoop = Task.Run(() => SendLoopAsync(_session.Token));
                _receiveLoop = Task.Run(() => ReceiveLoopAsync(_session.Token));
                NotifyDiagnostics();
            }
            catch (Exception exc)
            {
                _lastError = FriendlyError(exc);
                await StopCoreAsync();
                throw new InvalidOperationException(_lastError, exc);
            }
        }
        finally
        {
            _lifecycleLock.Release();
        }
    }

    public async Task StopAsync()
    {
        await _lifecycleLock.WaitAsync();
        try
        {
            await StopCoreAsync();
        }
        finally
        {
            _lifecycleLock.Release();
        }
    }

    private async Task StopCoreAsync()
    {
        _stopping = true;
        SetCaptureEnabled(false);
        _session?.Cancel();

        if (_input is not null)
        {
            _input.DataAvailable -= CaptureData;
            _input.RecordingStopped -= InputRecordingStopped;
            try { _input.StopRecording(); } catch { }
        }

        if (_socket?.State == WebSocketState.Open)
        {
            try
            {
                using var closeTimeout = new CancellationTokenSource(TimeSpan.FromSeconds(1));
                await _socket.CloseAsync(
                    WebSocketCloseStatus.NormalClosure, "microphone stopped", closeTimeout.Token);
            }
            catch { }
        }

        await IgnoreCompletion(_sendLoop);
        await IgnoreCompletion(_receiveLoop);
        _sendLoop = null;
        _receiveLoop = null;

        _input?.Dispose();
        _input = null;
        _output?.Stop();
        _output?.Dispose();
        _output = null;
        _playback = null;
        _socket?.Dispose();
        _socket = null;
        _aec?.Dispose();
        _aec = null;
        // Clear the frame channel and codecs under the capture lock so a
        // lingering capture callback can never observe a non-null _frames
        // with a null _encoder.
        lock (_captureLock)
        {
            _frames = null;
            _encoder = null;
            _decoder = null;
        }
        _session?.Dispose();
        _session = null;
        _stopping = false;
        PlaybackLevelChanged?.Invoke(this, 0);
        PlaybackVisemeEventArgs reset;
        lock (_playbackAnalysisLock)
            reset = _visemeAnalyzer.Reset();
        PlaybackVisemeChanged?.Invoke(this, reset);
        CaptureLevelChanged?.Invoke(this, 0);
        NotifyDiagnostics();
    }

    private void CaptureData(object? sender, WaveInEventArgs args)
    {
        if (!_captureEnabled || args.BytesRecorded <= 0)
            return;
        var captured = args.Buffer.AsSpan(0, args.BytesRecorded).ToArray();
        CaptureLevelChanged?.Invoke(this, PlaybackLevelFromBytes(captured));
        if (_aec?.Active == true && captured.Length % 2 == 0)
        {
            var samples = new short[captured.Length / 2];
            Buffer.BlockCopy(captured, 0, samples, 0, captured.Length);
            _aec.ProcessCapture(samples.AsSpan());
            Buffer.BlockCopy(samples, 0, captured, 0, captured.Length);
        }
        lock (_captureLock)
        {
            if (!_captureEnabled || _frames is null)
                return;
            _capture.AddRange(captured);
            var bytesPerFrame = InputSamples * 2;
            while (_capture.Count >= bytesPerFrame)
            {
                var pcm = new short[InputSamples];
                for (var index = 0; index < InputSamples; index++)
                    pcm[index] = (short)(_capture[index * 2] | (_capture[index * 2 + 1] << 8));
                _capture.RemoveRange(0, bytesPerFrame);
                var encoded = new byte[4096];
                var length = _encoder!.Encode(
                    pcm.AsSpan(), InputSamples, encoded.AsSpan(), encoded.Length);
                if (_frames.Writer.TryWrite(encoded[..length]))
                    Interlocked.Increment(ref _framesCaptured);
            }
        }
    }

    private void InputRecordingStopped(object? sender, StoppedEventArgs args)
    {
        if (!_stopping && args.Exception is not null)
            ReportFault($"Microphone stopped: {FriendlyError(args.Exception)}");
    }

    private async Task SendLoopAsync(CancellationToken cancellationToken)
    {
        try
        {
            await foreach (var frame in _frames!.Reader.ReadAllAsync(cancellationToken))
            {
                if (_socket?.State != WebSocketState.Open)
                    throw new WebSocketException("The local Ren audio connection closed");
                await _socket.SendAsync(
                    frame, WebSocketMessageType.Binary, true, cancellationToken);
                Interlocked.Increment(ref _framesSent);
            }
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { }
        catch (Exception exc) { ReportFault($"Audio upload stopped: {FriendlyError(exc)}"); }
    }

    private async Task ReceiveLoopAsync(CancellationToken cancellationToken)
    {
        var encoded = new byte[64 * 1024];
        var pcm = new short[OutputRate * 120 / 1000];
        try
        {
            while (_socket?.State == WebSocketState.Open)
            {
                using var stream = new MemoryStream();
                WebSocketReceiveResult result;
                do
                {
                    result = await _socket.ReceiveAsync(encoded, cancellationToken);
                    if (result.MessageType == WebSocketMessageType.Close)
                        throw new WebSocketException("The local Ren audio connection closed");
                    stream.Write(encoded, 0, result.Count);
                } while (!result.EndOfMessage);
                var frame = stream.ToArray();
                var samples = _decoder!.Decode(frame.AsSpan(), pcm.AsSpan(), pcm.Length, false);
                Interlocked.Increment(ref _framesReceived);
                var bytes = new byte[samples * 2];
                Buffer.BlockCopy(pcm, 0, bytes, 0, bytes.Length);
                _playback?.AddSamples(bytes, 0, bytes.Length);
            }
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { }
        catch (Exception exc) { ReportFault($"Audio playback stopped: {FriendlyError(exc)}"); }
    }

    private void AnalyzeRenderedAudio(short[] samples)
    {
        if (_stopping || samples.Length == 0)
            return;
        PlaybackVisemeEventArgs viseme;
        lock (_playbackAnalysisLock)
            viseme = _visemeAnalyzer.Analyze(samples, OutputRate);
        PlaybackLevelChanged?.Invoke(this, PlaybackLevel(samples));
        PlaybackVisemeChanged?.Invoke(this, viseme);

        // WebRTC APM accepts complete 10 ms frames. WaveOut normally requests
        // 40 ms with the latency settings above, but trim defensively.
        var referenceSamples = samples.Length - samples.Length % (OutputRate / 100);
        if (referenceSamples > 0)
            _aec?.FeedSpeakerReference(samples.AsSpan(0, referenceSamples));
    }

    private void ReportFault(string message)
    {
        if (_stopping || _shutdown.IsCancellationRequested
            || Interlocked.Exchange(ref _faultSignaled, 1) != 0)
            return;
        _lastError = message;
        SetCaptureEnabled(false);
        NotifyDiagnostics();
        ConnectionFaulted?.Invoke(this, message);
    }

    private static AudioDeviceOption SelectDevice(
        IReadOnlyList<AudioDeviceOption> devices, string preferredName, string kind)
    {
        if (devices.Count == 0)
            throw new InvalidOperationException($"Windows reported no {kind} devices");
        var exact = devices.FirstOrDefault(device =>
            string.Equals(device.Name, preferredName, StringComparison.OrdinalIgnoreCase));
        if (exact is not null)
            return exact;
        var fuzzy = devices.FirstOrDefault(device =>
            device.Name.Contains(preferredName, StringComparison.OrdinalIgnoreCase)
            || preferredName.Contains(device.Name, StringComparison.OrdinalIgnoreCase));
        return fuzzy ?? devices[0];
    }

    private static double PlaybackLevelFromBytes(ReadOnlySpan<byte> bytes)
    {
        if (bytes.Length < 2)
            return 0;
        var squares = 0d;
        var sampleCount = bytes.Length / 2;
        for (var index = 0; index < sampleCount; index++)
        {
            var sample = (short)(bytes[index * 2] | (bytes[index * 2 + 1] << 8));
            var normalized = sample / 32768.0;
            squares += normalized * normalized;
        }
        var rms = Math.Sqrt(squares / sampleCount);
        return Math.Clamp((rms - 0.004) / 0.12, 0, 1);
    }

    private static double PlaybackLevel(ReadOnlySpan<short> samples)
    {
        if (samples.IsEmpty)
            return 0;
        double squares = 0;
        foreach (var sample in samples)
        {
            var normalized = sample / 32768.0;
            squares += normalized * normalized;
        }
        var rms = Math.Sqrt(squares / samples.Length);
        return Math.Clamp((rms - 0.008) / 0.16, 0, 1);
    }

    private void NotifyDiagnostics() => DiagnosticsChanged?.Invoke(this, Status);

    private static async Task IgnoreCompletion(Task? task)
    {
        if (task is null)
            return;
        try { await task; }
        catch (OperationCanceledException) { }
        catch { }
    }

    private static string FriendlyError(Exception exception) => exception switch
    {
        MmException => $"Windows audio error: {exception.Message}",
        WebSocketException => $"Ren Core audio link error: {exception.Message}",
        _ => exception.Message,
    };

    private static AudioPreferences LoadPreferences()
    {
        try
        {
            if (File.Exists(PreferencesPath))
                return JsonSerializer.Deserialize<AudioPreferences>(
                           File.ReadAllText(PreferencesPath))
                       ?? new AudioPreferences(DefaultPreferredDevice, DefaultPreferredDevice);
        }
        catch { }
        return new AudioPreferences(DefaultPreferredDevice, DefaultPreferredDevice);
    }

    private static string PreferencesPath => Path.Combine(
        Ren.Shell.Core.PortablePaths.DataDir, "audio-devices.json");

    private sealed record AudioPreferences(string InputName, string OutputName);

    public async ValueTask DisposeAsync()
    {
        _shutdown.Cancel();
        await StopAsync();
        _lifecycleLock.Dispose();
        _shutdown.Dispose();
    }
}
