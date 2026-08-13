// 控制面板
import QtQuick
import QtQuick.Layouts
import "../theme"
import "../controls"

Rectangle {
    id: root

    color: Theme.backgroundSecondary

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.spacingMd
        spacing: Theme.spacingMd

        // 输入区域
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spacingSm

            XTextField {
                id: inputField
                Layout.fillWidth: true
                placeholderText: "Type a message..."

                Keys.onReturnPressed: sendText()
            }

            XButton {
                text: "Send"
                onClicked: sendText()
            }
        }

        // 控制按钮区域
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spacingMd

            XButton {
                Layout.fillWidth: true
                text: mainModel.buttonText
                onClicked: eventBridge.onAutoStart()
            }

            // 中断按钮
            XButton {
                Layout.preferredWidth: 80
                text: "Interrupt"
                variant: "secondary"
                onClicked: eventBridge.onAbort()
            }
        }
    }

    function sendText() {
        let text = inputField.text.trim()
        if (text.length > 0) {
            eventBridge.onSendText(text)
            inputField.text = ""
        }
    }
}
