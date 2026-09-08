using System.IO;
using System.Net.WebSockets;
using System.Speech.Synthesis;
using Concentus;
using Concentus.Enums;
using NAudio.Wave;
using NAudio.Wave.SampleProviders;

namespace Ren.Shell.Audio;

public static class MachineSpeechBridge
{
    private const int SampleRate = 16000;
    private const int FrameMilliseconds = 60;
    private const int SamplesPerFrame = SampleRate * FrameMilliseconds / 1000;
    private const int TrailingSilenceFrames = 20;

    public static async Task<object> InjectAsync(Uri coreBaseUri, string role, string text)
    {
        if (!role.Equals("operator", StringComparison.OrdinalIgnoreCase)
            && !role.Equals("presence", StringComparison.OrdinalIgnoreCase)
            && !role.Equals("memory", StringComparison.OrdinalIgnoreCase)
            && !role.Equals("research", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Unknown internal machine-speech channel");
        if (string.IsNullOrWhiteSpace(text) || text.Length > 1000)
            throw new InvalidOperationException("Machine speech text must be between 1 and 1000 characters");

        var samples = await Task.Run(() => Synthesize(text));
        var endpoint = new UriBuilder(coreBaseUri)
        {
            Scheme = coreBaseUri.Scheme == "https" ? "wss" : "ws",
            Path = $"/ws/audio/{role}",
        }.Uri;

        using var socket = new ClientWebSocket();
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(45));
        await socket.ConnectAsync(endpoint, timeout.Token);
        var encoder = OpusCodecFactory.CreateEncoder(
            SampleRate, 1, OpusApplication.OPUS_APPLICATION_VOIP, null);
        encoder.Bitrate = 24000;
        var encoded = new byte[4096];
        var frame = new short[SamplesPerFrame];
        var sentFrames = 0;

        for (var offset = 0; offset < samples.Length + SamplesPerFrame * TrailingSilenceFrames; offset += SamplesPerFrame)
        {
            Array.Clear(frame);
            if (offset < samples.Length)
                Array.Copy(samples, offset, frame, 0, Math.Min(SamplesPerFrame, samples.Length - offset));
            var length = encoder.Encode(
                frame.AsSpan(), SamplesPerFrame, encoded.AsSpan(), encoded.Length);
            await socket.SendAsync(
                encoded.AsMemory(0, length), WebSocketMessageType.Binary, true, timeout.Token);
            sentFrames++;
            await Task.Delay(TimeSpan.FromMilliseconds(FrameMilliseconds - 3), timeout.Token);
        }

        // This is an intentionally one-way internal microphone. XiaoZhi may
        // already be returning TTS on the same socket, so a graceful close can
        // wait forever for unread audio. Abort after the final silence frame;
        // the normal Presence audio bridge remains connected independently.
        socket.Abort();
        return new
        {
            ok = true,
            role,
            frames = sentFrames,
            duration_seconds = sentFrames * FrameMilliseconds / 1000.0,
        };
    }

    public static async Task<object> RenderVoiceAsync(string text, string outputPath)
    {
        if (string.IsNullOrWhiteSpace(text) || text.Length > 1000)
            throw new InvalidOperationException("Voice message text must be between 1 and 1000 characters");
        if (string.IsNullOrWhiteSpace(outputPath)
            || !Path.GetExtension(outputPath).Equals(".mp3", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Voice message output must be an MP3 path");

        var fullPath = Path.GetFullPath(outputPath);
        Directory.CreateDirectory(Path.GetDirectoryName(fullPath)!);
        var wavePath = Path.ChangeExtension(fullPath, ".wav");
        try
        {
            var samples = await Task.Run(() => Synthesize(text));
            await Task.Run(() =>
            {
                using (var writer = new WaveFileWriter(wavePath, new WaveFormat(SampleRate, 16, 1)))
                {
                    var pcm = new byte[samples.Length * sizeof(short)];
                    Buffer.BlockCopy(samples, 0, pcm, 0, pcm.Length);
                    writer.Write(pcm, 0, pcm.Length);
                }
                using var reader = new WaveFileReader(wavePath);
                MediaFoundationEncoder.EncodeToMp3(reader, fullPath, 48000);
            });
            return new { ok = true, path = fullPath };
        }
        finally
        {
            try { File.Delete(wavePath); } catch { }
        }
    }

    public static short[] Synthesize(string text)
    {
        using var wave = new MemoryStream();
        // SpeechSynthesizer finalizes the WAV data length only when its output
        // is released. Reading while it still owns the stream can look like an
        // endless audio file to NAudio.
        using (var speech = new SpeechSynthesizer())
        {
            speech.Rate = 1;
            speech.Volume = 100;
            speech.SetOutputToWaveStream(wave);
            speech.Speak(text);
            speech.SetOutputToNull();
        }
        wave.Position = 0;

        using var reader = new WaveFileReader(wave);
        ISampleProvider provider = reader.ToSampleProvider();
        if (provider.WaveFormat.Channels == 2)
            provider = new StereoToMonoSampleProvider(provider);
        else if (provider.WaveFormat.Channels != 1)
            throw new InvalidOperationException(
                $"Unsupported Windows speech channel count: {provider.WaveFormat.Channels}");
        if (provider.WaveFormat.SampleRate != SampleRate)
            provider = new WdlResamplingSampleProvider(provider, SampleRate);

        var output = new List<short>();
        var buffer = new float[4096];
        var maximumSamples = SampleRate * 30;
        int read;
        while ((read = provider.Read(buffer, 0, buffer.Length)) > 0)
        {
            if (output.Count + read > maximumSamples)
                throw new InvalidOperationException("Internal machine speech exceeded 30 seconds");
            for (var index = 0; index < read; index++)
                output.Add((short)Math.Round(Math.Clamp(buffer[index], -1f, 1f) * short.MaxValue));
        }
        if (output.Count == 0)
            throw new InvalidOperationException("Windows speech synthesis returned no audio");
        return output.ToArray();
    }
}
