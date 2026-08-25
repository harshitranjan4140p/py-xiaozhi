using NAudio.Wave;

namespace Ren.Shell.Audio;

/// <summary>
/// Observes PCM at the point WaveOut reads it. This keeps lip deformation and
/// the AEC speaker reference aligned with audible playback instead of network
/// arrival, which may be ahead by the buffered duration.
/// </summary>
public sealed class PlaybackTapWaveProvider(
    IWaveProvider source,
    Action<short[]> onSamples) : IWaveProvider
{
    public WaveFormat WaveFormat => source.WaveFormat;

    public int Read(byte[] buffer, int offset, int count)
    {
        var read = source.Read(buffer, offset, count);
        var sampleCount = read / 2;
        if (sampleCount <= 0)
            return read;

        var samples = new short[sampleCount];
        Buffer.BlockCopy(buffer, offset, samples, 0, sampleCount * 2);
        onSamples(samples);
        return read;
    }
}
