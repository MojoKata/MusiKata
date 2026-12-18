import QtQuick
import QtQuick.Controls.Basic
import "."

// The sidebar (R6.3): the app's icon and name, the library's views (Albums, Artists, Songs,
// Genres, Folders, and Needs attention with its count, R2.8), Playlists with New smart playlist…
// (R8.9) and + (R8.3) and each playlist with its count, its right-click menu Rename, Duplicate and
// Delete playlist… (R8.4), taking songs and files dropped on it, highlighted and named while a drag
// is over it (R8.5; a smart playlist refuses them, saying why, R8.9), and
// the music root's card at the bottom (R2.1.1): its path, its line, and its dot, red with the card
// when the root isn't there (R2.10). While the playlists can't be changed (R1.5.2: the music root
// read-only, its playlists folder under it; `playlists.editNote`), + , New smart playlist… and the
// menu's items wait, saying why. Its top, the logo's row, is the window's title bar (R6.4,
// WindowDrag); on macOS it leaves room above it for the system's buttons (`topRoom`).
// It narrows to its icons (R6.3) by itself when the window is narrow, or by its (<) button on the
// split line (Main.qml), as musikata.narrow decides: the app's icon, each view's icon (Needs
// attention's count a small badge on it), each playlist's, + and New smart playlist…, and the
// root's card as its folder with its dot, every name and count in a tooltip. While a playlist's
// name is edited it stays open. When it is short, the root's card takes one line, its second in
// its tooltip. While a scan reads files (R2.3) the card has a thin bar under its text, or under
// its folder when narrowed, and its tooltip says the rate and the time left (musikata.scanprogress).
Rectangle {
    id: side
    required property var library
    property var playlists: null      // what changes them (musikata.playlists)
    property var dragging: null       // drag and drop (musikata.dragging): songs dropped on one
    property var smart: null          // New smart playlist… (musikata.smart, R8.9)
    property var sync: null           // the card's sync icon, once the library is paired (musikata.sync, R20.7)
    property var bar: null            // the window's title bar (musikata.titlebar, R6.4)
    property real topRoom: 0          // the room the system's buttons take above it (macOS)
    readonly property bool collapsed: side.library.narrow.collapsed  // narrowed to its icons
    readonly property real logoMiddle: logo.y + logo.height / 2  // the (<) button's level
    width: side.library.narrow.sideWidth
    color: Theme.side
    // a playlist's name edited holds it open (R8.3)
    Binding { target: side.library.narrow; property: "holdOpen"; value: side.playlists !== null && side.playlists.editing >= 0 }

    signal openSync()                 // the card's sync icon clicked: Settings › Sync (R20.7)

    Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.border }

    WindowDrag {  // the logo's row moves the window (R6.4)
        objectName: "sideDrag"
        width: side.width
        height: sideScroll.y
        bar: side.bar
    }

    Rectangle {
        id: logo
        objectName: "sideLogo"
        x: side.collapsed ? (side.width - width) / 2 : 18
        y: 16 + side.topRoom
        width: 30
        height: 30
        radius: 9
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Theme.icon[0] }
            GradientStop { position: 0.55; color: Theme.icon[1] }
            GradientStop { position: 1; color: Theme.icon[2] }
        }
        Repeater {
            model: [6, 12, 17, 10, 14, 7]
            Rectangle {
                required property int index
                required property int modelData
                x: 5.5 + index * 3.6
                y: 15 - modelData / 2
                width: 2
                height: modelData
                radius: 1
                color: "#ffffff"
            }
        }
    }
    Text {
        x: 58
        y: logo.y
        height: logo.height
        visible: !side.collapsed
        verticalAlignment: Text.AlignVCenter
        text: "MusiKata"
        color: Theme.text
        font { family: Theme.sans; pixelSize: 16; weight: Font.Bold }
    }

    Flickable {  // the library and the playlists, scrolled when the window is short (R18.3)
        id: sideScroll
        objectName: "sideScroll"
        SmoothWheel { }  // R6.13
        y: 56 + side.topRoom
        width: side.width
        height: Math.max(0, card.y - 10 - y)
        contentHeight: side.collapsed ? newSmart.y + newSmart.height + 4 : playlistsList.y + playlistsList.height
        interactive: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        ScrollBar.vertical: ScrollBar { }

        Text {
            x: 22
            y: 10
            visible: !side.collapsed
            text: "LIBRARY"
            color: Theme.faint
            font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4 }
        }
        Repeater {
            model: [["albums", qsTr("Albums"), "album"], ["artists", qsTr("Artists"), "artist"],
                    ["songs", qsTr("Songs"), "song"], ["genres", qsTr("Genres"), "genre"],
                    ["folders", qsTr("Folders"), "folder"], ["attention", qsTr("Needs attention"), "attention"]]
            SideItem {
                required property int index
                required property var modelData
                objectName: "side-" + modelData[0]
                y: 34 + index * 36
                width: side.width
                label: modelData[1]
                icon: modelData[2]
                collapsed: side.collapsed
                active: side.library.section === modelData[0]
                badge: modelData[0] === "attention" ? side.library.attentionCount : ""
                badgeTip: modelData[0] === "attention" ? side.library.attentionTip : ""
                onClicked: side.library.show(modelData[0])
            }
        }

        Rectangle {  // narrowed: a line where the Playlists heading is
            x: 16
            width: side.width - 32
            anchors.verticalCenter: playlistsTitle.verticalCenter
            height: 1
            visible: side.collapsed
            color: Theme.border
        }
        Text {
            id: playlistsTitle
            x: 22
            y: 34 + 6 * 36 + 18
            visible: !side.collapsed
            text: qsTr("PLAYLISTS")
            color: Theme.faint
            font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4 }
        }
        Item {  // + (R8.3): New playlist, its name selected for editing
            id: newPlaylist
            objectName: "newPlaylist"
            // beside the heading; narrowed, under the playlists, before New smart playlist…
            x: side.collapsed ? (side.width - width) / 2 : side.width - 22 - width + 6
            y: side.collapsed ? playlistsList.y + playlistsList.height + 8 : playlistsTitle.y + (playlistsTitle.height - height) / 2
            width: side.collapsed ? 32 : 24
            height: side.collapsed ? 32 : 24
            readonly property string later: side.playlists !== null ? side.playlists.editNote : ""
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("New playlist")
            Accessible.description: later
            opacity: later === "" ? 1 : 0.45
            HoverHandler { id: plusHover; cursorShape: newPlaylist.later === "" ? Qt.PointingHandCursor : Qt.ArrowCursor }
            TapHandler { enabled: newPlaylist.later === ""; onTapped: if (side.playlists) side.playlists.create() }
            Ring { reachable: newPlaylist.later === ""; onActivated: if (side.playlists) side.playlists.create() }
            Rectangle { anchors.fill: parent; radius: 6; color: Theme.hover; visible: plusHover.hovered && newPlaylist.later === "" }
            Icon { anchors.centerIn: parent; name: "plus"; size: side.collapsed ? 17 : 15; color: Theme.muted }
            ToolTip.visible: plusHover.hovered
            ToolTip.text: later || Theme.keyed(qsTr("New playlist"), "newPlaylist")
            ToolTip.delay: 400
        }
        Item {  // New smart playlist… (R8.9): its dialog, the rule chosen there
            id: newSmart
            objectName: "newSmartPlaylist"
            x: side.collapsed ? (side.width - width) / 2 : side.width - 22 - width + 6 - 28
            y: side.collapsed ? newPlaylist.y + newPlaylist.height + 4 : playlistsTitle.y + (playlistsTitle.height - height) / 2
            width: side.collapsed ? 32 : 24
            height: side.collapsed ? 32 : 24
            readonly property string later: side.playlists !== null ? side.playlists.editNote : ""
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("New smart playlist…")
            Accessible.description: later
            opacity: later === "" ? 1 : 0.45
            HoverHandler { id: smartHover; cursorShape: newSmart.later === "" ? Qt.PointingHandCursor : Qt.ArrowCursor }
            TapHandler { enabled: newSmart.later === ""; onTapped: if (side.smart) side.smart.openNew() }
            Ring { reachable: newSmart.later === ""; onActivated: if (side.smart) side.smart.openNew() }
            Rectangle { anchors.fill: parent; radius: 6; color: Theme.hover; visible: smartHover.hovered && newSmart.later === "" }
            Icon { anchors.centerIn: parent; name: "wand"; size: side.collapsed ? 17 : 15; color: Theme.muted }
            ToolTip.visible: smartHover.hovered
            ToolTip.text: newSmart.later || qsTr("New smart playlist…")
            ToolTip.delay: 400
        }
        ListView {
            id: playlistsList
            objectName: "sidePlaylists"
            y: playlistsTitle.y + playlistsTitle.height + 10
            width: side.width
            height: contentHeight  // all of them: the sidebar scrolls (sideScroll)
            interactive: false
            spacing: 4
            model: side.library.playlists
            delegate: PlaylistItem {
                id: entry
                required property int playlistId
                objectName: "side-playlist"
                width: playlistsList.width
                collapsed: side.collapsed
                z: entry.targeted ? 2 : 0  // its card and label over the playlists after it
                active: side.library.view === "playlist" && side.library.playlistPage.id === playlistId
                editing: side.playlists !== null && side.playlists.editing === playlistId
                targeted: side.dragging !== null && side.dragging.target === "playlist:" + playlistId
                refused: entry.targeted && side.dragging.refused
                dropText: entry.targeted ? side.dragging.targetText : ""
                card: entry.targeted && side.dragging.held ? side.dragging.card : null
                onClicked: side.library.openPlaylist(playlistId)
                onMenu: (byKey) => playlistMenu.openFor(playlistId, byKey ? entry : null)
                onRenamed: (text) => side.playlists.rename(playlistId, text)
                onCancelled: side.playlists.cancelRename()
                DropArea {  // songs dragged onto it are added at its end; a file manager's files too (R8.5)
                    objectName: "playlistDrop"
                    anchors.fill: parent
                    enabled: side.dragging !== null
                    onEntered: (drag) => drag.accepted = side.dragging.enter("playlist", entry.playlistId, drag.getDataAsString(side.dragging.mime), drag.urls)
                    onExited: side.dragging.leave("playlist", entry.playlistId)
                    onDropped: (drop) => { if (side.dragging.drop("playlist", entry.playlistId, drop.getDataAsString(side.dragging.mime), drop.urls)) drop.accept(Qt.CopyAction) }
                }
            }
        }
    }
    RaisedMenu {  // a playlist's right-click menu (R8.4)
        id: playlistMenu
        property int playlist: -1
        function openFor(id, at) {  // at the pointer, or under the playlist (the keys, R18.2)
            playlistMenu.playlist = id
            if (at)
                playlistMenu.popup(at, 24, at.height)
            else
                playlistMenu.popup()
        }
        RaisedItem {
            objectName: "renamePlaylist"
            text: qsTr("Rename")
            later: side.playlists !== null ? side.playlists.editNote : ""
            onChosen: side.playlists.startRename(playlistMenu.playlist)
        }
        RaisedItem {
            objectName: "duplicatePlaylist"
            text: qsTr("Duplicate")
            later: side.playlists !== null ? side.playlists.editNote : ""
            onChosen: side.playlists.duplicate(playlistMenu.playlist)
        }
        RaisedItem {
            objectName: "deletePlaylist"
            text: qsTr("Delete")
            later: side.playlists !== null ? side.playlists.editNote : ""
            onChosen: side.playlists.askDelete(playlistMenu.playlist)
        }
    }

    Rectangle {
        id: card
        objectName: "rootCard"
        readonly property bool missing: side.library.dot === "missing"
        // one line, its second in its tooltip, while the sidebar is short (musikata.narrow)
        readonly property bool oneLine: side.collapsed || side.library.narrow.cardLines(side.height) === 1
        x: 12
        width: side.width - 24
        height: side.collapsed ? width : card.oneLine ? 40 : 62
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 14
        radius: 10
        color: card.missing ? Theme.errSoft : Theme.surface
        border.color: card.missing ? Qt.rgba(Theme.err.r, Theme.err.g, Theme.err.b, 0.5) : Theme.border
        Accessible.role: Accessible.StaticText
        Accessible.name: side.library.root + ", " + side.library.line
        Accessible.description: side.library.dotTip
        // what it has no room for: its path and line narrowed, its line on one line, and a scan's
        // rate and time left at any size (scanprogress.card_tip)
        readonly property string tip: side.library.cardTip(side.collapsed, card.oneLine, side.library.line,
                                                           side.library.progress.detail)
        HoverHandler { id: cardHover }
        ToolTip.visible: cardHover.hovered && !dotHover.hovered && card.tip !== ""
        ToolTip.text: card.tip
        ToolTip.delay: 400

        Icon {
            objectName: "rootFolder"
            x: side.collapsed ? (card.width - size) / 2 : 12
            y: side.collapsed ? (card.height - size) / 2 : 12
            size: 16
            name: "folder"
            color: card.missing ? Theme.err : Theme.accentHi
        }
        Text {
            objectName: "rootPath"
            x: 36
            y: 8
            width: card.width - 36 - (syncIcon.visible ? 52 : 28)
            height: 24
            visible: !side.collapsed
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideMiddle
            text: side.library.root
            color: Theme.text
            font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
        }
        // the dot (R2.1.1): green when up to date, turning while a scan runs, amber when something
        // couldn't be read, red when the root isn't there (R2.10); its tooltip says which
        Item {
            id: dot
            objectName: "rootDot"
            x: side.collapsed ? card.width - 16 : card.width - 24
            y: side.collapsed ? 0 : 12
            width: 16
            height: 16
            Rectangle {
                anchors.centerIn: parent
                width: 8
                height: 8
                radius: 4
                visible: side.library.dot !== "scanning"
                color: side.library.dot === "missing" ? Theme.err
                     : side.library.dot === "warn" ? Theme.warn : Theme.ok
            }
            Rectangle {  // a ring with a gap, turning
                id: ring
                anchors.centerIn: parent
                width: 10
                height: 10
                radius: 5
                color: "transparent"
                border.width: 2
                border.color: Theme.accent
                visible: side.library.dot === "scanning"
                Rectangle { x: 6; y: -1; width: 5; height: 5; color: card.color }
                RotationAnimator on rotation {
                    running: ring.visible
                    from: 0
                    to: 360
                    duration: 900
                    loops: Animation.Infinite
                }
            }
            HoverHandler { id: dotHover }
            ToolTip.visible: dotHover.hovered && side.library.dotTip !== ""
            ToolTip.text: side.library.dotTip
            ToolTip.delay: 300
        }
        // the sync icon (R2.1.1, R20.7, L39-sync-card): left of the dot once the library is paired,
        // its tooltip the state; a click opens Settings › Sync
        Item {
            id: syncIcon
            objectName: "rootSync"
            readonly property var look: side.sync !== null ? side.sync.cardShown : ({ shown: false })
            visible: look.shown === true && !side.collapsed
            x: card.width - 50
            y: 12
            width: 16
            height: 16
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Sync")
            Accessible.description: syncIcon.look.tip || ""
            Icon {
                anchors.centerIn: parent
                name: "sync"
                size: 15
                color: syncIcon.look.tone === "warn" ? Theme.warn : syncIcon.look.tone === "faint" ? Theme.faint : Theme.muted
            }
            HoverHandler { id: syncHover; cursorShape: Qt.PointingHandCursor }
            TapHandler { onTapped: side.openSync() }
            ToolTip.visible: syncHover.hovered && (syncIcon.look.tip || "") !== ""
            ToolTip.text: syncIcon.look.tip || ""
            ToolTip.delay: 300
            ToolTip {  // a tour's L39: the tooltip as the pointer on the icon shows it (`pinned`)
                objectName: "rootSyncPinned"
                visible: syncIcon.visible && syncIcon.look.pinned === true && !syncHover.hovered
                text: syncIcon.look.tip || ""
            }
        }
        Rectangle {  // the green line along its bottom edge while songs move, as far as they have got (R20.7, R20.18)
            objectName: "rootSyncLine"
            visible: syncIcon.visible && syncIcon.look.moving === true
            x: 1
            y: card.height - 4
            width: Math.max(6, (card.width - 2) * (syncIcon.look.progress || 0))
            height: 3
            color: Theme.progress
        }
        Text {
            objectName: "rootLine"
            x: 12
            y: 34
            width: card.width - 24
            height: 18
            visible: !card.oneLine
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
            text: side.library.line
            color: card.missing ? Theme.err : Theme.muted
            font { family: Theme.sans; pixelSize: 11; weight: card.missing ? Font.DemiBold : Font.Normal }
        }
        // the scan's progress (R2.3): under the card's text, or under its folder when narrowed; a
        // stripe moving along it while the walk still counts the files, then filling as they're read
        ProgressBar {
            id: scanBar
            objectName: "rootProgress"
            readonly property bool counting: side.library.progress.bar === "counting"
            x: side.collapsed ? (card.width - width) / 2 : 12
            y: side.collapsed ? (card.height + 16) / 2 + 4 : card.height - 8
            width: side.collapsed ? 20 : card.width - 24
            height: 3
            visible: side.library.progress.bar !== ""
            from: 0
            to: scanBar.counting ? 0 : 1  // no end while counting: busy, as screen readers take it
            value: side.library.progress.value
            indeterminate: scanBar.counting
            Accessible.name: side.library.line
            Accessible.description: card.tip
            background: Rectangle { radius: 1.5; color: Theme.border }
            contentItem: Item {
                clip: true
                Rectangle {
                    width: scanBar.counting ? 0 : parent.width * scanBar.value
                    height: parent.height
                    radius: 1.5
                    color: Theme.accent
                }
                Rectangle {
                    id: stripe
                    width: parent.width * 0.4
                    height: parent.height
                    radius: 1.5
                    color: Theme.accent
                    visible: scanBar.counting
                    XAnimator on x {
                        running: scanBar.visible && scanBar.counting
                        from: -stripe.width
                        to: scanBar.width
                        duration: 1200
                        loops: Animation.Infinite
                    }
                }
            }
        }
    }
}
