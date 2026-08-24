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
        menu.Items.Add("Open Ren controls", null, (_, _) => main.Dispatcher.Invoke(main.TogglePanel));
        menu.Items.Add("Talk / interrupt", null, (_, _) => main.Dispatcher.InvokeAsync(main.ToggleListeningAsync));
        menu.Items.Add("Reset avatar position", null, (_, _) => main.Dispatcher.Invoke(main.ResetPosition));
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
        _icon.DoubleClick += (_, _) => main.Dispatcher.Invoke(main.TogglePanel);
    }

    public void Dispose()
    {
        _icon.Visible = false;
        _icon.ContextMenuStrip?.Dispose();
        _icon.Dispose();
    }
}
