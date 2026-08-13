// 主题系统 - 定义颜色、字体、间距等
pragma Singleton
import QtQuick

QtObject {
    id: theme

    // ========== 响应式断点 ==========
    readonly property int breakpointSm: 480
    readonly property int breakpointMd: 768
    readonly property int breakpointLg: 1024

    // 当前窗口宽度（由 AppWindow 设置）
    property int windowWidth: 800

    // 缩放因子
    readonly property real scaleFactor: {
        if (windowWidth < breakpointSm) return 0.8
        if (windowWidth < breakpointMd) return 0.9
        return 1.0
    }

    // ========== 颜色 ==========
    // 主色系
    readonly property color primary: "#32D6FF"
    readonly property color primaryHover: "#70E5FF"
    readonly property color primaryPressed: "#13A6D1"
    readonly property color primaryLight: "#10283A"
    readonly property color primaryText: "#84E8FF"

    // 功能色
    readonly property color success: "#39E6A7"
    readonly property color successLight: "#0E2B24"
    readonly property color successBorder: "#1E6B55"

    readonly property color warning: "#FFB454"
    readonly property color warningLight: "#322415"
    readonly property color warningBorder: "#6F4D22"

    readonly property color error: "#FF5C7A"
    readonly property color errorHover: "#FF7892"
    readonly property color errorLight: "#351724"
    readonly property color errorBorder: "#713047"

    // 背景色
    readonly property color background: "#070B13"
    readonly property color backgroundSecondary: "#0D1420"
    readonly property color backgroundHover: "#172235"

    // 文字色
    readonly property color textPrimary: "#F2F7FF"
    readonly property color textSecondary: "#A8B7CE"
    readonly property color textPlaceholder: "#6E7E98"

    // 边框分割线
    readonly property color border: "#22324A"
    readonly property color divider: "#162133"

    // ========== 字体大小 ==========
    readonly property int fontSizeXs: Math.round(10 * scaleFactor)
    readonly property int fontSizeSm: Math.round(12 * scaleFactor)
    readonly property int fontSizeMd: Math.round(14 * scaleFactor)
    readonly property int fontSizeLg: Math.round(16 * scaleFactor)
    readonly property int fontSizeXl: Math.round(20 * scaleFactor)
    readonly property int fontSizeXxl: Math.round(24 * scaleFactor)

    // ========== 间距 ==========
    readonly property int spacingXs: Math.round(4 * scaleFactor)
    readonly property int spacingSm: Math.round(8 * scaleFactor)
    readonly property int spacingMd: Math.round(12 * scaleFactor)
    readonly property int spacingLg: Math.round(16 * scaleFactor)
    readonly property int spacingXl: Math.round(20 * scaleFactor)
    readonly property int spacingXxl: Math.round(24 * scaleFactor)

    // ========== 圆角 ==========
    readonly property int radiusSm: 4
    readonly property int radiusMd: 8
    readonly property int radiusLg: 12
    readonly property int radiusXl: 16

    // ========== 阴影 ==========
    readonly property color shadowColor: "#99000000"
    readonly property color shadowLight: "#66000000"
    readonly property color shadowMedium: "#44000000"
    readonly property color shadowSubtle: "#22000000"
    readonly property int shadowRadius: 12

    // ========== 动画 ==========
    readonly property int animationFast: 150
    readonly property int animationNormal: 200
    readonly property int animationSlow: 300

    // ========== 窗口 ==========
    readonly property int windowRadius: 8
    readonly property int titleBarHeight: Math.round(40 * scaleFactor)
    readonly property int resizeMargin: 8

    // ========== 字体家族 ==========
    readonly property string fontFamily: Qt.platform.os === "osx" ? "PingFang SC" : (Qt.platform.os === "windows" ? "Microsoft YaHei UI" : "sans-serif")
    readonly property string fontFamilyMono: Qt.platform.os === "osx" ? "SF Mono" : "monospace"

    // ========== 平台检测 ==========
    readonly property string currentPlatform: Qt.platform.os  // "osx", "windows", "linux"
    readonly property bool isMacOS: Qt.platform.os === "osx"
    readonly property bool isWindows: Qt.platform.os === "windows"
    readonly property bool isLinux: Qt.platform.os === "linux"
    readonly property bool titleButtonsOnLeft: isMacOS  // macOS 按钮在左边
}
