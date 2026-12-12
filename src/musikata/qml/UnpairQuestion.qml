import QtQuick
import "."

// The questions Unpair asks first (R20.12, S12-sync-unpair), over the window: Unpair this
// computer's, "Unpair this computer?" naming the computers it stops syncing with, and a copy's
// line's, "Unpair Media-PC?" saying it takes that computer out of sync on every copy; each with
// Unpair and Cancel, the default, rightmost and filled, which Enter presses. Escape cancels. What
// it says is the bridge's (musikata.sync's `questionShown`, `answerUnpair`).
Item {
    id: ask
    required property var sync
    readonly property var question: ask.sync === null ? ({ open: false }) : ask.sync.questionShown
    visible: ask.question.open === true
    onVisibleChanged: if (visible) card.forceActiveFocus()

    Scrim { }  // the window behind, dimmed and out of reach
    FocusScope {
        id: card
        objectName: "unpairQuestion"
        width: Math.min(parent.width - 96, 560)
        height: detail.y + detail.height + 112
        anchors.centerIn: parent
        Accessible.role: Accessible.AlertMessage
        Accessible.name: ask.question.title || ""
        Accessible.description: ask.question.detail || ""
        Keys.onEscapePressed: ask.sync.answerUnpair(false)
        Keys.onReturnPressed: ask.sync.answerUnpair(false)  // Cancel, the default
        Keys.onEnterPressed: ask.sync.answerUnpair(false)

        Rectangle {
            anchors.fill: parent
            radius: 16
            color: Theme.side
            border.color: Theme.borderStrong
        }
        Text {
            id: heading
            objectName: "unpairTitle"
            x: 28
            y: 26
            width: parent.width - 56
            wrapMode: Text.WordWrap
            text: ask.question.title || ""
            color: Theme.text
            font { family: Theme.sans; pixelSize: 22; weight: Font.Bold }
        }
        Text {
            id: detail
            objectName: "unpairDetail"
            x: 28
            anchors.top: heading.bottom
            anchors.topMargin: 12
            width: parent.width - 56
            wrapMode: Text.WordWrap
            text: ask.question.detail || ""
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 15 }
        }
        Rectangle {
            x: 0
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 80
            width: parent.width
            height: 1
            color: Theme.border
        }
        Row {
            anchors { right: parent.right; rightMargin: 28; bottom: parent.bottom; bottomMargin: 20 }
            spacing: 12
            Btn {
                objectName: "unpairYes"
                minWidth: 110
                height: 40
                label: qsTr("Unpair")
                tip: qsTr("Take it out of sync on every copy; the music stays")
                onClicked: ask.sync.answerUnpair(true)
            }
            Btn {
                objectName: "unpairCancel"
                minWidth: 120
                height: 40
                primary: true
                label: qsTr("Cancel")
                onClicked: ask.sync.answerUnpair(false)
            }
        }
    }
}
