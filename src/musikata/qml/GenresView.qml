import QtQuick
import QtQuick.Controls.Basic
import "."

// Genres (R9.1, G01-genres): at the top, the banner of genres that look like one (R9.5), with
// Review…, the merge's preview with the most used name chosen, and Not now; then a tile per genre,
// by number of songs or by name as the header's sort says, worked out off the GUI thread
// (musikata.genres). As Albums (R6.12.2): a click selects a genre, as does its checkbox, a double
// click or Enter opens its page, a plain click does with Open on double-click off, as the model
// decides (`picks`, musikata.picks); the selection bar counts them, with Play, Add to playlist and
// ×. Its ⋯ opens its menu (R9.4). `loading` is what the tour waits on: the banner still being
// worked out. A genre dragged carries its songs (R6.10, DragSource).
Item {
    id: view
    required property var library
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    required property var player
    required property var genres
    property var dragging: null  // a genre dragged: its songs (R6.10)
    property var playlists: null  // the selection bar's Add to playlist (R8.5)
    readonly property bool loading: view.genres.reading
    readonly property var picks: view.library.genreList.picks

    Banner {
        id: banner
        objectName: "genreBanner"
        x: 28
        y: 2
        width: view.width - 56
        height: visible ? 64 : 0
        visible: view.genres.banner.title !== undefined
        tone: "accent"
        icon: "merge"
        title: view.genres.banner.title || ""
        detail: view.genres.banner.detail || ""
        Btn {
            objectName: "genreNotNow"
            label: qsTr("Not now")
            quiet: true
            minWidth: 100
            height: 36
            onClicked: view.genres.notNow()
        }
        Btn {
            objectName: "genreReview"
            label: qsTr("Review…")
            icon: "merge"
            primary: true
            minWidth: 104
            height: 36
            later: view.library.available ? view.library.writeNote : view.library.playNote  // R1.5.2
            onClicked: view.genres.review()
        }
    }

    GridView {
        id: grid
        bottomMargin: 80            // room above the selection bar
        objectName: "genreTiles"
        SmoothWheel { }  // R6.13
        // its tiles of one size, as many to a row as fit, the room left at the row's end (#148)
        readonly property var layout: view.library.narrow.grid("genres", width)
        readonly property int columns: layout.columns
        x: 28
        y: banner.visible ? banner.y + banner.height + 20 : 8
        width: view.width - 56 + 16
        height: view.height - y
        cellWidth: layout.cellWidth
        cellHeight: layout.cellHeight
        clip: true
        reuseItems: true
        boundsBehavior: Flickable.StopAtBounds
        model: view.library.genreList
        TapHandler { onTapped: view.picks.clearSelection() }  // on no genre: nothing selected
        delegate: Item {
            id: cell
            required property int index
            required property string name
            required property string line
            required property var covers
            required property int tone
            required property bool selected
            width: grid.cellWidth
            height: grid.cellHeight
            function menu() { genreMenu.openFor(cell.name, tile, 24, tile.height - 24) }
            GenreTile {
                id: tile
                width: grid.layout.tileWidth
                name: cell.name
                line: cell.line
                covers: cell.covers
                tone: cell.tone
                selected: cell.selected
                menuOpen: genreMenu.opened && genreMenu.genre === cell.name
                onTapped: (modifiers) => {  // current, and the model decides: select or open
                    grid.forceActiveFocus()
                    grid.currentIndex = cell.index
                    view.picks.tap(cell.index, (modifiers & Qt.ControlModifier) !== 0, (modifiers & Qt.ShiftModifier) !== 0, Theme.openOnDoubleClick)
                }
                onActivated: view.picks.activate(cell.index)
                onToggled: view.picks.toggle(cell.index)
                onMenu: (button) => genreMenu.openFor(cell.name, button, 0, button.height + 4)
                // the tour's (A1.6): the menu G01-genres draws open
                readonly property bool asked: view.genres.menuFor === cell.name
                onAskedChanged: if (asked) genreMenu.openFor(cell.name, tile, tile.width - 30, 36)
                Component.onCompleted: if (asked) genreMenu.openFor(cell.name, tile, tile.width - 30, 36)
                DragSource { dragging: view.dragging; onCarry: view.dragging.carryPicked(view.picks, cell.name) }
                Ring { reachable: false; presses: false; shown: cell.GridView.isCurrentItem && grid.activeFocus }
            }
        }
        ScrollBar.vertical: ScrollBar { }
        // R6.9, R18.2: the arrows select, Enter opens the current genre, the Menu key its ⋯ menu
        ListKeys { view: grid; picks: view.picks; columns: grid.columns; onActivated: (index) => view.picks.activate(index); onMenu: grid.currentItem.menu() }
    }
    PicksBar {  // the genres selected (R6.12.2): Play, Add to playlist, ×
        objectName: "genresBar"
        picks: view.picks
        library: view.library
        player: view.player
        playlists: view.playlists
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 20
    }

    GenreMenu {
        id: genreMenu
        library: view.library
        player: view.player
        genres: view.genres
        onShut: view.genres.menuClosed()
    }

    Text {  // the library empty, or a search that found nothing (R2.7)
        objectName: "empty"
        anchors.horizontalCenter: parent.horizontalCenter
        y: grid.y + 72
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
        flick: grid
        waiting: view.library.searching
        current: grid.currentIndex
        onRestoreCurrent: (index) => grid.currentIndex = index
    }
}
