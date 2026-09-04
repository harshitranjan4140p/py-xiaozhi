using System.Text.Json;
using System.Drawing;
using Ren.Shell.Audio;
using Ren.Shell.Core;
using Ren.Shell.Tools;
using Xunit;

namespace Ren.Shell.Tests;

public sealed class ContractTests
{
    [Fact]
    public void AgentStatus_UsesSnakeCaseWireFields()
    {
        const string payload = """
            {"role":"presence","state":"connected","paired":true,"connected":true,"tools_ready":true,"desired_connected":true,
             "device_id":"02:00:00:00:00:01","client_id":"client","code":null,
             "message":"","authorization_url":"https://example.test",
             "listening":true,"speaking":false,"continuous_listening":true,
             "audio_frames_received":120,"audio_frames_forwarded":118,"audio_frames_dropped":2,
             "ignored_stt_messages":7,"wake_word_required":true,
             "asr_provider":"xiaozhi-cloud-auto","asr_languages":["en-IN","hi-IN"],
             "last_asr_language":"hi-IN+en-IN","last_asr_confidence":0.91,"last_asr_latency_ms":245.5}
            """;
        var value = JsonSerializer.Deserialize<AgentStatus>(payload, new JsonSerializerOptions(JsonSerializerDefaults.Web));
        Assert.NotNull(value);
        Assert.Equal("02:00:00:00:00:01", value.DeviceId);
        Assert.True(value.Connected);
        Assert.True(value.ToolsReady);
        Assert.True(value.DesiredConnected);
        Assert.True(value.Listening);
        Assert.False(value.Speaking);
        Assert.True(value.ContinuousListening);
        Assert.Equal(120, value.AudioFramesReceived);
        Assert.Equal(118, value.AudioFramesForwarded);
        Assert.Equal(2, value.AudioFramesDropped);
        Assert.Equal(7, value.IgnoredSttMessages);
        Assert.True(value.WakeWordRequired);
        Assert.Equal("xiaozhi-cloud-auto", value.AsrProvider);
        Assert.Equal(["en-IN", "hi-IN"], value.AsrLanguages);
        Assert.Equal("hi-IN+en-IN", value.LastAsrLanguage);
        Assert.Equal(0.91, value.LastAsrConfidence);
        Assert.Equal(245.5, value.LastAsrLatencyMs);
    }

    [Fact]
    public void ToolRequest_DeserializesArguments()
    {
        const string payload = """{"name":"ren.overlay.clear","arguments":{}}""";
        var value = JsonSerializer.Deserialize<ToolRequestPayload>(payload, new JsonSerializerOptions(JsonSerializerDefaults.Web));
        Assert.Equal("ren.overlay.clear", value?.Name);
        Assert.Equal(JsonValueKind.Object, value?.Arguments.ValueKind);
    }

    [Fact]
    public void WebRtcAec_LoadsAndProcessesTenMillisecondFrames()
    {
        using var aec = new EchoCancellationProcessor();
        Assert.True(aec.Active, aec.Error);
        var silence = new short[160];
        aec.FeedSpeakerReference(silence);
        aec.ProcessCapture(silence);
        Assert.True(aec.Active, aec.Error);
    }

    [Fact]
    public void SystemInspection_ReturnsSpecsPerformanceAndProcesses()
    {
        var service = new SystemInspectionService();
        using var specs = JsonDocument.Parse(JsonSerializer.Serialize(service.Specs()));
        Assert.True(specs.RootElement.GetProperty("ok").GetBoolean());
        Assert.True(specs.RootElement.GetProperty("memory").GetProperty("total_bytes").GetUInt64() > 0);

        using var performance = JsonDocument.Parse(JsonSerializer.Serialize(service.Performance()));
        Assert.True(performance.RootElement.GetProperty("ok").GetBoolean());
        Assert.InRange(performance.RootElement.GetProperty("cpu_percent").GetDouble(), 0, 100);

        using var processes = JsonDocument.Parse(JsonSerializer.Serialize(service.Processes("", 5, "memory")));
        Assert.True(processes.RootElement.GetProperty("ok").GetBoolean());
        Assert.InRange(processes.RootElement.GetProperty("processes").GetArrayLength(), 1, 5);
    }

    [Fact]
    public void AvatarRig_IsSeamSafeFixedHalfBodyAndTextureBounded()
    {
        var root = FindRepositoryRoot();
        var avatar = Path.Combine(root, "src", "Ren.Shell", "Assets", "AvatarHalfBody");
        var rig = Path.Combine(avatar, "Mouth");
        using var manifest = JsonDocument.Parse(File.ReadAllText(
            Path.Combine(avatar, "rig-manifest.json")));
        var document = manifest.RootElement;
        Assert.Equal("native-wpf-connected-deformation-mesh", document.GetProperty("renderer").GetString());
        Assert.Equal("ren-halfbody-master.png", document.GetProperty("source").GetString());
        Assert.Equal(2, document.GetProperty("parts").EnumerateObject().Count());
        Assert.False(document.GetProperty("runtime_guarantees")
            .GetProperty("moving_portrait_cutouts").GetBoolean());
        Assert.True(document.GetProperty("runtime_guarantees")
            .GetProperty("connected_portrait_mesh").GetBoolean());
        Assert.True(document.GetProperty("runtime_guarantees")
            .GetProperty("cursor_eye_uv_warp").GetBoolean());
        Assert.True(document.GetProperty("runtime_guarantees")
            .GetProperty("frame_synchronized_motion").GetBoolean());
        Assert.True(document.GetProperty("runtime_guarantees")
            .GetProperty("procedural_blinking").GetBoolean());
        Assert.True(document.GetProperty("runtime_guarantees")
            .GetProperty("expression_brow_deformation").GetBoolean());
        Assert.True(document.GetProperty("runtime_guarantees")
            .GetProperty("left_to_right_wind_field").GetBoolean());
        Assert.False(document.GetProperty("runtime_guarantees")
            .GetProperty("alternate_mouth_artwork").GetBoolean());
        Assert.True(document.GetProperty("runtime_guarantees")
            .GetProperty("continuous_pcm_deformation").GetBoolean());

        long decodedPixels = 0;
        foreach (var part in document.GetProperty("parts").EnumerateObject())
        {
            var value = part.Value;
            using var bitmap = new Bitmap(Path.Combine(rig, value.GetProperty("file").GetString()!));
            Assert.Equal(value.GetProperty("width").GetInt32(), bitmap.Width);
            Assert.Equal(value.GetProperty("height").GetInt32(), bitmap.Height);
            decodedPixels += (long)bitmap.Width * bitmap.Height;
        }

        Assert.True(decodedPixels < 3_000_000,
            $"Avatar texture budget regressed to {decodedPixels:N0} decoded pixels");

        using var baseImage = new Bitmap(Path.Combine(rig, "base-mouthless.png"));
        Assert.True(Enumerable.Range(0, baseImage.Width)
            .Any(x => baseImage.GetPixel(x, baseImage.Height - 1).A > 0),
            "The half-body art must touch the bottom edge without a transparent taskbar gap");

        var xaml = File.ReadAllText(Path.Combine(root, "src", "Ren.Shell", "MainWindow.xaml"));
        Assert.Contains("HalfBodyStage", xaml);
        Assert.Contains("MouthUpperImage", xaml);
        Assert.Contains("MouthLowerImage", xaml);
        Assert.Contains("MouthCavity", xaml);
        Assert.Contains("PortraitViewport", xaml);
        Assert.DoesNotContain("MouthAhImage", xaml);
        Assert.DoesNotContain("HairLeftLayer", xaml);
        Assert.DoesNotContain("IrisViewerLeftImage", xaml);
        Assert.DoesNotContain("FullBodyStage", xaml);
        Assert.DoesNotContain("LeftLegRotate", xaml);
    }

    [Fact]
    public void AvatarInteraction_IsSeamlessContinuouslyDeformedAndTrayControlled()
    {
        var root = FindRepositoryRoot();
        var xaml = File.ReadAllText(Path.Combine(root, "src", "Ren.Shell", "MainWindow.xaml"));
        var code = File.ReadAllText(Path.Combine(root, "src", "Ren.Shell", "MainWindow.xaml.cs"));
        var mesh = File.ReadAllText(Path.Combine(
            root, "src", "Ren.Shell", "Avatar", "PortraitMeshRenderer.cs"));
        var audio = File.ReadAllText(Path.Combine(
            root, "src", "Ren.Shell", "Audio", "AudioBridge.cs"));
        var native = File.ReadAllText(Path.Combine(
            root, "src", "Ren.Shell", "Interop", "NativeMethods.cs"));
        var tray = File.ReadAllText(Path.Combine(root, "src", "Ren.Shell", "TrayController.cs"));

        Assert.Contains("MouthShapeScale", xaml);
        Assert.Contains("MouthUpperShift", xaml);
        Assert.Contains("MouthLowerShift", xaml);
        Assert.Contains("MouthTongue", xaml);
        Assert.Contains("MouthTeeth", xaml);
        Assert.DoesNotContain("MouthClosedImage", xaml);
        Assert.DoesNotContain("MouthOoImage", xaml);
        Assert.DoesNotContain("HairPointerDown", xaml);
        Assert.DoesNotContain("ReactionGlyph", xaml);
        Assert.Contains("PositionBottomRight", code);
        Assert.Contains("PlaybackVisemeChanged", code);
        Assert.Contains("MouthDeformation", code);
        Assert.DoesNotContain("SetMouthOpacity", code);
        Assert.Contains("FinishPresenceSpeechAsync", code);
        Assert.Contains("BufferedPlaybackDuration", code);
        Assert.Contains("CompositionTarget.Rendering", code);
        Assert.Contains("HoldGazeAtDesktopPoint", code);
        Assert.Contains("UpdateBlink", code);
        Assert.Contains("BufferedPlaybackDuration", audio);
        Assert.Contains("MeshGeometry3D", mesh);
        Assert.Contains("TextureCoordinates", mesh);
        Assert.Contains("SpringChannel", mesh);
        Assert.Contains("_ponytail", mesh);
        Assert.Contains("browLift", mesh);
        Assert.Contains("leftEye", mesh);
        Assert.Contains("rightEye", mesh);
        Assert.Contains("VertexProfile", mesh);
        Assert.Contains("private static double Damp", code);
        Assert.DoesNotContain("private static void StepHair", code);
        Assert.DoesNotContain("ReactionGlyph", code);
        Assert.DoesNotContain("AnimateWindowAsync", code);
        Assert.DoesNotContain("FallToGroundAsync", code);
        Assert.DoesNotContain("AutonomousReposition", code);
        Assert.Contains("type.GetString() == \"llm\"", code);
        Assert.Contains("VisibilityHotkeyId", native);
        Assert.Contains("VkF10", native);
        Assert.DoesNotContain("e.ClickCount == 2", code);
        Assert.Contains("Settings and connections", tray);
        Assert.Contains("Hide Ren", tray);
        Assert.DoesNotContain("main.TogglePanel", tray);
    }

    [Fact]
    public void PlaybackVisemeAnalyzer_IsQuietAtSilenceAndStableForSpeech()
    {
        var analyzer = new PlaybackVisemeAnalyzer();
        var silence = new short[320];
        Assert.Equal(MouthViseme.Neutral, analyzer.Analyze(silence, 24000).Viseme);

        var voiced = Enumerable.Range(0, 320)
            .Select(index => (short)(Math.Sin(index * 2 * Math.PI * 250 / 24000) * 12000))
            .ToArray();
        analyzer.Analyze(voiced, 24000);
        var stable = analyzer.Analyze(voiced, 24000);
        Assert.NotEqual(MouthViseme.Neutral, stable.Viseme);
        Assert.True(stable.Intensity > 0.1);
        Assert.True(stable.Openness > 0);
        Assert.InRange(stable.Width, 0.68, 1.13);
        Assert.InRange(stable.Pucker, 0, 0.83);

        var normalTtsLevel = Enumerable.Range(0, 320)
            .Select(index => (short)(Math.Sin(index * 2 * Math.PI * 220 / 24000) * 1200))
            .ToArray();
        analyzer.Reset();
        analyzer.Analyze(normalTtsLevel, 24000);
        var audible = analyzer.Analyze(normalTtsLevel, 24000);
        Assert.NotEqual(MouthViseme.Neutral, audible.Viseme);
        Assert.NotEqual(MouthViseme.Closed, audible.Viseme);
        Assert.True(audible.Intensity > 0.2);
        Assert.Equal(MouthViseme.Neutral, analyzer.Reset().Viseme);
    }

    [Fact]
    public void PlaybackVisemeAnalyzer_CoarticulatesAndReleasesSmoothly()
    {
        var analyzer = new PlaybackVisemeAnalyzer();
        var voiced = Enumerable.Range(0, 480)
            .Select(index => (short)(
                (Math.Sin(index * 2 * Math.PI * 260 / 24000) * 8500)
                + (Math.Sin(index * 2 * Math.PI * 1200 / 24000) * 2600)))
            .ToArray();
        analyzer.Analyze(voiced, 24000);
        var open = analyzer.Analyze(voiced, 24000);
        Assert.True(open.Openness > 0.08);

        var silence = new short[480];
        var firstRelease = analyzer.Analyze(silence, 24000);
        Assert.Equal(MouthViseme.Neutral, firstRelease.Viseme);
        Assert.True(firstRelease.Openness > 0);
        var settled = firstRelease;
        for (var index = 0; index < 12; index++)
            settled = analyzer.Analyze(silence, 24000);
        Assert.True(settled.Openness < firstRelease.Openness);
        Assert.True(Math.Abs(settled.Width - 1) < Math.Abs(firstRelease.Width - 1));
    }

    [Fact]
    public void PlaybackVisemeAnalyzer_AdaptsToQuietSpeechAndFricatives()
    {
        var analyzer = new PlaybackVisemeAnalyzer();
        var quietHigh = Enumerable.Range(0, 480)
            .Select(index => (short)(
                (Math.Sin(index * 2 * Math.PI * 2600 / 24000) * 1450)
                + (Math.Sin(index * 2 * Math.PI * 3400 / 24000) * 900)))
            .ToArray();
        var frame = analyzer.Analyze(quietHigh, 24000);
        frame = analyzer.Analyze(quietHigh, 24000);
        Assert.NotEqual(MouthViseme.Neutral, frame.Viseme);
        Assert.True(frame.Openness > 0.01);
        Assert.True(frame.Width >= 0.95);
    }

    [Fact]
    public void PlaybackTap_AnalyzesTheBytesReadByWaveOut()
    {
        var format = new NAudio.Wave.WaveFormat(16000, 16, 1);
        var source = new NAudio.Wave.BufferedWaveProvider(format)
        {
            ReadFully = false,
        };
        short[]? observed = null;
        var tap = new PlaybackTapWaveProvider(source, samples => observed = samples);
        var input = Enumerable.Range(0, 640)
            .Select(index => (short)(Math.Sin(index * 2 * Math.PI * 240 / 16000) * 9000))
            .ToArray();
        var bytes = new byte[input.Length * 2];
        Buffer.BlockCopy(input, 0, bytes, 0, bytes.Length);
        source.AddSamples(bytes, 0, bytes.Length);

        var rendered = new byte[bytes.Length];
        Assert.Equal(bytes.Length, tap.Read(rendered, 0, rendered.Length));
        Assert.Equal(input, observed);
        Assert.Equal(bytes, rendered);
    }

    [Fact]
    public void AnnotationOverlay_SupportsCirclesAcrossTheRecordedVirtualDesktop()
    {
        var root = FindRepositoryRoot();
        var overlay = File.ReadAllText(Path.Combine(
            root, "src", "Ren.Shell", "Overlay", "OverlayWindow.xaml.cs"));
        var tools = File.ReadAllText(Path.Combine(
            root, "services", "ren-core", "src", "ren_core", "tools.py"));

        Assert.Contains("case \"circle\"", overlay);
        Assert.Contains("new Ellipse", overlay);
        Assert.Contains("SystemParameters.VirtualScreenLeft", overlay);
        Assert.Contains("NativeMethods.WdaNone", overlay);
        Assert.Contains("[\"rectangle\", \"circle\", \"arrow\"", tools);
    }

    [Fact]
    public void DesktopInput_ParsesAliasesAndDigits()
    {
        // Parse the aliases without injecting real keystrokes into the host.
        Assert.Equal(System.Windows.Forms.Keys.ControlKey, DesktopInputService.ParseKey("ctrl"));
        Assert.Equal(System.Windows.Forms.Keys.Menu, DesktopInputService.ParseKey("alt"));
        Assert.Equal(System.Windows.Forms.Keys.D1, DesktopInputService.ParseKey("1"));
        Assert.Equal(System.Windows.Forms.Keys.Enter, DesktopInputService.ParseKey("enter"));
        Assert.Equal(System.Windows.Forms.Keys.Space, DesktopInputService.ParseKey("space"));
        Assert.Equal(System.Windows.Forms.Keys.Tab, DesktopInputService.ParseKey("tab"));
        Assert.Equal(System.Windows.Forms.Keys.LWin, DesktopInputService.ParseKey("win"));
        Assert.Throws<ArgumentException>(() => DesktopInputService.ParseKey("not-a-key"));
    }

    [Fact]
    public void CoreClient_EnforcesTheLoopbackToolBridgeBoundary()
    {
        var root = FindRepositoryRoot();
        var client = File.ReadAllText(Path.Combine(
            root, "src", "Ren.Shell", "Core", "CoreClient.cs"));

        Assert.Contains("BaseUri.IsLoopback", client);
        Assert.Contains("_toolTasks", client);
        Assert.Contains("Task.WhenAll(activeToolTasks)", client);
    }

    [Fact]
    public void VoiceDefaultsToContinuousListeningWithoutWakeGate()
    {
        var root = FindRepositoryRoot();
        var audio = File.ReadAllText(Path.Combine(
            root, "src", "Ren.Shell", "Audio", "AudioBridge.cs"));
        var presence = File.ReadAllText(Path.Combine(
            root, "config", "personas", "presence.md"));

        Assert.Contains("REN_WAKE_WORD_ENABLED\"), \"true\"", audio);
        Assert.Contains("ordinary speech is accepted without a wake word", presence);
        Assert.Contains("Never interpret silence as a conversational turn", presence);
        Assert.Contains("ren.context.query` with `source: auto`", presence);
    }

    private static string FindRepositoryRoot()
    {
        for (var directory = new DirectoryInfo(AppContext.BaseDirectory);
             directory is not null;
             directory = directory.Parent)
        {
            if (File.Exists(Path.Combine(directory.FullName, "Ren.slnx")))
                return directory.FullName;
        }
        throw new DirectoryNotFoundException("Could not locate Ren.slnx");
    }
}
