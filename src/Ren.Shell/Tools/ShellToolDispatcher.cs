using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Text.Json;
using System.Windows;
using Ren.Shell.Audio;
using Ren.Shell.Core;
using Ren.Shell.Interop;
using Ren.Shell.Overlay;

namespace Ren.Shell.Tools;

public sealed class ShellToolDispatcher
{
    private readonly OverlayWindow _overlay;
    private readonly UiAutomationService _automation;
    private readonly DesktopInputService _input = new();
    private readonly SystemInspectionService _system = new();
    private MainWindow? _companion;
    private Uri? _coreBaseUri;

    public ShellToolDispatcher(OverlayWindow overlay, UiAutomationService automation)
    {
        _overlay = overlay;
        _automation = automation;
    }

    public void AttachCompanion(MainWindow companion) => _companion = companion;
    public void AttachCore(Uri coreBaseUri) => _coreBaseUri = coreBaseUri;
    public object DesktopActivity() => _automation.ActivitySnapshot();

    public async Task<object> DispatchAsync(string name, JsonElement arguments)
    {
        try
        {
            return name switch
            {
                "ren.overlay.show" => await _overlay.ShowAnnotationAsync(arguments),
                "ren.overlay.clear" => await ClearOverlayAsync(),
                "ren.screen.context" => await Task.Run(() => _automation.Context(Bool(arguments, "include_elements"))),
                "ren.screen.inspect" => await Task.Run<object>(() => new { ok = true, elements = _automation.Inspect(Text(arguments, "query"), Text(arguments, "control_type"), Int(arguments, "limit", 20)) }),
                "ren.screen.capture" => await Task.Run(() => Capture(arguments)),
                "ren.apps.open" => await Task.Run(() => OpenApplication(Text(arguments, "application"))),
                "ren.input.click" => await Task.Run(() => _automation.Click(Text(arguments, "target_id"), Text(arguments, "process"), Text(arguments, "window"))),
                "ren.input.type" => await Task.Run(() => _automation.TypeText(Text(arguments, "target_id"), Text(arguments, "text"), Text(arguments, "process"), Text(arguments, "window"))),
                "ren.input.move" => await Task.Run(() => _input.Move(Int(arguments, "x", 0), Int(arguments, "y", 0), Int(arguments, "duration_ms", 250))),
                "ren.input.click_at" => await Task.Run(() => _input.ClickAt(Int(arguments, "x", 0), Int(arguments, "y", 0), Text(arguments, "button", "left"), Int(arguments, "count", 1))),
                "ren.input.scroll" => await Task.Run(() => _input.Scroll(Int(arguments, "x", 0), Int(arguments, "y", 0), Int(arguments, "delta", -120))),
                "ren.input.hotkey" => await Task.Run(() => _input.Hotkey(StringArray(arguments, "keys"))),
                "ren.system.specs" => await Task.Run(_system.Specs),
                "ren.system.performance" => await Task.Run(_system.Performance),
                "ren.system.processes" => await Task.Run(() => _system.Processes(Text(arguments, "query"), Int(arguments, "limit", 25), Text(arguments, "sort_by", "memory"))),
                "ren.clipboard.read" => await ReadClipboardAsync(),
                "ren.clipboard.write" => await WriteClipboardAsync(Text(arguments, "text")),
                "ren.notification.show" => await BubbleAsync(arguments),
                "ren.workspace.present" => await Task.Run(() => PresentWorkspaceArtifact(Text(arguments, "path"))),
                "ren.audio.inject" => await MachineSpeechBridge.InjectAsync(
                    CoreBaseUri(), Text(arguments, "role"), Text(arguments, "text")),
                "ren.audio.render_voice" => await MachineSpeechBridge.RenderVoiceAsync(
                    Text(arguments, "text"), Text(arguments, "output_path")),
                "ren.avatar.move" => await Companion().MoveToAsync(
                    Number(arguments, "x"), Number(arguments, "y"),
                    Number(arguments, "duration_seconds", 0.45), Text(arguments, "message")),
                "ren.avatar.point" => await PointAsync(arguments),
                "ren.avatar.look" => await Companion().LookAtAsync(
                    Number(arguments, "x"), Number(arguments, "y")),
                "ren.avatar.act" => await Companion().ActAsync(
                    Text(arguments, "action"),
                    NullableNumber(arguments, "x"), NullableNumber(arguments, "y"),
                    Text(arguments, "message")),
                "ren.avatar.reset" => await ResetAvatarAsync(),
                "ren.avatar.hide" => await HideAvatarAsync(),
                "ren.avatar.return" => await ReturnAvatarAsync(),
                "ren.avatar.bubble" => await BubbleAsync(arguments),
                _ => new { ok = false, error = $"Unknown shell tool: {name}" },
            };
        }
        catch (Exception exc)
        {
            return new { ok = false, error = exc.Message };
        }
    }

    private async Task<object> PointAsync(JsonElement arguments)
    {
        var x = Number(arguments, "x");
        var y = Number(arguments, "y");
        var width = Number(arguments, "width", 80);
        var height = Number(arguments, "height", 50);
        var label = Text(arguments, "label");
        var ttl = Int(arguments, "ttl_seconds", 5);
        if (Bool(arguments, "highlight", true))
        {
            var overlay = JsonSerializer.SerializeToElement(new
            {
                action = "show",
                shape = Text(arguments, "shape", "rectangle"),
                x,
                y,
                width,
                height,
                label,
                color = "#68E5FF",
                ttl_seconds = ttl,
                dim_background = false,
            });
            await _overlay.ShowAnnotationAsync(overlay);
        }
        return await Companion().PointAtAsync(x, y, width, height, label, ttl);
    }

    private Task<object> ResetAvatarAsync()
    {
        Companion().ResetPosition();
        return Task.FromResult<object>(new { ok = true });
    }

    private async Task<object> HideAvatarAsync()
    {
        await Companion().HideCompanionAsync();
        return new { ok = true, visible = false };
    }

    private Task<object> ReturnAvatarAsync()
    {
        Companion().RevealCompanion();
        return Task.FromResult<object>(new { ok = true, visible = true });
    }

    private Task<object> BubbleAsync(JsonElement arguments)
    {
        Companion().ShowBubble(Text(arguments, "text"), Int(arguments, "ttl_seconds", 4));
        return Task.FromResult<object>(new { ok = true });
    }

    private async Task<object> ReadClipboardAsync()
    {
        return await System.Windows.Application.Current.Dispatcher.InvokeAsync<object>(() =>
        {
            try
            {
                var text = System.Windows.Clipboard.ContainsText()
                    ? System.Windows.Clipboard.GetText()
                    : "";
                return new { ok = true, text, has_text = text.Length > 0 };
            }
            catch (Exception exc)
            {
                return new { ok = false, error = $"Clipboard is temporarily unavailable: {exc.Message}" };
            }
        });
    }

    private async Task<object> WriteClipboardAsync(string text)
    {
        if (text.Length > 200_000)
            throw new ArgumentException("Clipboard text is too long");
        return await System.Windows.Application.Current.Dispatcher.InvokeAsync<object>(() =>
        {
            try
            {
                System.Windows.Clipboard.SetText(text);
                return new { ok = true, characters = text.Length };
            }
            catch (Exception exc)
            {
                return new { ok = false, error = $"Clipboard is temporarily unavailable: {exc.Message}" };
            }
        });
    }

    private static object PresentWorkspaceArtifact(string path)
    {
        var root = Path.GetFullPath(Path.Combine(PortablePaths.DataDir, "workspace"));
        var candidate = Path.GetFullPath(path);
        var prefix = root.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        if (!candidate.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)
            || !File.Exists(candidate))
            throw new UnauthorizedAccessException("Only Ren workspace artifacts can be presented");
        Process.Start(new ProcessStartInfo(candidate) { UseShellExecute = true });
        return new { ok = true, path = candidate };
    }

    private MainWindow Companion() => _companion
        ?? throw new InvalidOperationException("The Ren avatar is not attached yet");

    private Uri CoreBaseUri() => _coreBaseUri
        ?? throw new InvalidOperationException("Ren Core is not attached yet");

    private async Task<object> ClearOverlayAsync()
    {
        await _overlay.Dispatcher.InvokeAsync(_overlay.Clear);
        return new { ok = true };
    }

    private object Capture(JsonElement arguments)
    {
        var mode = Text(arguments, "display", "virtual").ToLowerInvariant();
        if (mode is not ("foreground" or "primary" or "virtual"))
            mode = "virtual";
        Rectangle rectangle;
        var foreground = _automation.Foreground();
        if (mode == "foreground" && foreground.Process.Equals("Ren.Shell.exe", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Focus the app you want Ren to inspect; Ren never captures its own control center");
        if (mode == "foreground" && NativeMethods.GetWindowRect(foreground.Handle, out var windowRect) && windowRect.Width > 0 && windowRect.Height > 0)
            rectangle = new Rectangle(windowRect.Left, windowRect.Top, windowRect.Width, windowRect.Height);
        else if (mode == "virtual")
        {
            // Build the virtual rectangle from physical monitor bounds. WPF's
            // VirtualScreen* properties are DIPs, which diverge from the
            // physical pixels CopyFromScreen and the returned coordinate
            // metadata use at any display scale other than 100%.
            var screens = System.Windows.Forms.Screen.AllScreens;
            var left = screens.Min(screen => screen.Bounds.Left);
            var top = screens.Min(screen => screen.Bounds.Top);
            var right = screens.Max(screen => screen.Bounds.Right);
            var bottom = screens.Max(screen => screen.Bounds.Bottom);
            rectangle = new Rectangle(left, top, right - left, bottom - top);
        }
        else
            rectangle = System.Windows.Forms.Screen.PrimaryScreen?.Bounds ?? new Rectangle(0, 0, 1920, 1080);

        const double maxPixels = 12_000_000;
        const double maxEdge = 4096;
        var scale = Math.Min(1.0, Math.Min(
            maxEdge / Math.Max(rectangle.Width, rectangle.Height),
            Math.Sqrt(maxPixels / ((double)rectangle.Width * rectangle.Height))));
        var outputWidth = Math.Max(1, (int)Math.Round(rectangle.Width * scale));
        var outputHeight = Math.Max(1, (int)Math.Round(rectangle.Height * scale));
        using var bitmap = new Bitmap(outputWidth, outputHeight, PixelFormat.Format24bppRgb);
        using (var graphics = Graphics.FromImage(bitmap))
        {
            graphics.Clear(Color.Black);
            graphics.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic;
            var regions = mode == "virtual"
                ? System.Windows.Forms.Screen.AllScreens
                    .Select(screen => Rectangle.Intersect(screen.Bounds, rectangle))
                    .Where(region => region.Width > 0 && region.Height > 0)
                : [rectangle];
            foreach (var region in regions)
            {
                using var tile = new Bitmap(region.Width, region.Height, PixelFormat.Format24bppRgb);
                using (var tileGraphics = Graphics.FromImage(tile))
                    tileGraphics.CopyFromScreen(region.Location, System.Drawing.Point.Empty, region.Size, CopyPixelOperation.SourceCopy);
                var destination = new RectangleF(
                    (float)((region.X - rectangle.X) * scale),
                    (float)((region.Y - rectangle.Y) * scale),
                    (float)(region.Width * scale),
                    (float)(region.Height * scale));
                graphics.DrawImage(tile, destination);
            }
        }
        using var stream = new MemoryStream();
        var encoder = ImageCodecInfo.GetImageEncoders().First(value => value.FormatID == ImageFormat.Jpeg.Guid);
        using var parameters = new EncoderParameters(1);
        parameters.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, 72L);
        bitmap.Save(stream, encoder, parameters);
        return new
        {
            ok = true,
            jpeg_base64 = Convert.ToBase64String(stream.ToArray()),
            display = mode,
            width = outputWidth,
            height = outputHeight,
            x = rectangle.X,
            y = rectangle.Y,
            desktop_width = rectangle.Width,
            desktop_height = rectangle.Height,
            coordinate_scale_x = rectangle.Width / (double)outputWidth,
            coordinate_scale_y = rectangle.Height / (double)outputHeight,
            monitor_count = System.Windows.Forms.Screen.AllScreens.Length,
            monitors = System.Windows.Forms.Screen.AllScreens.Select(screen => new
            {
                name = screen.DeviceName,
                primary = screen.Primary,
                x = screen.Bounds.X,
                y = screen.Bounds.Y,
                width = screen.Bounds.Width,
                height = screen.Bounds.Height,
            }).ToArray(),
            process = mode == "foreground" ? foreground.Process : "virtual-desktop",
            window = mode == "foreground" ? foreground.Title : $"{System.Windows.Forms.Screen.AllScreens.Length} monitors",
        };
    }

    private static object OpenApplication(string application)
    {
        if (string.IsNullOrWhiteSpace(application) || application.Length > 1024 || application.Contains('\n') || application.Contains('\r'))
            return new { ok = false, error = "Invalid application target" };
        var requested = application.Trim();
        var normalized = requested.ToLowerInvariant();
        var aliases = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["notepad"] = "notepad.exe",
            ["notes"] = "notepad.exe",
            ["calculator"] = "calc.exe",
            ["calc"] = "calc.exe",
            ["task manager"] = "taskmgr.exe",
            ["taskmanager"] = "taskmgr.exe",
            ["file explorer"] = "explorer.exe",
            ["explorer"] = "explorer.exe",
            ["settings"] = "ms-settings:",
            ["windows settings"] = "ms-settings:",
            ["terminal"] = "wt.exe",
            ["windows terminal"] = "wt.exe",
            ["powershell"] = "powershell.exe",
        };
        var target = aliases.GetValueOrDefault(normalized, requested);
        if (normalized is "brave" or "brave browser")
            target = FindBraveExecutable() ?? "brave.exe";
        Process.Start(new ProcessStartInfo(target) { UseShellExecute = true });
        return new { ok = true, application = requested, launched = target };
    }

    private static string? FindBraveExecutable()
    {
        var candidates = new[]
        {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        };
        return candidates.FirstOrDefault(File.Exists);
    }

    private static string Text(JsonElement element, string name, string fallback = "") =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() ?? fallback : fallback;

    private static int Int(JsonElement element, string name, int fallback) =>
        element.TryGetProperty(name, out var value) && value.TryGetInt32(out var number) ? number : fallback;

    private static bool Bool(JsonElement element, string name, bool fallback = false) =>
        element.TryGetProperty(name, out var value)
            ? value.ValueKind is JsonValueKind.True
            : fallback;

    private static double Number(JsonElement element, string name, double fallback = 0) =>
        element.TryGetProperty(name, out var value) && value.TryGetDouble(out var number) ? number : fallback;

    private static double? NullableNumber(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.TryGetDouble(out var number) ? number : null;

    private static string[] StringArray(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.Array
            ? value.EnumerateArray()
                .Where(item => item.ValueKind == JsonValueKind.String)
                .Select(item => item.GetString() ?? "")
                .Where(item => !string.IsNullOrWhiteSpace(item))
                .ToArray()
            : [];
}
