using System.Diagnostics;
using System.IO;
using System.Net.NetworkInformation;
using System.Runtime.InteropServices;
using Microsoft.Win32;
using Ren.Shell.Interop;

namespace Ren.Shell.Tools;

public sealed class SystemInspectionService
{
    public object Specs()
    {
        var memory = MemoryStatus();
        return new
        {
            ok = true,
            computer_name = Environment.MachineName,
            os = new
            {
                description = RuntimeInformation.OSDescription,
                architecture = RuntimeInformation.OSArchitecture.ToString(),
                framework = RuntimeInformation.FrameworkDescription,
                is_64_bit = Environment.Is64BitOperatingSystem,
            },
            cpu = new
            {
                name = RegistryValue(@"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString"),
                logical_processors = Environment.ProcessorCount,
                architecture = RuntimeInformation.ProcessArchitecture.ToString(),
            },
            gpu = VideoAdapters(),
            memory,
            system = new
            {
                manufacturer = RegistryValue(@"HARDWARE\DESCRIPTION\System\BIOS", "SystemManufacturer"),
                model = RegistryValue(@"HARDWARE\DESCRIPTION\System\BIOS", "SystemProductName"),
                bios = RegistryValue(@"HARDWARE\DESCRIPTION\System\BIOS", "BIOSVersion"),
            },
            drives = DriveInfo.GetDrives()
                .Where(drive => drive.IsReady)
                .Select(drive => new
                {
                    name = drive.Name,
                    format = drive.DriveFormat,
                    type = drive.DriveType.ToString(),
                    total_bytes = drive.TotalSize,
                    free_bytes = drive.AvailableFreeSpace,
                }).ToArray(),
        };
    }

    public object Performance()
    {
        var memory = MemoryStatus();
        var cpu = CpuUsage();
        var network = NetworkInterface.GetAllNetworkInterfaces()
            .Where(adapter => adapter.OperationalStatus == OperationalStatus.Up
                && adapter.NetworkInterfaceType != NetworkInterfaceType.Loopback)
            .Select(adapter =>
            {
                try
                {
                    var stats = adapter.GetIPv4Statistics();
                    return new NetworkRow(
                        adapter.Name,
                        adapter.NetworkInterfaceType.ToString(),
                        adapter.Speed,
                        stats.BytesReceived,
                        stats.BytesSent);
                }
                catch
                {
                    return null;
                }
            }).Where(row => row is not null).Cast<NetworkRow>().Select(row => new
            {
                name = row.Name,
                type = row.Type,
                speed_bits_per_second = row.SpeedBitsPerSecond,
                bytes_received = row.BytesReceived,
                bytes_sent = row.BytesSent,
            }).ToArray();
        return new
        {
            ok = true,
            cpu_percent = cpu,
            memory,
            process_count = Process.GetProcesses().Length,
            uptime_seconds = Environment.TickCount64 / 1000,
            network,
        };
    }

    public object Processes(string query, int limit, string sortBy)
    {
        var normalized = query.Trim();
        var rows = Process.GetProcesses().Select(process =>
        {
            try
            {
                return new ProcessRow(
                    process.Id,
                    process.ProcessName,
                    process.WorkingSet64,
                    process.TotalProcessorTime.TotalSeconds,
                    process.MainWindowTitle,
                    process.Responding);
            }
            catch
            {
                return null;
            }
            finally
            {
                process.Dispose();
            }
        }).Where(row => row is not null
            && (string.IsNullOrWhiteSpace(normalized)
                || row.Name.Contains(normalized, StringComparison.OrdinalIgnoreCase)
                || row.Window.Contains(normalized, StringComparison.OrdinalIgnoreCase)))
          .Cast<ProcessRow>();

        rows = sortBy.Trim().ToLowerInvariant() switch
        {
            "cpu" => rows.OrderByDescending(row => row.CpuSeconds),
            "name" => rows.OrderBy(row => row.Name, StringComparer.OrdinalIgnoreCase),
            _ => rows.OrderByDescending(row => row.MemoryBytes),
        };
        var selected = rows.Take(Math.Clamp(limit, 1, 100)).Select(row => new
        {
            process_id = row.Id,
            name = row.Name,
            memory_bytes = row.MemoryBytes,
            cpu_time_seconds = Math.Round(row.CpuSeconds, 2),
            window = row.Window,
            responding = row.Responding,
        }).ToArray();
        return new { ok = true, query = normalized, sort_by = sortBy, processes = selected };
    }

    private static object MemoryStatus()
    {
        var status = new NativeMethods.MemoryStatusEx();
        if (!NativeMethods.GlobalMemoryStatusEx(status))
            throw new InvalidOperationException("Windows did not return memory status");
        return new
        {
            load_percent = status.MemoryLoad,
            total_bytes = status.TotalPhysical,
            available_bytes = status.AvailablePhysical,
            used_bytes = status.TotalPhysical - status.AvailablePhysical,
        };
    }

    private static double CpuUsage()
    {
        if (!NativeMethods.GetSystemTimes(out var idleA, out var kernelA, out var userA))
            return 0;
        Thread.Sleep(140);
        if (!NativeMethods.GetSystemTimes(out var idleB, out var kernelB, out var userB))
            return 0;
        var idle = idleB.ToUInt64() - idleA.ToUInt64();
        var kernel = kernelB.ToUInt64() - kernelA.ToUInt64();
        var user = userB.ToUInt64() - userA.ToUInt64();
        var total = kernel + user;
        return total == 0 ? 0 : Math.Round((total - idle) * 100.0 / total, 1);
    }

    private static string RegistryValue(string path, string name)
    {
        try { return Registry.LocalMachine.OpenSubKey(path)?.GetValue(name)?.ToString()?.Trim() ?? ""; }
        catch { return ""; }
    }

    private static string[] VideoAdapters()
    {
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        try
        {
            using var root = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Control\Video");
            foreach (var device in root?.GetSubKeyNames() ?? [])
            foreach (var slot in new[] { "0000", "0001" })
            {
                var name = root?.OpenSubKey($@"{device}\{slot}")?.GetValue("DriverDesc")?.ToString();
                if (!string.IsNullOrWhiteSpace(name)) names.Add(name.Trim());
            }
        }
        catch { }
        return names.ToArray();
    }

    private sealed record ProcessRow(
        int Id, string Name, long MemoryBytes, double CpuSeconds, string Window, bool Responding);

    private sealed record NetworkRow(
        string Name, string Type, long SpeedBitsPerSecond, long BytesReceived, long BytesSent);
}
