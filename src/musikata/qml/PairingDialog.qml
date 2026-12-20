import QtQuick
import QtQuick.Controls.Basic
import "."

// Pairing's dialogs over the window (R20.10, R20.11, A8.19): the pairing panel on the computer
// picked in Find computers (`shown.calling`, S09-sync-pairing, S10-sync-pairing-ended), and the
// request another computer's pick brings up here (X09-pair-request), whatever is open. The panel
// says "Pair with Desktop" over the computer and its address; the request asks "Pair with
// 'Desktop'?", "From 192.168.1.37" on its own line, what it means, and the name-clash warning in
// amber. Both show
// the three words, large, and the line under them while they are compared; then the wait, Paired
// in green with the room line, or why it ended in amber. Where the two folders hold different
// libraries, the panel then asks to combine them (S13-sync-combine): Cancel and Combine. Pair while the words are compared, Cancel
// until it is over, then Done or Close; the request's Cancel is its default button, rightmost and
// filled, which Enter presses. Escape cancels or closes. What it shows and does is the bridge's
// (musikata.sync: `panelShown` or `requestShown`, `pair` and `cancel`); this only lays it out.
Item {
    id: dialog
    required property var sync
    property bool calling: true
    readonly property var shown: dialog.sync === null ? ({ open: false })
                                 : dialog.calling ? dialog.sync.panelShown : dialog.sync.requestShown
    readonly property real pad: 28
    visible: dialog.shown.open === true
    onVisibleChanged: if (visible) card.forceActiveFocus()

    function cancel() { dialog.sync.cancel(dialog.shown.serial) }  // for the pairing shown

    Scrim { }  // the window behind, dimmed and out of reach: the pairing is answered here
    FocusScope {
        id: card
        objectName: dialog.calling ? "pairingPanel" : "pairRequest"
        width: Math.min(parent.width - 64, dialog.calling ? 560 : 600)
        height: body.y + body.height + 24 + foot.height
        anchors.centerIn: parent
        Accessible.role: Accessible.Dialog
        Accessible.name: dialog.shown.title || ""
        Keys.onEscapePressed: dialog.cancel()
        Keys.onReturnPressed: dialog.enter()
        Keys.onEnterPressed: dialog.enter()

        Rectangle {
            anchors.fill: parent
            radius: 16
            color: Theme.side
            border.color: Theme.borderStrong
        }
        Column {
            id: body
            x: dialog.pad
            y: 26
            width: parent.width - 2 * dialog.pad
            spacing: 12
            Text {
                objectName: dialog.calling ? "pairingTitle" : "requestTitle"
                width: parent.width
                wrapMode: Text.WordWrap
                text: dialog.shown.title || ""
                color: Theme.text
                font { family: Theme.sans; pixelSize: dialog.calling ? 20 : 22; weight: Font.Bold }
            }
            Row {  // the request's address, on its own line, where no name can pass for it (X09)
                objectName: "requestFrom"
                visible: (dialog.shown.from || "") !== ""
                width: parent.width
                spacing: 8
                Icon { name: "computer"; size: 15; color: Theme.muted; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    width: parent.width - 23
                    elide: Text.ElideRight
                    text: dialog.shown.from || ""
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 14 }
                }
            }
            Text {  // the request's line under its question (X09)
                objectName: "requestDetail"
                visible: text !== ""
                width: parent.width
                wrapMode: Text.WordWrap
                topPadding: -4
                text: dialog.shown.detail || ""
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 14 }
            }
            Row {  // the name-clash warning (X09)
                objectName: "requestClash"
                visible: (dialog.shown.clash || "") !== ""
                width: parent.width
                spacing: 8
                Icon { name: "attention"; size: 16; color: Theme.warn; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    width: parent.width - 24
                    wrapMode: Text.WordWrap
                    text: dialog.shown.clash || ""
                    color: Theme.warn
                    font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
                }
            }
            Item {  // the panel's computer and its address, "Paired" once paired (S09)
                visible: dialog.calling
                width: parent.width
                height: 24
                Accessible.role: Accessible.StaticText
                Accessible.name: dialog.shown.who || ""
                Icon { id: whoIcon; name: "computer"; size: 16; color: Theme.muted; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    id: whoName
                    anchors { left: whoIcon.right; leftMargin: 8; verticalCenter: parent.verticalCenter }
                    text: dialog.shown.name || ""
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
                }
                Text {
                    id: whoAddress
                    anchors { left: whoName.right; baseline: whoName.baseline }
                    visible: (dialog.shown.address || "") !== "" && dialog.shown.address !== dialog.shown.name
                    text: " · " + (dialog.shown.address || "")
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Chip {
                    objectName: "pairingPaired"
                    anchors { left: whoAddress.visible ? whoAddress.right : whoName.right; leftMargin: 10; verticalCenter: parent.verticalCenter }
                    visible: (dialog.shown.pill || "") !== ""
                    tone: "ok"
                    label: dialog.shown.pill || ""
                    tip: qsTr("This computer and that one are paired")
                }
            }
            Rectangle {  // the three words, large and plain (S09, X09)
                objectName: dialog.calling ? "pairingWords" : "requestWords"
                visible: (dialog.shown.words || "") !== ""
                width: parent.width
                height: visible ? wordsColumn.height + 36 : 0
                radius: 12
                color: Theme.input
                border.color: Theme.border
                Accessible.role: Accessible.StaticText
                Accessible.name: dialog.shown.words || ""
                Accessible.description: dialog.shown.wordsLine || ""
                Column {
                    id: wordsColumn
                    y: 18
                    width: parent.width
                    spacing: 8
                    Text {
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: dialog.shown.words || ""
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: dialog.calling ? 36 : 40; weight: Font.Bold }
                    }
                    Text {
                        width: parent.width
                        leftPadding: 12
                        rightPadding: 12
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: dialog.shown.wordsLine || ""
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                }
            }
            Rectangle {  // the wait, Paired with its room line, or why it ended (S09, S10)
                objectName: dialog.calling ? "pairingStatus" : "requestStatus"
                readonly property string status: dialog.shown.status || ""
                visible: status !== ""
                width: parent.width
                height: visible ? statusWords.height + 24 : 0
                radius: 10
                color: status === "asking" ? Theme.accentSoft : status === "paired" ? Qt.rgba(Theme.ok.r, Theme.ok.g, Theme.ok.b, 0.12)
                     : status === "ended" ? Theme.warnSoft : Theme.surface
                border.color: status === "asking" ? Theme.accent : status === "paired" ? Qt.rgba(Theme.ok.r, Theme.ok.g, Theme.ok.b, 0.5)
                            : status === "ended" ? Qt.rgba(Theme.warn.r, Theme.warn.g, Theme.warn.b, 0.6)
                            : Theme.border
                Accessible.role: status === "ended" ? Accessible.AlertMessage : Accessible.StaticText
                Accessible.name: dialog.shown.line || ""
                Accessible.description: dialog.shown.lineDetail || ""
                Icon {
                    x: 16
                    y: 13
                    name: parent.status === "paired" ? "check" : parent.status === "ended" ? "attention"
                          : parent.status === "asking" ? "merge" : "sync"
                    size: 16
                    color: parent.status === "paired" ? Theme.ok : parent.status === "ended" ? Theme.warn
                           : parent.status === "asking" ? Theme.accentHi : Theme.muted
                }
                Column {
                    id: statusWords
                    x: 44
                    y: 12
                    width: parent.width - x - 16
                    spacing: 4
                    Text {
                        objectName: dialog.calling ? "pairingLine" : "requestLine"
                        width: parent.width
                        wrapMode: Text.WordWrap
                        text: dialog.shown.line || ""
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
                    }
                    Text {
                        visible: text !== ""
                        width: parent.width
                        wrapMode: Text.WordWrap
                        text: dialog.shown.lineDetail || ""
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                }
            }
        }
        Rectangle {
            id: foot
            anchors.bottom: parent.bottom
            width: parent.width
            height: 80
            color: "transparent"
            Rectangle { width: parent.width; height: 1; color: Theme.border }
            Row {
                anchors { right: parent.right; rightMargin: dialog.pad; verticalCenter: parent.verticalCenter }
                spacing: 12
                Btn {  // the panel's: Cancel, then Pair (S09)
                    objectName: "pairingCancel"
                    visible: dialog.calling && dialog.shown.cancel === true
                    minWidth: 110
                    height: 40
                    label: qsTr("Cancel")
                    tip: qsTr("Stop pairing; nothing changes on either computer")
                    onClicked: dialog.cancel()
                }
                Btn {  // the request's Pair, plain; its Cancel is the default (X09)
                    objectName: dialog.calling ? "pairingPair" : "requestPair"
                    visible: dialog.shown.pair === true
                    minWidth: 110
                    height: 40
                    primary: dialog.calling
                    label: qsTr("Pair")
                    tip: qsTr("The words match on both computers")
                    onClicked: dialog.sync.pair(dialog.shown.serial)
                }
                Btn {  // two libraries made one, once the words matched (S13)
                    objectName: "pairingCombine"
                    visible: dialog.shown.combine === true
                    minWidth: 110
                    height: 40
                    primary: true
                    label: qsTr("Combine")
                    tip: qsTr("Make one library of the two, on every computer")
                    onClicked: dialog.sync.combine(dialog.shown.serial)
                }
                Btn {
                    objectName: "requestCancel"
                    visible: !dialog.calling && dialog.shown.cancel === true
                    minWidth: 120
                    height: 40
                    primary: true
                    label: qsTr("Cancel")
                    tip: qsTr("Don't pair; requests from that computer are ignored for 30 minutes")
                    onClicked: dialog.cancel()
                }
                Btn {  // Done once paired, Close once it ended
                    objectName: dialog.calling ? "pairingDone" : "requestDone"
                    visible: (dialog.shown.close || "") !== ""
                    minWidth: 110
                    height: 40
                    primary: true
                    label: dialog.shown.close === "Done" ? qsTr("Done") : qsTr("Close")
                    onClicked: dialog.cancel()
                }
            }
        }
    }

    // Enter: the request's Cancel, its default; Done or Close once it is over
    function enter() {
        if ((dialog.shown.close || "") !== "" || (!dialog.calling && dialog.shown.cancel === true))
            dialog.cancel()
    }
}
