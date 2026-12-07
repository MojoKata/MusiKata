import QtQuick
import QtQuick.Controls.Basic
import "."

// Review… (R2.12, L30-review-copies; from Needs attention's group of copies and the Problems
// panel): the group's copies in a dialog over the window: its title, the artist and lengths, a
// row per copy best first (ReviewRow: ▶, its folder as a link, its pill, format, plays, rating,
// why, Trash and Delete), and the footer saying what will happen, then Ignore (the ear struck
// through, its tooltip saying what it does), Cancel and a red Clean up, disabled until a copy goes,
// which acts at once or asks first (L32, CopiesQuestion) when a copy is deleted or none is kept.
// Esc, the × or Cancel closes it, nothing done. What it shows and does is musikata.duplicates'.
Item {
    id: dialog
    required property var copies
    property string writeNote: ""  // the music root read-only: its action waits (R1.5.2)
    property var previews: null  // the preview players (R7.11): a copy's ▶
    readonly property real pad: 32
    visible: dialog.copies.opened
    onVisibleChanged: {  // closed: its previews let go, one playing stopped (R7.11)
        if (visible)
            card.forceActiveFocus()
        else if (dialog.previews !== null)
            dialog.previews.release("review")
    }

    Scrim { }  // the window behind, dimmed and out of reach
    FocusScope {
        id: card
        objectName: "reviewDialog"
        width: Math.min(parent.width - 96, 1180)
        height: Math.min(parent.height - 80, about.y + about.height + 20 + heads.height + 5
                         + table.contentHeight + 20 + foot.height)
        anchors.centerIn: parent
        Accessible.role: Accessible.Dialog
        Accessible.name: dialog.copies.title
        Keys.onEscapePressed: dialog.copies.close()

        Rectangle {
            anchors.fill: parent
            radius: 16
            color: Theme.side
            border.color: Theme.borderStrong
        }
        Text {
            id: title
            objectName: "reviewTitle"
            x: dialog.pad
            y: 26
            width: Math.min(implicitWidth, close.x - x - 24)
            elide: Text.ElideRight
            text: dialog.copies.title
            color: Theme.text
            font { family: Theme.sans; pixelSize: 22; weight: Font.Bold }
        }
        Item {
            id: close
            objectName: "closeReview"
            x: parent.width - 56
            y: 22
            width: 32
            height: 32
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Close %1").arg(dialog.copies.title)
            Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
            Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
            HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: closeHover.hovered
            ToolTip.text: Theme.keyed(qsTr("Close"), "close")
            ToolTip.delay: 400
            TapHandler { onTapped: dialog.copies.close() }
            Ring { onActivated: dialog.copies.close() }
        }
        Text {
            id: about
            objectName: "reviewAbout"
            x: dialog.pad
            anchors.top: title.bottom
            anchors.topMargin: 6
            width: parent.width - 2 * dialog.pad
            elide: Text.ElideRight
            text: dialog.copies.about
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 14 }
        }

        // where the columns sit, from the row's end (L30): the toggles, why, rating, plays, format
        // and pill; the file takes what is left. Narrow (a large text size, R18.3), why goes after
        // the file name.
        QtObject {
            id: columns
            readonly property real width: table.width
            readonly property bool compact: width < 940
            readonly property real file: 44
            readonly property real whyWidth: compact ? 0 : 190
            readonly property real why: width - 98 - whyWidth
            readonly property real rating: why - (compact ? 80 : 92)
            readonly property real playsWidth: 70
            readonly property real plays: rating - 18 - playsWidth
            readonly property real formatWidth: compact ? 140 : 170
            readonly property real format: plays - formatWidth - 10
            readonly property real pill: format - 80
            readonly property real fileWidth: Math.max(60, pill - 12 - file)
            readonly property string trashTip: dialog.copies.trashTip
            readonly property string deleteTip: dialog.copies.deleteTip
        }

        Rectangle {  // the copies, as T01's preview lists the files
            id: frame
            x: dialog.pad
            anchors.top: about.bottom
            anchors.topMargin: 20
            anchors.bottom: foot.top
            anchors.bottomMargin: 20
            width: parent.width - 2 * dialog.pad
            radius: 12
            color: Theme.surface
            border.color: Theme.border
            Item {  // the heads of the columns
                id: heads
                x: 14
                width: parent.width - 28
                height: 44
                Repeater {
                    model: [
                        { x: columns.file, w: columns.fileWidth, text: qsTr("FILE") },
                        { x: columns.format, w: columns.formatWidth, text: qsTr("FORMAT") },
                        { x: columns.plays, w: columns.playsWidth, text: qsTr("PLAYS"), right: true },
                        { x: columns.rating, w: 72, text: qsTr("RATING") },
                        { x: columns.why, w: columns.whyWidth, text: columns.compact ? "" : qsTr("WHY") },
                        { x: heads.width - 160, w: 160, text: qsTr("TRASH · DELETE"), right: true }
                    ]
                    Text {
                        required property var modelData
                        x: modelData.x
                        width: modelData.w
                        height: heads.height
                        verticalAlignment: Text.AlignVCenter
                        horizontalAlignment: modelData.right ? Text.AlignRight : Text.AlignLeft
                        elide: Text.ElideRight
                        text: modelData.text
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.4 }
                    }
                }
            }
            Rectangle { x: 1; y: heads.height; width: parent.width - 2; height: 1; color: Theme.border }
            ListView {
                id: table
                objectName: "reviewCopies"
                SmoothWheel { }  // R6.13
                x: 14
                y: heads.height + 1
                width: parent.width - 28
                height: parent.height - y - 4
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: dialog.copies.rows
                delegate: ReviewRow {
                    required property var modelData
                    width: table.width
                    copy: modelData
                    cols: columns
                    previews: dialog.previews
                    onShow: dialog.copies.showFile(modelData.path)
                    onToggle: (kind) => dialog.copies.toggle(modelData.song, kind)
                }
            }
        }

        Rectangle { y: foot.y - 1; width: parent.width; height: 1; color: Theme.border }
        Item {  // what will happen, Ignore, Cancel and Clean up
            id: foot
            x: dialog.pad
            y: parent.height - height
            width: parent.width - 2 * dialog.pad
            height: Math.max(84, footer.implicitHeight + 40)
            Text {
                id: footer
                objectName: "reviewFooter"
                width: ignore.x - 16
                anchors.verticalCenter: parent.verticalCenter
                wrapMode: Text.WordWrap
                maximumLineCount: 3
                elide: Text.ElideRight
                text: dialog.copies.footer
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 14 }
            }
            Btn {
                id: ignore
                objectName: "ignoreCopies"
                x: cancel.x - width - 16
                anchors.verticalCenter: parent.verticalCenter
                icon: "earOff"
                label: ""
                tip: dialog.copies.ignoreTip
                Accessible.name: qsTr("Ignore")
                height: 40
                later: dialog.copies.moving ? qsTr("A clean-up is going on") : ""
                onClicked: dialog.copies.ignore()
            }
            Btn {
                id: cancel
                objectName: "cancelReview"
                x: clean.x - width - 12
                anchors.verticalCenter: parent.verticalCenter
                minWidth: 110
                label: qsTr("Cancel")
                height: 40
                onClicked: dialog.copies.close()
            }
            Btn {
                id: clean
                objectName: "cleanCopies"
                x: parent.width - width
                anchors.verticalCenter: parent.verticalCenter
                minWidth: 150
                label: dialog.copies.cleanLabel
                destructive: true
                height: 40
                later: dialog.writeNote || dialog.copies.cleanLater
                onClicked: dialog.copies.clean()
            }
        }
    }
}
