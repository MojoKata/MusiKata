import QtQuick
import QtQuick.Controls.Basic
import "."

// Songs (R2.6): every song of the library, or those the header's search finds (R2.7), paged from the
// index as it scrolls (A1.5); a click on a column's header sorts by it, again the other way.
//
// Its rows are selected (L03-songs-bulk-edit) with a click, Ctrl/⌘-click, Shift-click and their
// checkboxes, the header's checkbox selecting all or none; with the keyboard, ↑ and ↓ (Page Up and
// Down, Home and End) move the current row, Shift extending the range, Ctrl+A (⌘A) selects all and
// Esc clears it; all of it forwarded to the model, which decides. A double click plays a song, Enter
// the selection from its first song, the rest of the list after it the queue (R7.1); a right click
// opens the menu, Play next and Add to queue, for the selection when the row is in it (R7.2); the
// selection bar counts it and offers Play next and Edit tags, which the menu and Ctrl+E open too (R4.2),
// Infer from path (R3.1), which the menu has too, and Add to playlist (R8), which the menu has too
// with New playlist (R8.3).
// A row dragged carries its song, or the selection when it is in it (R6.10, DragSource).
// It keeps all its columns at any width: narrow, its rows scroll across under a scrollbar, the
// checkbox, # and the title pinned at the left with the heads over them (musikata.narrow, R18.3).
// A narrow column after the checkbox holds a song's mark (R2.8.2, L33), a click on it opening the
// Problems panel (R2.8.1), whose right-click menu's Problems opens too.
Item {
    id: view
    required property var library
    property var problems: null  // the Problems panel (R2.8.1): a mark's click, the menu's Problems
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    required property var player
    property var playlists: null  // Add to playlist and New playlist (R8)
    property var edit: null
    property var infer: null    // Infer from path's dialog (R3)
    property var organize: null  // Organize files' dialog (R12.2)
    property var removing: null  // Move to trash (R2.11): the menu's, and Delete's (R6.9)
    property var ratings: null  // a star clicked in a row rates its song (R10.2)
    property var dragging: null  // a row dragged: the selection when it is in it (R6.10)
    readonly property var songs: library.songs
    focus: true
    activeFocusOnTab: true  // Tab reaches the list, whose keys move and select its rows (R6.9)

    // a column head pressed by the keys: sorted, and the focus kept on its head, made again with
    // the headers (R18.2)
    function sortByKey(sort) {
        view.library.sortSongs(sort)
        Qt.callLater(() => {
            for (const heads of [pinnedHeads, scrolledHeads]) {
                for (let i = 0; i < heads.count; i++) {
                    if (heads.itemAt(i) && heads.itemAt(i).objectName === "head-" + sort)
                        heads.itemAt(i).forceActiveFocus(Qt.TabFocusReason)
                }
            }
        })
    }

    function tapped(index, modifiers) {
        view.forceActiveFocus()
        view.songs.click(index, (modifiers & Qt.ControlModifier) !== 0, (modifiers & Qt.ShiftModifier) !== 0)
    }
    Keys.onReturnPressed: view.player.playSelection(view.songs)
    Keys.onEnterPressed: view.player.playSelection(view.songs)
    Keys.onDeletePressed: if (view.removing !== null && view.library.writeNote === "") view.removing.askSelection(view.songs)
    Keys.onPressed: (event) => {
        if (Theme.menuKey(event)) {  // the Menu key or Shift+F10: the current row's menu (R18.2)
            const at = view.songs.currentRow()
            if (at >= 0) {
                songMenu.openFor(view.songs, at, list.itemAtIndex(at))
                event.accepted = true
                return
            }
        }
        const row = view.songs.press(event.key, event.modifiers, Math.max(1, Math.floor(list.height / 36)))
        event.accepted = row !== -2
        if (row >= 0)
            list.positionViewAtIndex(row, ListView.Contain)
    }

    Item {
        id: table
        x: 20
        y: 6
        width: view.width - 36
        height: view.height - y

        // the columns after the checkbox, as musikata.narrow lays them out ("songs"): #, title,
        // artist, album, genre, year, rating, plays, time; the four of text share what the fixed
        // ones leave, each down to its least, then the rows are wider than the table and scroll
        readonly property var layout: view.library.narrow.columns("songs", width)
        readonly property var columns: layout.columns
        readonly property int pinned: 2  // # and the title, with the checkbox before them

        component Head: Item {
            id: head
            required property int column
            required property var modelData
            readonly property bool atRight: column === 0 || column >= 7
            objectName: "head-" + modelData.sort
            x: table.columns[column][0]
            width: table.columns[column][1]
            height: 32
            Accessible.role: modelData.sort ? Accessible.ColumnHeader : Accessible.StaticText
            Accessible.name: modelData.label
            HoverHandler { id: headHover; enabled: head.modelData.sort !== ""; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: headHover.hovered
            ToolTip.text: head.modelData.tip
            ToolTip.delay: 400
            TapHandler { enabled: head.modelData.sort !== ""; onTapped: view.library.sortSongs(head.modelData.sort) }
            Ring { reachable: head.modelData.sort !== ""; onActivated: view.sortByKey(head.modelData.sort) }
            Row {
                anchors.verticalCenter: parent.verticalCenter
                anchors.right: head.atRight ? parent.right : undefined
                spacing: 3
                layoutDirection: head.atRight ? Qt.RightToLeft : Qt.LeftToRight
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.min(implicitWidth, head.width - (arrow.visible ? 15 : 0))
                    elide: Text.ElideRight
                    text: head.modelData.label
                    color: head.modelData.order !== "" || headHover.hovered ? Theme.text : Theme.faint
                    font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4 }
                }
                Icon {
                    id: arrow
                    anchors.verticalCenter: parent.verticalCenter
                    visible: head.modelData.order !== ""
                    name: head.modelData.order === "down" ? "chevDown" : "chevUp"
                    size: 12
                    color: Theme.text
                }
            }
        }
        Item {  // the columns' headers, each sorting by its column (R2.6)
            width: table.width
            height: 32
            Repeater {
                id: pinnedHeads
                model: view.library.songHeaders.slice(0, table.pinned)
                Head { required property int index; column: index }
            }
            Across {
                layout: table.layout
                shift: across.shift
                Repeater {
                    id: scrolledHeads
                    model: view.library.songHeaders.slice(table.pinned)
                    Head { required property int index; column: index + table.pinned }
                }
            }
        }
        Check {  // all or none (R2.6)
            reachable: false  // the list's keys select its rows (Ctrl+A all), R6.9
            objectName: "selectAllSongs"
            x: 12
            y: 6
            mark: view.songs.selectionState
            Accessible.name: qsTr("Select all")
            onToggled: view.songs.toggleAll()
        }
        Icon {  // the mark column's head (L33)
            objectName: "markHead"
            x: table.columns[0][0] - 22 + 3
            y: 9
            name: "attention"
            size: 14
            color: Theme.faint
            Accessible.role: Accessible.ColumnHeader
            Accessible.name: qsTr("Problems")
        }
        Rectangle { y: 32; width: table.width; height: 1; color: Theme.border }

        ListView {
            id: list
            objectName: "songs"
            SmoothWheel { }  // R6.13
            y: 34
            width: table.width
            height: table.height - y
            clip: true
            reuseItems: true
            boundsBehavior: Flickable.StopAtBounds
            model: view.library.songs
            delegate: SongRow {
                required property int index
                width: list.width
                columns: table.columns
                layout: table.layout
                shift: across.shift
                focused: view.activeFocus
                onTapped: (modifiers) => view.tapped(index, modifiers)
                onToggled: view.songs.toggle(index)
                onActivated: view.player.playFrom(view.songs, index)
                onMenu: songMenu.openFor(view.songs, index)
                onProblems: if (view.problems !== null) view.problems.openRow(view.songs, index)
                rateLater: view.ratings !== null ? view.ratings.rateNote : ""
                onRated: (star) => { if (view.ratings) view.ratings.rateRow(view.songs, index, star) }
                DragSource { dragging: view.dragging; onCarry: view.dragging.carry(view.songs, index) }
            }
            ScrollBar.vertical: ScrollBar { }
            bottomMargin: across.visible ? across.height : 0  // the last row clear of the bar across
            // Shift+wheel, and a touchpad's sideways, scroll the columns across
            WheelHandler { target: null; acceptedModifiers: Qt.ShiftModifier; enabled: across.visible; onWheel: (event) => across.by(event.angleDelta.y || event.angleDelta.x) }
            WheelHandler { target: null; orientation: Qt.Horizontal; enabled: across.visible; onWheel: (event) => across.by(event.angleDelta.x) }
        }
        AcrossBar {
            id: across
            layout: table.layout
            span: list.width
            x: list.x + table.layout.pinned
            width: list.width - table.layout.pinned - 10
            anchors.bottom: list.bottom
        }
        SongMenu { id: songMenu; problems: view.problems; player: view.player; edit: view.edit; infer: view.infer; removing: view.removing; playlists: view.playlists; playlistList: view.library.playlists; writeNote: view.library.writeNote }
        Connections {
            target: view.songs
            // once the list has taken its rows: a search's come with the selection it waited for
            function onRevealRow(row) { if (row >= 0) Qt.callLater(() => list.positionViewAtIndex(row, ListView.Center)) }
        }
        SelectionBar {
            objectName: "songsSelectionBar"
            writeNote: view.library.writeNote  // its actions that change files (R1.5.2)
            text: view.songs.selectionText
            playLabel: qsTr("Play next")
            playIcon: "playNext"
            playTip: qsTr("Play the songs selected after the song playing")
            playObjectName: "playNextSelection"
            laterActions: view.songs.laterActions
            playlists: view.playlists
            playlistList: view.library.playlists
            songs: view.songs
            editing: view.edit !== null && view.edit.opened
            onAct: (action) => {
                if (action === "edit")
                    view.edit.editSelection(view.songs)
                else if (action === "infer" && view.infer !== null)
                    view.infer.openSelection(view.songs)
                else if (action === "organize" && view.organize !== null)
                    view.organize.openSelection(view.songs)
            }
            visible: view.songs.selectionCount > 0
            anchors.horizontalCenter: list.horizontalCenter
            anchors.bottom: list.bottom
            anchors.bottomMargin: 20
            onPlay: view.player.playNextSelection(view.songs)
            onClear: view.songs.clearSelection()
        }
        Text {
            anchors.centerIn: list
            visible: text !== ""
            text: view.library.emptyText
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 14 }
        }
    }
    KeepPlace {  // its scroll (its lists' selections are their models'), for Back and Forward (R6.11)
        id: keep
        navigation: view.navigation
        flick: list
        waiting: view.library.searching
    }
}
