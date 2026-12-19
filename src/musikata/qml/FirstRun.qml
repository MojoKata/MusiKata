import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Shapes
import "."

// The first start (R2.1, X01-first-run): no root configured and none given, so the window asks for
// the folder the music lives in, dropped anywhere onto it, chosen with the platform's folder dialog,
// or the platform's music folder; under it, the three things MusiKata does and the kinds it reads
// (R2.2). What it settles on, and what went wrong, are the FirstRun bridge's (firstrun.py). On Linux
// and Windows it draws its own header, as the main window does (R6.4, musikata.titlebar): its top
// moves it, and its buttons sit at its top right corner, as X01 draws them. Ctrl++ (Ctrl+=), Ctrl+−
// and Ctrl+0 (⌘ on macOS) step the Text size as in the main window (R13.8, R18.3, ZoomKeys).
// Ctrl+, (⌘, on macOS) opens Settings over the whole window (R13.1, S04-settings-first-start), as in
// the main window: the shared groups work, the music folder's say it comes first
// (musikata.preferences, `State.folder`); the theme shown is Settings' (R6.2). The window has no ⋮
// menu, so the key is the way in.
// Once a folder is chosen, the last step (R20.10, X10-first-run-pair) takes the welcome's place:
// the folder at the top with a tick, "Have MusiKata on another computer?", Find computers and Not
// now, and what Find computers found under them, each row picked to pair with it; the pairing
// panel and another computer's request come up over it as over the Sync page (PairingDialog).
// What it shows and does is the FirstRun bridge's and the root's Sync bridge's (`first.sync`). Its
// Settings were the folder's step's: what they set is kept before the root opens, and Ctrl+, waits
// for the library's window.
Window {
    id: win
    required property var first
    required property var settings  // its Settings, with no music folder yet (R13.1)
    required property var input  // whether the keyboard is the input in use (musikata.lastinput)
    property var titleBar: null  // the window's own header and buttons (musikata.titlebar, R6.4)
    property var zoom: null  // the interface's scale and the zoom keys' (musikata.scaling, R18.3)
    Binding { target: Theme; property: "dark"; value: win.settings.dark }  // R6.2, R13.8
    Binding { target: Theme; property: "palette"; value: win.settings.palette }  // R6.2.3
    Binding { target: Theme; property: "keys"; value: win.input }  // R18.2: the keys, the rings
    Binding { target: Theme; property: "keyboard"; value: win.input.keyboard }
    Binding { target: Theme; property: "zoom"; value: win.zoom !== null ? win.zoom.scale : 1 }  // R18.3
    Binding { target: Theme; property: "wheel"; value: win.settings.scrolling }  // R6.13
    component Logo: Rectangle {  // MusiKata's icon, drawn
        width: 68
        height: 68
        radius: 20
        gradient: Gradient {
            GradientStop { position: 0; color: Theme.icon[0] }
            GradientStop { position: 0.55; color: Theme.icon[1] }
            GradientStop { position: 1; color: Theme.icon[2] }
        }
        Repeater {
            model: [14, 28, 40, 22, 32, 16]
            Rectangle {
                required property int index
                required property int modelData
                x: 34 - 22 + index * 8.4 - 2.2
                y: 34 - modelData / 2
                width: 4.4
                height: modelData
                radius: 2.2
                color: "#ffffff"
            }
        }
    }
    width: 1280
    height: 800
    minimumWidth: 960
    minimumHeight: 600
    title: "MusiKata"
    color: Theme.bg

    // everything it shows, in one item filling the window's content from its corner, which the
    // interface's scale reaches (scaling.Zoom scales the items the content holds, from its corner)
    Item {
        objectName: "firstPage"
        anchors.fill: parent
        Shape {  // the soft light behind the welcome
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: "transparent"
                fillGradient: RadialGradient {
                    centerX: win.contentItem.width / 2
                    centerY: win.first.step === "folder" ? content.y + 158 : pairStep.y + 110
                    centerRadius: 520
                    focalX: centerX
                    focalY: centerY
                    GradientStop { position: 0; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.16) }
                    GradientStop { position: 1; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0) }
                }
                PathRectangle { x: 0; y: 0; width: win.contentItem.width; height: win.contentItem.height }
            }
        }

        DropArea {
            id: drop
            objectName: "dropArea"
            anchors.fill: parent
            enabled: !win.settings.opened && win.first.step === "folder"  // Settings over it, or past it
            keys: ["text/uri-list"]
            property bool folder: false
            onEntered: (drag) => { drop.folder = win.first.accepts(drag.urls); drag.accepted = drop.folder }
            onExited: drop.folder = false
            onDropped: (dropped) => { drop.folder = false; win.first.drop(dropped.urls) }
        }

        ZoomKeys { zoom: win.zoom }
        WindowDrag {  // its top moves the window (R6.4), where the welcome takes no click
            objectName: "firstDrag"
            width: win.contentItem.width
            height: 64
            bar: win.titleBar
        }

        Flickable {  // the welcome, scrolled when the window is smaller than it (a large text size, R18.3)
            id: room
            objectName: "firstRoom"
            SmoothWheel { }  // R6.13
            anchors.fill: parent
            readonly property Item shown: win.first.step === "folder" ? content : pairStep
            contentWidth: Math.max(width, room.shown.width + 48)
            contentHeight: Math.max(height, room.shown.height + 48)
            interactive: contentWidth > width || contentHeight > height
            boundsBehavior: Flickable.StopAtBounds
            clip: true

            Item {
                id: content
                visible: win.first.step === "folder"
                width: 900
                height: 590
                x: (room.contentWidth - width) / 2
                y: Math.max(24, (room.contentHeight - height) / 2 - 18)

                Logo {
                    id: logo
                    anchors.horizontalCenter: parent.horizontalCenter
                }
                Text {
                    objectName: "welcome"
                    y: 88
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    text: qsTr("Welcome to MusiKata")
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 30; weight: Font.Bold }
                }
                Text {
                    y: 136
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    text: qsTr("Point it at the folder your music lives in. Nothing is changed until you say so.")
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 15 }
                }

                Item {
                    id: box
                    objectName: "dropBox"
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 188
                    width: 660
                    height: 190
                    Shape {
                        anchors.fill: parent
                        preferredRendererType: Shape.CurveRenderer
                        ShapePath {
                            strokeColor: Theme.accent
                            strokeWidth: 1.5
                            strokeStyle: drop.folder ? ShapePath.SolidLine : ShapePath.DashLine
                            dashPattern: [4, 2.7]
                            fillColor: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, drop.folder ? 0.16 : 0.06)
                            PathRectangle { x: 0.75; y: 0.75; width: box.width - 1.5; height: box.height - 1.5; radius: 18 }
                        }
                    }
                    Icon {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 32
                        size: 40
                        lineWidth: 1.5
                        name: "folder"
                        color: Theme.accentHi
                    }
                    Text {
                        y: 80
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        text: qsTr("Drop your music folder here")
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 17; weight: Font.DemiBold }
                    }
                    Text {
                        y: 108
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        text: qsTr("or")
                        color: Theme.faint
                        font { family: Theme.sans; pixelSize: 12 }
                    }
                    Row {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 134
                        spacing: 20
                        Btn {
                            objectName: "chooseFolder"
                            label: qsTr("Choose folder…")
                            icon: "folder"
                            primary: true
                            minWidth: 150
                            height: 34
                            onClicked: pick.open()
                        }
                        Btn {
                            objectName: "useMusic"
                            label: win.first.musicText
                            minWidth: 150
                            height: 34
                            onClicked: win.first.useMusic()
                        }
                    }
                }
                Text {
                    objectName: "firstError"
                    y: box.y + box.height + 10
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    visible: text !== ""
                    text: win.first.error
                    color: Theme.err
                    font { family: Theme.sans; pixelSize: 12; weight: Font.DemiBold }
                }

                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 420
                    spacing: 18
                    Repeater {
                        model: [
                            ["wand", qsTr("Tags from paths"), qsTr("Artist/Album/01 - Title.mp3 becomes tags, shown before anything is written.")],
                            ["image", qsTr("Album art, sorted"), qsTr("Finds folder images and embedded art, and puts the same cover on every track.")],
                            ["playlist", qsTr("Plain playlists"), qsTr("M3U playlists with relative paths, readable by any other player.")]
                        ]
                        Rectangle {
                            required property var modelData
                            width: 288
                            height: 112
                            radius: 14
                            color: Theme.surface
                            border.color: Theme.border
                            Rectangle {
                                x: 18
                                y: 18
                                width: 34
                                height: 34
                                radius: 10
                                color: Theme.accentSoft
                                Icon { anchors.centerIn: parent; size: 18; name: modelData[0]; color: Theme.accentHi }
                            }
                            Text {
                                x: 64
                                y: 18
                                width: parent.width - 64 - 18
                                height: 34
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                                text: modelData[1]
                                color: Theme.text
                                font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
                            }
                            Text {
                                x: 18
                                y: 60
                                width: parent.width - 36
                                height: 44
                                wrapMode: Text.WordWrap
                                maximumLineCount: 2
                                elide: Text.ElideRight
                                text: modelData[2]
                                color: Theme.muted
                                font { family: Theme.sans; pixelSize: 12 }
                            }
                        }
                    }
                }
                Text {
                    y: 568
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    text: qsTr("Supported: MP3, FLAC, M4A/AAC, Ogg Vorbis, Opus, WAV, AIFF")
                    color: Theme.faint
                    font { family: Theme.sans; pixelSize: 12 }
                }
            }

            Column {  // the last step (R20.10, X10-first-run-pair)
                id: pairStep
                objectName: "pairStep"
                visible: win.first.step === "pair"
                readonly property var sync: win.first.sync
                readonly property var page: pairStep.sync !== null ? pairStep.sync.pageShown : ({ found: [] })
                width: 900
                x: (room.contentWidth - width) / 2
                y: 26  // at the top, as X10 draws it, the list growing under it
                spacing: 0

                Rectangle {  // the folder chosen, with a tick
                    objectName: "pairFolder"
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: folderRow.width + 28
                    height: 28
                    radius: 14
                    color: Theme.surface
                    border.color: Theme.border
                    Accessible.role: Accessible.StaticText
                    Accessible.name: qsTr("Music folder: %1").arg(win.first.folderText)
                    Row {
                        id: folderRow
                        anchors.centerIn: parent
                        spacing: 8
                        Icon { name: "folder"; size: 15; color: Theme.muted; anchors.verticalCenter: parent.verticalCenter }
                        Text {
                            objectName: "pairFolderText"
                            anchors.verticalCenter: parent.verticalCenter
                            text: win.first.folderText
                            color: Theme.text
                            font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
                        }
                        Icon { name: "check"; size: 14; color: Theme.ok; anchors.verticalCenter: parent.verticalCenter }
                    }
                }
                Item { width: 1; height: 14 }
                Item {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 52
                    height: 52
                    Logo { anchors.centerIn: parent; scale: 52 / 68 }
                }
                Item { width: 1; height: 16 }
                Text {
                    objectName: "pairQuestion"
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    text: qsTr("Have MusiKata on another computer?")
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 30; weight: Font.Bold }
                }
                Item { width: 1; height: 8 }
                Text {
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    text: qsTr("Pair with it to keep your library in step.")
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 15 }
                }
                Item { width: 1; height: 20 }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 20
                    Btn {
                        objectName: "pairFind"
                        label: qsTr("Find computers")
                        icon: "search"
                        primary: true
                        minWidth: 170
                        height: 38
                        tip: qsTr("Turn sync on and list the computers on this network that have MusiKata")
                        later: pairStep.page.findEnabled === false ? pairStep.page.blocked : ""
                        onClicked: win.first.findComputers()
                    }
                    Btn {
                        objectName: "pairNotNow"
                        label: qsTr("Not now")
                        minWidth: 170
                        height: 38
                        tip: qsTr("Open the library; Settings › Sync pairs later")
                        onClicked: win.first.notNow()
                    }
                }
                Item { width: 1; height: 14 }
                Text {  // Looking for computers, none found yet, or a Public network's line (A8.5)
                    objectName: "pairFindStatus"
                    visible: text !== ""
                    width: parent.width
                    bottomPadding: 10
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    text: pairStep.page.findPublic || pairStep.page.findStatus || ""
                    color: (pairStep.page.findPublic || "") !== "" ? Theme.warn : Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Rectangle {  // what Find computers found, each row picked to pair with it
                    objectName: "pairFoundList"
                    anchors.horizontalCenter: parent.horizontalCenter
                    visible: pairStep.page.found.length > 0
                    width: 480
                    height: pairFound.height + 8
                    radius: 10
                    color: Theme.surface
                    border.color: Theme.border
                    Column {
                        id: pairFound
                        x: 4
                        y: 4
                        width: parent.width - 8
                        Repeater {
                            model: pairStep.page.found
                            Rectangle {
                                id: pairRow
                                required property var modelData
                                required property int index
                                readonly property bool picked: pairRow.modelData.key === win.first.picked
                                objectName: "pairFound_" + pairRow.index
                                width: pairFound.width
                                height: 36
                                radius: 8
                                color: pairRow.picked ? Theme.accentSoft : pairHover.hovered ? Theme.hover : "transparent"
                                Accessible.role: Accessible.Button
                                Accessible.name: pairRow.modelData.text
                                Accessible.description: [pairRow.modelData.pill, qsTr("Pair with this computer")].filter(t => t).join(" · ")
                                HoverHandler { id: pairHover; cursorShape: Qt.PointingHandCursor }
                                TapHandler { onTapped: win.first.pick(pairRow.modelData.key) }
                                Ring { onActivated: win.first.pick(pairRow.modelData.key) }
                                ToolTip.visible: pairHover.hovered
                                ToolTip.text: qsTr("Pair with this computer")
                                ToolTip.delay: 400
                                Rectangle {
                                    visible: pairRow.index > 0 && !pairRow.picked
                                    x: 12
                                    width: parent.width - 24
                                    height: 1
                                    color: Theme.border
                                }
                                Icon {
                                    id: pairIcon
                                    x: 14
                                    anchors.verticalCenter: parent.verticalCenter
                                    name: "computer"
                                    size: 16
                                    color: Theme.muted
                                }
                                Text {
                                    id: pairName
                                    anchors { left: pairIcon.right; leftMargin: 10; verticalCenter: parent.verticalCenter }
                                    text: pairRow.modelData.name
                                    color: Theme.text
                                    font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
                                }
                                Text {
                                    anchors { left: pairName.right; right: pairPill.left; rightMargin: 10; baseline: pairName.baseline }
                                    elide: Text.ElideRight
                                    text: " · " + pairRow.modelData.address
                                    color: Theme.muted
                                    font { family: Theme.sans; pixelSize: 14 }
                                }
                                Chip {
                                    id: pairPill
                                    anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
                                    visible: pairRow.modelData.pill !== ""
                                    tone: pairRow.modelData.paired ? "quiet" : "accent"
                                    label: pairRow.modelData.pill
                                    tip: pairRow.modelData.pillTip
                                }
                            }
                        }
                    }
                }
            }
        }

        FolderDialog {
            id: pick
            title: qsTr("Choose your music folder")
            onAccepted: win.first.choose(selectedFolder.toString())
        }

        WindowButtons {  // the window's own (R6.4), under Settings' scrim
            objectName: "windowButtons"
            enabled: !win.settings.opened  // nothing behind a dialog takes a click
            anchors { top: parent.top; right: parent.right; topMargin: 8; rightMargin: 5 }
            bar: win.titleBar
        }

        SettingsDialog {  // Settings (R13.1), over the window's buttons as the main window's dialogs are
            objectName: "settingsOverlay"
            anchors.fill: parent
            settings: win.settings
        }
        PairingDialog {  // the pairing panel over the last step (R20.10, X10, S09, S10)
            objectName: "pairingOverlay"
            anchors.fill: parent
            sync: win.first.sync
            calling: true
        }
        PairingDialog {  // another computer's request, over whatever is open (R20.10, X09)
            objectName: "requestOverlay"
            anchors.fill: parent
            sync: win.first.sync
            calling: false
        }
    }
    Shortcut {  // Settings (R13.1, R6.9): ⌘, on macOS
        objectName: "settingsKey"
        sequence: "Ctrl+,"
        // the folder's step only: once it is chosen, its root's Settings are the library's
        enabled: !win.settings.opened && win.first.step === "folder"
        onActivated: win.settings.open()
    }
}
