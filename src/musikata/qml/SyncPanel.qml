import QtQuick
import QtQuick.Controls.Basic
import "."

// A sync problem's panel (R20.23, L40-attention-sync, L42-sync-panels), docked on the right in the
// Problems panel's place: the song (its cover, title, artist and file), or what a problem with none
// or many is about; the problem; then a row a choice, drawn as what it is: text, a rating in stars,
// a cover, a place (its folder, a link), a file (▶, its length, kind and size), Moved to trash; with
// a pill per computer that chose it and the map pin on this computer's own. One is chosen with the
// round mark; files at one path have a checkbox each. The songs of a problem over many are listed
// above the choices. Apply, at the bottom right, settles it on every computer and shows the next.
// What it shows and does is the bridge's (musikata.syncpanel). Esc or the × closes it.
Rectangle {
    id: panel
    required property var sync
    property string writeNote: ""  // why the root's files can't be changed (Library.writeNote)
    property real topRoom: 0       // the room the window's own buttons take above its heading (R6.4)
    property var previews: null    // the preview players (R7.11): a file's ▶
    onVisibleChanged: if (!visible && panel.previews !== null) panel.previews.release("sync")
    readonly property real pad: 24
    color: Theme.side
    Accessible.role: Accessible.Pane
    Accessible.name: qsTr("Sync problem")
    Keys.onEscapePressed: panel.sync.hide()

    TapHandler { }  // a click inside the panel stays in it
    Rectangle { width: 1; height: parent.height; color: Theme.border }

    Text {
        x: panel.pad
        y: 26 + panel.topRoom
        width: close.x - x - 8
        elide: Text.ElideRight
        text: qsTr("Sync")
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13; weight: Font.Bold; letterSpacing: 0.5; capitalization: Font.AllUppercase }
    }
    Item {
        id: close
        objectName: "closeSync"
        x: parent.width - 48
        y: 18 + panel.topRoom
        width: 32
        height: 32
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Close")
        Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
        Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
        HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: closeHover.hovered
        ToolTip.text: Theme.keyed(qsTr("Close"), "close")
        ToolTip.delay: 400
        TapHandler { onTapped: panel.sync.hide() }
        Ring { onActivated: panel.sync.hide() }
    }

    Flickable {
        objectName: "syncBody"
        SmoothWheel { }  // R6.13
        y: 66 + panel.topRoom
        width: parent.width
        height: foot.y - y - 8
        clip: true
        contentHeight: body.height + 16
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { }

        Column {
            id: body
            x: panel.pad
            width: panel.width - 2 * panel.pad
            spacing: 14

            Item {  // the song, or what the problem is about
                width: parent.width
                height: Math.max(64, names.height)
                Cover {
                    id: art
                    width: 64
                    height: 64
                    radius: 8
                    matte: panel.color
                    source: panel.sync.cover
                    emptyIcon: panel.sync.icon
                    emptyText: ""
                }
                Column {
                    id: names
                    x: art.width + 14
                    width: parent.width - x
                    spacing: 3
                    Text {
                        objectName: "syncTitle"
                        width: parent.width
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        text: panel.sync.title
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 17; weight: Font.Bold }
                    }
                    Text {
                        width: parent.width
                        visible: text !== ""
                        elide: Text.ElideRight
                        text: panel.sync.line
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                    Text {
                        width: parent.width
                        visible: text !== ""
                        elide: Text.ElideMiddle
                        text: panel.sync.file
                        color: Theme.muted
                        font { family: Theme.mono; pixelSize: 12 }
                    }
                }
            }
            Rectangle { width: parent.width; height: 1; color: Theme.border }
            Row {
                width: parent.width
                spacing: 10
                Icon { y: 2; name: "attention"; size: 18; color: Theme.warn }
                Text {
                    objectName: "syncHeading"
                    width: parent.width - 28
                    wrapMode: Text.WordWrap
                    text: panel.sync.heading
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
                }
            }
            Rectangle {  // the songs of a problem over many (R20.16), made as they scroll into view
                width: parent.width
                height: Math.min(180, songs.contentHeight + 16)
                visible: panel.sync.songNames.length > 0
                radius: 8
                color: Theme.input
                border.color: Theme.border
                ListView {
                    id: songs
                    objectName: "syncSongs"
                    SmoothWheel { }  // R6.13
                    anchors { fill: parent; margins: 8 }
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    model: panel.sync.songNames
                    delegate: Text {
                        required property string modelData
                        width: songs.width - 8
                        height: 22
                        verticalAlignment: Text.AlignVCenter
                        elide: Text.ElideRight
                        text: modelData
                        color: Theme.cell
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                    ScrollBar.vertical: ScrollBar { }
                }
            }
            Column {
                width: parent.width
                spacing: 8
                Repeater {
                    model: panel.sync.choices
                    Choice { }
                }
            }
            Text {
                objectName: "syncNote"
                width: parent.width
                visible: text !== ""
                wrapMode: Text.WordWrap
                text: panel.sync.note
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
            Flow {  // the song's other problems, each a link
                width: parent.width
                visible: panel.sync.alsoLinks.length > 0
                spacing: 6
                Text {
                    text: qsTr("Also:")
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Repeater {
                    model: panel.sync.alsoLinks
                    Text {
                        id: also
                        required property var modelData
                        objectName: "syncAlso"
                        width: Math.min(implicitWidth, body.width)
                        elide: Text.ElideRight
                        text: modelData.text
                        color: Theme.accentHi
                        font { family: Theme.sans; pixelSize: 13; underline: alsoHover.hovered }
                        Accessible.role: Accessible.Link
                        Accessible.name: text
                        HoverHandler { id: alsoHover; cursorShape: Qt.PointingHandCursor }
                        ToolTip.visible: alsoHover.hovered
                        ToolTip.text: qsTr("Show this problem")
                        ToolTip.delay: 400
                        TapHandler { onTapped: panel.sync.show(also.modelData.id) }
                        Ring { onActivated: panel.sync.show(also.modelData.id) }
                    }
                }
            }
        }
    }

    Item {
        id: foot
        width: parent.width
        height: 60
        anchors.bottom: parent.bottom
        Btn {
            objectName: "syncApply"
            anchors.right: parent.right
            anchors.rightMargin: panel.pad
            y: 8
            primary: true
            label: qsTr("Apply")
            tip: qsTr("Settle this on every computer, then show the next")
            later: panel.writeNote || panel.sync.applyLater
            onClicked: panel.sync.apply()
        }
    }

    component Choice: Rectangle {
        id: choice
        required property int index
        required property var modelData
        readonly property bool link: modelData.draws === "place"
        objectName: "syncChoice"
        width: parent.width
        height: Math.max(44, words.height + 20)
        radius: 10
        color: modelData.checked ? Theme.sel : hover.hovered ? Theme.hover : Theme.surface
        border.color: modelData.checked ? Theme.accent : Theme.border
        Accessible.role: panel.sync.several ? Accessible.CheckBox : Accessible.RadioButton
        Accessible.name: [modelData.text, modelData.line, ...modelData.pills.map(p => p.name)].filter(t => t !== "").join(", ")
        Accessible.checked: modelData.checked
        HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: panel.sync.check(choice.index) }
        Ring { onActivated: panel.sync.check(choice.index) }

        Rectangle {  // the round mark, or a file's checkbox
            id: mark
            x: 12
            y: 12
            width: 20
            height: 20
            radius: panel.sync.several ? 5 : 10
            color: panel.sync.several && choice.modelData.checked ? Theme.accent : "transparent"
            border.color: choice.modelData.checked ? Theme.accent : Theme.borderStrong
            border.width: 2
            Icon { anchors.centerIn: parent; visible: panel.sync.several && choice.modelData.checked; name: "check"; size: 13; lineWidth: 2.2; color: Theme.bg }
            Rectangle { anchors.centerIn: parent; visible: !panel.sync.several && choice.modelData.checked; width: 10; height: 10; radius: 5; color: Theme.accent }
        }
        Item {  // the pin: this computer's own choice
            id: pin
            objectName: "syncPin"
            visible: choice.modelData.pin
            x: 38
            y: 13
            width: 16
            height: 18
            Icon { anchors.centerIn: parent; name: "here"; size: 18; color: Theme.accentHi }
            HoverHandler { id: pinHover }
            ToolTip.visible: pinHover.hovered
            ToolTip.text: qsTr("This computer's own")
            ToolTip.delay: 400
        }
        Column {
            id: words
            x: 60
            y: choice.modelData.draws === "cover" ? 8 : choice.modelData.draws === "stars" ? 15 : 11
            width: pills.x - x - 8
            spacing: 4
            Stars {
                visible: choice.modelData.draws === "stars"
                rating: choice.modelData.stars
                size: 14
            }
            Row {
                visible: choice.modelData.draws !== "stars" && (choice.modelData.text !== "" || choice.modelData.draws === "cover")
                width: parent.width
                spacing: 6
                Icon { visible: choice.modelData.draws === "trash"; anchors.verticalCenter: parent.verticalCenter; name: "trash"; size: 15; color: Theme.muted }
                Image {
                    visible: choice.modelData.cover !== ""
                    width: visible ? 48 : 0
                    height: 48
                    source: choice.modelData.cover
                    sourceSize: Qt.size(96, 96)
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                }
                Text {
                    id: value
                    objectName: "syncValue"
                    visible: text !== ""
                    width: Math.min(implicitWidth, words.width - (choice.modelData.draws === "trash" ? 21 : 0))
                    wrapMode: choice.link ? Text.NoWrap : Text.Wrap
                    maximumLineCount: 4
                    elide: choice.link ? Text.ElideMiddle : Text.ElideRight
                    text: choice.modelData.text
                    color: choice.link ? Theme.accentHi : Theme.text
                    font { family: Theme.sans; pixelSize: 14; weight: choice.link ? Font.Normal : Font.DemiBold; underline: placeHover.hovered }
                    Item {  // the link: its press its own, not the row's
                        anchors.fill: parent
                        HoverHandler { id: placeHover; enabled: choice.link; cursorShape: Qt.PointingHandCursor }
                        ToolTip.visible: placeHover.hovered
                        ToolTip.text: qsTr("Show %1 in Folders").arg(choice.modelData.text)
                        ToolTip.delay: 400
                        TapHandler { enabled: choice.link; gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: panel.sync.goTo(choice.index) }
                    }
                }
            }
            Row {
                width: parent.width
                visible: choice.modelData.line !== ""
                spacing: 2
                PreviewButton {  // ▶: that file previewed (R7.11)
                    objectName: "playSyncFile"
                    visible: choice.modelData.song >= 0
                    width: visible ? 24 : 0
                    height: 20
                    iconSize: 11
                    previews: panel.previews
                    key: "sync:" + choice.modelData.path
                    song: choice.modelData.song
                    path: choice.modelData.path
                    name: choice.modelData.text
                }
                Text {
                    objectName: "syncLine"
                    width: words.width - (choice.modelData.song >= 0 ? 26 : 0)
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.Wrap
                    maximumLineCount: 3
                    elide: Text.ElideRight
                    text: choice.modelData.line
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12 }
                }
            }
        }
        Column {  // a pill per computer that chose it
            id: pills
            anchors.right: parent.right
            anchors.rightMargin: 12
            y: 11
            spacing: 4
            Repeater {
                model: choice.modelData.pills
                ComputerPill {
                    required property var modelData
                    anchors.right: parent.right
                    name: modelData.name
                    place: modelData.color
                }
            }
        }
    }
}
