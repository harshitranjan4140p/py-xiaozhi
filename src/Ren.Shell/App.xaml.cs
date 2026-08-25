using System.Diagnostics;
using System.IO;
using System.Windows;
using Ren.Shell.Core;
using Ren.Shell.Overlay;
using Ren.Shell.Tools;

namespace Ren.Shell;

public partial class App : System.Windows.Application
{
    private const string MutexName = @"Local\RenAiCompanion.SingleInstance";
    private const string RevealEventName = @"Local\RenAiCompanion.Reveal";
    private Process? _ownedCore;
    private CoreClient? _core;
    private TrayController? _tray;
    private OverlayWindow? _overlay;
    private MainWindow? _main;
    private Mutex? _singleInstance;
    private EventWaitHandle? _revealEvent;
    private Task? _coreMonitor;
    private readonly CancellationTokenSource _instanceShutdown = new();
    private bool _shuttingDown;

    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        _singleInstance = new Mutex(true, MutexName, out var isFirstInstance);
        if (!isFirstInstance)
        {
            try { using var signal = EventWaitHandle.OpenExisting(RevealEventName); signal.Set(); }
            catch { }
            _singleInstance.Dispose();
            _singleInstance = null;
            Shutdown();
            return;
        }
        _revealEvent = new EventWaitHandle(false, EventResetMode.AutoReset, RevealEventName);
        _ = Task.Run(WaitForRevealRequests);
        DispatcherUnhandledException += (_, args) =>
        {
            Log("UI error", args.Exception);
            args.Handled = true;
        };

        try
        {
            Log("Ren Shell starting");
            _overlay = new OverlayWindow();
            var automation = new UiAutomationService();
            var tools = new ShellToolDispatcher(_overlay, automation);
            _core = new CoreClient(tools);
            tools.AttachCore(_core.BaseUri);

            if (!await _core.IsHealthyAsync())
            {
                _ownedCore = TryStartCore();
                if (_ownedCore is null)
                    throw new InvalidOperationException("Ren Core was not found. Run scripts\\setup.ps1 first.");
                await _core.WaitUntilHealthyAsync(TimeSpan.FromSeconds(25));
            }

            // A separately started Core can outlive its previous Shell. Its
            // HTTP endpoint remains healthy after graceful shutdown, while its
            // XiaoZhi sessions, microphone routing, jobs, and timers are paused.
            // Always reactivate that runtime before trusting the health check.
            await _core.EnsureRuntimeActiveAsync();

            _main = new MainWindow(_core, _overlay);
            tools.AttachCompanion(_main);
            _tray = new TrayController(_main, _overlay, _core, ShutdownCleanly);
            _main.Show();
            _main.RevealCompanion();
            await _core.ConnectEventsAsync();
            if (_ownedCore is not null)
                _coreMonitor = Task.Run(MonitorOwnedCoreAsync);
            if (Environment.GetEnvironmentVariable("REN_OPEN_SETUP") == "1")
                _main.ShowControlPanel();
            Log("Ren Shell ready");
        }
        catch (Exception exc)
        {
            Log("Startup failed", exc);
            System.Windows.MessageBox.Show(
                $"Ren could not start.\n\n{exc.Message}\n\nLog: {LogPath}",
                "Ren startup problem",
                MessageBoxButton.OK,
                MessageBoxImage.Error);
            ShutdownCleanly();
        }
    }

    private Process? TryStartCore()
    {
        var cursor = new DirectoryInfo(AppContext.BaseDirectory);
        while (cursor is not null)
        {
            var executable = Path.Combine(cursor.FullName, ".venv", "Scripts", "ren-core.exe");
            if (File.Exists(executable))
            {
                var process = Process.Start(new ProcessStartInfo(executable)
                {
                    WorkingDirectory = cursor.FullName,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    WindowStyle = ProcessWindowStyle.Hidden,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                });
                if (process is not null)
                {
                    process.OutputDataReceived += (_, args) => { if (args.Data is not null) Log($"core: {args.Data}"); };
                    process.ErrorDataReceived += (_, args) => { if (args.Data is not null) Log($"core: {args.Data}"); };
                    process.BeginOutputReadLine();
                    process.BeginErrorReadLine();
                }
                return process;
            }
            cursor = cursor.Parent;
        }
        return null;
    }

    private async Task MonitorOwnedCoreAsync()
    {
        while (!_instanceShutdown.IsCancellationRequested)
        {
            var process = _ownedCore;
            if (process is null)
                return;
            try
            {
                await process.WaitForExitAsync(_instanceShutdown.Token);
            }
            catch (OperationCanceledException)
            {
                return;
            }
            if (_instanceShutdown.IsCancellationRequested || _shuttingDown)
                return;

            Log($"Ren Core exited unexpectedly with code {process.ExitCode}; restarting");
            await Dispatcher.InvokeAsync(() =>
                _main?.ShowBubble("Ren Core stopped unexpectedly. Restarting…", 6));

            var delaySeconds = 1;
            while (!_instanceShutdown.IsCancellationRequested && !_shuttingDown)
            {
                try
                {
                    await Task.Delay(TimeSpan.FromSeconds(delaySeconds), _instanceShutdown.Token);
                    var replacement = TryStartCore()
                        ?? throw new InvalidOperationException("ren-core.exe was not found");
                    _ownedCore = replacement;
                    await _core!.WaitUntilHealthyAsync(TimeSpan.FromSeconds(25));
                    Log("Ren Core restarted successfully");
                    await Dispatcher.InvokeAsync(() =>
                        _main?.ShowBubble("Ren Core restored. Reconnecting voice and agents…", 6));
                    break;
                }
                catch (OperationCanceledException)
                {
                    return;
                }
                catch (Exception exc)
                {
                    Log("Ren Core restart failed", exc);
                    delaySeconds = Math.Min(delaySeconds * 2, 30);
                }
            }
        }
    }

    private async void ShutdownCleanly()
    {
        if (_shuttingDown)
            return;
        _shuttingDown = true;
        if (_core is not null)
        {
            try { await _core.PrepareShutdownAsync(); }
            catch (Exception exc) { Log("Core pre-shutdown archive failed", exc); }
        }
        _instanceShutdown.Cancel();
        if (_coreMonitor is not null)
        {
            try { await _coreMonitor; }
            catch (OperationCanceledException) { }
        }
        _tray?.Dispose();
        _overlay?.Clear();
        if (_core is not null)
            await _core.DisposeAsync();
        if (_ownedCore is { HasExited: false })
        {
            _ownedCore.Kill(entireProcessTree: true);
            await _ownedCore.WaitForExitAsync();
        }
        _revealEvent?.Dispose();
        _singleInstance?.ReleaseMutex();
        _singleInstance?.Dispose();
        Log("Ren Shell stopped");
        Shutdown();
    }

    private void WaitForRevealRequests()
    {
        var handles = new WaitHandle[] { _revealEvent!, _instanceShutdown.Token.WaitHandle };
        while (!_instanceShutdown.IsCancellationRequested)
        {
            if (WaitHandle.WaitAny(handles) != 0)
                return;
            // Double-clicking start.bat while Ren is already running is a safe
            // recovery path for a portrait that was hidden from the tray/tool.
            Dispatcher.Invoke(() => _main?.RevealCompanion());
        }
    }

    private static string LogPath => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Ren", "shell.log");

    private static void Log(string message, Exception? exception = null)
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(LogPath)!);
            File.AppendAllText(LogPath, $"{DateTimeOffset.Now:O} {message}{(exception is null ? "" : $" | {exception}")}\n");
        }
        catch { }
    }
}
