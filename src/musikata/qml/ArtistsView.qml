import QtQuick
import QtQuick.Controls.Basic
import "."

// Artists (R2.6): every artist by their sort name (R2.13), each with a mosaic of their covers,
// paged from the index as they scroll (A1.5). As Albums (R6.12.2): a click selects an artist, as
// does their checkbox, a double click or Enter opens their page, a plain click does with Open on
// double-click off, as the model decides (`picks`, musikata.picks); the selection bar counts them,
// with Play, Add to playlist and ×. An artist dragged carries their songs (R6.10, DragSource).
Item {
    id: view
    required property var library
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    property var player: null  // the selection bar's Play (R7.1)
    property var dragging: null  // an artist dragged: their songs (R6.10)
    property var playlists: null  // the selection bar's Add to playlist (R8.5)
    readonly property var picks: view.library.artists.picks

    GridView {
        id: grid
        bottomMargin: 80            // room above the selection bar
        objectName: "artists"
        SmoothWheel { }  // R6.13
        // its tiles of one size, as many to a row as fit, the room left at the row's end (#148)
        readonly property var layout: view.library.narrow.grid("small", width)
        readonly property int columns: layout.columns
        x: 28
        y: 8
        width: view.width - 28 - 10
        height: view.height - y
        cellWidth: layout.cellWidth
        cellHeight: layout.cellHeight
        clip: true
        reuseItems: true
        boundsBehavior: Flickable.StopAtBounds
        model: view.library.artists
        TapHandler { onTapped: view.picks.clearSelection() }  // on no artist: nothing selected
        delegate: Item {
            id: cell
            required property int index
            required property int artistId
            required property string name
            required property string line
            required property var tiles
            required property bool selected
            width: grid.cellWidth
            height: grid.cellHeight
            ArtistTile {
                x: 4
                y: 4
                width: grid.layout.tileWidth
                name: cell.name
                line: cell.line
                tiles: cell.tiles
                selected: cell.selected
                onTapped: (modifiers) => {  // current, and the model decides: select or open
                    grid.forceActiveFocus()
                    grid.currentIndex = cell.index
                    view.picks.tap(cell.index, (modifiers & Qt.ControlModifier) !== 0, (modifiers & Qt.ShiftModifier) !== 0, Theme.openOnDoubleClick)
                }
                onActivated: view.picks.activate(cell.index)
                onToggled: view.picks.toggle(cell.index)
                DragSource { dragging: view.dragging; onCarry: view.dragging.carryPicked(view.picks, cell.artistId) }
                Ring { reachable: false; presses: false; shown: cell.GridView.isCurrentItem && grid.activeFocus }
            }
        }
        ScrollBar.vertical: ScrollBar { }
        ListKeys { view: grid; picks: view.picks; columns: grid.columns; onActivated: (index) => view.picks.activate(index) }  // R6.9, R18.2
    }
    PicksBar {  // the artists selected (R6.12.2): Play, Add to playlist, ×
        objectName: "artistsBar"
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
        y: 80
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
