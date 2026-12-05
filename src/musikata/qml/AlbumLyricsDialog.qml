import QtQuick
import QtQuick.Controls.Basic
import "."

// Find lyrics (R17.4), over the window, from an album's ⋯ menu: a row per song of the album that
// has no lyrics, each with its title, what was found on LRCLIB (its kind in a pill, the detail in
// the pill's tooltip, and its first line) or "Not found", and a checkbox, on where found. While it
// looks up, the footer shows its progress and Cancel stops it at once; then it says what is sent
// and to whom (R16.3), with Save N songs, which saves the checked lyrics as one change (R4.9), its
// progress and Cancel, and the files that failed with Retry (R4.7). While lookups are off, R16.2's
// question stands in the list's place. While the music root is read-only (R1.5.2) Save waits, saying
// why. What it shows and does is musikata.lyricsonline's (AlbumLyrics).
Item {
    id: dialog
    required property var find
    property string writeNote: ""  // the music root read-only: Save waits (R1.5.2)
    readonly property bool loading: dialog.find.finding  // the tour waits while it looks up
    readonly property real pad: 28
    visible: dialog.find.opened
    onVisibleChanged: if (visible) card.forceActiveFocus()

    Rectangle {  // the scrim: the window behind, dimmed and out of reach
        anchors.fill: parent
        color: Theme.scrim
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onWheel: (wheel) => { wheel.accepted = true }
        }
    }
    FocusScope {
        id: card
        objectName: "albumLyricsDialog"
        width: Math.min(parent.width - 64, 900)
        height: Math.min(parent.height - 48, 590)
        anchors.centerIn: parent
        Accessible.role: Accessible.Dialog
        Accessible.name: dialog.find.title
        Keys.onEscapePressed: dialog.find.close()

        Rectangle {
            anchors.fill: parent
            radius: 16
            color: Theme.surface
            border.color: Theme.borderStrong
            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.AllButtons
                onWheel: (wheel) => { wheel.accepted = true }
            }
        }
        Text {
            id: title
            objectName: "albumLyricsTitle"
            x: dialog.pad
            y: 24
            width: close.x - x - 12
            elide: Text.ElideRight
            text: dialog.find.title
            color: Theme.text
            font { family: Theme.sans; pixelSize: 22; weight: Font.Bold }
        }
        Item {
            id: close
            objectName: "closeAlbumLyrics"
            x: parent.width - 52
            y: 22
            width: 32
            height: 32
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Close %1").arg(dialog.find.title)
            Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
            Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
            HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: closeHover.hovered
            ToolTip.text: Theme.keyed(qsTr("Close"), "close")
            ToolTip.delay: 400
            TapHandler { onTapped: dialog.find.close() }
            Ring { onActivated: dialog.find.close() }
        }
        Text {
            id: about
            x: dialog.pad
            anchors.top: title.bottom
            anchors.topMargin: 4
            width: parent.width - 2 * dialog.pad
            elide: Text.ElideRight
            text: dialog.find.about
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 14 }
        }

        // R16.2: lookups are off; asked before anything is sent
        Rectangle {
            id: question
            objectName: "albumLyricsQuestion"
            x: dialog.pad
            y: 92
            width: parent.width - 2 * dialog.pad
            height: questionText.height + 76
            visible: (dialog.find.question.text || "") !== ""
            radius: 10
            color: Theme.raised
            border.color: Theme.border
            Accessible.role: Accessible.AlertMessage
            Accessible.name: dialog.find.question.text || ""
            Text {
                id: questionText
                x: 16
                y: 14
                width: parent.width - 32
                wrapMode: Text.WordWrap
                text: dialog.find.question.text || ""
                color: Theme.text
                font { family: Theme.sans; pixelSize: 14 }
            }
            Row {
                x: 16
                anchors.top: questionText.bottom
                anchors.topMargin: 12
                spacing: 10
                Btn {
                    objectName: "albumLyricsAllow"
                    label: dialog.find.question.first || ""
                    primary: true
                    height: 34
                    onClicked: dialog.find.question.allow ? dialog.find.allowLookups() : dialog.find.openSettings()
                }
                Btn { objectName: "albumLyricsNotNow"; label: qsTr("Not now"); height: 34; onClicked: dialog.find.notNow() }
            }
        }

        // the songs without lyrics, a row each (R17.4)
        ListView {
            id: rows
            objectName: "albumLyricsRows"
            SmoothWheel { }  // R6.13
            x: dialog.pad
            y: 92
            width: parent.width - 2 * dialog.pad
            height: (failedBox.visible ? failedBox.y : statusLine.y) - y - 10
            visible: !question.visible
            clip: true
            spacing: 8
            boundsBehavior: Flickable.StopAtBounds
            model: dialog.find.rows
            ScrollBar.vertical: ScrollBar { }
            delegate: Rectangle {
                id: row
                required property var modelData
                required property int index
                objectName: "albumLyricsRow"
                width: ListView.view.width
                height: 56
                radius: 10
                color: Theme.raised
                border.color: Theme.border
                Accessible.role: Accessible.ListItem
                Accessible.name: row.modelData.title + ", " + row.modelData.foundText
                Text {
                    id: songTitle
                    x: 16
                    anchors.verticalCenter: parent.verticalCenter
                    width: row.width * 0.36 - x
                    elide: Text.ElideRight
                    text: row.modelData.title
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
                }
                Chip {  // what was found: Timed, Plain or Instrumental, the detail in its tooltip
                    id: pill
                    objectName: "albumLyricsKind"
                    x: row.width * 0.36 + 8
                    anchors.verticalCenter: parent.verticalCenter
                    visible: row.modelData.word !== ""
                    label: row.modelData.word
                    tone: row.modelData.tone
                    tip: row.modelData.tip
                }
                Text {  // its first line, or why there is none
                    x: pill.visible ? pill.x + pill.width + 12 : pill.x
                    anchors.verticalCenter: parent.verticalCenter
                    width: tick.x - x - 16
                    elide: Text.ElideRight
                    text: row.modelData.foundText
                    color: row.modelData.state === "found" ? Theme.cell : Theme.muted
                    font { family: Theme.sans; pixelSize: 13; italic: row.modelData.state === "found" }
                }
                Check {
                    id: tick
                    objectName: "albumLyricsCheck"
                    x: row.width - width - 16
                    anchors.verticalCenter: parent.verticalCenter
                    visible: row.modelData.checkable
                    mark: row.modelData.checked ? "all" : "none"
                    Accessible.name: qsTr("Save the lyrics of %1").arg(row.modelData.title)
                    onToggled: dialog.find.toggle(row.index)
                    TapHandler { onTapped: dialog.find.toggle(row.index) }
                }
            }
        }

        Rectangle {  // R4.7: the files that failed, with why, and Retry
            id: failedBox
            objectName: "albumLyricsFailed"
            x: dialog.pad
            y: statusLine.y - height - 8
            width: parent.width - 2 * dialog.pad
            height: Math.min(failedColumn.height + 24, 140)
            visible: (dialog.find.failed.title || "") !== ""
            radius: 10
            clip: true
            color: Theme.errSoft
            border.color: Qt.rgba(Theme.err.r, Theme.err.g, Theme.err.b, 0.45)
            Accessible.role: Accessible.AlertMessage
            Accessible.name: dialog.find.failed.title || ""
            Column {
                id: failedColumn
                x: 12
                y: 12
                width: parent.width - 24
                spacing: 6
                Row {
                    width: parent.width
                    spacing: 8
                    Text {
                        width: parent.width - retry.width - dismiss.width - 16
                        anchors.verticalCenter: parent.verticalCenter
                        elide: Text.ElideRight
                        text: dialog.find.failed.title || ""
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
                    }
                    Btn { id: retry; objectName: "retryAlbumLyrics"; label: qsTr("Retry"); icon: "refresh"; height: 30; later: dialog.writeNote; onClicked: dialog.find.retry() }
                    Btn { id: dismiss; objectName: "dismissAlbumLyrics"; label: qsTr("Dismiss"); quiet: true; height: 30; onClicked: dialog.find.dismissFailed() }
                }
                Repeater {
                    model: (dialog.find.failed.rows || []).slice(0, 3)
                    Text {
                        required property var modelData
                        width: failedColumn.width
                        elide: Text.ElideRight
                        text: modelData.file + ": " + modelData.why
                        color: Theme.cell
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                }
            }
        }

        Text {  // what the lookup came to, or why it stopped (R16.7)
            id: statusLine
            objectName: "albumLyricsStatus"
            x: dialog.pad
            y: foot.y - height - 14
            width: parent.width - 2 * dialog.pad
            elide: Text.ElideRight
            text: dialog.find.message || dialog.find.status
            color: dialog.find.message ? Theme.err : Theme.muted
            font { family: Theme.sans; pixelSize: 13 }
            Accessible.role: Accessible.AlertMessage
            Accessible.name: text
        }

        Rectangle { y: foot.y - 1; width: parent.width; height: 1; color: Theme.border }
        Item {  // R16.3: what is sent and to whom; the progress and Cancel; Save
            id: foot
            x: dialog.pad
            y: parent.height - height
            width: parent.width - 2 * dialog.pad
            height: 74
            Row {
                id: sentLine
                objectName: "albumLyricsSent"
                width: buttons.x - 16
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                visible: !progressBar.visible
                Icon { id: globe; anchors.verticalCenter: parent.verticalCenter; name: "globe"; size: 15; color: Theme.muted }
                Text {
                    width: sentLine.width - globe.width - 8
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: dialog.find.sent
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12 }
                }
            }
            Item {
                id: progressBar
                objectName: "albumLyricsProgress"
                width: buttons.x - 16
                height: 40
                anchors.verticalCenter: parent.verticalCenter
                visible: (dialog.find.progress.text || "") !== ""
                Accessible.role: Accessible.ProgressBar
                Accessible.name: dialog.find.progress.text || ""
                Text {
                    width: parent.width
                    elide: Text.ElideRight
                    text: dialog.find.progress.text || ""
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Rectangle {
                    y: 28
                    width: parent.width
                    height: 4
                    radius: 2
                    color: Theme.border
                    Rectangle {
                        width: parent.width * (dialog.find.progress.fraction || 0)
                        height: parent.height
                        radius: 2
                        color: Theme.accent
                    }
                }
            }
            Row {
                id: buttons
                x: parent.width - width
                anchors.verticalCenter: parent.verticalCenter
                spacing: 12
                Btn {
                    objectName: "albumLyricsAgain"
                    visible: dialog.find.canFindAgain
                    height: 40
                    quiet: true
                    label: qsTr("Find again")
                    onClicked: dialog.find.findAgain()
                }
                Btn {
                    objectName: "cancelAlbumLyrics"
                    minWidth: 110
                    height: 40
                    label: dialog.find.finding || dialog.find.saving ? qsTr("Cancel") : qsTr("Close")
                    onClicked: dialog.find.cancel()
                }
                Btn {
                    objectName: "saveAlbumLyrics"
                    minWidth: 140
                    height: 40
                    primary: true
                    icon: "check"
                    label: dialog.find.saveLabel
                    later: dialog.writeNote || dialog.find.saveLater
                    onClicked: dialog.find.save()
                }
            }
        }
    }
}
