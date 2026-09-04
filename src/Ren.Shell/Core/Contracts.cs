using System.Text.Json;
using System.Text.Json.Serialization;

namespace Ren.Shell.Core;

public sealed record AgentStatus(
    string Role,
    string State,
    bool Paired,
    bool Connected,
    [property: JsonPropertyName("tools_ready")] bool ToolsReady,
    [property: JsonPropertyName("desired_connected")] bool DesiredConnected,
    [property: JsonPropertyName("device_id")] string DeviceId,
    [property: JsonPropertyName("client_id")] string ClientId,
    string? Code,
    string Message,
    [property: JsonPropertyName("authorization_url")] string AuthorizationUrl,
    bool Listening = false,
    bool Speaking = false,
    [property: JsonPropertyName("continuous_listening")] bool ContinuousListening = false,
    [property: JsonPropertyName("audio_frames_received")] long AudioFramesReceived = 0,
    [property: JsonPropertyName("audio_frames_forwarded")] long AudioFramesForwarded = 0,
    [property: JsonPropertyName("audio_frames_dropped")] long AudioFramesDropped = 0,
    [property: JsonPropertyName("vision_ready")] bool VisionReady = false,
    [property: JsonPropertyName("stt_messages")] long SttMessages = 0,
    [property: JsonPropertyName("ignored_stt_messages")] long IgnoredSttMessages = 0,
    [property: JsonPropertyName("wake_word_required")] bool WakeWordRequired = false,
    [property: JsonPropertyName("asr_provider")] string AsrProvider = "",
    [property: JsonPropertyName("asr_languages")] IReadOnlyList<string>? AsrLanguages = null,
    [property: JsonPropertyName("last_asr_language")] string LastAsrLanguage = "",
    [property: JsonPropertyName("last_asr_confidence")] double? LastAsrConfidence = null,
    [property: JsonPropertyName("last_asr_latency_ms")] double? LastAsrLatencyMs = null,
    [property: JsonPropertyName("mcp_tool_calls")] long McpToolCalls = 0,
    [property: JsonPropertyName("last_tool_name")] string LastToolName = "");

public sealed record JobStatus(
    string Id,
    string Goal,
    string State,
    string Progress,
    JsonElement? Result,
    string? Error,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updated_at")] DateTimeOffset UpdatedAt);

public sealed record TimerStatus(
    string Id,
    string Label,
    string Source,
    string State,
    [property: JsonPropertyName("due_at")] DateTimeOffset DueAt,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("fired_at")] DateTimeOffset? FiredAt,
    [property: JsonPropertyName("cancelled_at")] DateTimeOffset? CancelledAt);

public sealed record MemoryStatus(
    string Id,
    string Kind,
    string Tier,
    string Title,
    string Content,
    bool Confirmed,
    string Status);

public sealed record ApprovalStatus(
    string Id,
    [property: JsonPropertyName("job_id")] string JobId,
    [property: JsonPropertyName("tool_name")] string ToolName,
    string Reason,
    [property: JsonPropertyName("permission_class")] string PermissionClass,
    [property: JsonPropertyName("target_process")] string? TargetProcess,
    [property: JsonPropertyName("target_window")] string? TargetWindow,
    [property: JsonPropertyName("expires_at")] DateTimeOffset ExpiresAt);

public sealed record AdultModeStatus(
    bool Enabled,
    [property: JsonPropertyName("age_attested_18_plus")] bool AgeAttested18Plus,
    [property: JsonPropertyName("stated_age")] int StatedAge,
    [property: JsonPropertyName("consent_accepted")] bool ConsentAccepted,
    [property: JsonPropertyName("consent_version")] string ConsentVersion,
    string Scope,
    [property: JsonPropertyName("changes_tool_permissions")] bool ChangesToolPermissions,
    string Storage);

public sealed record PreferenceStatus(
    [property: JsonPropertyName("adult_mode")] AdultModeStatus AdultMode,
    [property: JsonPropertyName("load_error")] string LoadError);

public sealed record CoreEvent(
    string Type,
    [property: JsonPropertyName("request_id")] string? RequestId,
    JsonElement Payload);

public sealed record ToolRequestPayload(string Name, JsonElement Arguments);
