using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Media3D;

namespace Ren.Shell.Avatar;

/// <summary>
/// Seam-safe 2.5D deformation for Ren's intact portrait. The renderer owns one
/// texture and one connected mesh: eye attention changes local UV coordinates,
/// while blinking, expression, wind, and inertia deform connected geometry.
/// No transparent portrait pieces can separate because no portrait pieces exist.
/// </summary>
public sealed class PortraitMeshRenderer
{
    private const double AspectHeight = 1.5;
    private const double MinimumFrameSeconds = 1.0 / 120.0;
    private const double LeftEyeU = 0.421;
    private const double LeftEyeV = 0.335;
    private const double RightEyeU = 0.546;
    private const double RightEyeV = 0.330;
    private readonly MeshGeometry3D _mesh = new();
    private readonly double[] _uCoordinates;
    private readonly double[] _vCoordinates;
    private readonly VertexProfile[] _vertices;
    private readonly SpringChannel _wind = new(0.62);
    private readonly SpringChannel _leftHair = new(0.52);
    private readonly SpringChannel _rightHair = new(0.68);
    private readonly SpringChannel _ponytail = new(0.64);
    private readonly SpringChannel _accessories = new(0.45);
    private readonly SpringChannel _sleeves = new(0.38);
    private double _lastUpdateSeconds = double.NegativeInfinity;
    private double _eyeX;
    private double _eyeY;
    private double _blink;
    private double _previousAttention;

    public ModelVisual3D Visual { get; }
    public int VertexCount => _vertices.Length;

    public PortraitMeshRenderer(ImageSource portrait)
    {
        _uCoordinates = Coordinates(
            28,
            FeatureLines(LeftEyeU, 0.046, 0.0075),
            FeatureLines(RightEyeU, 0.046, 0.0075),
            FeatureLines(0.486, 0.115, 0.012));
        _vCoordinates = Coordinates(
            42,
            FeatureLines(0.330, 0.044, 0.0065),
            FeatureLines(0.294, 0.024, 0.006),
            FeatureLines(0.397, 0.085, 0.008));
        _vertices = BuildVertexProfiles();

        BuildStaticMesh();
        var brush = new ImageBrush(portrait)
        {
            Stretch = Stretch.Fill,
            AlignmentX = AlignmentX.Center,
            AlignmentY = AlignmentY.Center,
            TileMode = TileMode.None,
        };
        var material = new DiffuseMaterial(brush);
        var model = new GeometryModel3D(_mesh, material)
        {
            BackMaterial = material,
        };
        var group = new Model3DGroup();
        group.Children.Add(new AmbientLight(Colors.White));
        group.Children.Add(model);
        Visual = new ModelVisual3D { Content = group };
        Update(0, 0, 0, 0, 0, 0, 1, 0, false, false, 0, 0, force: true);
    }

    public void Update(
        double timeSeconds,
        double eyeTargetX,
        double eyeTargetY,
        double blink,
        double browLift,
        double browPinch,
        double windStrength,
        double attentionMotion,
        bool speaking,
        bool listening,
        double mouthOpen,
        double speechEnergy,
        bool force = false)
    {
        var elapsed = double.IsNegativeInfinity(_lastUpdateSeconds)
            ? 1.0 / 60.0
            : Math.Clamp(timeSeconds - _lastUpdateSeconds, 1.0 / 240.0, 0.05);
        if (!force && elapsed < MinimumFrameSeconds)
            return;
        _lastUpdateSeconds = timeSeconds;

        _eyeX = Damp(_eyeX, Math.Clamp(eyeTargetX, -1, 1), 18, elapsed);
        _eyeY = Damp(_eyeY, Math.Clamp(eyeTargetY, -1, 1), 16, elapsed);
        _blink = Damp(_blink, Math.Clamp(blink, 0, 1), blink > _blink ? 42 : 24, elapsed);

        var attentionVelocity = Math.Clamp(
            (attentionMotion - _previousAttention) / elapsed,
            -4.0,
            4.0);
        _previousAttention = attentionMotion;
        StepSecondaryMotion(timeSeconds, elapsed, windStrength, attentionVelocity, speaking);

        var positions = new Point3DCollection(VertexCount);
        var textureCoordinates = new PointCollection(VertexCount);
        var gazeMagnitude = Math.Sqrt(_eyeX * _eyeX + _eyeY * _eyeY);
        var convergence = Math.Max(0, 1 - gazeMagnitude) * 0.035;
        var microX = Math.Sin(timeSeconds * 0.73 + 0.4) * 0.008
            + Math.Sin(timeSeconds * 1.91) * 0.004;
        var microY = Math.Sin(timeSeconds * 0.61 + 1.2) * 0.006;
        var leftTargetX = Math.Clamp(_eyeX + convergence + microX, -1, 1);
        var rightTargetX = Math.Clamp(_eyeX - convergence + microX, -1, 1);
        var targetY = Math.Clamp(_eyeY + microY, -1, 1);
        var clampedBrowLift = Math.Clamp(browLift, -1, 1);
        var clampedBrowPinch = Math.Clamp(browPinch, 0, 1);
        var open = Math.Clamp(mouthOpen, 0, 1);
        var speechJaw = 0.0065 + Math.Clamp(speechEnergy, 0, 1) * 0.0025;
        var attentive = listening && !speaking;

        for (var index = 0; index < _vertices.Length; index++)
        {
            ref readonly var vertex = ref _vertices[index];
            var x = vertex.BaseX;
            var y = vertex.BaseY;

            ApplySecondaryMotion(vertex, timeSeconds, ref x, ref y);

            // The open eye artwork is compressed inside the connected mesh.
            // Neighbouring triangles fill the eyelid area, so a blink never
            // exposes a cutout edge or requires alternate eye artwork.
            y += AspectHeight * (vertex.V - LeftEyeV) * _blink * vertex.LeftEye * 0.94;
            y += AspectHeight * (vertex.V - RightEyeV) * _blink * vertex.RightEye * 0.94;

            y += clampedBrowLift * vertex.BrowWeight * 0.0052;
            x += clampedBrowPinch * vertex.BrowWeight * vertex.BrowDirection * 0.0028;
            y -= open * vertex.Jaw * speechJaw;
            x += vertex.JawDirection * open * vertex.Jaw * 0.0022;
            y += vertex.Cheeks * open * 0.0012;
            if (attentive)
                y += vertex.BrowWeight * 0.00055;

            positions.Add(new Point3D(x, y, 0));

            // Pull texture samples opposite the look direction. Independent
            // eye fields add restrained convergence near the face while the
            // dense local grid keeps the warp smooth at the sclera boundary.
            var textureU = vertex.U
                - leftTargetX * 0.0080 * vertex.LeftEye
                - rightTargetX * 0.0080 * vertex.RightEye;
            var textureV = vertex.V
                - targetY * 0.0048 * vertex.LeftEye
                - targetY * 0.0048 * vertex.RightEye;
            textureCoordinates.Add(new System.Windows.Point(
                Math.Clamp(textureU, 0, 1),
                Math.Clamp(textureV, 0, 1)));
        }

        _mesh.Positions = positions;
        _mesh.TextureCoordinates = textureCoordinates;
    }

    private void StepSecondaryMotion(
        double timeSeconds,
        double elapsed,
        double windStrength,
        double attentionVelocity,
        bool speaking)
    {
        var wind = Math.Clamp(windStrength, 0, 1.5);
        var gustTarget = wind * (0.56
            + Math.Sin(timeSeconds * 0.59) * 0.18
            + Math.Sin(timeSeconds * 1.31 + 0.8) * 0.09
            + Math.Sin(timeSeconds * 0.17 + 2.1) * 0.07);
        var speechPulse = speaking ? Math.Sin(timeSeconds * 4.8) * 0.055 : 0;
        var inertia = Math.Clamp(-attentionVelocity * 0.075, -0.32, 0.32);

        _wind.Step(gustTarget, 10.5, 5.4, elapsed);
        _leftHair.Step(_wind.Value * 0.78 + inertia * 0.55, 11.5, 5.7, elapsed);
        _rightHair.Step(_wind.Value * 1.04 + inertia * 0.78, 10.0, 5.0, elapsed);
        _ponytail.Step(_wind.Value * 1.16 + inertia * 1.35, 7.2, 3.8, elapsed);
        _accessories.Step(_wind.Value * 0.72 + inertia + speechPulse, 14.5, 5.5, elapsed);
        _sleeves.Step(_wind.Value * 0.48 + inertia * 0.52 + speechPulse * 0.45, 8.8, 4.6, elapsed);
    }

    private void ApplySecondaryMotion(
        in VertexProfile vertex,
        double timeSeconds,
        ref double x,
        ref double y)
    {
        var displacement = (
            vertex.LeftOuter * _leftHair.Value * 0.0041
            + vertex.RightOuter * _rightHair.Value * 0.0046
            + vertex.Ponytail * _ponytail.Value * 0.0038
            + vertex.SideLocks * (_leftHair.Value + _rightHair.Value) * 0.0008
            + vertex.Earrings * _accessories.Value * 0.0020
            + vertex.SleeveOrnaments * _sleeves.Value * 0.0018)
            * vertex.VerticalEnvelope
            * vertex.FaceAnchor;
        x += displacement;

        y += vertex.LeftOuter * _leftHair.Value
            * Math.Sin(timeSeconds * 1.45 + vertex.V * 10.8) * 0.0010;
        y += vertex.RightOuter * _rightHair.Value
            * Math.Sin(timeSeconds * 1.38 + vertex.V * 11.4 + 1.1) * 0.00115;
        y += vertex.Ponytail * _ponytail.Value
            * Math.Sin(timeSeconds * 1.18 + vertex.V * 12.6 + 0.5) * 0.00125;
        y += vertex.Earrings * _accessories.Value
            * Math.Sin(timeSeconds * 1.9 + vertex.U * 7.0) * 0.00135;
        y += vertex.SleeveOrnaments * _sleeves.Value
            * Math.Sin(timeSeconds * 1.24 + vertex.U * 5.0) * 0.00065;
    }

    private VertexProfile[] BuildVertexProfiles()
    {
        var vertices = new VertexProfile[_uCoordinates.Length * _vCoordinates.Length];
        var index = 0;
        foreach (var v in _vCoordinates)
        {
            foreach (var u in _uCoordinates)
            {
                var edge = Math.Pow(Math.Clamp(Math.Abs(u - 0.5) * 2, 0, 1), 2.5);
                var leftEye = Gaussian(u, v, LeftEyeU, LeftEyeV, 0.036, 0.020);
                var rightEye = Gaussian(u, v, RightEyeU, RightEyeV, 0.036, 0.020);
                var browWeight = Math.Clamp(
                    Gaussian(u, v, LeftEyeU, 0.294, 0.052, 0.021)
                    + Gaussian(u, v, RightEyeU, 0.291, 0.052, 0.021), 0, 1);
                var jaw = Gaussian(u, v, 0.486, 0.423, 0.115, 0.075)
                    * SmoothStep(0.385, 0.475, v);
                var cheeks = Math.Clamp(
                    Gaussian(u, v, 0.410, 0.375, 0.070, 0.055)
                    + Gaussian(u, v, 0.563, 0.370, 0.070, 0.055), 0, 1);
                var ponytail = Math.Clamp(
                    Gaussian(u, v, 0.58, 0.16, 0.23, 0.16)
                    + Gaussian(u, v, 0.76, 0.31, 0.25, 0.24) * 0.62, 0, 1);
                var sideLocks = Math.Clamp(
                    Gaussian(u, v, 0.31, 0.46, 0.07, 0.18)
                    + Gaussian(u, v, 0.69, 0.45, 0.07, 0.18), 0, 1);
                var earrings = Math.Clamp(
                    Gaussian(u, v, 0.377, 0.397, 0.030, 0.052)
                    + Gaussian(u, v, 0.622, 0.390, 0.030, 0.052), 0, 1);
                var sleeveOrnaments = Math.Clamp(
                    Gaussian(u, v, 0.17, 0.79, 0.17, 0.22)
                    + Gaussian(u, v, 0.84, 0.79, 0.17, 0.22), 0, 1);

                vertices[index++] = new VertexProfile(
                    u,
                    v,
                    u - 0.5,
                    AspectHeight * (0.5 - v),
                    leftEye,
                    rightEye,
                    browWeight,
                    u < 0.484 ? 1 : -1,
                    jaw,
                    Math.Sign(u - 0.486),
                    cheeks,
                    SmoothStep(0.06, 0.28, v) * (1 - SmoothStep(0.97, 1.0, v)),
                    1 - Gaussian(u, v, 0.49, 0.39, 0.20, 0.25) * 0.94,
                    Gaussian(u, v, 0.15, 0.62, 0.25, 0.43) * edge,
                    Gaussian(u, v, 0.84, 0.61, 0.25, 0.43) * edge,
                    ponytail,
                    sideLocks,
                    earrings,
                    sleeveOrnaments);
            }
        }
        return vertices;
    }

    private void BuildStaticMesh()
    {
        var indices = new Int32Collection(
            (_uCoordinates.Length - 1) * (_vCoordinates.Length - 1) * 6);
        for (var row = 0; row < _vCoordinates.Length - 1; row++)
        {
            for (var column = 0; column < _uCoordinates.Length - 1; column++)
            {
                var topLeft = row * _uCoordinates.Length + column;
                var topRight = topLeft + 1;
                var bottomLeft = topLeft + _uCoordinates.Length;
                var bottomRight = bottomLeft + 1;
                indices.Add(topLeft);
                indices.Add(bottomLeft);
                indices.Add(topRight);
                indices.Add(topRight);
                indices.Add(bottomLeft);
                indices.Add(bottomRight);
            }
        }
        _mesh.TriangleIndices = indices;
    }

    private static double[] Coordinates(
        int divisions,
        params IEnumerable<double>[] additional)
    {
        var values = new SortedSet<double>(
            Enumerable.Range(0, divisions + 1).Select(index => index / (double)divisions));
        foreach (var group in additional)
            foreach (var value in group)
                values.Add(Math.Clamp(value, 0, 1));
        return values.ToArray();
    }

    private static IEnumerable<double> FeatureLines(
        double center,
        double radius,
        double spacing)
    {
        for (var offset = -radius; offset <= radius + spacing * 0.1; offset += spacing)
            yield return center + offset;
    }

    private static double Gaussian(
        double u,
        double v,
        double centerU,
        double centerV,
        double radiusU,
        double radiusV)
    {
        var x = (u - centerU) / radiusU;
        var y = (v - centerV) / radiusV;
        return Math.Exp(-(x * x + y * y) * 1.55);
    }

    private static double SmoothStep(double edge0, double edge1, double value)
    {
        var normalized = Math.Clamp((value - edge0) / (edge1 - edge0), 0, 1);
        return normalized * normalized * (3 - 2 * normalized);
    }

    private static double Damp(double current, double target, double sharpness, double delta) =>
        current + (target - current) * (1 - Math.Exp(-sharpness * delta));

    private readonly record struct VertexProfile(
        double U,
        double V,
        double BaseX,
        double BaseY,
        double LeftEye,
        double RightEye,
        double BrowWeight,
        double BrowDirection,
        double Jaw,
        double JawDirection,
        double Cheeks,
        double VerticalEnvelope,
        double FaceAnchor,
        double LeftOuter,
        double RightOuter,
        double Ponytail,
        double SideLocks,
        double Earrings,
        double SleeveOrnaments);

    private sealed class SpringChannel(double initialValue)
    {
        public double Value { get; private set; } = initialValue;
        private double _velocity;

        public void Step(double target, double stiffness, double damping, double delta)
        {
            _velocity += ((target - Value) * stiffness - _velocity * damping) * delta;
            Value = Math.Clamp(Value + _velocity * delta, -1.25, 1.75);
        }
    }
}
