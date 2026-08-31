using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Effects;
using System.Windows.Shapes;
using Ren.Shell.Interop;
using MediaBrush = System.Windows.Media.Brush;
using MediaBrushes = System.Windows.Media.Brushes;
using MediaColor = System.Windows.Media.Color;
using ShapePath = System.Windows.Shapes.Path;
using ShapeRectangle = System.Windows.Shapes.Rectangle;
using WpfPanel = System.Windows.Controls.Panel;
using WpfPoint = System.Windows.Point;
using WpfHorizontalAlignment = System.Windows.HorizontalAlignment;
using WpfVerticalAlignment = System.Windows.VerticalAlignment;

namespace Ren.Shell.Overlay;

public partial class OverlayWindow : Window
{
    private long _generation;

    public OverlayWindow()
    {
        InitializeComponent();
        RefreshVirtualBounds();
        Surface.UseLayoutRounding = true;
        RenderOptions.SetEdgeMode(Surface, EdgeMode.Unspecified);
        TextOptions.SetTextFormattingMode(Surface, TextFormattingMode.Display);
        SystemParameters.StaticPropertyChanged += SystemParametersChanged;
        SourceInitialized += (_, _) => ConfigureWindow();
        Closed += (_, _) => SystemParameters.StaticPropertyChanged -= SystemParametersChanged;
    }

    public async Task<object> ShowAnnotationAsync(JsonElement arguments)
    {
        return await Dispatcher.InvokeAsync<object>(() =>
        {
            var append = Boolean(arguments, "append");
            if (!append)
            {
                ++_generation;
                Surface.Children.Clear();
            }

            var layer = new Canvas
            {
                Width = Width,
                Height = Height,
                IsHitTestVisible = false,
                Opacity = Math.Clamp(Number(arguments, "opacity", 1), 0.1, 1),
            };
            Surface.Children.Add(layer);

            // Core reports desktop coordinates in physical pixels. Convert to
            // this window's DIP space before subtracting the window origin, so
            // marks land correctly at any display scale.
            var dpi = VisualTreeHelper.GetDpi(this);
            var scaleX = dpi.DpiScaleX;
            var scaleY = dpi.DpiScaleY;
            var x = Number(arguments, "x") * scaleX - Left;
            var y = Number(arguments, "y") * scaleY - Top;
            var width = Math.Max(4, Number(arguments, "width", 80) * scaleX);
            var height = Math.Max(4, Number(arguments, "height", 50) * scaleY);
            var shape = Text(arguments, "shape", "rectangle").ToLowerInvariant();
            var label = Text(arguments, "label", string.Empty);
            var brush = Brush(Text(arguments, "color", "#66D9FF"));
            var strokeWidth = Math.Clamp(Number(arguments, "stroke_width", 4), 1, 24);

            if (Boolean(arguments, "dim_background") || shape == "spotlight")
                AddSpotlight(layer, x, y, width, height);

            switch (shape)
            {
                case "circle":
                case "ellipse":
                    AddEllipse(layer, x, y, width, height, brush, strokeWidth);
                    break;
                case "underline":
                    AddLine(layer, x, y + height, x + width, y + height, brush, strokeWidth + 1);
                    break;
                case "arrow":
                    AddArrow(layer, x, y, x + width, y + height, brush, strokeWidth);
                    break;
                case "label":
                    AddLabel(layer, x, y, label, brush);
                    break;
                case "callout":
                    AddArrow(layer, x, y, x + width, y + height, brush, strokeWidth);
                    AddLabel(layer, x + width + 12, Math.Max(4, y + height - 20), label, brush);
                    break;
                case "crosshair":
                    AddCrosshair(layer, x, y, width, height, brush, strokeWidth);
                    break;
                case "freehand":
                    AddFreehand(layer, arguments, brush, strokeWidth, scaleX, scaleY);
                    break;
                case "number":
                    AddNumber(layer, x, y, Number(arguments, "number", 1), brush);
                    break;
                default:
                    AddRectangle(layer, x, y, width, height, brush, strokeWidth, shape == "spotlight");
                    break;
            }

            if (!string.IsNullOrWhiteSpace(label) && shape is not ("label" or "callout"))
                AddLabel(layer, x, Math.Max(4, y - 44), label, brush);

            Animate(layer, Text(arguments, "animation", "pulse"), x, y, width, height);
            if (!IsVisible) Show();

            var ttl = Math.Clamp((int)Number(arguments, "ttl_seconds", 8), 1, 300);
            _ = RemoveAfterAsync(layer, TimeSpan.FromSeconds(ttl));
            return new
            {
                ok = true,
                shape,
                ttl_seconds = ttl,
                appended = append,
                scene_items = Surface.Children.Count,
                renderer = "custom-vector-overlay-v2",
            };
        });
    }

    public void Clear()
    {
        if (!Dispatcher.CheckAccess())
        {
            Dispatcher.Invoke(Clear);
            return;
        }
        ++_generation;
        Surface.Children.Clear();
        Hide();
    }

    private void ConfigureWindow()
    {
        var hwnd = new WindowInteropHelper(this).Handle;
        var style = NativeMethods.GetWindowLong(hwnd, NativeMethods.GwlExStyle);
        NativeMethods.SetWindowLong(hwnd, NativeMethods.GwlExStyle,
            style | NativeMethods.WsExTransparent | NativeMethods.WsExNoActivate |
            NativeMethods.WsExToolWindow | NativeMethods.WsExLayered);
        NativeMethods.SetWindowDisplayAffinity(hwnd, NativeMethods.WdaNone);
    }

    private void SystemParametersChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName is nameof(SystemParameters.VirtualScreenLeft)
            or nameof(SystemParameters.VirtualScreenTop)
            or nameof(SystemParameters.VirtualScreenWidth)
            or nameof(SystemParameters.VirtualScreenHeight))
            Dispatcher.Invoke(RefreshVirtualBounds);
    }

    private void RefreshVirtualBounds()
    {
        Left = SystemParameters.VirtualScreenLeft;
        Top = SystemParameters.VirtualScreenTop;
        Width = SystemParameters.VirtualScreenWidth;
        Height = SystemParameters.VirtualScreenHeight;
    }

    private async Task RemoveAfterAsync(UIElement layer, TimeSpan delay)
    {
        await Task.Delay(delay);
        await Dispatcher.InvokeAsync(() =>
        {
            Surface.Children.Remove(layer);
            if (Surface.Children.Count == 0) Hide();
        });
    }

    private void AddSpotlight(WpfPanel layer, double x, double y, double width, double height)
    {
        var geometry = new GeometryGroup { FillRule = FillRule.EvenOdd };
        geometry.Children.Add(new RectangleGeometry(new Rect(0, 0, Width, Height)));
        geometry.Children.Add(new RectangleGeometry(new Rect(x - 12, y - 12, width + 24, height + 24), 16, 16));
        layer.Children.Add(new ShapePath
        {
            Data = geometry,
            Fill = new SolidColorBrush(MediaColor.FromArgb(166, 3, 8, 18)),
        });
    }

    private static void AddEllipse(WpfPanel layer, double x, double y, double width, double height, MediaBrush brush, double thickness)
    {
        var ellipse = new Ellipse
        {
            Width = width,
            Height = height,
            Stroke = brush,
            StrokeThickness = thickness,
            Fill = MediaBrushes.Transparent,
            Effect = Glow(brush),
        };
        Canvas.SetLeft(ellipse, x);
        Canvas.SetTop(ellipse, y);
        layer.Children.Add(ellipse);
    }

    private static void AddRectangle(WpfPanel layer, double x, double y, double width, double height, MediaBrush brush, double thickness, bool spotlight)
    {
        var rectangle = new ShapeRectangle
        {
            Width = width,
            Height = height,
            Stroke = brush,
            StrokeThickness = thickness,
            RadiusX = 11,
            RadiusY = 11,
            Fill = spotlight ? new SolidColorBrush(MediaColor.FromArgb(14, 102, 217, 255)) : MediaBrushes.Transparent,
            Effect = Glow(brush),
        };
        Canvas.SetLeft(rectangle, x);
        Canvas.SetTop(rectangle, y);
        layer.Children.Add(rectangle);
    }

    private static void AddCrosshair(WpfPanel layer, double x, double y, double width, double height, MediaBrush brush, double thickness)
    {
        var centerX = x + width / 2;
        var centerY = y + height / 2;
        AddEllipse(layer, x, y, width, height, brush, thickness);
        AddLine(layer, centerX, y - 12, centerX, y + height + 12, brush, Math.Max(2, thickness - 1));
        AddLine(layer, x - 12, centerY, x + width + 12, centerY, brush, Math.Max(2, thickness - 1));
    }

    private void AddFreehand(
        WpfPanel layer, JsonElement arguments, MediaBrush brush, double thickness,
        double scaleX, double scaleY)
    {
        if (!arguments.TryGetProperty("points", out var raw) || raw.ValueKind != JsonValueKind.Array)
            return;
        var points = new PointCollection();
        foreach (var item in raw.EnumerateArray().Take(200))
        {
            if (item.ValueKind != JsonValueKind.Array) continue;
            var coordinates = item.EnumerateArray().Take(2).ToArray();
            if (coordinates.Length == 2 && coordinates[0].TryGetDouble(out var x) && coordinates[1].TryGetDouble(out var y))
                points.Add(new WpfPoint(x * scaleX - Left, y * scaleY - Top));
        }
        if (points.Count < 2) return;
        layer.Children.Add(new Polyline
        {
            Points = points,
            Stroke = brush,
            StrokeThickness = thickness,
            StrokeLineJoin = PenLineJoin.Round,
            StrokeStartLineCap = PenLineCap.Round,
            StrokeEndLineCap = PenLineCap.Round,
            Effect = Glow(brush),
        });
    }

    private static void AddNumber(WpfPanel layer, double x, double y, double value, MediaBrush brush)
    {
        const double size = 42;
        var badge = new Grid { Width = size, Height = size, Effect = Glow(brush) };
        badge.Children.Add(new Ellipse { Fill = brush, Stroke = MediaBrushes.White, StrokeThickness = 2 });
        badge.Children.Add(new TextBlock
        {
            Text = Math.Clamp((int)value, 1, 999).ToString(),
            Foreground = MediaBrushes.White,
            FontSize = 18,
            FontWeight = FontWeights.Bold,
            HorizontalAlignment = WpfHorizontalAlignment.Center,
            VerticalAlignment = WpfVerticalAlignment.Center,
        });
        Canvas.SetLeft(badge, x);
        Canvas.SetTop(badge, y);
        layer.Children.Add(badge);
    }

    private static void AddArrow(WpfPanel layer, double x1, double y1, double x2, double y2, MediaBrush brush, double thickness)
    {
        AddLine(layer, x1, y1, x2, y2, brush, thickness);
        var angle = Math.Atan2(y2 - y1, x2 - x1);
        var head = Math.Max(18, thickness * 4.5);
        AddLine(layer, x2, y2, x2 - head * Math.Cos(angle - 0.55), y2 - head * Math.Sin(angle - 0.55), brush, thickness);
        AddLine(layer, x2, y2, x2 - head * Math.Cos(angle + 0.55), y2 - head * Math.Sin(angle + 0.55), brush, thickness);
    }

    private static void AddLine(WpfPanel layer, double x1, double y1, double x2, double y2, MediaBrush brush, double thickness) =>
        layer.Children.Add(new Line
        {
            X1 = x1,
            Y1 = y1,
            X2 = x2,
            Y2 = y2,
            Stroke = brush,
            StrokeThickness = thickness,
            StrokeStartLineCap = PenLineCap.Round,
            StrokeEndLineCap = PenLineCap.Round,
            Effect = Glow(brush),
        });

    private static void AddLabel(WpfPanel layer, double x, double y, string text, MediaBrush brush)
    {
        var border = new Border
        {
            Background = new SolidColorBrush(MediaColor.FromArgb(242, 5, 13, 28)),
            BorderBrush = brush,
            BorderThickness = new Thickness(1.5),
            CornerRadius = new CornerRadius(10),
            Padding = new Thickness(13, 8, 13, 8),
            Effect = Glow(brush, 14, 0.65),
            Child = new TextBlock
            {
                Text = string.IsNullOrWhiteSpace(text) ? "Look here" : text,
                Foreground = MediaBrushes.White,
                FontSize = 15,
                FontWeight = FontWeights.SemiBold,
                MaxWidth = 440,
                TextWrapping = TextWrapping.Wrap,
            },
        };
        Canvas.SetLeft(border, x);
        Canvas.SetTop(border, y);
        layer.Children.Add(border);
    }

    private static void Animate(UIElement layer, string animation, double x, double y, double width, double height)
    {
        if (animation.Equals("none", StringComparison.OrdinalIgnoreCase)) return;
        if (animation.Equals("draw", StringComparison.OrdinalIgnoreCase))
        {
            layer.RenderTransformOrigin = new WpfPoint(
                Math.Clamp((x + width / 2) / Math.Max(1, ((FrameworkElement)layer).Width), 0, 1),
                Math.Clamp((y + height / 2) / Math.Max(1, ((FrameworkElement)layer).Height), 0, 1));
            var scale = new ScaleTransform(0.92, 0.92);
            layer.RenderTransform = scale;
            var easing = new CubicEase { EasingMode = EasingMode.EaseOut };
            scale.BeginAnimation(ScaleTransform.ScaleXProperty, new DoubleAnimation(0.92, 1, TimeSpan.FromMilliseconds(240)) { EasingFunction = easing });
            scale.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(0.92, 1, TimeSpan.FromMilliseconds(240)) { EasingFunction = easing });
            layer.BeginAnimation(OpacityProperty, new DoubleAnimation(0.1, layer.Opacity, TimeSpan.FromMilliseconds(180)));
            return;
        }
        layer.BeginAnimation(OpacityProperty, new DoubleAnimation
        {
            From = layer.Opacity,
            To = Math.Max(0.48, layer.Opacity * 0.64),
            Duration = TimeSpan.FromMilliseconds(620),
            AutoReverse = true,
            RepeatBehavior = RepeatBehavior.Forever,
            EasingFunction = new SineEase { EasingMode = EasingMode.EaseInOut },
        });
    }

    private static DropShadowEffect Glow(MediaBrush brush, double radius = 18, double opacity = 0.9) => new()
    {
        Color = brush is SolidColorBrush solid ? solid.Color : Colors.DeepSkyBlue,
        BlurRadius = radius,
        ShadowDepth = 0,
        Opacity = opacity,
    };

    private static MediaBrush Brush(string value)
    {
        try { return (MediaBrush)new BrushConverter().ConvertFromString(value)!; }
        catch { return MediaBrushes.DeepSkyBlue; }
    }

    private static string Text(JsonElement element, string name, string fallback) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() ?? fallback : fallback;

    private static double Number(JsonElement element, string name, double fallback = 0) =>
        element.TryGetProperty(name, out var value) && value.TryGetDouble(out var number) ? number : fallback;

    private static bool Boolean(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind is JsonValueKind.True;
}
