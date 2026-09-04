using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Threading.Channels;

namespace Ren.Shell.Audio;

/// <summary>Runs the tiny sherpa-onnx keyword model out of process.
/// PCM crosses only a local anonymous pipe and is never persisted.</summary>
public sealed class LocalWakeWordDetector : IAsyncDisposable
{
    private readonly Channel<byte[]> _audio = Channel.CreateBounded<byte[]>(
        new BoundedChannelOptions(100)
        {
            FullMode = BoundedChannelFullMode.DropOldest,
            SingleReader = true,
            SingleWriter = true,
        });
    private readonly CancellationTokenSource _shutdown = new();
    private Process? _process;
    private Task? _writer;
    private Task? _reader;

    public bool Ready { get; private set; }
    public string LastError { get; private set; } = "";
    public event EventHandler<string>? Detected;
    public event EventHandler? StateChanged;

    public void Start()
    {
        if (_process is not null)
            return;
        var root = FindProjectRoot();
        var worker = ResolveBundled(root, Path.Combine("wake", "wake_word_worker.py"),
            Path.Combine("src", "Ren.Shell", "Audio", "wake_word_worker.py"));
        var model = ResolveBundled(root, Path.Combine("wake", "models", "en"),
            Path.Combine("external", "py-xiaozhi", "models", "en"));
        var keywords = ResolveBundled(root, Path.Combine("wake", "models", "en", "ren_keywords.txt"),
            Path.Combine("assets", "wake", "ren_keywords.txt"));
        var python = ResolvePython(root);
        if (!File.Exists(worker) || !Directory.Exists(model) || !File.Exists(keywords))
        {
            LastError = "Local wake-word files are missing";
            StateChanged?.Invoke(this, EventArgs.Empty);
            return;
        }
        var start = new ProcessStartInfo(python)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        start.ArgumentList.Add(worker);
        start.ArgumentList.Add("--model-dir");
        start.ArgumentList.Add(model.Replace('\\', '/'));
        start.ArgumentList.Add("--keywords");
        start.ArgumentList.Add(keywords.Replace('\\', '/'));
        try
        {
            _process = Process.Start(start) ?? throw new InvalidOperationException("Could not start wake detector");
            _writer = Task.Run(() => WriteLoopAsync(_shutdown.Token));
            _reader = Task.Run(() => ReadLoopAsync(_shutdown.Token));
            _ = Task.Run(async () =>
            {
                var error = await _process.StandardError.ReadToEndAsync();
                if (!string.IsNullOrWhiteSpace(error) && !_shutdown.IsCancellationRequested)
                {
                    LastError = error.Trim().Split('\n').Last().Trim();
                    StateChanged?.Invoke(this, EventArgs.Empty);
                }
            });
        }
        catch (Exception exc)
        {
            LastError = exc.Message;
            _process?.Dispose();
            _process = null;
            StateChanged?.Invoke(this, EventArgs.Empty);
        }
    }

    public void Offer(ReadOnlySpan<byte> pcm)
    {
        if (_process is not null && !_shutdown.IsCancellationRequested)
            _audio.Writer.TryWrite(pcm.ToArray());
    }

    private async Task WriteLoopAsync(CancellationToken cancellationToken)
    {
        try
        {
            await foreach (var frame in _audio.Reader.ReadAllAsync(cancellationToken))
            {
                var stream = _process!.StandardInput.BaseStream;
                await stream.WriteAsync(BitConverter.GetBytes((uint)frame.Length), cancellationToken);
                await stream.WriteAsync(frame, cancellationToken);
                await stream.FlushAsync(cancellationToken);
            }
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { }
        catch (Exception exc)
        {
            LastError = exc.Message;
            StateChanged?.Invoke(this, EventArgs.Empty);
        }
    }

    private async Task ReadLoopAsync(CancellationToken cancellationToken)
    {
        try
        {
            while (!cancellationToken.IsCancellationRequested)
            {
                var line = await _process!.StandardOutput.ReadLineAsync(cancellationToken);
                if (line is null)
                    break;
                using var message = JsonDocument.Parse(line);
                var type = message.RootElement.GetProperty("type").GetString();
                if (type == "ready")
                {
                    Ready = true;
                    LastError = "";
                    StateChanged?.Invoke(this, EventArgs.Empty);
                }
                else if (type == "detected")
                {
                    var keyword = message.RootElement.GetProperty("keyword").GetString() ?? "Ren";
                    Detected?.Invoke(this, keyword);
                }
                else if (type == "error")
                {
                    LastError = message.RootElement.GetProperty("message").GetString() ?? "Wake detector failed";
                    StateChanged?.Invoke(this, EventArgs.Empty);
                }
            }
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { }
        catch (Exception exc)
        {
            LastError = exc.Message;
            StateChanged?.Invoke(this, EventArgs.Empty);
        }
        finally
        {
            Ready = false;
            StateChanged?.Invoke(this, EventArgs.Empty);
        }
    }

    private static string ResolvePython(string? root)
    {
        var configured = Environment.GetEnvironmentVariable("REN_PYTHON_EXE");
        if (!string.IsNullOrWhiteSpace(configured))
            return configured;
        if (root is not null)
        {
            var local = Path.Combine(root, ".venv", "Scripts", "python.exe");
            if (File.Exists(local))
                return local;
        }
        return "python";
    }

    private static string ResolveBundled(string? root, string bundled, string source)
    {
        var packaged = Path.Combine(AppContext.BaseDirectory, bundled);
        if (File.Exists(packaged) || Directory.Exists(packaged))
            return packaged;
        return root is null ? packaged : Path.Combine(root, source);
    }

    private static string? FindProjectRoot()
    {
        for (var directory = new DirectoryInfo(AppContext.BaseDirectory);
             directory is not null; directory = directory.Parent)
            if (File.Exists(Path.Combine(directory.FullName, "Ren.slnx")))
                return directory.FullName;
        return null;
    }

    public async ValueTask DisposeAsync()
    {
        _shutdown.Cancel();
        _audio.Writer.TryComplete();
        try
        {
            if (_process is { HasExited: false })
                _process.Kill(entireProcessTree: true);
        }
        catch { }
        await Task.WhenAll(_writer ?? Task.CompletedTask, _reader ?? Task.CompletedTask);
        _process?.Dispose();
        _shutdown.Dispose();
    }
}
