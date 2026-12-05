import QtQuick
import QtQuick.Controls.Basic
import "."

// Albums (R2.6, L01-albums): the genre chips of the most common genres, and the albums as a grid
// of covers or, with the header's switch (R6.4), a list; paged from the index as they scroll (A1.5).
// In both, as Folders (R6.12.2): a click selects an album (Ctrl/Cmd-click adds, Shift-click takes
// the range), as does its checkbox, and a click on no album clears the selection; a double click or
// Enter opens it, and with Open on double-click off a plain click does; the arrows move across the
// grid selecting, Ctrl+A selects every album, Esc clears. What a click does is the model's
// (`picks`, musikata.picks). The selection bar counts the albums selected, with Play, Add to playlist
// and ×. An album dragged, from the grid or the list, carries its songs (R6.10, DragSource).
Item {
    id: view
    required property var library
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    required property var player
    property var coverBars: null  // the bars over the cover of what's playing (CoverBars.qml, R2.6.1)
    property var art: null  // Album art (R5.4): an image dropped on a cover
    property var dragging: null  // an album dragged (R6.10)
    property var playlists: null  // the selection bar's Add to playlist (R8.5)
    readonly property bool listMode: view.library.albumsMode === "list"
    readonly property var picks: view.library.albums.picks

    // a click on the album at `index` of `flick` (the grid or the list): current, and the model
    // decides whether it selects or opens (R6.12.2)
    function tapped(flick, index, modifiers) {
        flick.forceActiveFocus()
        flick.currentIndex = index
        view.picks.tap(index, (modifiers & Qt.ControlModifier) !== 0, (modifiers & Qt.ShiftModifier) !== 0, Theme.openOnDoubleClick)
    }

    Flickable {  // the genre chips (R2.6)
        id: chips
        x: 28
        y: 0
        width: view.width - 28 - 24
        height: 34
        contentWidth: chipRow.width
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Row {
            id: chipRow
            spacing: 8
            Chip {
                label: qsTr("All")
                chosen: view.library.genre === ""
                onClicked: view.library.setGenre("")
            }
            Repeater {
                model: view.library.genres
                Chip {
                    required property string modelData
                    label: modelData
                    chosen: view.library.genre === modelData
                    onClicked: view.library.setGenre(modelData)
                }
            }
            Chip {
                id: more
                visible: view.library.moreGenres.length > 0
                label: view.library.moreText
                chosen: view.library.moreChosen
                onClicked: moreMenu.popup(more, 0, more.height + 4)
            }
        }
    }
    RaisedMenu {
        id: moreMenu
        Repeater {
            model: view.library.moreGenres
            RaisedItem {
                required property string modelData
                text: modelData
                onTriggered: view.library.setGenre(modelData)
            }
        }
    }

    GridView {
        id: grid
        bottomMargin: 80            // room above the selection bar
        objectName: "albums"
        SmoothWheel { }  // R6.13
        visible: !view.listMode
        // its tiles of one size, as many to a row as fit, the room left at the row's end (#148)
        readonly property var layout: view.library.narrow.grid("small", width)
        readonly property int columns: layout.columns
        x: 28
        y: chips.y + chips.height + 22
        width: view.width - 28 - 10
        height: view.height - y
        cellWidth: layout.cellWidth
        cellHeight: layout.cellHeight
        clip: true
        reuseItems: true
        boundsBehavior: Flickable.StopAtBounds
        model: view.listMode ? null : view.library.albums
        TapHandler { onTapped: view.picks.clearSelection() }  // on no album: nothing selected
        delegate: Item {
            id: cell
            required property int index
            required property int albumId
            required property string title
            required property string line
            required property string cover
            required property bool playing
            required property bool selected
            required property string dot
            required property string dotTip
            width: grid.cellWidth
            height: grid.cellHeight
            AlbumTile {
                x: 4
                y: 4
                width: grid.layout.tileWidth
                title: cell.title
                line: cell.line
                cover: cell.cover
                playing: cell.playing
                selected: cell.selected
                mark: cell.dot
                markTip: cell.dotTip
                coverBars: view.coverBars
                onTapped: (modifiers) => view.tapped(grid, cell.index, modifiers)
                onActivated: view.picks.activate(cell.index)
                onToggled: view.picks.toggle(cell.index)
                onPlay: view.player.playAlbum(cell.albumId)
                onImageDropped: (urls) => { if (view.art) view.art.dropOnAlbum(cell.albumId, urls) }
                DragSource { dragging: view.dragging; onCarry: view.dragging.carryPicked(view.picks, cell.albumId) }
                Ring { reachable: false; presses: false; shown: cell.GridView.isCurrentItem && grid.activeFocus }
            }
        }
        ScrollBar.vertical: ScrollBar { }
        ListKeys { view: grid; picks: view.picks; columns: grid.columns; onActivated: (index) => view.picks.activate(index) }  // R6.9, R18.2
    }

    Item {
        id: table
        visible: view.listMode
        x: 20
        y: chips.y + chips.height + 14
        width: view.width - 36
        height: view.height - y

        // [x, width] of each column: checkbox, cover, title, artist, year, genre, songs, time
        readonly property real gap: 16
        readonly property var fixed: [20, 36, 0, 0, 44, 0, 70, 52]
        readonly property var share: [0, 0, 0.38, 0.34, 0, 0.28, 0, 0]
        readonly property real free: Math.max(0, width - 24 - fixed.reduce((a, b) => a + b, 0) - gap * 7)
        readonly property var columns: {
            let x = 12, out = []
            for (let i = 0; i < fixed.length; i++) {
                const w = fixed[i] + share[i] * free
                out.push([x, w])
                x += w + gap
            }
            return out
        }

        Repeater {
            model: ["", "", qsTr("TITLE"), qsTr("ARTIST"), qsTr("YEAR"), qsTr("GENRE"), qsTr("SONGS"), qsTr("TIME")]
            Text {
                required property int index
                required property string modelData
                x: table.columns[index][0]
                width: table.columns[index][1]
                height: 32
                verticalAlignment: Text.AlignVCenter
                horizontalAlignment: index >= 6 ? Text.AlignRight : Text.AlignLeft
                text: modelData
                color: Theme.faint
                font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4 }
            }
        }
        Rectangle { y: 32; width: table.width; height: 1; color: Theme.border }

        ListView {
            id: rows
            bottomMargin: 80            // room above the selection bar
            objectName: "albumRows"
            SmoothWheel { }  // R6.13
            y: 34
            width: table.width
            height: table.height - y
            clip: true
            reuseItems: true
            boundsBehavior: Flickable.StopAtBounds
            model: view.listMode ? view.library.albums : null
            TapHandler { onTapped: view.picks.clearSelection() }  // on no album: nothing selected
            delegate: AlbumRow {
                id: albumRow
                required property int index
                width: rows.width
                Ring { reachable: false; presses: false; inset: 1; shown: albumRow.ListView.isCurrentItem && rows.activeFocus }
                columns: table.columns
                coverBars: view.coverBars
                onTapped: (modifiers) => view.tapped(rows, albumRow.index, modifiers)
                onActivated: view.picks.activate(albumRow.index)
                onToggled: view.picks.toggle(albumRow.index)
                onImageDropped: (urls) => { if (view.art) view.art.dropOnAlbum(albumId, urls) }
                DragSource { dragging: view.dragging; onCarry: view.dragging.carryPicked(view.picks, albumId) }
            }
            ScrollBar.vertical: ScrollBar { }
            ListKeys { view: rows; picks: view.picks; onActivated: (index) => view.picks.activate(index) }  // R6.9, R18.2
        }
    }

    PicksBar {  // the albums selected (R6.12.2, L01-albums): Play, Add to playlist, ×
        objectName: "albumsBar"
        picks: view.picks
        library: view.library
        player: view.player
        playlists: view.playlists
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 20
    }

    Text {  // the library empty, or a search that found nothing (R2.7)
        objectName: "empty"
        anchors.horizontalCenter: parent.horizontalCenter
        y: chips.y + chips.height + 80
        width: Math.min(implicitWidth, view.width - 56)
        elide: Text.ElideRight
        visible: text !== ""
        text: view.library.emptyText
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 14 }
    }
    KeepPlace {  // its scroll and current row, for Back and Forward (R6.11)
        id: keep
        navigation: view.navigation
        flick: view.listMode ? rows : grid
        waiting: view.library.searching
        current: keep.flick.currentIndex
        onRestoreCurrent: (index) => keep.flick.currentIndex = index
    }
}
