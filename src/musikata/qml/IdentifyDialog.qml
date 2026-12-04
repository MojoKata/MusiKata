import QtQuick
import QtQuick.Controls.Basic
import "."

// Identify by sound (R16.6), over the window, from Needs attention's files whose tags and path say
// nothing and from the Edit tags panel on any selection of songs: its title and what it does; while
// it identifies, file after file, what it does now (fingerprinting, asking AcoustID) and how far it
// has come, Cancel stopping it at once; then Only fill empty tags or Correct tags that differ, Keep
// my genres and Save MusicBrainz ids (R16.5.1), and Look up tags' preview (PreviewTable, R3.7) with
// how sure each match is in a pill in its last column, the files not recognised listed after with
// why; and the footer saying what was sent and to whom (R16.3), the files and changes that will be
// saved, Cancel and Save N files (R3.8). A failure says which in R16.7's words, with Identify again.
// While lookups are off, R16.2's question comes first. While the music root is read-only (R1.5.2)
// Save waits, saying why; identifying still works. What it shows and does is musikata.identify's.
Item {
    id: dialog
    required property var ident
    property string writeNote: ""  // the music root read-only: Save waits (R1.5.2)
    readonly property bool loading: dialog.ident.loading  // the tour waits while it identifies
    readonly property real pad: 32
    visible: dialog.ident.opened
    onVisibleChanged: if (visible) card.forceActiveFocus()

    Rectangle {  // the scrim: the window behind, dimmed and out of reach
        anchors.fill: parent
        color: Theme.scrim
        TapHandler { }
        WheelHandler { }
    }
    Flickable {  // the card, scrolled when the window is too short for it (a large text size, R18.3)
        id: cardArea
        objectName: "identifyArea"
        SmoothWheel { }  // R6.13
        width: card.width
        height: Math.min(card.height, parent.height - 16)
        anchors.centerIn: parent
        contentWidth: card.width
        contentHeight: card.height
        interactive: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        ScrollBar.vertical: ScrollBar { }
        FocusScope {
            id: card
            objectName: "identifyDialog"
            width: Math.min(dialog.width - 96, 1180)
            // the window's height, or what a preview of a few rows needs at least (R18.3): the card
            // then scrolls (cardArea)
            height: Math.max(dialog.height - 80, upper.y + upper.height + 14 + 200 + 18 + foot.height)
            Accessible.role: Accessible.Dialog
            Accessible.name: dialog.ident.title
            Keys.onEscapePressed: dialog.ident.close()

            Rectangle {
                anchors.fill: parent
                radius: 16
                color: Theme.side
                border.color: Theme.borderStrong
            }
            Text {
                id: title
                objectName: "identifyTitle"
                x: dialog.pad
                y: 26
                width: close.x - x - 12
                elide: Text.ElideRight
                text: dialog.ident.title
                color: Theme.text
                font { family: Theme.sans; pixelSize: 22; weight: Font.Bold }
            }
            Item {
                id: close
                objectName: "closeIdentify"
                x: parent.width - 56
                y: 22
                width: 32
                height: 32
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Close %1").arg(dialog.ident.title)
                Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
                Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
                HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
                ToolTip.visible: closeHover.hovered
                ToolTip.text: Theme.keyed(qsTr("Close"), "close")
                ToolTip.delay: 400
                TapHandler { onTapped: dialog.ident.close() }
                Ring { onActivated: dialog.ident.close() }
            }
            Text {
                id: about
                objectName: "identifyAbout"
                x: dialog.pad
                anchors.top: title.bottom
                anchors.topMargin: 6
                width: parent.width - 2 * dialog.pad
                elide: Text.ElideRight
                text: dialog.ident.about
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 14 }
            }

            Column {  // what it does now, the options, and what failed
                id: upper
                x: dialog.pad
                anchors.top: about.bottom
                anchors.topMargin: 20
                width: parent.width - 2 * dialog.pad
                spacing: 10

                // R16.2: lookups are off; asked before anything is sent
                Rectangle {
                    id: question
                    objectName: "identifyQuestion"
                    width: parent.width
                    height: questionText.height + 76
                    visible: (dialog.ident.question.text || "") !== ""
                    radius: 10
                    color: Theme.raised
                    border.color: Theme.border
                    Accessible.role: Accessible.AlertMessage
                    Accessible.name: dialog.ident.question.text || ""
                    Text {
                        id: questionText
                        x: 16
                        y: 14
                        width: parent.width - 32
                        wrapMode: Text.WordWrap
                        text: dialog.ident.question.text || ""
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 14 }
                    }
                    Row {
                        x: 16
                        anchors.top: questionText.bottom
                        anchors.topMargin: 12
                        spacing: 10
                        Btn {
                            objectName: "identifyAllow"
                            label: dialog.ident.question.first || ""
                            primary: true
                            height: 34
                            onClicked: dialog.ident.question.allow ? dialog.ident.allowLookups() : dialog.ident.openSettings()
                        }
                        Btn { objectName: "identifyNotNow"; label: qsTr("Not now"); height: 34; onClicked: dialog.ident.notNow() }
                    }
                }

                Item {  // what it does now and how far it has come, what it found, or why it stopped (R16.7)
                    objectName: "identifyState"
                    width: parent.width
                    height: 48
                    visible: !question.visible
                    Text {
                        id: stateText
                        width: again.visible ? again.x - 16 : parent.width
                        y: bar.visible ? 4 : (parent.height - height) / 2
                        elide: Text.ElideRight
                        text: dialog.ident.message || dialog.ident.status
                        color: dialog.ident.message ? Theme.err : Theme.muted
                        font { family: Theme.sans; pixelSize: 14 }
                        Accessible.role: Accessible.AlertMessage
                        Accessible.name: text
                    }
                    Rectangle {  // how far it has come, file by file
                        id: bar
                        objectName: "identifyProgress"
                        y: stateText.y + stateText.height + 10
                        width: parent.width
                        height: 6
                        radius: 3
                        visible: dialog.ident.finding
                        color: Theme.raised
                        Accessible.role: Accessible.ProgressBar
                        Accessible.name: stateText.text
                        Rectangle {
                            width: parent.width * dialog.ident.progress
                            height: parent.height
                            radius: 3
                            color: Theme.accent
                        }
                    }
                    Btn {
                        id: again
                        objectName: "identifyAgain"
                        x: parent.width - width
                        anchors.verticalCenter: parent.verticalCenter
                        visible: dialog.ident.canFindAgain
                        height: 34
                        label: qsTr("Identify again")
                        onClicked: dialog.ident.findAgain()
                    }
                }

                Flow {  // R3.5's mode and R16.5.1's checkboxes
                    width: parent.width
                    spacing: 32
                    visible: !question.visible && dialog.ident.ended
                    Repeater {
                        model: dialog.ident.modes
                        Radio {
                            required property var modelData
                            objectName: "identifyMode-" + modelData.name
                            label: modelData.label
                            chosen: modelData.chosen
                            onClicked: dialog.ident.setOption("mode", modelData.name)
                        }
                    }
                    Repeater {
                        model: dialog.ident.checks
                        Row {
                            required property var modelData
                            height: 32
                            spacing: 10
                            Check {
                                objectName: "identifyCheck-" + modelData.name
                                anchors.verticalCenter: parent.verticalCenter
                                mark: modelData.on ? "all" : "none"
                                Accessible.name: modelData.label
                                onToggled: dialog.ident.toggle(modelData.name)
                            }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: modelData.label
                                color: Theme.text
                                font { family: Theme.sans; pixelSize: 14 }
                            }
                        }
                    }
                }
                Text {  // a save that failed, with why
                    objectName: "identifyProblem"
                    width: parent.width
                    visible: text !== ""
                    elide: Text.ElideRight
                    text: dialog.ident.problem
                    color: Theme.err
                    font { family: Theme.sans; pixelSize: 13 }
                }
            }

            PreviewTable {
                objectName: "identifyPreview"
                x: dialog.pad
                anchors.top: upper.bottom
                anchors.topMargin: 14
                anchors.bottom: foot.top
                anchors.bottomMargin: 18
                width: parent.width - 2 * dialog.pad
                visible: dialog.ident.ended
                preview: dialog.ident.preview
            }

            Rectangle { y: foot.y - 1; width: parent.width; height: 1; color: Theme.border }
            Item {  // R16.3: what was sent and to whom; R3.8: the files and changes, Cancel and Save
                id: foot
                x: dialog.pad
                y: parent.height - height
                width: parent.width - 2 * dialog.pad
                height: 76
                Row {
                    id: sentLine
                    objectName: "identifySent"
                    width: Math.min(sentText.implicitWidth + globe.width + 8, buttons.x - 240)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 8
                    Icon { id: globe; anchors.verticalCenter: parent.verticalCenter; name: "globe"; size: 15; color: Theme.muted }
                    Text {
                        id: sentText
                        width: sentLine.width - globe.width - 8
                        anchors.verticalCenter: parent.verticalCenter
                        elide: Text.ElideRight
                        text: dialog.ident.sent
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                }
                Text {
                    objectName: "identifyFooter"
                    x: sentLine.width + 24
                    width: buttons.x - x - 24
                    anchors.verticalCenter: parent.verticalCenter
                    horizontalAlignment: Text.AlignRight
                    elide: Text.ElideRight
                    text: dialog.ident.footer
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 14 }
                }
                Row {
                    id: buttons
                    x: parent.width - width
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 12
                    Btn {
                        objectName: "cancelIdentify"
                        minWidth: 120
                        height: 40
                        label: qsTr("Cancel")
                        onClicked: dialog.ident.cancel()
                    }
                    Btn {
                        objectName: "saveIdentify"
                        minWidth: 160
                        height: 40
                        primary: true
                        icon: "check"
                        label: dialog.ident.saveLabel
                        later: dialog.writeNote || dialog.ident.saveLater
                        onClicked: dialog.ident.save()
                    }
                }
            }
        }
    }
}
