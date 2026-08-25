using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Shapes;
using Ren.Shell.Interop;
using MediaBrush = System.Windows.Media.Brush;
using MediaBrushes = System.Windows.Media.Brushes;
using MediaColor = System.Windows.Media.Color;
using ShapeRectangle = System.Windows.Shapes.Rectangle;

namespace Ren.Shell.Overlay;

public partial class OverlayWindow : Window
{
    private long _generation;

    public OverlayWindow()
    {
        InitializeComponent();
        RefreshVirtualBounds();
        SystemParameters.StaticPropertyChanged += SystemParametersChanged;
        SourceInitialized += (_, _) => ConfigureWindow();
        Closed += (_, _) => SystemParameters.StaticPropertyChanged -= SystemParametersChanged;
    }

    public async Task<object> ShowAnnotationAsync(JsonElement arguments)
    {
        return await Dispatcher.InvokeAsync<object>(() =>
        {
            var generation = ++_generation;
            Surface.Children.Clear();
            var x = Number(arguments, "x") - Left;
            var y = Number(arguments, "y") - Top;
            var width = Math.Max(4, Number(arguments, "width"));
            var height = Math.Max(4, Number(arguments, "height"));
            var shape = Text(arguments, "shape", "rectangle");
            var label = Text(arguments, "label", string.Empty);
            var brush = Brush(Text(arguments, "color", "#66D9FF"));

            if (Boolean(arguments, "dim_background") || shape == "spotlight")
                AddSpotlight(x, y, width, height);

            switch (shape)
            {
                case "circle":
                case "ellipse":
                    var ellipse = new Ellipse
                    {
                        Width = width,
                        Height = height,
                        Stroke = brush,
                        StrokeThickness = 4,
                        Fill = MediaBrushes.Transparent,
                        Effect = new System.Windows.Media.Effects.DropShadowEffect
                        {
                            Color = Colors.DeepSkyBlue,
                            BlurRadius = 18,
                            ShadowDepth = 0,
                            Opacity = 0.9,
                        },
                    };
                    Canvas.SetLeft(ellipse, x);
                    Canvas.SetTop(ellipse, y);
                    Surface.Children.Add(ellipse);
                    break;
                case "underline":
                    AddLine(x, y + height, x + width, y + height, brush, 5);
                    break;
                case "arrow":
                    AddArrow(x, y, x + width, y + height, brush);
                    break;
                case "label":
                    AddLabel(x, y, label, brush);
                    break;
                default:
                    var rectangle = new ShapeRectangle
                    {
                        Width = width,
                        Height = height,
                        Stroke = brush,
                        StrokeThickness = 4,
                        RadiusX = 10,
                        RadiusY = 10,
                        Fill = shape == "spotlight" ? new SolidColorBrush(MediaColor.FromArgb(12, 102, 217, 255)) : MediaBrushes.Transparent,
                        Effect = new System.Windows.Media.Effects.DropShadowEffect
                        {
                            Color = Colors.DeepSkyBlue,
                            BlurRadius = 18,
                            ShadowDepth = 0,
                            Opacity = 0.9,
                        },
                    };
                    Canvas.SetLeft(rectangle, x);
                    Canvas.SetTop(rectangle, y);
                    Surface.Children.Add(rectangle);
                    break;
            }
            if (!string.IsNullOrWhiteSpace(label) && shape != "label")
                AddLabel(x, Math.Max(4, y - 44), label, brush);
            if (!IsVisible)
                Show();

            var ttl = Math.Clamp((int)Number(arguments, "ttl_seconds", 8), 1, 300);
            _ = ClearAfterAsync(generation, TimeSpan.FromSeconds(ttl));
            return new { ok = true, shape, ttl_seconds = ttl };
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
        // Annotations are part of Ren's visible explanation and should also be
        // visible in ordinary screen recordings and screen shares.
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

    private async Task ClearAfterAsync(long generation, TimeSpan delay)
    {
        await Task.Delay(delay);
        await Dispatcher.InvokeAsync(() =>
        {
            if (_generation == generation)
                Clear();
        });
    }

    private void AddSpotlight(double x, double y, double width, double height)
    {
        var geometry = new GeometryGroup { FillRule = FillRule.EvenOdd };
        geometry.Children.Add(new RectangleGeometry(new Rect(0, 0, Width, Height)));
        geometry.Children.Add(new RectangleGeometry(new Rect(x - 10, y - 10, width + 20, height + 20), 14, 14));
        Surface.Children.Add(new Path
        {
            Data = geometry,
            Fill = new SolidColorBrush(MediaColor.FromArgb(155, 3, 8, 18)),
        });
    }

    private void AddArrow(double x1, double y1, double x2, double y2, System.Windows.Media.Brush brush)
    {
        AddLine(x1, y1, x2, y2, brush, 5);
        var angle = Math.Atan2(y2 - y1, x2 - x1);
        const double head = 22;
        AddLine(x2, y2, x2 - head * Math.Cos(angle - 0.55), y2 - head * Math.Sin(angle - 0.55), brush, 5);
        AddLine(x2, y2, x2 - head * Math.Cos(angle + 0.55), y2 - head * Math.Sin(angle + 0.55), brush, 5);
    }

    private void AddLine(double x1, double y1, double x2, double y2, System.Windows.Media.Brush brush, double thickness) =>
        Surface.Children.Add(new Line { X1 = x1, Y1 = y1, X2 = x2, Y2 = y2, Stroke = brush, StrokeThickness = thickness, StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round });

    private void AddLabel(double x, double y, string text, System.Windows.Media.Brush brush)
    {
        var border = new Border
        {
            Background = new SolidColorBrush(MediaColor.FromArgb(235, 5, 13, 28)),
            BorderBrush = brush,
            BorderThickness = new Thickness(1.5),
            CornerRadius = new CornerRadius(9),
            Padding = new Thickness(12, 7, 12, 7),
            Child = new TextBlock { Text = text, Foreground = MediaBrushes.White, FontSize = 15, FontWeight = FontWeights.SemiBold, MaxWidth = 420, TextWrapping = TextWrapping.Wrap },
        };
        Canvas.SetLeft(border, x);
        Canvas.SetTop(border, y);
        Surface.Children.Add(border);
    }

    private static System.Windows.Media.Brush Brush(string value)
    {
        try { return (System.Windows.Media.Brush)new BrushConverter().ConvertFromString(value)!; }
        catch { return MediaBrushes.DeepSkyBlue; }
    }

    private static string Text(JsonElement element, string name, string fallback) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() ?? fallback : fallback;

    private static double Number(JsonElement element, string name, double fallback = 0) =>
        element.TryGetProperty(name, out var value) && value.TryGetDouble(out var number) ? number : fallback;

    private static bool Boolean(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind is JsonValueKind.True;
}
