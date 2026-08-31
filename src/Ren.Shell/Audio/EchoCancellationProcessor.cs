using System.Runtime.InteropServices;

namespace Ren.Shell.Audio;

/// <summary>
/// Thin managed wrapper over the MIT-licensed WebRTC APM binary shipped by
/// py-xiaozhi. WebRTC APM consumes 10 ms near/far PCM frames and removes Ren's
/// speaker output from the microphone before it is sent to XiaoZhi.
/// </summary>
public sealed class EchoCancellationProcessor : IDisposable
{
    private const string Library = "libwebrtc_apm.dll";
    private const int SampleRate = 16000;
    private const int FrameSamples = SampleRate / 100;

    private readonly object _sync = new();
    private IntPtr _handle;
    private IntPtr _streamConfig;

    public bool Active { get; private set; }
    public string Error { get; private set; } = "";

    public EchoCancellationProcessor(int delayMilliseconds = 80)
    {
        try
        {
            _handle = WebRTC_APM_Create();
            if (_handle == IntPtr.Zero)
                throw new InvalidOperationException("WebRTC APM instance creation failed");
            _streamConfig = WebRTC_APM_CreateStreamConfig(SampleRate, 1);
            if (_streamConfig == IntPtr.Zero)
                throw new InvalidOperationException("WebRTC APM stream creation failed");

            var config = CreateDefaultConfig();
            config.Echo.Enabled = true;
            config.HighPass.Enabled = true;
            config.NoiseSuppress.Enabled = true;
            config.NoiseSuppress.NoiseLevel = 1;
            var result = WebRTC_APM_ApplyConfig(_handle, ref config);
            if (result != 0)
                throw new InvalidOperationException($"WebRTC APM configuration failed ({result})");
            WebRTC_APM_SetStreamDelayMs(_handle, delayMilliseconds);
            Active = true;
        }
        catch (Exception exc)
        {
            Error = exc.Message;
            Dispose();
        }
    }

    public void ProcessCapture(Span<short> samples)
    {
        if (samples.Length % FrameSamples != 0)
            return;
        lock (_sync)
        {
            if (!Active)
                return;
            var input = new short[FrameSamples];
            var output = new short[FrameSamples];
            for (var offset = 0; offset < samples.Length; offset += FrameSamples)
            {
                samples.Slice(offset, FrameSamples).CopyTo(input);
                WebRTC_APM_SetStreamDelayMs(_handle, 80);
                var result = WebRTC_APM_ProcessStream(
                    _handle, input, _streamConfig, _streamConfig, output);
                if (result != 0)
                {
                    Disable($"capture processing failed ({result})");
                    return;
                }
                output.CopyTo(samples.Slice(offset, FrameSamples));
            }
        }
    }

    public void FeedSpeakerReference(ReadOnlySpan<short> samples)
    {
        if (samples.Length % FrameSamples != 0)
            return;
        lock (_sync)
        {
            if (!Active)
                return;
            var input = new short[FrameSamples];
            var output = new short[FrameSamples];
            for (var offset = 0; offset < samples.Length; offset += FrameSamples)
            {
                samples.Slice(offset, FrameSamples).CopyTo(input);
                var result = WebRTC_APM_ProcessReverseStream(
                    _handle, input, _streamConfig, _streamConfig, output);
                if (result != 0)
                {
                    Disable($"speaker-reference processing failed ({result})");
                    return;
                }
            }
        }
    }

    private void Disable(string error)
    {
        Error = error;
        Active = false;
    }

    public void Dispose()
    {
        // Destroy the native handles under the same lock the processing paths
        // use, so an in-flight ProcessCapture/FeedSpeakerReference call can
        // never race the destruction (native use-after-free).
        lock (_sync)
        {
            Active = false;
            if (_streamConfig != IntPtr.Zero)
            {
                WebRTC_APM_DestroyStreamConfig(_streamConfig);
                _streamConfig = IntPtr.Zero;
            }
            if (_handle != IntPtr.Zero)
            {
                WebRTC_APM_Destroy(_handle);
                _handle = IntPtr.Zero;
            }
        }
    }

    private static Config CreateDefaultConfig() => new()
    {
        PipelineConfig = new Pipeline
        {
            MaximumInternalProcessingRate = 48000,
            CaptureDownmixMethod = 0,
        },
        PreAmp = new PreAmplifier { FixedGainFactor = 1.0f },
        LevelAdjustment = new CaptureLevelAdjustment
        {
            PreGainFactor = 1.0f,
            PostGainFactor = 1.0f,
            MicGainEmulation = new AnalogMicGainEmulation { InitialLevel = 255 },
        },
        HighPass = new HighPassFilter { ApplyInFullBand = true },
        Echo = new EchoCanceller { EnforceHighPassFiltering = true },
        NoiseSuppress = new NoiseSuppression { NoiseLevel = 1 },
        GainControl1 = new GainController1
        {
            TargetLevelDbfs = 3,
            CompressionGainDb = 9,
            EnableLimiter = true,
            AnalogController = new AnalogGainController
            {
                ClippedLevelMin = 70,
                EnableDigitalAdaptive = true,
                ClippedLevelStep = 15,
                ClippedRatioThreshold = 0.1f,
                ClippedWaitFrames = 300,
                Predictor = new ClippingPredictor
                {
                    WindowLength = 5,
                    ReferenceWindowLength = 5,
                    ReferenceWindowDelay = 5,
                    ClippingThreshold = -1.0f,
                    CrestFactorMargin = 3.0f,
                    UsePredictedStep = true,
                },
            },
        },
        GainControl2 = new GainController2
        {
            AdaptiveController = new AdaptiveDigital
            {
                HeadroomDb = 5.0f,
                MaxGainDb = 50.0f,
                InitialGainDb = 15.0f,
                MaxGainChangeDbPerSecond = 6.0f,
                MaxOutputNoiseLevelDbfs = -50.0f,
            },
        },
    };

    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern IntPtr WebRTC_APM_Create();

    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern void WebRTC_APM_Destroy(IntPtr handle);

    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern IntPtr WebRTC_APM_CreateStreamConfig(int sampleRate, int channels);

    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern IntPtr WebRTC_APM_DestroyStreamConfig(IntPtr config);

    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern int WebRTC_APM_ApplyConfig(IntPtr handle, ref Config config);

    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern int WebRTC_APM_ProcessReverseStream(
        IntPtr handle, [In] short[] source, IntPtr sourceConfig,
        IntPtr destinationConfig, [Out] short[] destination);

    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern int WebRTC_APM_ProcessStream(
        IntPtr handle, [In] short[] source, IntPtr sourceConfig,
        IntPtr destinationConfig, [Out] short[] destination);

    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern void WebRTC_APM_SetStreamDelayMs(IntPtr handle, int delayMilliseconds);

    [StructLayout(LayoutKind.Sequential)]
    private struct Pipeline
    {
        public int MaximumInternalProcessingRate;
        [MarshalAs(UnmanagedType.I1)] public bool MultiChannelRender;
        [MarshalAs(UnmanagedType.I1)] public bool MultiChannelCapture;
        public int CaptureDownmixMethod;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct PreAmplifier
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        public float FixedGainFactor;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct AnalogMicGainEmulation
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        public int InitialLevel;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct CaptureLevelAdjustment
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        public float PreGainFactor;
        public float PostGainFactor;
        public AnalogMicGainEmulation MicGainEmulation;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct HighPassFilter
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        [MarshalAs(UnmanagedType.I1)] public bool ApplyInFullBand;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct EchoCanceller
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        [MarshalAs(UnmanagedType.I1)] public bool MobileMode;
        [MarshalAs(UnmanagedType.I1)] public bool ExportLinearAecOutput;
        [MarshalAs(UnmanagedType.I1)] public bool EnforceHighPassFiltering;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NoiseSuppression
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        public int NoiseLevel;
        [MarshalAs(UnmanagedType.I1)] public bool AnalyzeLinearAecOutputWhenAvailable;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct TransientSuppression
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ClippingPredictor
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        public int PredictorMode;
        public int WindowLength;
        public int ReferenceWindowLength;
        public int ReferenceWindowDelay;
        public float ClippingThreshold;
        public float CrestFactorMargin;
        [MarshalAs(UnmanagedType.I1)] public bool UsePredictedStep;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct AnalogGainController
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        public int StartupMinVolume;
        public int ClippedLevelMin;
        [MarshalAs(UnmanagedType.I1)] public bool EnableDigitalAdaptive;
        public int ClippedLevelStep;
        public float ClippedRatioThreshold;
        public int ClippedWaitFrames;
        public ClippingPredictor Predictor;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct GainController1
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        public int ControllerMode;
        public int TargetLevelDbfs;
        public int CompressionGainDb;
        [MarshalAs(UnmanagedType.I1)] public bool EnableLimiter;
        public AnalogGainController AnalogController;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct InputVolumeController
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct AdaptiveDigital
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        public float HeadroomDb;
        public float MaxGainDb;
        public float InitialGainDb;
        public float MaxGainChangeDbPerSecond;
        public float MaxOutputNoiseLevelDbfs;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct FixedDigital
    {
        public float GainDb;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct GainController2
    {
        [MarshalAs(UnmanagedType.I1)] public bool Enabled;
        public InputVolumeController VolumeController;
        public AdaptiveDigital AdaptiveController;
        public FixedDigital FixedController;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Config
    {
        public Pipeline PipelineConfig;
        public PreAmplifier PreAmp;
        public CaptureLevelAdjustment LevelAdjustment;
        public HighPassFilter HighPass;
        public EchoCanceller Echo;
        public NoiseSuppression NoiseSuppress;
        public TransientSuppression TransientSuppress;
        public GainController1 GainControl1;
        public GainController2 GainControl2;
    }
}
