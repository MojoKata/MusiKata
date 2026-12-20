import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import "."

// The main window (R6.1): the sidebar, narrowed to its icons by its (<) button on the split line or
// when the window is narrow (R6.3), and the open view or page (R2.6), as the library says, either
// under its header (R6.4); `/` opens the header's search (R2.7, R6.9). Over the view, the banner of
// a root or linked folder that isn't there (R2.10, X02-root-unavailable), with Try again and Choose
// another folder… (the platform's folder dialog), and the question of songs gone (R2.10.1). The
// title names a root given for this run only (R2.1.2). The now-playing bar (R6.5) runs along the
// bottom, and Up next (R7.2) opens over the view's right side above it. Space plays and pauses,
// Ctrl+→ and Ctrl+← (⌘ on macOS) go to the next song and the one before, and ← and → seek 5 seconds
// (R6.9, R7.4), unless what has the focus uses them: a text box, the Folders view's grid, the
// volume. ⋮ › Change history docks its panel on the right (R4.9), Ctrl+Z (⌘Z) undoes the most
// recent save unless a text box takes it, and the message that follows a save or an undo, with its
// Undo, shows at the foot of the view (R6.7). Edit tags (R4.2) docks its panel in the same place,
// under Change history while that is open; Ctrl+E (⌘E) opens it on the open view's selection, and
// the views open it from their buttons, selection bars and right-click menus. The Problems panel
// (R2.8.1) docks in the same place, one of the two at a time, from a song's mark, Problems in its
// right-click menu, Ctrl+I (⌘I) and F4, on the open view's selection, which close it again too. A bulk tool of its ⋯
// menu (R4.5) opens its dialog over the whole window, as Album art (R5.2) does from an album's page,
// the panel's cover or an image dropped on an album's cover (R5.4). While a modal dialog is open over
// the window (`modal`: a bulk tool's, Album art's), the window's shortcuts don't act on what is
// behind it, nor does a click reach it. A genre's Rename… and Merge into… (R9.4) open the same
// dialog as a bulk tool, over the whole window, as Needs attention's Merge of an artist's or an
// album's names does (R2.8). Needs attention's Review… of a song's copies opens its dialog over the
// whole window (R2.12), and moving copies to the trash asks first, over it (R2.11). Fix encoding…
// (R4.10), from Needs attention or the Edit tags panel's ⋯ menu, opens its dialog over the whole
// window too, as Infer from path (R3) does from Folders, an album's page, the selection bars, the
// right-click menus, the panel's ⋯ menu and Needs attention, and Look up tags (R16.5) from an
// album's page, the panel's ⋯ menu and Needs attention's album entries. A star clicked
// in a list's row or the bar sets that song's rating, Ctrl+1 to Ctrl+5 (⌘ on macOS) the
// selection's, and Ctrl+Backspace (⌘⌫) clears it, unless a text box has the focus (R10.2). A playlist of the sidebar opens its page (R8.2, P01-playlist-drag); Delete
// playlist asks first, over the window (R8.4, R6.8); Find (R8.7) and Export… (R8.8) open their
// dialogs over the whole window, as New smart playlist… and Edit rule (R8.9) do. Songs, albums,
// artists, genres, folders and a playlist's entries are dragged from every view (R6.10) onto a
// playlist in the sidebar, within a playlist's page, onto Up next or the queue button, and out of
// MusiKata as their files; the drag's picture is a card kept off the window (DragCard), and files
// from another app dropped anywhere else are brought into the library (R12.5). Organize files (R12)
// opens its dialog over the whole window, from the header's ⋮ menu in Folders and on an album's
// page, the selection bars and the right-click menus, and for files dropped from outside. Move to
// trash (R2.11), from the right-click menus, an album's ⋯ menu, Folders' ⋮ menu and Delete in the
// library views, asks first over the window; Ignore this folder (R2.11.1) doesn't.
// The Equalizer panel (R19.2) floats over the view above the bar, opened from Now Playing's Equalizer
// button or ⋮ › Equalizer…; while it is open `/` and Ctrl+E don't act on the view under it, and its
// Delete asks first over the window (R6.8).
// Now Playing (R11.4) opens from the bar's Now Playing button or its cover over everything above the
// bar, the sidebar and the header included; while it is open, the shortcuts of the view under it
// (`/`, Ctrl+E) don't act on it, and Esc closes it (R11.4.4). With its 3D analyzer, its controls
// rest (R11.4.2, N11): the now-playing bar slides down out of the window and back as they fade
// (NowPlayingView's `reveal`), Now Playing's foot following it, the window's buttons fade with
// them, and the song's progress shows as a thin gradient line along the window's foot while the
// bar is away; the window's buttons under the pointer, the Equalizer panel and Up next keep them
// shown, as the bar does (NowPlayingBar's `holding`). An album's page and Folders' Cards are
// tinted with their covers' colors (R6.2.2, `tints`). The mini player (R15) is a mode of this one
// window (A1.8): its content (MiniPlayer.qml) is shown in place of the full-size content, from the
// bar's pop-out button, ⋮ › Mini-player mode, F6 and Ctrl+Shift+M, and back from its menu and the
// same keys; Ctrl+F6 steps through full size and its layouts (musikata.miniplayer). Python sets the
// window's flags, limits and place for each mode, its flags through `takeFlags`.
// Ctrl++ (Ctrl+=), Ctrl+− and Ctrl+0 (⌘ on macOS) step Settings' Text size and set it back to
// 100 % (R13.8, R18.3, ZoomKeys), saying the size in the message at the view's foot.
// F1 opens the Keyboard shortcuts sheet over the whole window (R6.9, X08), as ⋮ › Keyboard shortcuts
// does; F3 and Ctrl+F search as `/` does, F2 opens Edit tags as Ctrl+E does, F5 rescans the library,
// Ctrl+L shows the song playing in its list (Library.showPlaying), Ctrl+N makes a new playlist, F11
// (Ctrl+Cmd+F on macOS) fills the screen and Ctrl+M minimizes the window (musikata.titlebar); none
// of the library's keys acts behind a dialog (`modal`).
// Back and Forward (R6.11, musikata.navigation) go through the window's one history of the places
// opened in it: Alt+Left and Alt+Right (and Cmd+[ and Cmd+] on macOS) unless a text box has the
// focus, the keyboard's own Back and Forward keys, the mouse's buttons and the trackpad's swipe (Python's filter on the window), none of
// them behind a dialog or in the mini player; each view keeps its scroll and current row for it
// (KeepPlace).
// Settings (R13.1) opens over the whole window from Ctrl+, (⌘, on macOS) and ⋮ › Settings…; its
// Library › Change… opens the folder dialog Choose another folder… opens. The theme shown is
// Settings' (R6.2: `settings.dark`), in both of the window's modes. ⋮ › Check for updates…
// (R1.9), and the weekly check at start when it finds a newer release, open the update's dialog
// over the whole window.
// On Linux and Windows the window draws its own header (R6.4, musikata.titlebar): frameless, its
// header's empty space and the sidebar's top move it, and its buttons (minimize, maximize, close)
// sit at its top right corner, over the docked panel and Now Playing as L03 and N03 draw them, and
// under a dialog's and the Equalizer panel's scrim as T01 and N05 do; on macOS the system's buttons
// sit over the sidebar's top, which leaves them room. Full size's pin (R15.2, #159) leads that row
// at the top right on every platform, on macOS alone.
Window {
    id: win
    required property var library
    required property var player
    required property var history
    required property var edit
    required property var ratings
    required property var art
    required property var genres
    required property var attention
    required property var problems  // the Problems panel (musikata.problems, R2.8.1)
    required property var syncPanel  // a sync problem's panel (musikata.syncpanel, R20.23)
    required property var names
    required property var copies
    required property var encodings
    required property var infer
    required property var playlists
    required property var dragging
    required property var smart
    required property var organize
    required property var removing
    required property var waveforms
    required property var nowPlaying
    required property var tints
    required property var playingCovers  // the cover of what's playing in the lists (R2.6.1)
    required property var lyrics
    required property var mini
    required property var equalizer
    required property var appLog
    required property var settings
    required property var coversOnline
    required property var tagsOnline
    required property var identify
    required property var findLyrics
    required property var albumLyrics
    required property var updates
    required property var about  // ⋮ › About MusiKata and Quit MusiKata (musikata.about, R6.6)
    required property var shortcuts  // the Keyboard shortcuts sheet (musikata.shortcuts, R6.9)
    required property var navigation  // Back and Forward, the window's history (musikata.navigation, R6.11)
    required property var input  // whether the keyboard is the input in use (musikata.lastinput)
    property var titleBar: null  // the window's own header and buttons (musikata.titlebar, R6.4)
    property var zoom: null  // the interface's scale and the zoom keys' (musikata.scaling, R18.3)
    width: 1280
    height: 800
    title: win.library.windowTitle
    // see-through where the mini player's card leaves its margin for its shadow (R15.2); full
    // size, its content's ground fills it
    color: "transparent"
    // a modal dialog is open over the window, or the window is the mini player: its shortcuts are
    // the dialog's or the mini player's, not the views'
    readonly property bool modal: win.mini.opened || win.edit.tool.opened || win.art.opened || win.genres.opened
                                  || (win.settings.sync !== null && win.settings.sync.dialogOpen)
                                  || win.names.opened || win.copies.opened
                                  || win.copies.question.title !== undefined
                                  || win.encodings.opened || win.infer.opened
                                  || win.playlists.opened || win.smart.opened
                                  || win.organize.opened
                                  || win.removing.question.title !== undefined
                                  || win.lyrics.editing
                                  || win.player.sleepTimer.sheet.title !== undefined
                                  || win.settings.opened || win.coversOnline.opened
                                  || win.tagsOnline.opened || win.identify.opened
                                  || win.findLyrics.opened || win.albumLyrics.opened
                                  || win.updates.opened || win.about.opened
                                  || win.shortcuts.opened

    Binding { target: Theme; property: "dark"; value: win.settings.dark }  // R6.2, R13.8
    Binding { target: Theme; property: "palette"; value: win.settings.palette }  // R6.2.3
    Binding { target: Theme; property: "keys"; value: win.input }  // R18.2: the keys, the rings
    Binding { target: Theme; property: "keyboard"; value: win.input.keyboard }
    Binding { target: Theme; property: "tabbed"; value: win.input.tabbed }  // R11.4.2, R15.4
    Binding { target: Theme; property: "zoom"; value: win.zoom !== null ? win.zoom.scale : 1 }  // R18.3
    Binding { target: Theme; property: "menuKeys"; value: win.shortcuts.menuKeys }  // R6.6
    Binding { target: Theme; property: "tipKeys"; value: win.shortcuts.tipKeys }  // R6.12
    Binding { target: Theme; property: "wheel"; value: win.settings.scrolling }  // R6.13
    Binding { target: Theme; property: "openOnDoubleClick"; value: win.settings.openOnDoubleClick }  // R6.12.2
    Connections {  // Settings › Library › Change… (R2.1)
        target: win.settings
        function onPickRoot() { pick.open() }
    }
    Rectangle {  // the full-size window's content: hidden while the window is the mini player (R15.1)
        id: fullSize
        objectName: "fullSize"
        anchors.fill: parent
        color: Theme.bg
        visible: !win.mini.opened
        CoverBars {  // the spectrum's bars over the cover of what's playing in the lists (R2.6.1)
            id: lentBars
            player: win.player
            tints: win.tints
            look: win.playingCovers
            covered: win.nowPlaying.opened  // Now Playing over the lists: drawn by none
        }
        DropArea {  // files from another app dropped anywhere else (R6.10): into the library (R12.5)
            objectName: "windowDrop"
            anchors.fill: parent
            enabled: !win.modal
            onEntered: (drag) => drag.accepted = win.dragging.enter("window", -1, drag.getDataAsString(win.dragging.mime), drag.urls)
            onExited: win.dragging.leave("window", -1)
            onDropped: (drop) => { if (win.dragging.drop("window", -1, drop.getDataAsString(win.dragging.mime), drop.urls)) drop.accept(Qt.CopyAction) }
        }
        DragCard {  // the drag's picture (musikata.dragging grabs it), off the window
            id: dragCard
            objectName: "dragCard"
            x: -width - 40
            Accessible.ignored: true  // a picture for the platform's drag, never seen in the window
            card: win.dragging.card
            Component.onCompleted: win.dragging.setCard(dragCard)
        }
        Rectangle {  // an album's page tinted with its cover's color, behind its header (R6.2.2, L02)
            id: albumTint
            objectName: "albumTint"
            readonly property string tint: win.library.view === "album"
                                           ? (win.tints.revision, win.tints.of(win.library.album.cover)) : ""
            readonly property color shade: tint !== "" ? tint : Theme.bg
            anchors { left: sidebar.right; right: dock.left; top: parent.top }
            height: 380
            visible: tint !== ""
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(albumTint.shade.r, albumTint.shade.g, albumTint.shade.b, 0.75) }
                GradientStop { position: 1; color: "transparent" }
            }
        }
        Sidebar {
            enabled: !win.modal  // nothing behind a dialog takes a click
            id: sidebar
            anchors { left: parent.left; top: parent.top; bottom: bar.top }
            library: win.library
            playlists: win.playlists
            dragging: win.dragging
            smart: win.smart
            sync: win.settings.sync  // the card's sync icon (R20.7)
            onOpenSync: { win.settings.choose("sync"); win.settings.open() }
            bar: win.titleBar
            topRoom: win.titleBar !== null ? win.titleBar.systemTop : 0
        }
        ViewHeader {
            enabled: !win.modal  // nothing behind a dialog takes a click
            id: header
            objectName: "header"
            anchors { left: sidebar.right; right: dock.left; top: parent.top }
            visible: win.library.searchable
            library: win.library
            history: win.history
            organize: win.organize
            removing: win.removing
            mini: win.mini
            equalizer: win.equalizer
            sleep: win.player.sleepTimer
            appLog: win.appLog
            settings: win.settings
            updates: win.updates
            about: win.about
            shortcuts: win.shortcuts
            bar: win.titleBar
            // the window's buttons' corner, while the header reaches the window's right edge
            endRoom: windowButtons.visible && dock.width === 0
                     ? windowButtons.width + windowButtons.anchors.rightMargin + 14 - 24 : 0
        }
        Rectangle {  // the sidebar's (<) on the split line, level with the title; (>) once narrowed (R6.3)
            id: sideFold
            objectName: "sideFold"
            readonly property bool collapsed: win.library.narrow.collapsed
            enabled: !win.modal  // nothing behind a dialog takes a click
            x: sidebar.width - width / 2
            y: sidebar.logoMiddle - height / 2
            width: 22
            height: 22
            radius: 11
            color: foldHover.hovered ? Theme.raised : Theme.side
            border.color: Theme.borderStrong
            Accessible.role: Accessible.Button
            Accessible.name: sideFold.collapsed ? qsTr("Expand sidebar") : qsTr("Collapse sidebar")
            HoverHandler { id: foldHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: foldHover.hovered
            ToolTip.text: sideFold.collapsed ? qsTr("Expand sidebar") : qsTr("Collapse sidebar")
            ToolTip.delay: 400
            TapHandler { onTapped: win.library.narrow.press() }
            Ring { onActivated: win.library.narrow.press() }
            Icon {
                anchors.centerIn: parent
                name: "chevLeft"
                rotation: sideFold.collapsed ? 180 : 0
                size: 14
                color: foldHover.hovered ? Theme.text : Theme.muted
            }
        }
        Item {  // the panel docked on the right: Change history over Edit tags or Problems
            enabled: !win.modal  // nothing behind a dialog takes a click
            id: dock
            anchors { right: parent.right; top: parent.top; bottom: bar.top }
            width: win.history.opened || win.edit.opened || win.problems.opened || win.syncPanel.opened ? Math.min(380, Math.max(320, win.contentItem.width * 0.3)) : 0
            EditTagsPanel {
                objectName: "editPanel"
                anchors.fill: parent
                visible: win.edit.opened && !win.history.opened
                focus: visible
                edit: win.edit
                art: win.art
                writeNote: win.library.writeNote
                topRoom: win.titleBar !== null && windowButtons.shown ? win.titleBar.room : 0
            }
            ProblemsPanel {  // one of it and Edit tags at a time (R2.8.1)
                objectName: "problemsPanel"
                previews: win.player.previewPlayers  // R7.11
                anchors.fill: parent
                visible: win.problems.opened && !win.edit.opened && !win.history.opened
                focus: visible
                problems: win.problems
                writeNote: win.library.writeNote
                topRoom: win.titleBar !== null && windowButtons.shown ? win.titleBar.room : 0
            }
            SyncPanel {  // a sync problem's (R20.23), one of the three at a time
                objectName: "syncPanel"
                previews: win.player.previewPlayers  // R7.11
                anchors.fill: parent
                visible: win.syncPanel.opened && !win.problems.opened && !win.edit.opened && !win.history.opened
                focus: visible
                sync: win.syncPanel
                writeNote: win.library.writeNote
                topRoom: win.titleBar !== null && windowButtons.shown ? win.titleBar.room : 0
            }
            ChangeHistoryPanel {
                objectName: "historyPanel"
                anchors.fill: parent
                visible: win.history.opened
                history: win.history
                topRoom: win.titleBar !== null && windowButtons.shown ? win.titleBar.room : 0
            }
        }
        Column {
            enabled: !win.modal  // nothing behind a dialog takes a click
            id: banners
            anchors {
                left: sidebar.right; right: dock.left; leftMargin: 28; rightMargin: 28
                top: win.library.searchable ? header.bottom : parent.top
                topMargin: banners.height > 0 ? 8 : 0
            }
            spacing: 8
            Banner {
                objectName: "rootBanner"
                width: banners.width
                visible: win.library.banner.title !== undefined
                tone: "err"
                title: win.library.banner.title || ""
                detail: win.library.banner.detail || ""
                Btn {
                    objectName: "tryAgain"
                    label: qsTr("Try again")
                    icon: "refresh"
                    height: 34
                    onClicked: win.library.retry()
                }
                Btn {
                    objectName: "chooseAnother"
                    label: qsTr("Choose another folder…")
                    icon: "folder"
                    quiet: true
                    height: 34
                    visible: win.library.banner.choose === true
                    onClicked: pick.open()
                }
            }
            Banner {
                objectName: "question"
                width: banners.width
                visible: win.library.question.text !== undefined
                tone: "warn"
                title: win.library.question.text || ""
                Btn {
                    objectName: "keepMissing"
                    label: win.library.question.keep || ""
                    height: 34
                    onClicked: win.library.keepMissing()
                }
                Btn {
                    objectName: "removeMissing"
                    label: win.library.question.remove || ""
                    height: 34
                    onClicked: win.library.removeMissing()
                }
            }
        }
        FolderDialog {
            id: pick
            title: qsTr("Choose your music folder")
            onAccepted: win.library.chooseRoot(selectedFolder.toString())
        }
        Shortcut {  // search (R2.7, R6.9): /, F3 and Ctrl+F (⌘F on macOS)
            objectName: "searchKey"
            sequences: ["/", "F3", "Ctrl+F"]
            enabled: win.library.searchable && !win.modal && !win.nowPlaying.opened && !win.equalizer.opened
            onActivated: header.openSearch()
        }
        Loader {
            enabled: !win.modal  // nothing behind a dialog takes a click
            id: view
            objectName: "view"
            anchors {
                left: sidebar.right; right: dock.left; bottom: bar.top
                top: banners.bottom
                topMargin: banners.height > 0 ? 12 : 0
            }
            sourceComponent: ({
                albums: albums, album: album, artists: artists, artist: artist, songs: songs,
                genres: genreList, genre: genre, folders: folders, attention: needs,
                playlist: playlist
            })[win.library.view]
        }
        Component { id: albums; AlbumsView { coverBars: lentBars; navigation: win.navigation; library: win.library; player: win.player; art: win.art; dragging: win.dragging; playlists: win.playlists } }
        Component { id: album; AlbumPage { problems: win.problems; coverBars: lentBars; navigation: win.navigation; tints: win.tints; library: win.library; player: win.player; edit: win.edit; ratings: win.ratings; art: win.art; infer: win.infer; lookup: win.tagsOnline; playlists: win.playlists; dragging: win.dragging; organize: win.organize; removing: win.removing; lyrics: win.albumLyrics } }
        Component { id: artists; ArtistsView { navigation: win.navigation; library: win.library; player: win.player; dragging: win.dragging; playlists: win.playlists } }
        Component { id: artist; ArtistPage { problems: win.problems; coverBars: lentBars; navigation: win.navigation; library: win.library; player: win.player; edit: win.edit; ratings: win.ratings; art: win.art; playlists: win.playlists; dragging: win.dragging; removing: win.removing } }
        Component { id: genreList; GenresView { navigation: win.navigation; library: win.library; player: win.player; genres: win.genres; dragging: win.dragging; playlists: win.playlists } }
        Component { id: genre; GenrePage { problems: win.problems; coverBars: lentBars; navigation: win.navigation; library: win.library; player: win.player; edit: win.edit; ratings: win.ratings; art: win.art; genres: win.genres; playlists: win.playlists; dragging: win.dragging; removing: win.removing } }
        Component { id: songs; SongsView { problems: win.problems; navigation: win.navigation; library: win.library; player: win.player; edit: win.edit; ratings: win.ratings; infer: win.infer; playlists: win.playlists; dragging: win.dragging; organize: win.organize; removing: win.removing } }
        Component { id: needs; AttentionView { navigation: win.navigation; library: win.library; attention: win.attention; player: win.player; removing: win.removing; problems: win.problems; edit: win.edit; infer: win.infer; art: win.art; organize: win.organize; playlists: win.playlists } }
        Component { id: folders; FoldersView { problems: win.problems; coverBars: lentBars; navigation: win.navigation; objectName: "foldersView"; tints: win.tints; library: win.library; player: win.player; edit: win.edit; ratings: win.ratings; art: win.art; infer: win.infer; playlists: win.playlists; dragging: win.dragging; organize: win.organize; attention: win.attention; removing: win.removing } }
        Component { id: playlist; PlaylistPage { coverBars: lentBars; navigation: win.navigation; objectName: "playlistPage"; library: win.library; player: win.player; edit: win.edit; ratings: win.ratings; infer: win.infer; playlists: win.playlists; dragging: win.dragging; smart: win.smart; removing: win.removing } }

        NowPlayingView {  // over everything above the bar (R11.4)
            id: nowView
            enabled: !win.modal  // nothing behind a dialog takes a click
            objectName: "nowPlaying"
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: bar.top }
            visible: win.nowPlaying.opened
            onVisibleChanged: if (visible) forceActiveFocus()
            now: win.nowPlaying
            slid: -bar.anchors.bottomMargin
            player: win.player
            tints: win.tints
            waveforms: win.waveforms
            ratings: win.ratings
            playlists: win.playlists
            dragging: win.dragging
            lyrics: win.lyrics
            equalizer: win.equalizer
            bar: win.titleBar
        }
        WindowButtons {  // the window's own (R6.4): over the views and Now Playing, under a dialog
            id: windowButtons
            enabled: !win.modal  // nothing behind a dialog takes a click
            objectName: "windowButtons"
            anchors { top: parent.top; right: parent.right; topMargin: 8; rightMargin: 5 }
            bar: win.titleBar
            mini: win.mini  // full size's pin, first in the row on every platform (R15.2, #159)
            opacity: nowView.reveal  // at rest with Now Playing's 3D analyzer (R11.4.2)
            visible: windowButtons.shown && opacity > 0
            HoverHandler { id: buttonsHover }
        }
        // what else keeps Now Playing's controls shown (R11.4.2): the window's buttons under the
        // pointer, and the Equalizer panel or Up next open over it
        readonly property bool nowHeld: buttonsHover.hovered || win.equalizer.opened || win.player.upNextOpen
        onNowHeldChanged: win.nowPlaying.hold(nowHeld)
        EqualizerPanel {  // over the view above the bar, while the music plays (R19.2)
            enabled: !win.modal  // nothing behind a dialog takes a click
            objectName: "equalizer"
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: bar.top }
            eq: win.equalizer
            onClosed: if (win.nowPlaying.opened) nowView.forceActiveFocus()
        }
        MessageBar {
            enabled: !win.modal  // nothing behind a dialog takes a click
            objectName: "message"
            anchors { horizontalCenter: view.horizontalCenter; bottom: bar.top; bottomMargin: 16 }
            maxWidth: view.width - 48
            history: win.history
        }
        NowPlayingBar {
            enabled: !win.modal  // nothing behind a dialog takes a click
            id: bar
            objectName: "nowPlayingBar"
            // slid down out of the window while Now Playing's controls rest (R11.4.2)
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; bottomMargin: -height * (1 - nowView.reveal) }
            visible: nowView.reveal > 0
            player: win.player
            ratings: win.ratings
            dragging: win.dragging
            waveforms: win.waveforms
            now: win.nowPlaying
            mini: win.mini
        }
        Item {  // the song's progress along the window's foot while the bar is away (R11.4.2, N11)
            objectName: "restProgress"
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 3
            opacity: 1 - nowView.reveal
            visible: opacity > 0
            Rectangle { anchors.fill: parent; color: Qt.rgba(0, 0, 0, 0.4) }
            Rectangle {  // played, as the mini player's gradient line
                objectName: "restProgressDone"
                width: parent.width * win.player.progress
                height: parent.height
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: Theme.cyan }
                    GradientStop { position: 0.6; color: Theme.accent }
                    GradientStop { position: 1; color: Theme.pink }
                }
            }
        }
        // the Up next popup (R7.2, #161, N08-up-next), over the views and the bar's edge: centered over
        // the bar's queue button and pointing down to it, kept in the window; a click anywhere
        // outside it closes it, and goes on to what it was on
        Item {
            id: upNextPlace
            readonly property var button: bar.queueButton
            // the queue button's center and top, in this item's parent: worked out again as it
            // opens and as the window changes, the bar's buttons moving with it
            property point at: Qt.point(0, 0)
            function place() { upNextPlace.at = button.mapToItem(upNextPlace.parent, button.width / 2, 0) }
            readonly property real point: 10  // how far the point reaches down from its foot
            visible: win.player.upNextOpen
            anchors.fill: parent
            onVisibleChanged: if (visible) place()
            onWidthChanged: Qt.callLater(place)
            onHeightChanged: Qt.callLater(place)
            TapHandler {  // passive: what was clicked takes the click too
                objectName: "upNextOutside"
                enabled: upNextPlace.visible && !win.modal
                gesturePolicy: TapHandler.DragThreshold
                onTapped: (point) => {
                    const p = point.scenePosition
                    const inside = (item) => {
                        const q = item.mapFromItem(null, p.x, p.y)
                        return q.x >= 0 && q.y >= 0 && q.x <= item.width && q.y <= item.height
                    }
                    if (!inside(upNext) && !inside(upNextPlace.button))
                        win.player.closeUpNext()
                }
            }
            Repeater {  // its shadow, as the mini player's: soft rings a little below it
                model: 6
                Rectangle {
                    required property int index
                    x: upNext.x - index * 2
                    y: upNext.y - index * 2 + 3
                    width: upNext.width + index * 4
                    height: upNext.height + index * 4
                    radius: upNext.radius + index * 2
                    color: "transparent"
                    border.width: 2
                    border.color: Qt.rgba(0, 0, 0, 0.11 - index * 0.016)
                }
            }
            Rectangle {  // the point down to the queue button, its upper half under the popup
                objectName: "upNextPoint"
                width: upNextPlace.point * Math.SQRT2
                height: width
                rotation: 45
                x: upNextPlace.at.x - width / 2
                y: upNext.y + upNext.height - height / 2
                color: Theme.surface
            }
            UpNext {
                id: upNext
                enabled: !win.modal  // nothing behind a dialog takes a click
                objectName: "upNext"
                width: Math.min(420, win.contentItem.width - 32)
                x: Math.max(16, Math.min(parent.width - width - 16, upNextPlace.at.x - width / 2))
                y: 76
                height: Math.max(200, upNextPlace.at.y - 4 - upNextPlace.point - y)
                visible: win.player.upNextOpen
                player: win.player
                dragging: win.dragging
            }
        }
        ToolDialog {
            objectName: "toolOverlay"
            previews: win.player.previewPlayers  // R7.11
            anchors.fill: parent
            tool: win.genres.opened ? win.genres : win.names.opened ? win.names : win.edit.tool  // never two: each is modal
            writeNote: win.library.writeNote
        }
        AlbumArtDialog {
            objectName: "artOverlay"
            anchors.fill: parent
            art: win.art
            writeNote: win.art.shownWritable ? "" : win.library.writeNote  // the tour's: as writable
        }
        FindCoversDialog {  // Needs attention's Find covers online (R16.4.1)
            objectName: "findCoversOverlay"
            anchors.fill: parent
            covers: win.coversOnline
            writeNote: win.coversOnline.shownWritable ? "" : win.library.writeNote  // the tour's: as writable
        }
        LookUpTagsDialog {  // Look up tags (R16.5), from an album's page, the panel, Needs attention
            objectName: "lookUpOverlay"
            previews: win.player.previewPlayers  // R7.11
            anchors.fill: parent
            look: win.tagsOnline
            writeNote: win.tagsOnline.shownWritable ? "" : win.library.writeNote  // the tour's: as writable
        }
        IdentifyDialog {  // Identify by sound (R16.6), from Needs attention and the panel
            objectName: "identifyOverlay"
            previews: win.player.previewPlayers  // R7.11
            anchors.fill: parent
            ident: win.identify
            writeNote: win.identify.shownWritable ? "" : win.library.writeNote  // the tour's: as writable
        }
        FindLyricsDialog {  // Find online… of Now Playing's lyrics (R17.4)
            objectName: "findLyricsOverlay"
            anchors.fill: parent
            find: win.findLyrics
            writeNote: win.findLyrics.shownWritable ? "" : win.library.writeNote  // the tour's: as writable
        }
        AlbumLyricsDialog {  // an album's Find lyrics (R17.4)
            objectName: "albumLyricsOverlay"
            anchors.fill: parent
            find: win.albumLyrics
            writeNote: win.albumLyrics.shownWritable ? "" : win.library.writeNote  // the tour's: as writable
        }
        UpdateDialog {  // ⋮ › Check for updates… and the weekly check's newer release (R1.9)
            objectName: "updateOverlay"
            anchors.fill: parent
            updates: win.updates
        }
        AboutDialog {  // ⋮ › About MusiKata (R6.6)
            objectName: "aboutOverlay"
            anchors.fill: parent
            about: win.about
        }
        ShortcutsSheet {  // F1 and ⋮ › Keyboard shortcuts (R6.9, X08)
            objectName: "shortcutsOverlay"
            anchors.fill: parent
            sheet: win.shortcuts
        }
        ReviewDialog {
            objectName: "reviewOverlay"
            previews: win.player.previewPlayers  // R7.11
            anchors.fill: parent
            copies: win.copies
            writeNote: win.library.writeNote
        }
        CopiesQuestion {
            objectName: "questionOverlay"
            anchors.fill: parent
            copies: win.copies
        }
        FixEncodingDialog {
            objectName: "fixOverlay"
            previews: win.player.previewPlayers  // R7.11
            anchors.fill: parent
            fix: win.encodings
            writeNote: win.library.writeNote
        }
        InferDialog {
            objectName: "inferOverlay"
            previews: win.player.previewPlayers  // R7.11
            anchors.fill: parent
            infer: win.infer
            writeNote: win.library.writeNote
        }
        OrganizeDialog {
            objectName: "organizeOverlay"
            anchors.fill: parent
            organize: win.organize
            writeNote: win.library.writeNote
        }
        FindDialog {
            objectName: "findOverlay"
            anchors.fill: parent
            playlists: win.playlists
        }
        ExportDialog {
            objectName: "exportOverlay"
            anchors.fill: parent
            playlists: win.playlists
        }
        SmartRuleDialog {  // New smart playlist… and Edit rule (R8.9)
            objectName: "smartOverlay"
            anchors.fill: parent
            smart: win.smart
        }
        CopiesQuestion {  // Delete playlist's question (R8.4, R6.8)
            objectName: "playlistQuestion"
            anchors.fill: parent
            copies: win.playlists
        }
        CopiesQuestion {  // the Equalizer panel's Delete (R19.3, R6.8)
            objectName: "equalizerQuestion"
            anchors.fill: parent
            copies: win.equalizer
        }
        CopiesQuestion {  // Move to trash's question (R2.11, R6.8)
            objectName: "removingQuestion"
            anchors.fill: parent
            copies: win.removing
        }
        SleepSheet {  // the sleep timer's Custom… (R7.10, R6.8)
            objectName: "sleepOverlay"
            anchors.fill: parent
            sleep: win.player.sleepTimer
        }
        LyricsEditor {  // Edit… and Add… of Now Playing's lyrics (R17.5)
            objectName: "lyricsOverlay"
            anchors.fill: parent
            lyrics: win.lyrics
        }
        SettingsDialog {  // Settings (R13.1, S01-settings-tags)
            objectName: "settingsOverlay"
            anchors.fill: parent
            settings: win.settings
        }
        PairingDialog {  // the pairing panel over Settings › Sync (R20.10, S09, S10)
            objectName: "pairingOverlay"
            anchors.fill: parent
            sync: win.settings.sync
            calling: true
        }
        UnpairQuestion {  // Unpair's questions (R20.12, S12)
            objectName: "unpairOverlay"
            anchors.fill: parent
            sync: win.settings.sync
        }
        PairingDialog {  // another computer's request, over whatever is open (R20.10, X09)
            objectName: "requestOverlay"
            anchors.fill: parent
            sync: win.settings.sync
            calling: false
        }
    }
    Shortcut {  // Settings (R13.1, R6.9): ⌘, on macOS
        objectName: "settingsKey"
        sequence: "Ctrl+,"
        enabled: !win.modal
        onActivated: win.settings.open()
    }
    Shortcut {  // the Problems panel (R2.8.1, R6.9): Ctrl+I (⌘I on macOS) and F4, on the open view's
        // selection, and closed again, as Edit tags' Ctrl+E and F2 open it
        objectName: "problemsKey"
        sequences: ["Ctrl+I", "F4"]
        enabled: !win.modal && !win.nowPlaying.opened && !win.equalizer.opened
        onActivated: win.problems.toggleCurrent()
    }
    Shortcut {  // Edit tags (R6.9): Ctrl+E (⌘E on macOS) and F2, while the root's files can be
        // changed (R1.5.2)
        objectName: "editKey"
        sequences: ["Ctrl+E", "F2"]
        enabled: !win.modal && !win.nowPlaying.opened && !win.equalizer.opened && win.library.writeNote === ""
        onActivated: win.edit.editCurrent(win.library)
    }
    Repeater {  // Ctrl+1 to Ctrl+5 (⌘ on macOS) rate the selection (R10.2)
        model: 5
        Item {
            id: rateKey
            required property int index
            Shortcut {
                sequence: "Ctrl+" + (rateKey.index + 1)
                enabled: !win.modal
                onActivated: win.ratings.rateSelection(win.library, rateKey.index + 1)
            }
        }
    }
    Shortcut {  // Ctrl+Backspace (⌘⌫) clears the selection's rating (R10.2); in a text box it is
        // the box's own (deleting before the cursor), which the box doesn't claim from the
        // window's shortcuts itself (musikata.lastinput's `edits`)
        objectName: "clearRatingKey"
        sequence: "Ctrl+Backspace"
        enabled: !win.modal && !win.input.edits(win.activeFocusItem)
        onActivated: win.ratings.rateSelection(win.library, 0)
    }
    ZoomKeys { zoom: win.zoom }  // Text size (R13.8, R18.3): Ctrl++, Ctrl+− and Ctrl+0
    Shortcut {  // the Keyboard shortcuts sheet (R6.9): F1 opens it, and closes it again
        objectName: "shortcutsKey"
        sequence: "F1"
        enabled: !win.modal || win.shortcuts.opened
        onActivated: win.shortcuts.toggle()
    }
    Shortcut {  // Back (R6.11): Alt+Left, and Cmd+[ on macOS; in a text box Alt+Left is the box's
        // own (a word back, on macOS), which it doesn't claim from the window's shortcuts itself
        objectName: "backKey"
        sequences: win.navigation.backKeys
        enabled: !win.modal && !win.input.edits(win.activeFocusItem)
        onActivated: win.navigation.back()
    }
    Shortcut {  // Forward (R6.11): Alt+Right, and Cmd+] on macOS; a text box's own as Back's
        objectName: "forwardKey"
        sequences: win.navigation.forwardKeys
        enabled: !win.modal && !win.input.edits(win.activeFocusItem)
        onActivated: win.navigation.forward()
    }
    Shortcut {  // the keyboard's own Back and Forward keys (R6.11), which some Linux setups send for
        // the mouse's side buttons: a text box has no use for them, so they act in one too
        objectName: "ownBackKey"
        sequence: win.navigation.backKey
        enabled: !win.modal
        onActivated: win.navigation.back()
    }
    Shortcut {
        objectName: "ownForwardKey"
        sequence: win.navigation.forwardKey
        enabled: !win.modal
        onActivated: win.navigation.forward()
    }
    Shortcut {  // Rescan library (R2.3, R6.9)
        objectName: "rescanKey"
        sequence: "F5"
        enabled: !win.modal && !win.library.scanning
        onActivated: win.library.rescan()
    }
    Shortcut {  // the playing song shown in its list (R6.9): ⌘L on macOS
        objectName: "playingKey"
        sequence: "Ctrl+L"
        enabled: !win.modal
        onActivated: win.library.showPlaying()
    }
    Shortcut {  // New playlist (R8.3, R6.9): ⌘N on macOS
        objectName: "newPlaylistKey"
        sequence: "Ctrl+N"
        enabled: !win.modal
        onActivated: win.playlists.create()
    }
    Shortcut {  // full screen and back (R6.9): F11, Ctrl+Cmd+F on macOS; full size only
        objectName: "fullScreenKey"
        sequence: win.titleBar !== null ? win.titleBar.fullScreenKey : ""
        enabled: win.titleBar !== null && !win.mini.opened
        onActivated: win.titleBar.toggleFullScreen()
    }
    Shortcut {  // minimize (R6.9): ⌘M on macOS, in either mode
        objectName: "minimizeKey"
        sequence: "Ctrl+M"
        enabled: win.titleBar !== null
        onActivated: win.titleBar.minimize()
    }
    Shortcut {
        sequences: [StandardKey.Undo]
        enabled: !win.modal
        onActivated: win.history.undoLast()
    }
    Shortcut {
        sequence: "Space"
        enabled: !win.modal
        onActivated: win.player.toggle()
    }
    Shortcut {
        sequence: "Ctrl+Right"
        enabled: !win.modal
        onActivated: win.player.next()
    }
    Shortcut {
        sequence: "Ctrl+Left"
        enabled: !win.modal
        onActivated: win.player.previous()
    }
    Shortcut {
        sequence: "Left"
        enabled: !win.modal
        onActivated: win.player.seekBack()
    }
    Shortcut {
        sequence: "Right"
        enabled: !win.modal
        onActivated: win.player.seekAhead()
    }
    Shortcut {  // Quit MusiKata (R6.6): ⌘Q on macOS; a dialog open or not
        objectName: "quitKey"
        sequence: "Ctrl+Q"
        onActivated: win.about.quit()
    }
    Shortcut {  // mini-player mode and full size (R15.1, R6.9): F6, and Ctrl+Shift+M (⇧⌘M on macOS)
        objectName: "modeKey"
        sequences: ["F6", "Ctrl+Shift+M"]
        onActivated: win.mini.toggle()
    }
    Shortcut {  // full size and the twelve layouts in turn (R15.1, R6.9): ⌘F6 on macOS
        objectName: "cycleKey"
        sequence: "Ctrl+F6"
        onActivated: win.mini.cycle()
    }
    // the window's flags for its mode (miniplayer.mode_flags), as Python asks with the GIL let go
    // (musikata.windows.set_flags): a change of them can have Qt draw the window anew
    function takeFlags(flags) { win.flags = flags }
    MiniPlayer {  // the window as the mini player (R15, A1.8)
        anchors.fill: parent
        visible: win.mini.opened
        mini: win.mini
        player: win.player
        waveforms: win.waveforms
        tints: win.tints
        ratings: win.ratings
        dragging: win.dragging
        now: win.nowPlaying
    }
}
