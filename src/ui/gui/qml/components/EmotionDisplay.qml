// 表情与动作视频显示组件
import QtQuick
import QtMultimedia
import "../theme"

Item {
    id: root

    property string source: ""
    readonly property bool isVideo: source.endsWith(".mp4") || source.endsWith(".webm") || source.endsWith(".mov")

    implicitWidth: 200
    implicitHeight: 200

    property bool usePlayerA: true

    onSourceChanged: {
        if (!source || source.length === 0) return;
        
        if (isVideo) {
            if (usePlayerA) {
                playerB.source = root.source;
                playerB.play();
                fadeToB.restart();
                usePlayerA = false;
            } else {
                playerA.source = root.source;
                playerA.play();
                fadeToA.restart();
                usePlayerA = true;
            }
        }
    }

    Component.onCompleted: {
        if (root.source && isVideo) {
            playerA.source = root.source;
            playerA.play();
            videoOutA.opacity = 1.0;
            videoOutB.opacity = 0.0;
        }
    }

    // --- Video Player A ---
    MediaPlayer {
        id: playerA
        source: root.isVideo ? root.source : ""
        loops: MediaPlayer.Infinite
        videoOutput: videoOutA
        audioOutput: null
    }

    VideoOutput {
        id: videoOutA
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height) * 0.95
        height: width * 1.333
        fillMode: VideoOutput.PreserveAspectFit
        visible: root.isVideo
        opacity: 1.0
    }

    // --- Video Player B ---
    MediaPlayer {
        id: playerB
        source: ""
        loops: MediaPlayer.Infinite
        videoOutput: videoOutB
        audioOutput: null
    }

    VideoOutput {
        id: videoOutB
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height) * 0.95
        height: width * 1.333
        fillMode: VideoOutput.PreserveAspectFit
        visible: root.isVideo
        opacity: 0.0
    }

    // --- Cross-Fade Animations ---
    ParallelAnimation {
        id: fadeToB
        NumberAnimation { target: videoOutB; property: "opacity"; to: 1.0; duration: 250; easing.type: Easing.InOutQuad }
        NumberAnimation { target: videoOutA; property: "opacity"; to: 0.0; duration: 250; easing.type: Easing.InOutQuad }
    }

    ParallelAnimation {
        id: fadeToA
        NumberAnimation { target: videoOutA; property: "opacity"; to: 1.0; duration: 250; easing.type: Easing.InOutQuad }
        NumberAnimation { target: videoOutB; property: "opacity"; to: 0.0; duration: 250; easing.type: Easing.InOutQuad }
    }

    // --- Fallback Image for static images ---
    Image {
        id: staticImage
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height) * 0.95
        height: width * 1.333
        source: root.isVideo ? "" : root.source
        fillMode: Image.PreserveAspectFit
        visible: !root.isVideo && root.source.length > 0
        smooth: true
        mipmap: true
    }

    Text {
        anchors.centerIn: parent
        text: "REN"
        font.pixelSize: Math.min(parent.width, parent.height) * 0.18
        font.letterSpacing: 4
        color: Theme.primaryText
        visible: root.source.length === 0
        opacity: 0.55
    }
}
