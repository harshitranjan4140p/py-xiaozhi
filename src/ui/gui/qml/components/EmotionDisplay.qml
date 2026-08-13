// 表情显示组件
import QtQuick
import "../theme"

Item {
    id: root

    property string source: ""

    implicitWidth: 200
    implicitHeight: 200

    // Ren avatar image
    Image {
        id: image
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height) * 0.9
        height: width
        source: root.source
        fillMode: Image.PreserveAspectFit
        visible: root.source.length > 0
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
