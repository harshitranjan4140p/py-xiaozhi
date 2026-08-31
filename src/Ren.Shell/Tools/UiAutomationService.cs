using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text.Json;
using System.Windows.Automation;
using Ren.Shell.Interop;

namespace Ren.Shell.Tools;

public sealed class UiAutomationService
{
    private sealed record Target(AutomationElement Element, int ProcessId, nint Window, DateTimeOffset ObservedAt);
    private readonly ConcurrentDictionary<string, Target> _targets = new();

    public object Context(bool includeElements)
    {
        var foreground = Foreground();
        if (foreground.Element is null)
            return new { ok = false, error = "No accessible foreground window" };
        var result = includeElements ? Inspect(string.Empty, string.Empty, 30) : Array.Empty<object>();
        return new
        {
            ok = true,
            process = foreground.Process,
            process_id = foreground.ProcessId,
            window = foreground.Title,
            bounds = Bounds(foreground.Element.Current.BoundingRectangle),
            elements = result,
        };
    }

    public object ActivitySnapshot()
    {
        var foreground = Foreground();
        var focusName = string.Empty;
        var focusType = string.Empty;
        var focusAutomationId = string.Empty;
        try
        {
            var focused = AutomationElement.FocusedElement;
            if (focused is not null && focused.Current.ProcessId == foreground.ProcessId)
            {
                focusName = focused.Current.Name ?? string.Empty;
                focusType = focused.Current.ControlType?.ProgrammaticName
                    .Replace("ControlType.", "") ?? "Unknown";
                focusAutomationId = focused.Current.AutomationId ?? string.Empty;
            }
        }
        catch (ElementNotAvailableException) { }
        catch (InvalidOperationException) { }
        catch (System.Runtime.InteropServices.COMException) { }
        catch (UnauthorizedAccessException) { }
        NativeMethods.GetCursorPos(out var cursor);
        return new
        {
            observed_at = DateTimeOffset.UtcNow,
            process = foreground.Process,
            process_id = foreground.ProcessId,
            window = foreground.Title,
            focus = new
            {
                name = focusName,
                control_type = focusType,
                automation_id = focusAutomationId,
            },
            cursor = new { x = cursor.X, y = cursor.Y },
        };
    }

    public IReadOnlyList<object> Inspect(string query, string controlType, int limit)
    {
        Cleanup();
        var foreground = Foreground();
        if (foreground.Element is null)
            return Array.Empty<object>();
        var normalized = query.Trim();
        var found = new List<object>();
        AutomationElementCollection elements;
        try { elements = foreground.Element.FindAll(TreeScope.Descendants, Condition.TrueCondition); }
        catch { return found; }

        foreach (AutomationElement element in elements)
        {
            if (found.Count >= Math.Clamp(limit, 1, 50))
                break;
            try
            {
                var name = element.Current.Name ?? string.Empty;
                var type = element.Current.ControlType?.ProgrammaticName.Replace("ControlType.", "") ?? "Unknown";
                var automationId = element.Current.AutomationId ?? string.Empty;
                if (!string.IsNullOrWhiteSpace(controlType) && !type.Equals(controlType, StringComparison.OrdinalIgnoreCase))
                    continue;
                if (!string.IsNullOrWhiteSpace(normalized) &&
                    !name.Contains(normalized, StringComparison.OrdinalIgnoreCase) &&
                    !automationId.Contains(normalized, StringComparison.OrdinalIgnoreCase))
                    continue;
                var rect = element.Current.BoundingRectangle;
                if (rect.IsEmpty || rect.Width <= 1 || rect.Height <= 1 || element.Current.IsOffscreen)
                    continue;
                var id = Guid.NewGuid().ToString("N");
                _targets[id] = new Target(element, foreground.ProcessId, foreground.Handle, DateTimeOffset.UtcNow);
                found.Add(new
                {
                    target_id = id,
                    name,
                    automation_id = automationId,
                    control_type = type,
                    enabled = element.Current.IsEnabled,
                    bounds = Bounds(rect),
                });
            }
            catch (ElementNotAvailableException) { }
        }
        return found;
    }

    public object Click(string targetId, string expectedProcess, string expectedWindow)
    {
        var target = ValidateTarget(targetId, expectedProcess, expectedWindow);
        try
        {
            if (target.Element.TryGetCurrentPattern(InvokePattern.Pattern, out var invoke))
                ((InvokePattern)invoke).Invoke();
            else if (target.Element.TryGetCurrentPattern(SelectionItemPattern.Pattern, out var selection))
                ((SelectionItemPattern)selection).Select();
            else
            {
                var rect = target.Element.Current.BoundingRectangle;
                NativeMethods.SetCursorPos((int)(rect.Left + rect.Width / 2), (int)(rect.Top + rect.Height / 2));
                NativeMethods.mouse_event(NativeMethods.MouseeventfLeftdown, 0, 0, 0, 0);
                NativeMethods.mouse_event(NativeMethods.MouseeventfLeftup, 0, 0, 0, 0);
            }
            return new { ok = true, target_id = targetId };
        }
        catch (Exception exc) { return new { ok = false, error = exc.Message }; }
    }

    public object TypeText(string targetId, string text, string expectedProcess, string expectedWindow)
    {
        var target = ValidateTarget(targetId, expectedProcess, expectedWindow);
        try
        {
            if (!target.Element.Current.IsEnabled)
                throw new InvalidOperationException("Target is disabled");
            if (target.Element.TryGetCurrentPattern(ValuePattern.Pattern, out var value))
                ((ValuePattern)value).SetValue(text);
            else
                throw new InvalidOperationException("Target does not expose a safe ValuePattern");
            return new { ok = true, target_id = targetId, characters = text.Length };
        }
        catch (Exception exc) { return new { ok = false, error = exc.Message }; }
    }

    public (nint Handle, int ProcessId, string Process, string Title, AutomationElement? Element) Foreground()
    {
        var hwnd = NativeMethods.GetForegroundWindow();
        NativeMethods.GetWindowThreadProcessId(hwnd, out var processId);
        string processName;
        try { processName = Process.GetProcessById((int)processId).ProcessName + ".exe"; }
        catch { processName = "unknown"; }
        var buffer = new char[1024];
        var length = NativeMethods.GetWindowText(hwnd, buffer, buffer.Length);
        AutomationElement? element = null;
        try { element = hwnd == 0 ? null : AutomationElement.FromHandle(hwnd); }
        catch { }
        return (hwnd, (int)processId, processName, length > 0 ? new string(buffer, 0, length) : string.Empty, element);
    }

    private Target ValidateTarget(string targetId, string expectedProcess, string expectedWindow)
    {
        if (!_targets.TryGetValue(targetId, out var target) || DateTimeOffset.UtcNow - target.ObservedAt > TimeSpan.FromMinutes(2))
            throw new InvalidOperationException("Target expired; inspect the foreground window again");
        var foreground = Foreground();
        if (foreground.ProcessId != target.ProcessId || foreground.Handle != target.Window)
            throw new InvalidOperationException("Foreground window changed; refusing stale action");
        if (!string.IsNullOrWhiteSpace(expectedProcess) && !foreground.Process.Equals(expectedProcess, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Foreground process does not match the approved process");
        if (!string.IsNullOrWhiteSpace(expectedWindow)
            && !foreground.Title.Equals(expectedWindow, StringComparison.OrdinalIgnoreCase)
            && !foreground.Title.Contains(expectedWindow, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Foreground title does not match the approved window");
        return target;
    }

    private void Cleanup()
    {
        var cutoff = DateTimeOffset.UtcNow - TimeSpan.FromMinutes(2);
        foreach (var item in _targets.Where(item => item.Value.ObservedAt < cutoff))
            _targets.TryRemove(item.Key, out _);
    }

    private static object Bounds(System.Windows.Rect rect) => new { x = rect.X, y = rect.Y, width = rect.Width, height = rect.Height };
}
