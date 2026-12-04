import QtQuick
import QtQuick.Controls.Basic
import "."

// Check for updates… (R1.9), over the window, from ⋮ and from the weekly check at start (R13.10):
// while it asks GitHub, the footer shows it and Cancel stops it; then "MusiKata is up to date", or
// the newer version with its release notes (rich text made safe: no images, nothing fetched), the
// release's page, Later and Update. Update downloads this computer's file with its progress and
// Cancel, checks it and closes MusiKata to finish; a failure is said in R16.7's words, with the
// release's page and Try again. The footer says what is sent and to whom (R16.3). What it shows and
// does is musikata.updates' (Updates).
Item {
    id: dialog
    required property var updates
    readonly property bool loading: dialog.updates.busy  // the tour waits while it asks
    readonly property real pad: 28
    readonly property bool failed: dialog.updates.state === "failed"
    visible: dialog.updates.opened
    // rich text takes no link colour from its Text: the notes are made in the theme's
    Binding { target: dialog.updates; property: "linkColour"; value: String(Theme.accentHi) }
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
        objectName: "updateDialog"
        width: Math.min(parent.width - 64, 680)
        height: Math.min(parent.height - 48, dialog.updates.notes !== "" ? 560 : 260)
        anchors.centerIn: parent
        Accessible.role: Accessible.Dialog
        Accessible.name: dialog.updates.title
        Keys.onEscapePressed: dialog.updates.later()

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
            objectName: "updateTitle"
            x: dialog.pad
            y: 24
            width: close.x - x - 12
            elide: Text.ElideRight
            text: dialog.updates.title
            color: Theme.text
            font { family: Theme.sans; pixelSize: 22; weight: Font.Bold }
        }
        Item {
            id: close
            objectName: "closeUpdate"
            x: parent.width - 52
            y: 22
            width: 32
            height: 32
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Close %1").arg(dialog.updates.title)
            Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
            Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
            HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: closeHover.hovered
            ToolTip.text: Theme.keyed(qsTr("Close"), "close")
            ToolTip.delay: 400
            TapHandler { onTapped: dialog.updates.later() }
            Ring { onActivated: dialog.updates.later() }
        }
        Text {
            id: about
            objectName: "updateAbout"
            x: dialog.pad
            anchors.top: title.bottom
            anchors.topMargin: 4
            width: (page.visible ? page.x - 12 : parent.width - dialog.pad) - x
            elide: Text.ElideRight
            text: dialog.updates.about
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 14 }
        }

        Btn {  // the release's page on github.com, where its files can be had by hand
            id: page
            objectName: "updatePage"
            x: parent.width - dialog.pad - width
            anchors.verticalCenter: about.verticalCenter
            visible: (dialog.updates.newer || dialog.failed) && !dialog.updates.busy
            height: 30
            quiet: true
            icon: "globe"
            label: qsTr("Release page")
            onClicked: dialog.updates.openPage()
        }

        // the release's notes, as GitHub has them (Markdown made safe rich text)
        Rectangle {
            id: notesBox
            objectName: "updateNotes"
            x: dialog.pad
            y: 92
            width: parent.width - 2 * dialog.pad
            height: messageLine.y - y - 12
            visible: dialog.updates.notes !== ""
            radius: 10
            color: Theme.raised
            border.color: Theme.border
            clip: true
            Accessible.role: Accessible.StaticText
            Accessible.name: qsTr("Release notes")
            Flickable {
                id: notesFlick
                SmoothWheel { }  // R6.13
                anchors.fill: parent
                anchors.margins: 16
                contentHeight: notesText.paintedHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { }
                Text {
                    id: notesText
                    objectName: "updateNotesText"
                    width: notesFlick.width - 12
                    textFormat: Text.RichText
                    wrapMode: Text.Wrap
                    text: dialog.updates.notes
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 14 }
                    onLinkActivated: (link) => dialog.updates.openLink(link)
                    HoverHandler { cursorShape: notesText.hoveredLink !== "" ? Qt.PointingHandCursor : Qt.ArrowCursor }
                }
            }
        }

        Text {  // why it failed (R16.7)
            id: messageLine
            objectName: "updateMessage"
            x: dialog.pad
            y: foot.y - height - 14
            width: parent.width - 2 * dialog.pad
            wrapMode: Text.WordWrap
            maximumLineCount: 3
            elide: Text.ElideRight
            text: dialog.updates.message
            color: Theme.err
            font { family: Theme.sans; pixelSize: 13 }
            Accessible.role: Accessible.AlertMessage
            Accessible.name: text
        }

        Rectangle { y: foot.y - 1; width: parent.width; height: 1; color: Theme.border }
        Item {  // R16.3: what is sent and to whom; the progress and Cancel; Later and Update
            id: foot
            x: dialog.pad
            y: parent.height - height
            width: parent.width - 2 * dialog.pad
            height: 74
            Row {
                id: sentLine
                objectName: "updateSent"
                width: buttons.x - 16
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                visible: !progressBar.visible
                Icon { id: globe; anchors.verticalCenter: parent.verticalCenter; name: "globe"; size: 15; color: Theme.muted }
                Text {
                    width: sentLine.width - globe.width - 8
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    text: dialog.updates.sent
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12 }
                }
            }
            Item {
                id: progressBar
                objectName: "updateProgress"
                width: buttons.x - 16
                height: 40
                anchors.verticalCenter: parent.verticalCenter
                visible: (dialog.updates.progress.text || "") !== ""
                Accessible.role: Accessible.ProgressBar
                Accessible.name: dialog.updates.progress.text || ""
                Text {
                    width: parent.width
                    elide: Text.ElideRight
                    text: dialog.updates.progress.text || ""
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
                        width: parent.width * (dialog.updates.progress.fraction || 0)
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
                    objectName: "updateLater"
                    visible: dialog.updates.state !== "closing"
                    minWidth: 110
                    height: 40
                    label: dialog.updates.busy ? qsTr("Cancel")
                           : dialog.updates.newer ? qsTr("Later") : qsTr("Close")
                    onClicked: dialog.updates.busy ? dialog.updates.cancel() : dialog.updates.later()
                }
                Btn {
                    objectName: "updateNow"
                    visible: dialog.updates.newer
                    minWidth: 140
                    height: 40
                    primary: true
                    icon: "check"
                    label: qsTr("Update")
                    onClicked: dialog.updates.update()
                }
                Btn {
                    objectName: "updateAgain"
                    visible: dialog.failed
                    minWidth: 140
                    height: 40
                    primary: true
                    icon: "refresh"
                    label: qsTr("Try again")
                    onClicked: dialog.updates.tryAgain()
                }
            }
        }
    }
}
