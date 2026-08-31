using System;
using System.IO;

namespace Ren.Shell.Core;

/// <summary>
/// Resolves Ren's local data folder the same way Ren Core does: an explicit
/// REN_DATA_DIR override, then a project-local "data" folder when the
/// repository root is detectable, then the legacy per-user location. This
/// keeps logs, audio preferences, and control-panel shortcuts on the same
/// drive as the project instead of the system drive.
/// </summary>
public static class PortablePaths
{
    public static string DataDir
    {
        get
        {
            var overridePath = Environment.GetEnvironmentVariable("REN_DATA_DIR");
            if (!string.IsNullOrWhiteSpace(overridePath))
                return Path.GetFullPath(overridePath);
            for (var directory = new DirectoryInfo(AppContext.BaseDirectory);
                 directory is not null;
                 directory = directory.Parent)
            {
                if (File.Exists(Path.Combine(directory.FullName, "Ren.slnx")))
                    return Path.Combine(directory.FullName, "data");
            }
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Ren");
        }
    }
}
