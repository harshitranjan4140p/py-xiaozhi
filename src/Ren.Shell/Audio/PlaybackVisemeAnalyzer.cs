namespace Ren.Shell.Audio;

public enum MouthViseme
{
    Neutral,
    Closed,
    Ee,
    Ah,
    Oh,
    Oo,
}

public sealed class PlaybackVisemeEventArgs(
    MouthViseme viseme,
    double intensity,
    double openness = 0,
    double width = 1,
    double pucker = 0) : EventArgs
{
    public MouthViseme Viseme { get; } = viseme;
    public double Intensity { get; } = intensity;
    public double Openness { get; } = openness;
    public double Width { get; } = width;
    public double Pucker { get; } = pucker;
}

/// <summary>
/// Lightweight PCM classifier for Ren's continuous mouth-deformation profiles.
/// The architecture follows the renderer-agnostic frequency-band approach used
/// by Amoner/lipsync-engine (MIT), implemented natively for Ren's existing PCM
/// stream. The renderer converts each profile into smoothly damped openness,
/// width, and pucker values for one painted mouth, so no artwork is swapped and
/// no browser, cloud call, or local model is added.
/// </summary>
public sealed class PlaybackVisemeAnalyzer
{
    private MouthViseme _current = MouthViseme.Neutral;
    private MouthViseme _candidate = MouthViseme.Neutral;
    private int _candidateFrames;
    private double _openness;
    private double _width = 1;
    private double _pucker;

    public PlaybackVisemeEventArgs Analyze(ReadOnlySpan<short> samples, int sampleRate)
    {
        if (samples.IsEmpty)
            return CreateFrame(MouthViseme.Neutral, 0, 1.0 / 60.0);

        var squares = 0d;
        var zeroCrossings = 0;
        var previous = samples[0];
        foreach (var sample in samples)
        {
            var normalized = sample / 32768.0;
            squares += normalized * normalized;
            if ((sample >= 0) != (previous >= 0))
                zeroCrossings++;
            previous = sample;
        }
        var rms = Math.Sqrt(squares / samples.Length);
        // XiaoZhi TTS is intentionally mastered well below full scale. The old
        // 0.14 span classified most audible frames as "closed", so the mouth
        // changed expression but barely opened. Calibrate to the PCM actually
        // rendered by WaveOut while retaining a firm silence gate.
        var intensity = Math.Clamp((rms - 0.0035) / 0.060, 0, 1);
        if (rms < 0.006)
            return CreateFrame(
                MouthViseme.Neutral,
                0,
                samples.Length / (double)Math.Max(1, sampleRate));

        var low = SpectralEnergy(samples, sampleRate, 220, 420, 620);
        var mid = SpectralEnergy(samples, sampleRate, 900, 1250, 1550);
        var high = SpectralEnergy(samples, sampleRate, 2000, 2700, 3400);
        var total = Math.Max(1e-12, low + mid + high);
        low /= total;
        mid /= total;
        high /= total;
        var crossingRate = zeroCrossings / (double)samples.Length;

        MouthViseme detected;
        if (intensity < 0.07)
            detected = MouthViseme.Closed;
        else if (high > 0.38 || crossingRate > 0.20)
            detected = MouthViseme.Ee;
        else if (low > 0.57 && crossingRate < 0.10)
            detected = MouthViseme.Oo;
        else if (low > 0.43)
            detected = MouthViseme.Oh;
        else if (intensity > 0.24 || mid > 0.30)
            detected = MouthViseme.Ah;
        else
            detected = MouthViseme.Ah;
        return CreateFrame(
            detected,
            intensity,
            samples.Length / (double)Math.Max(1, sampleRate));
    }

    public PlaybackVisemeEventArgs Reset()
    {
        _current = MouthViseme.Neutral;
        _candidate = MouthViseme.Neutral;
        _candidateFrames = 0;
        _openness = 0;
        _width = 1;
        _pucker = 0;
        return new PlaybackVisemeEventArgs(MouthViseme.Neutral, 0, 0, 1, 0);
    }

    private PlaybackVisemeEventArgs CreateFrame(
        MouthViseme detected,
        double intensity,
        double frameSeconds)
    {
        if (detected == _candidate)
            _candidateFrames++;
        else
        {
            _candidate = detected;
            _candidateFrames = 1;
        }
        if (detected == MouthViseme.Neutral || _candidateFrames >= 2)
            _current = detected;

        var (profileOpen, profileWidth, profilePucker) = MouthProfile(_current);
        var voiced = Math.Clamp(intensity, 0, 1);
        var targetOpen = profileOpen * (0.34 + voiced * 0.84);
        var amplitudeFloor = _current switch
        {
            MouthViseme.Neutral => 0,
            MouthViseme.Closed => voiced * 0.045,
            MouthViseme.Ee => voiced * 0.22,
            MouthViseme.Oo => voiced * 0.39,
            MouthViseme.Oh => voiced * 0.58,
            _ => voiced * 0.70,
        };
        targetOpen = Math.Clamp(Math.Max(targetOpen, amplitudeFloor), 0, 1);
        var targetWidth = 1 + (profileWidth - 1) * (0.42 + voiced * 0.58);
        var targetPucker = profilePucker * (0.38 + voiced * 0.62);
        if (_current == MouthViseme.Neutral)
        {
            targetOpen = 0;
            targetWidth = 1;
            targetPucker = 0;
        }

        var delta = Math.Clamp(frameSeconds, 1.0 / 240.0, 0.08);
        _openness = Damp(
            _openness,
            targetOpen,
            targetOpen > _openness ? 30 : 19,
            delta);
        _width = Damp(_width, targetWidth, 22, delta);
        _pucker = Damp(_pucker, targetPucker, 20, delta);
        return new PlaybackVisemeEventArgs(
            _current,
            intensity,
            _openness,
            _width,
            _pucker);
    }

    private static (double Open, double Width, double Pucker) MouthProfile(
        MouthViseme viseme) => viseme switch
        {
            MouthViseme.Closed => (0.02, 0.96, 0.04),
            MouthViseme.Ee => (0.20, 1.12, 0.00),
            MouthViseme.Ah => (0.88, 1.00, 0.00),
            MouthViseme.Oh => (0.72, 0.82, 0.38),
            MouthViseme.Oo => (0.36, 0.70, 0.82),
            _ => (0.00, 1.00, 0.00),
        };

    private static double Damp(double current, double target, double sharpness, double delta) =>
        current + (target - current) * (1 - Math.Exp(-sharpness * delta));

    private static double SpectralEnergy(
        ReadOnlySpan<short> samples, int sampleRate, params double[] frequencies)
    {
        var energy = 0d;
        foreach (var frequency in frequencies)
        {
            var real = 0d;
            var imaginary = 0d;
            var step = 2 * Math.PI * frequency / sampleRate;
            for (var index = 0; index < samples.Length; index += 2)
            {
                var window = 0.5 - 0.5 * Math.Cos(2 * Math.PI * index / Math.Max(1, samples.Length - 1));
                var value = samples[index] / 32768.0 * window;
                var angle = step * index;
                real += value * Math.Cos(angle);
                imaginary -= value * Math.Sin(angle);
            }
            energy += real * real + imaginary * imaginary;
        }
        return energy;
    }
}
