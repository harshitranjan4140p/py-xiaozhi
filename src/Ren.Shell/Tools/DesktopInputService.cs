using Ren.Shell.Interop;

namespace Ren.Shell.Tools;

public sealed class DesktopInputService
{
    public object Move(int x, int y, int durationMilliseconds)
    {
        var start = System.Windows.Forms.Cursor.Position;
        var duration = Math.Clamp(durationMilliseconds, 0, 2500);
        var steps = duration == 0 ? 1 : Math.Clamp(duration / 12, 2, 120);
        for (var step = 1; step <= steps; step++)
        {
            var progress = step / (double)steps;
            var eased = progress * progress * (3 - 2 * progress);
            var nextX = (int)Math.Round(start.X + (x - start.X) * eased);
            var nextY = (int)Math.Round(start.Y + (y - start.Y) * eased);
            NativeMethods.SetCursorPos(nextX, nextY);
            if (duration > 0)
                Thread.Sleep(Math.Max(1, duration / steps));
        }
        return new { ok = true, x, y, duration_ms = duration };
    }

    public object ClickAt(int x, int y, string button, int count)
    {
        NativeMethods.SetCursorPos(x, y);
        var (down, up) = button.Trim().ToLowerInvariant() switch
        {
            "right" => (NativeMethods.MouseeventfRightdown, NativeMethods.MouseeventfRightup),
            "middle" => (NativeMethods.MouseeventfMiddledown, NativeMethods.MouseeventfMiddleup),
            _ => (NativeMethods.MouseeventfLeftdown, NativeMethods.MouseeventfLeftup),
        };
        var clicks = Math.Clamp(count, 1, 3);
        for (var index = 0; index < clicks; index++)
        {
            NativeMethods.mouse_event(down, 0, 0, 0, 0);
            NativeMethods.mouse_event(up, 0, 0, 0, 0);
            if (index + 1 < clicks)
                Thread.Sleep(70);
        }
        return new { ok = true, x, y, button = button.ToLowerInvariant(), count = clicks };
    }

    public object Scroll(int x, int y, int delta)
    {
        NativeMethods.SetCursorPos(x, y);
        var amount = Math.Clamp(delta, -2400, 2400);
        NativeMethods.mouse_event(
            NativeMethods.MouseeventfWheel,
            0,
            0,
            unchecked((uint)amount),
            0);
        return new { ok = true, x, y, delta = amount };
    }

    public object Hotkey(IReadOnlyList<string> keys)
    {
        if (keys.Count is < 1 or > 8)
            throw new ArgumentException("A hotkey needs between one and eight keys");
        var virtualKeys = keys.Select(ParseKey).Distinct().ToArray();
        foreach (var key in virtualKeys)
            NativeMethods.keybd_event((byte)key, 0, 0, 0);
        foreach (var key in virtualKeys.Reverse())
            NativeMethods.keybd_event((byte)key, 0, NativeMethods.KeyeventfKeyup, 0);
        return new { ok = true, keys = keys.ToArray() };
    }

    public static System.Windows.Forms.Keys ParseKey(string value)
    {
        var normalized = value.Trim().ToLowerInvariant() switch
        {
            "ctrl" or "control" => "ControlKey",
            "alt" => "Menu",
            "shift" => "ShiftKey",
            "win" or "windows" => "LWin",
            "escape" or "esc" => "Escape",
            "return" or "enter" => "Enter",
            "tab" => "Tab",
            "space" or "spacebar" => "Space",
            "backspace" or "back" => "Back",
            "delete" or "del" => "Delete",
            "insert" or "ins" => "Insert",
            "home" => "Home",
            "end" => "End",
            "pageup" or "pgup" => "PageUp",
            "pagedown" or "pgdn" => "PageDown",
            "up" => "Up",
            "down" => "Down",
            "left" => "Left",
            "right" => "Right",
            "0" => "D0",
            "1" => "D1",
            "2" => "D2",
            "3" => "D3",
            "4" => "D4",
            "5" => "D5",
            "6" => "D6",
            "7" => "D7",
            "8" => "D8",
            "9" => "D9",
            _ => value.Trim(),
        };
        if (!Enum.TryParse<System.Windows.Forms.Keys>(normalized, true, out var key)
            || key is System.Windows.Forms.Keys.None
            || (int)key > byte.MaxValue)
            throw new ArgumentException($"Unsupported hotkey key: {value}");
        return key;
    }
}
