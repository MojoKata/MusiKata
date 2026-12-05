import QtQuick
import QtQuick.Controls.Basic
import "."

// Look up tags (R16.5, T05-look-up-tags), over the window, from an album's page, the Edit tags panel
// and Needs attention's album entries: its title and what it does; the releases found on
// MusicBrainz, best first, each with a radio button, its title, its artist, year, country, format,
// label and tracks, and its match's word in a pill with the detail in the pill's tooltip, the best
// chosen; Only fill empty tags or Correct tags that differ, Keep my genres and Save MusicBrainz ids
// (R16.5.1); Infer from path's preview (PreviewTable, R3.7) with each song's length beside its
// track's; and the footer saying what was sent and to whom (R16.3), the files and changes that will
// be saved, Cancel and Save N files (R3.8), which while the save goes on says how far it has come.
// While it looks up, its progress shows and Cancel stops it at once; a failure says which in R16.7's
// words, with Look up again. While lookups are off, R16.2's question stands in the releases' place.
// While the music root is read-only (R1.5.2) Save waits, saying why; looking up still works. What it
// shows and does is musikata.tagsonline's.
Item {
    id: dialog
    required property var look
    property string writeNote: ""  // the music root read-only: Save waits (R1.5.2)
    readonly property bool loading: dialog.look.loading  // the tour waits while it looks up
    readonly property real pad: 32
    visible: dialog.look.opened
    onVisibleChanged: if (visible) card.forceActiveFocus()

    Rectangle {  // the scrim: the window behind, dimmed and out of reach
        anchors.fill: parent
        color: Theme.scrim
        TapHandler { }
        WheelHandler { }
    }
    Flickable {  // the card, scrolled when the window is too short for it (a large text size, R18.3)
        id: cardArea
        objectName: "lookUpTagsArea"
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
            objectName: "lookUpTagsDialog"
            width: Math.min(dialog.width - 96, 1180)
            // the window's height, or what a preview of a few rows needs at least (R18.3): the card
            // then scrolls (cardArea)
            height: Math.max(dialog.height - 80, upper.y + upper.height + 14 + 200 + 18 + foot.height)
            Accessible.role: Accessible.Dialog
            Accessible.name: dialog.look.title
            Keys.onEscapePressed: dialog.look.close()

            Rectangle {
                anchors.fill: parent
                radius: 16
                color: Theme.side
                border.color: Theme.borderStrong
            }
            Text {
                id: title
                objectName: "lookUpTitle"
                x: dialog.pad
                y: 26
                width: close.x - x - 12
                elide: Text.ElideRight
                text: dialog.look.title
                color: Theme.text
                font { family: Theme.sans; pixelSize: 22; weight: Font.Bold }
            }
            Item {
                id: close
                objectName: "closeLookUp"
                x: parent.width - 56
                y: 22
                width: 32
                height: 32
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Close %1").arg(dialog.look.title)
                Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
                Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
                HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
                ToolTip.visible: closeHover.hovered
                ToolTip.text: Theme.keyed(qsTr("Close"), "close")
                ToolTip.delay: 400
                TapHandler { onTapped: dialog.look.close() }
                Ring { onActivated: dialog.look.close() }
            }
            Text {
                id: about
                objectName: "lookUpAbout"
                x: dialog.pad
                anchors.top: title.bottom
                anchors.topMargin: 6
                width: parent.width - 2 * dialog.pad
                elide: Text.ElideRight
                text: dialog.look.about
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 14 }
            }

            Column {  // the releases, the options, and what failed
                id: upper
                x: dialog.pad
                anchors.top: about.bottom
                anchors.topMargin: 20
                width: parent.width - 2 * dialog.pad
                spacing: 10

                Text {
                    text: qsTr("Releases")
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.5; capitalization: Font.AllUppercase }
                }

                // R16.2: lookups are off; asked before anything is sent
                Rectangle {
                    id: question
                    objectName: "lookUpQuestion"
                    width: parent.width
                    height: questionText.height + 76
                    visible: (dialog.look.question.text || "") !== ""
                    radius: 10
                    color: Theme.raised
                    border.color: Theme.border
                    Accessible.role: Accessible.AlertMessage
                    Accessible.name: dialog.look.question.text || ""
                    Text {
                        id: questionText
                        x: 16
                        y: 14
                        width: parent.width - 32
                        wrapMode: Text.WordWrap
                        text: dialog.look.question.text || ""
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 14 }
                    }
                    Row {
                        x: 16
                        anchors.top: questionText.bottom
                        anchors.topMargin: 12
                        spacing: 10
                        Btn {
                            objectName: "lookUpAllow"
                            label: dialog.look.question.first || ""
                            primary: true
                            height: 34
                            onClicked: dialog.look.question.allow ? dialog.look.allowLookups() : dialog.look.openSettings()
                        }
                        Btn { objectName: "lookUpNotNow"; label: qsTr("Not now"); height: 34; onClicked: dialog.look.notNow() }
                    }
                }

                Item {  // while it looks up, or why it found nothing (R16.7)
                    objectName: "lookUpState"
                    width: parent.width
                    height: 48
                    visible: !question.visible && dialog.look.releases.length === 0
                    Text {
                        id: stateText
                        width: again.visible ? again.x - 16 : parent.width
                        anchors.verticalCenter: parent.verticalCenter
                        elide: Text.ElideRight
                        text: dialog.look.message || dialog.look.status
                        color: dialog.look.message ? Theme.err : Theme.muted
                        font { family: Theme.sans; pixelSize: 14 }
                        Accessible.role: Accessible.AlertMessage
                        Accessible.name: text
                    }
                    Btn {
                        id: again
                        objectName: "lookUpAgain"
                        x: parent.width - width
                        anchors.verticalCenter: parent.verticalCenter
                        visible: dialog.look.canFindAgain
                        height: 34
                        label: qsTr("Look up again")
                        onClicked: dialog.look.findAgain()
                    }
                }

                ListView {  // a row per release, best first (R16.5); three shown, the rest scrolled to
                    id: releaseList
                    objectName: "lookUpReleases"
                    SmoothWheel { }  // R6.13
                    width: parent.width
                    height: Math.min(count, 3) * 56 - (count ? 10 : 0)
                    visible: count > 0
                    spacing: 10
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    model: question.visible ? [] : dialog.look.releases
                    ScrollBar.vertical: ScrollBar { }
                    delegate: Rectangle {
                        id: release
                        required property var modelData
                        required property int index
                        objectName: "lookUpRelease"
                        width: releaseList.width - (releaseList.count > 3 ? 14 : 0)
                        height: 46
                        radius: 10
                        color: release.modelData.chosen ? Theme.accentSoft : (releaseHover.hovered ? Theme.hover : Theme.raised)
                        border.color: release.modelData.chosen ? Theme.accent : Theme.border
                        border.width: release.modelData.chosen ? 2 : 1
                        Accessible.role: Accessible.RadioButton
                        Accessible.name: release.modelData.title + ", " + release.modelData.line
                        Accessible.checked: release.modelData.chosen
                        HoverHandler { id: releaseHover; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: dialog.look.choose(release.index) }
                        Ring { onActivated: dialog.look.choose(release.index) }
                        Item {  // its radio button
                            x: 16
                            anchors.verticalCenter: parent.verticalCenter
                            width: 22
                            height: 22
                            Rectangle {
                                anchors.fill: parent
                                radius: 11
                                color: "transparent"
                                border.width: 2
                                border.color: release.modelData.chosen ? Theme.accent : Theme.borderStrong
                            }
                            Rectangle {
                                anchors.centerIn: parent
                                width: 10
                                height: 10
                                radius: 5
                                color: Theme.accent
                                visible: release.modelData.chosen
                            }
                        }
                        Text {
                            id: releaseTitle
                            x: 52
                            width: Math.min(release.width * 0.3, implicitWidth)
                            anchors.verticalCenter: parent.verticalCenter
                            elide: Text.ElideRight
                            text: release.modelData.title
                            color: Theme.text
                            font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
                        }
                        Text {
                            x: Math.max(releaseTitle.x + releaseTitle.width + 24, release.width * 0.3)
                            width: pill.x - x - 16
                            anchors.verticalCenter: parent.verticalCenter
                            elide: Text.ElideRight
                            text: release.modelData.line
                            color: Theme.muted
                            font { family: Theme.sans; pixelSize: 14 }
                        }
                        Chip {  // the match's word, its detail in the tooltip
                            id: pill
                            objectName: "lookUpMatch"
                            x: release.width - width - 16
                            anchors.verticalCenter: parent.verticalCenter
                            label: release.modelData.word
                            tone: release.modelData.tone
                            tip: release.modelData.tip
                        }
                    }
                }

                Flow {  // R3.5's mode and R16.5.1's checkboxes
                    width: parent.width
                    spacing: 32
                    visible: !question.visible && dialog.look.releases.length > 0
                    Repeater {
                        model: dialog.look.modes
                        Radio {
                            required property var modelData
                            objectName: "lookUpMode-" + modelData.name
                            label: modelData.label
                            chosen: modelData.chosen
                            onClicked: dialog.look.setOption("mode", modelData.name)
                        }
                    }
                    Repeater {
                        model: dialog.look.checks
                        Row {
                            required property var modelData
                            height: 32
                            spacing: 10
                            Check {
                                objectName: "lookUpCheck-" + modelData.name
                                anchors.verticalCenter: parent.verticalCenter
                                mark: modelData.on ? "all" : "none"
                                Accessible.name: modelData.label
                                onToggled: dialog.look.toggle(modelData.name)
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
                    objectName: "lookUpProblem"
                    width: parent.width
                    visible: text !== ""
                    elide: Text.ElideRight
                    text: dialog.look.problem
                    color: Theme.err
                    font { family: Theme.sans; pixelSize: 13 }
                }
            }

            PreviewTable {
                objectName: "lookUpPreview"
                x: dialog.pad
                anchors.top: upper.bottom
                anchors.topMargin: 14
                anchors.bottom: foot.top
                anchors.bottomMargin: 18
                width: parent.width - 2 * dialog.pad
                visible: dialog.look.releases.length > 0
                preview: dialog.look.preview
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
                    objectName: "lookUpSent"
                    width: Math.min(sentText.implicitWidth + globe.width + 8, buttons.x - 240)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 8
                    Icon { id: globe; anchors.verticalCenter: parent.verticalCenter; name: "globe"; size: 15; color: Theme.muted }
                    Text {
                        id: sentText
                        width: sentLine.width - globe.width - 8
                        anchors.verticalCenter: parent.verticalCenter
                        elide: Text.ElideRight
                        text: dialog.look.sent
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                }
                Text {
                    objectName: "lookUpFooter"
                    x: sentLine.width + 24
                    width: buttons.x - x - 24
                    anchors.verticalCenter: parent.verticalCenter
                    horizontalAlignment: Text.AlignRight
                    elide: Text.ElideRight
                    text: dialog.look.footer
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 14 }
                }
                Row {
                    id: buttons
                    x: parent.width - width
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 12
                    Btn {
                        objectName: "cancelLookUp"
                        minWidth: 120
                        height: 40
                        label: qsTr("Cancel")
                        onClicked: dialog.look.cancel()
                    }
                    Btn {
                        objectName: "saveLookUp"
                        minWidth: 160
                        height: 40
                        primary: true
                        icon: "check"
                        label: dialog.look.saveLabel
                        later: dialog.writeNote || dialog.look.saveLater
                        onClicked: dialog.look.save()
                    }
                }
            }
        }
    }
}
