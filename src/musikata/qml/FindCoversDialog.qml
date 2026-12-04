import QtQuick
import QtQuick.Controls.Basic
import "."

// Find covers online (R16.4.1), over the window, from Needs attention's Covers group: a row per
// album with no cover or a small one, each with its current cover or none, the best cover found on
// MusicBrainz and the Cover Art Archive with its release and size, the match's quality in a pill
// (its detail in the pill's tooltip) and a checkbox, on for a clear match. While it looks up, the
// footer shows its progress and Cancel stops it at once; then it says what is sent and to whom
// (R16.3), with Save N albums, which saves the checked covers as one change (R4.9), its progress
// and Cancel, and the files that failed with Retry (R4.7). While lookups are off, R16.2's question
// stands in the list's place. While the music root is read-only (R1.5.2) Save waits, saying why.
// What it shows and does is musikata.coversonline's.
Item {
    id: dialog
    required property var covers
    property string writeNote: ""  // the music root read-only: Save waits (R1.5.2)
    readonly property bool loading: dialog.covers.finding  // the tour waits while it looks up
    readonly property real pad: 28
    visible: dialog.covers.opened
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
        objectName: "findCoversDialog"
        width: Math.min(parent.width - 64, 900)
        height: Math.min(parent.height - 48, 590)
        anchors.centerIn: parent
        Accessible.role: Accessible.Dialog
        Accessible.name: dialog.covers.title
        Keys.onEscapePressed: dialog.covers.close()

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
            objectName: "findCoversTitle"
            x: dialog.pad
            y: 24
            width: close.x - x - 12
            elide: Text.ElideRight
            text: dialog.covers.title
            color: Theme.text
            font { family: Theme.sans; pixelSize: 22; weight: Font.Bold }
        }
        Item {
            id: close
            objectName: "closeFindCovers"
            x: parent.width - 52
            y: 22
            width: 32
            height: 32
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Close %1").arg(dialog.covers.title)
            Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
            Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
            HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: closeHover.hovered
            ToolTip.text: Theme.keyed(qsTr("Close"), "close")
            ToolTip.delay: 400
            TapHandler { onTapped: dialog.covers.close() }
            Ring { onActivated: dialog.covers.close() }
        }
        Text {
            id: about
            x: dialog.pad
            anchors.top: title.bottom
            anchors.topMargin: 4
            width: parent.width - 2 * dialog.pad
            elide: Text.ElideRight
            text: dialog.covers.about
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 14 }
        }

        // R16.2: lookups are off; asked before anything is sent
        Rectangle {
            id: question
            objectName: "findCoversQuestion"
            x: dialog.pad
            y: 92
            width: parent.width - 2 * dialog.pad
            height: questionText.height + 76
            visible: (dialog.covers.question.text || "") !== ""
            radius: 10
            color: Theme.raised
            border.color: Theme.border
            Accessible.role: Accessible.AlertMessage
            Accessible.name: dialog.covers.question.text || ""
            Text {
                id: questionText
                x: 16
                y: 14
                width: parent.width - 32
                wrapMode: Text.WordWrap
                text: dialog.covers.question.text || ""
                color: Theme.text
                font { family: Theme.sans; pixelSize: 14 }
            }
            Row {
                x: 16
                anchors.top: questionText.bottom
                anchors.topMargin: 12
                spacing: 10
                Btn {
                    objectName: "findCoversAllow"
                    label: dialog.covers.question.first || ""
                    primary: true
                    height: 34
                    onClicked: dialog.covers.question.allow ? dialog.covers.allowLookups() : dialog.covers.openSettings()
                }
                Btn { objectName: "findCoversNotNow"; label: qsTr("Not now"); height: 34; onClicked: dialog.covers.notNow() }
            }
        }

        // the albums, a row each (R16.4.1)
        ListView {
            id: rows
            objectName: "findCoversRows"
            SmoothWheel { }  // R6.13
            x: dialog.pad
            y: 92
            width: parent.width - 2 * dialog.pad
            height: (failedBox.visible ? failedBox.y : statusLine.y) - y - 10
            visible: !question.visible
            clip: true
            spacing: 8
            boundsBehavior: Flickable.StopAtBounds
            model: dialog.covers.rows
            ScrollBar.vertical: ScrollBar { }
            delegate: Rectangle {
                id: row
                required property var modelData
                required property int index
                objectName: "findCoversRow"
                width: ListView.view.width
                height: 72
                radius: 10
                color: Theme.raised
                border.color: Theme.border
                Accessible.role: Accessible.ListItem
                Accessible.name: row.modelData.title + ", " + row.modelData.foundText
                Cover {  // its cover now, or none
                    id: now
                    x: 12
                    y: 12
                    width: 48
                    height: 48
                    radius: 6
                    matte: row.color
                    sourceSide: 112
                    emptyText: ""
                    source: row.modelData.current
                }
                Text {
                    id: albumTitle
                    x: now.x + now.width + 14
                    y: 14
                    width: arrow.x - x - 12
                    elide: Text.ElideRight
                    text: row.modelData.title
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
                }
                Text {
                    x: albumTitle.x
                    y: 38
                    width: albumTitle.width
                    elide: Text.ElideRight
                    text: row.modelData.artist + " · " + row.modelData.currentText
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Icon {
                    id: arrow
                    x: row.width * 0.42
                    anchors.verticalCenter: parent.verticalCenter
                    name: "arrow"
                    size: 16
                    color: Theme.faint
                }
                Cover {  // the best cover found
                    id: found
                    x: arrow.x + arrow.width + 14
                    y: 12
                    width: 48
                    height: 48
                    radius: 6
                    matte: row.color
                    sourceSide: 112
                    emptyText: ""
                    visible: row.modelData.state === "found"
                    source: row.modelData.found
                }
                Text {
                    id: foundTitle
                    x: found.visible ? found.x + found.width + 14 : found.x
                    y: row.modelData.release !== "" ? 14 : 26
                    width: pill.x - x - 12
                    elide: Text.ElideRight
                    text: row.modelData.release !== "" ? row.modelData.release : row.modelData.foundText
                    color: row.modelData.state === "none" ? Theme.muted : Theme.text
                    font { family: Theme.sans; pixelSize: row.modelData.release !== "" ? 14 : 13 }
                }
                Text {
                    x: foundTitle.x
                    y: 38
                    width: foundTitle.width
                    visible: row.modelData.release !== ""
                    elide: Text.ElideRight
                    text: row.modelData.foundText
                    color: Theme.muted
                    font { family: Theme.mono; pixelSize: 12 }
                }
                Chip {  // the match's quality, its detail in the tooltip
                    id: pill
                    objectName: "findCoversMatch"
                    x: tick.x - width - 14
                    anchors.verticalCenter: parent.verticalCenter
                    visible: row.modelData.word !== ""
                    label: row.modelData.word
                    tone: row.modelData.tone
                    tip: row.modelData.tip
                }
                Check {
                    id: tick
                    objectName: "findCoversCheck"
                    x: row.width - width - 16
                    anchors.verticalCenter: parent.verticalCenter
                    visible: row.modelData.checkable
                    mark: row.modelData.checked ? "all" : "none"
                    Accessible.name: qsTr("Save the cover of %1").arg(row.modelData.title)
                    onToggled: dialog.covers.toggle(row.index)
                    TapHandler { onTapped: dialog.covers.toggle(row.index) }
                }
            }
        }

        Rectangle {  // R4.7: the files that failed, with why, and Retry
            id: failedBox
            objectName: "findCoversFailed"
            x: dialog.pad
            y: statusLine.y - height - 8
            width: parent.width - 2 * dialog.pad
            height: Math.min(failedColumn.height + 24, 140)
            visible: (dialog.covers.failed.title || "") !== ""
            radius: 10
            clip: true
            color: Theme.errSoft
            border.color: Qt.rgba(Theme.err.r, Theme.err.g, Theme.err.b, 0.45)
            Accessible.role: Accessible.AlertMessage
            Accessible.name: dialog.covers.failed.title || ""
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
                        text: dialog.covers.failed.title || ""
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
                    }
                    Btn { id: retry; objectName: "retryFindCovers"; label: qsTr("Retry"); icon: "refresh"; height: 30; later: dialog.writeNote; onClicked: dialog.covers.retry() }
                    Btn { id: dismiss; objectName: "dismissFindCovers"; label: qsTr("Dismiss"); quiet: true; height: 30; onClicked: dialog.covers.dismissFailed() }
                }
                Repeater {
                    model: (dialog.covers.failed.rows || []).slice(0, 3)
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
            objectName: "findCoversStatus"
            x: dialog.pad
            y: foot.y - height - 14
            width: parent.width - 2 * dialog.pad
            elide: Text.ElideRight
            text: dialog.covers.message || dialog.covers.status
            color: dialog.covers.message ? Theme.err : Theme.muted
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
                objectName: "findCoversSent"
                width: buttons.x - 16
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                visible: !progressBar.visible
                Icon { id: globe; anchors.verticalCenter: parent.verticalCenter; name: "globe"; size: 15; color: Theme.muted }
                Text {
                    width: sentLine.width - globe.width - 8
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: dialog.covers.sent
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12 }
                }
            }
            Item {
                id: progressBar
                objectName: "findCoversProgress"
                width: buttons.x - 16
                height: 40
                anchors.verticalCenter: parent.verticalCenter
                visible: (dialog.covers.progress.text || "") !== ""
                Accessible.role: Accessible.ProgressBar
                Accessible.name: dialog.covers.progress.text || ""
                Text {
                    width: parent.width
                    elide: Text.ElideRight
                    text: dialog.covers.progress.text || ""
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
                        width: parent.width * (dialog.covers.progress.fraction || 0)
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
                    objectName: "findCoversAgain"
                    visible: dialog.covers.canFindAgain
                    height: 40
                    quiet: true
                    label: qsTr("Find again")
                    onClicked: dialog.covers.findAgain()
                }
                Btn {
                    objectName: "cancelFindCovers"
                    minWidth: 110
                    height: 40
                    label: dialog.covers.finding || dialog.covers.saving ? qsTr("Cancel") : qsTr("Close")
                    onClicked: dialog.covers.cancel()
                }
                Btn {
                    objectName: "saveFindCovers"
                    minWidth: 140
                    height: 40
                    primary: true
                    icon: "check"
                    label: dialog.covers.saveLabel
                    later: dialog.writeNote || dialog.covers.saveLater
                    onClicked: dialog.covers.save()
                }
            }
        }
    }
}
