import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Qt5Compat.GraphicalEffects
import "../theme"
import "../components"

AppWindow {
    id: root

    width: 480
    height: 680
    minimumWidth: 410
    minimumHeight: 560
    title: ""
    visible: false

    readonly property string statusLower: (mainModel && mainModel.statusText ? mainModel.statusText : "ready").toLowerCase()
    readonly property bool isListening: statusLower.indexOf("listening") >= 0
    readonly property bool isSpeaking: statusLower.indexOf("speaking") >= 0
    readonly property bool isActive: isListening || isSpeaking

    Rectangle {
        anchors.fill: parent
        color: Theme.background
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#0B1425" }
            GradientStop { position: 0.52; color: "#070B13" }
            GradientStop { position: 1.0; color: "#0A101A" }
        }

        Rectangle {
            width: 360
            height: 360
            radius: 180
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 58
            color: root.isListening ? "#1432D6FF" : (root.isSpeaking ? "#142A70FF" : "#0B32D6FF")

            SequentialAnimation on opacity {
                loops: Animation.Infinite
                running: true
                NumberAnimation { to: root.isActive ? 0.95 : 0.45; duration: 1200; easing.type: Easing.InOutSine }
                NumberAnimation { to: root.isActive ? 0.45 : 0.25; duration: 1200; easing.type: Easing.InOutSine }
            }
        }

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            TitleBar {
                Layout.fillWidth: true
                title: "REN  //  AI COMPANION"
                showMaximize: true
                onMinimizeClicked: root.showMinimized()
                onMaximizeClicked: root.visibility === Window.Maximized ? root.showNormal() : root.showMaximized()
                onCloseClicked: if (eventBridge) eventBridge.onQuitRequest()
            }

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                ColumnLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Theme.spacingXl
                    anchors.rightMargin: Theme.spacingXl
                    anchors.topMargin: Theme.spacingMd
                    anchors.bottomMargin: Theme.spacingLg
                    spacing: Theme.spacingMd

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 34

                        Row {
                            spacing: 8
                            Layout.alignment: Qt.AlignVCenter

                            Rectangle {
                                width: 8
                                height: 8
                                radius: 4
                                color: mainModel && mainModel.connected ? Theme.success : Theme.error
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            Text {
                                text: mainModel && mainModel.connected ? "SYSTEM ONLINE" : "LOCAL MODE"
                                color: Theme.textPlaceholder
                                font.family: Theme.fontFamilyMono
                                font.pixelSize: Theme.fontSizeXs
                                font.letterSpacing: 1.4
                            }
                        }

                        Item { Layout.fillWidth: true }

                        Rectangle {
                            Layout.preferredWidth: statusLabel.implicitWidth + 28
                            Layout.preferredHeight: 30
                            radius: 15
                            color: root.isListening ? "#1832D6FF" : (root.isSpeaking ? "#182A70FF" : Theme.primaryLight)
                            border.width: 1
                            border.color: root.isActive ? Theme.primary : Theme.border

                            Text {
                                id: statusLabel
                                anchors.centerIn: parent
                                text: mainModel && mainModel.statusText ? mainModel.statusText : "Ready"
                                color: root.isActive ? Theme.primaryText : Theme.textSecondary
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSm
                                font.weight: Font.DemiBold
                            }
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumHeight: 260

                        Rectangle {
                            id: pulseRing
                            anchors.centerIn: parent
                            width: Math.min(parent.width, parent.height) * 0.90
                            height: width
                            radius: width / 2
                            color: "transparent"
                            border.width: root.isActive ? 2 : 1
                            border.color: root.isListening ? "#7A32D6FF" : (root.isSpeaking ? "#7A845BFF" : "#332C8FAA")

                            SequentialAnimation on scale {
                                loops: Animation.Infinite
                                running: true
                                NumberAnimation { to: root.isActive ? 1.035 : 1.015; duration: root.isActive ? 620 : 1600; easing.type: Easing.InOutSine }
                                NumberAnimation { to: 0.985; duration: root.isActive ? 620 : 1600; easing.type: Easing.InOutSine }
                            }
                        }

                        DropShadow {
                            anchors.fill: avatarFrame
                            source: avatarFrame
                            horizontalOffset: 0
                            verticalOffset: 0
                            radius: root.isActive ? 32 : 20
                            samples: 32
                            color: root.isListening ? "#8832D6FF" : (root.isSpeaking ? "#774E63FF" : "#552A70FF")
                            transparentBorder: true
                        }

                        Rectangle {
                            id: avatarFrame
                            anchors.centerIn: parent
                            width: Math.min(parent.width, parent.height) * 0.82
                            height: width
                            radius: 28
                            color: "#09111F"
                            border.width: 2
                            border.color: root.isActive ? Theme.primary : "#334B70"

                            Image {
                                id: avatarImage
                                anchors.fill: parent
                                anchors.margins: 4
                                source: mainModel && mainModel.emotionUrl ? mainModel.emotionUrl : ""
                                fillMode: Image.PreserveAspectCrop
                                smooth: true
                                mipmap: true
                                asynchronous: true

                                layer.enabled: true
                                layer.effect: OpacityMask {
                                    maskSource: Rectangle {
                                        width: avatarImage.width
                                        height: avatarImage.height
                                        radius: 24
                                    }
                                }

                                Behavior on opacity { NumberAnimation { duration: 180 } }
                                onSourceChanged: opacity = source.toString().length > 0 ? 1.0 : 0.0
                            }

                            Text {
                                anchors.centerIn: parent
                                visible: !avatarImage.source || avatarImage.source.toString().length === 0
                                text: "REN"
                                color: Theme.primaryText
                                font.family: Theme.fontFamilyMono
                                font.pixelSize: Theme.fontSizeXxl
                                font.letterSpacing: 5
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: musicText.visible ? 92 : 76
                        radius: Theme.radiusLg
                        color: "#B30D1624"
                        border.width: 1
                        border.color: "#243650"

                        Column {
                            anchors.fill: parent
                            anchors.margins: Theme.spacingMd
                            spacing: Theme.spacingXs

                            Text {
                                width: parent.width
                                height: musicText.visible ? parent.height - 24 : parent.height
                                text: mainModel && mainModel.ttsText ? mainModel.ttsText : "Say ‘Hey Ren’ when you need me."
                                color: mainModel && mainModel.ttsText ? Theme.textPrimary : Theme.textPlaceholder
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSm
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                wrapMode: Text.WordWrap
                                elide: Text.ElideRight
                            }

                            Text {
                                id: musicText
                                width: parent.width
                                visible: mainModel && mainModel.musicLine && mainModel.musicLine.length > 0
                                text: mainModel ? mainModel.musicLine : ""
                                color: Theme.primaryText
                                font.family: Theme.fontFamilyMono
                                font.pixelSize: Theme.fontSizeXs
                                horizontalAlignment: Text.AlignHCenter
                                elide: Text.ElideRight
                            }
                        }
                    }

                    // Sub-Agent Background Activity HUD Monitor
                    Rectangle {
                        id: subagentCard
                        Layout.fillWidth: true
                        visible: mainModel && (mainModel.subagentActive || (mainModel.subagentTask && mainModel.subagentTask.length > 0))
                        Layout.preferredHeight: visible ? 58 : 0
                        radius: Theme.radiusMd
                        color: mainModel && mainModel.subagentActive ? "#1A00F0FF" : "#111827"
                        border.width: 1
                        border.color: mainModel && mainModel.subagentActive ? "#00F0FF" : "#374151"

                        Behavior on Layout.preferredHeight { NumberAnimation { duration: 200 } }

                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 10

                            Rectangle {
                                width: 10
                                height: 10
                                radius: 5
                                color: mainModel && mainModel.subagentActive ? "#00F0FF" : Theme.success
                                Layout.alignment: Qt.AlignVCenter

                                SequentialAnimation on opacity {
                                    running: mainModel && mainModel.subagentActive
                                    loops: Animation.Infinite
                                    NumberAnimation { to: 1.0; duration: 400 }
                                    NumberAnimation { to: 0.2; duration: 400 }
                                }
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2

                                RowLayout {
                                    spacing: 6
                                    Text {
                                        text: mainModel && mainModel.subagentActive ? "⚡ SUB-AGENT EXECUTING" : "✓ SUB-AGENT TASK COMPLETE"
                                        color: mainModel && mainModel.subagentActive ? "#00F0FF" : Theme.success
                                        font.family: Theme.fontFamilyMono
                                        font.pixelSize: 10
                                        font.weight: Font.Bold
                                        font.letterSpacing: 1.1
                                    }
                                }

                                Text {
                                    Layout.fillWidth: true
                                    text: mainModel && mainModel.subagentStep ? mainModel.subagentStep : (mainModel ? mainModel.subagentTask : "")
                                    color: Theme.textPrimary
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 40
                        spacing: Theme.spacingSm

                        Button {
                            id: conversationBtn
                            Layout.fillWidth: true
                            Layout.preferredHeight: 40
                            text: mainModel && mainModel.buttonText ? mainModel.buttonText : "Start conversation"
                            background: Rectangle {
                                radius: Theme.radiusMd
                                color: conversationBtn.pressed ? Theme.primaryPressed : (conversationBtn.hovered ? Theme.primaryHover : Theme.primary)
                            }
                            contentItem: Text {
                                text: conversationBtn.text
                                color: "#041017"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSm
                                font.weight: Font.Bold
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            onClicked: if (eventBridge) eventBridge.onAutoStart()
                        }

                        Button {
                            id: interruptBtn
                            Layout.preferredWidth: 92
                            Layout.preferredHeight: 40
                            text: "Interrupt"
                            background: Rectangle {
                                radius: Theme.radiusMd
                                color: interruptBtn.pressed ? Theme.divider : (interruptBtn.hovered ? Theme.backgroundHover : Theme.backgroundSecondary)
                                border.width: 1
                                border.color: Theme.border
                            }
                            contentItem: Text {
                                text: interruptBtn.text
                                color: Theme.textPrimary
                                font.pixelSize: Theme.fontSizeSm
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            onClicked: if (eventBridge) eventBridge.onAbort()
                        }

                        Button {
                            id: settingsBtn
                            Layout.preferredWidth: 44
                            Layout.preferredHeight: 40
                            text: "⚙"
                            background: Rectangle {
                                radius: Theme.radiusMd
                                color: settingsBtn.pressed ? Theme.divider : (settingsBtn.hovered ? Theme.backgroundHover : Theme.backgroundSecondary)
                                border.width: 1
                                border.color: Theme.border
                            }
                            contentItem: Text {
                                text: settingsBtn.text
                                color: Theme.textSecondary
                                font.pixelSize: Theme.fontSizeLg
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            onClicked: if (eventBridge) eventBridge.onOpenSettings()
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 40
                        spacing: Theme.spacingSm

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 40
                            color: Theme.backgroundSecondary
                            radius: Theme.radiusMd
                            border.width: 1
                            border.color: textInput.activeFocus ? Theme.primary : Theme.border

                            TextInput {
                                id: textInput
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 12
                                verticalAlignment: TextInput.AlignVCenter
                                color: Theme.textPrimary
                                font.pixelSize: Theme.fontSizeSm
                                selectByMouse: true
                                clip: true
                                Keys.onReturnPressed: sendText()

                                Text {
                                    anchors.fill: parent
                                    text: "Type a message..."
                                    color: Theme.textPlaceholder
                                    font: textInput.font
                                    verticalAlignment: Text.AlignVCenter
                                    visible: !textInput.text && !textInput.activeFocus
                                }
                            }
                        }

                        Button {
                            id: sendBtn
                            Layout.preferredWidth: 68
                            Layout.preferredHeight: 40
                            text: "Send"
                            background: Rectangle {
                                radius: Theme.radiusMd
                                color: sendBtn.pressed ? Theme.primaryPressed : (sendBtn.hovered ? Theme.primaryHover : Theme.primaryLight)
                                border.width: 1
                                border.color: Theme.primary
                            }
                            contentItem: Text {
                                text: sendBtn.text
                                color: Theme.primaryText
                                font.pixelSize: Theme.fontSizeSm
                                font.weight: Font.DemiBold
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            onClicked: sendText()
                        }
                    }
                }
            }
        }
    }

    function sendText() {
        let text = textInput.text.trim()
        if (text.length > 0 && eventBridge) {
            eventBridge.onSendText(text)
            textInput.text = ""
        }
    }
}
