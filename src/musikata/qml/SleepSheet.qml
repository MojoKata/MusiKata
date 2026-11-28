import QtQuick
import "."

// The sleep timer's Custom… (R7.10): a small sheet over the window, of R6.8's kind, asking for the
// minutes, whole ones from 1 to 720, with Cancel and Start; Enter starts it, Esc cancels. What it
// says, and what it makes of what is typed, are musikata.sleeptimer's.
Item {
    id: ask
    required property var sleep
    readonly property var sheet: ask.sleep.sheet
    visible: ask.sheet.title !== undefined
    onVisibleChanged: if (visible) minutes.forceActiveFocus()

    Rectangle {
        anchors.fill: parent
        color: Theme.scrim
        TapHandler { }
        WheelHandler { }
    }
    FocusScope {
        id: card
        objectName: "sleepSheet"
        width: Math.min(parent.width - 96, 400)
        height: 196
        anchors.centerIn: parent
        Accessible.role: Accessible.Dialog
        Accessible.name: ask.sheet.title || ""
        Keys.onEscapePressed: ask.sleep.cancelCustom()

        Rectangle {
            anchors.fill: parent
            radius: 14
            color: Theme.side
            border.color: Theme.borderStrong
        }
        Text {
            id: heading
            objectName: "sleepSheetTitle"
            x: 24
            y: 20
            width: parent.width - 48
            elide: Text.ElideRight
            text: ask.sheet.title || ""
            color: Theme.text
            font { family: Theme.sans; pixelSize: 16; weight: Font.Bold }
        }
        Text {
            id: detail
            objectName: "sleepSheetDetail"
            x: 24
            y: 46
            width: parent.width - 48
            elide: Text.ElideRight
            text: ask.sheet.detail || ""
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 13 }
        }
        Rectangle {
            x: 24
            y: 74
            width: 120
            height: 34
            radius: 8
            color: Theme.input
            border.color: minutes.activeFocus ? Theme.accent : Theme.border
            TextInput {
                id: minutes
                objectName: "sleepMinutes"
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                verticalAlignment: TextInput.AlignVCenter
                clip: true
                text: ask.sheet.text || ""
                color: Theme.text
                selectByMouse: true
                selectionColor: Theme.sel
                inputMethodHints: Qt.ImhDigitsOnly
                font { family: Theme.sans; pixelSize: 13; features: { "tnum": 1 } }
                Accessible.role: Accessible.EditableText
                Accessible.name: qsTr("Minutes")
                Accessible.description: ask.sheet.hint || ""
                onActiveFocusChanged: if (activeFocus) selectAll()
                onTextEdited: ask.sleep.setCustomText(text)
                Keys.onReturnPressed: ask.sleep.submitCustom()
                Keys.onEnterPressed: ask.sleep.submitCustom()
            }
        }
        Text {
            objectName: "sleepSheetHint"
            x: 156
            y: 74
            height: 34
            width: parent.width - 156 - 24
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            text: ask.sheet.hint || ""
            color: Theme.faint
            font { family: Theme.sans; pixelSize: 12 }
        }
        Text {
            objectName: "sleepSheetProblem"
            x: 24
            y: 114
            width: parent.width - 48
            elide: Text.ElideRight
            text: ask.sheet.problem || ""
            color: Theme.err
            font { family: Theme.sans; pixelSize: 12 }
        }
        Row {
            anchors.right: parent.right
            anchors.rightMargin: 24
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 20
            spacing: 10
            Btn {
                objectName: "cancelSleep"
                minWidth: 96
                label: qsTr("Cancel")
                onClicked: ask.sleep.cancelCustom()
            }
            Btn {
                objectName: "startSleep"
                minWidth: 96
                label: ask.sheet.label || ""
                primary: true
                onClicked: ask.sleep.submitCustom()
            }
        }
    }
}
