using System.Text.Json;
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
             "audio_frames_received":120,"audio_frames_forwarded":118,"audio_frames_dropped":2}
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
}
