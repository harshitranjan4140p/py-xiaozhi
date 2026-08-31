using System.Drawing;
using Ren.Shell.Core;
using Ren.Shell.Overlay;

namespace Ren.Shell;

public sealed class TrayController : IDisposable
{
    private readonly System.Windows.Forms.NotifyIcon _icon;

    public TrayController(MainWindow main, OverlayWindow overlay, CoreClient core, Action exit)
    {
        var menu = new System.Windows.Forms.ContextMenuStrip();
        menu.Items.Add("Settings and connections", null, (_, _) => main.Dispatcher.Invoke(main.ShowControlPanel));
        menu.Items.Add("Talk / interrupt", null, (_, _) => main.Dispatcher.InvokeAsync(main.ToggleListeningAsync));
        menu.Items.Add("Show Ren", null, (_, _) => main.Dispatcher.Invoke(main.RevealCompanion));
        menu.Items.Add("Hide Ren", null, (_, _) => main.Dispatcher.InvokeAsync(main.HideCompanionAsync));
        menu.Items.Add(new System.Windows.Forms.ToolStripMenuItem(
            "Visibility hotkey: Win+Shift+F10 | Overlay clear: Escape") { Enabled = false });
        menu.Items.Add("Restore bottom-right position", null, (_, _) => main.Dispatcher.Invoke(main.ResetPosition));
        menu.Items.Add("Clear overlay", null, (_, _) => overlay.Dispatcher.Invoke(overlay.Clear));
        menu.Items.Add(new System.Windows.Forms.ToolStripSeparator());
        menu.Items.Add("Exit", null, (_, _) => main.Dispatcher.Invoke(exit));
        _icon = new System.Windows.Forms.NotifyIcon
        {
            Text = "Ren AI Companion",
            Icon = SystemIcons.Information,
            Visible = true,
            ContextMenuStrip = menu,
        };
        // The character and tray icon are not shortcuts to settings. Settings
        // intentionally live in this right-click menu so grabbing Ren feels like
        // interacting with the companion, not clicking a conventional button.
        _icon.DoubleClick += (_, _) => main.Dispatcher.Invoke(main.RevealCompanion);
    }

    public void Dispose()
    {
        _icon.Visible = false;
        _icon.ContextMenuStrip?.Dispose();
        _icon.Dispose();
    }
}
