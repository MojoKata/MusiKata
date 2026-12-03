import QtQuick
import QtQuick.Controls.Basic
import "."

// Artists (R2.6): every artist by their sort name (R2.13), each with a mosaic of their covers,
// paged from the index as they scroll (A1.5).
// An artist dragged carries their songs (R6.10, DragSource).
Item {
    id: view
    required property var library
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    property var dragging: null  // an artist dragged: their songs (R6.10)

    GridView {
        id: grid
        objectName: "artists"
        readonly property int columns: Math.max(2, Math.floor((width + 18) / (150 + 18)))
        x: 28
        y: 8
        width: view.width - 28 - 10
        height: view.height - y
        cellWidth: Math.floor((width - 14) / columns)
        cellHeight: (cellWidth - 18) + 56 + 22
        clip: true
        reuseItems: true
        boundsBehavior: Flickable.StopAtBounds
        model: view.library.artists
        delegate: Item {
            id: cell
            required property int artistId
            required property string name
            required property string line
            required property var tiles
            width: grid.cellWidth
            height: grid.cellHeight
            function open() { view.library.openArtist(cell.artistId) }
            ArtistTile {
                x: 4
                y: 4
                width: grid.cellWidth - 18
                name: cell.name
                line: cell.line
                tiles: cell.tiles
                onOpen: view.library.openArtist(cell.artistId)
                DragSource { dragging: view.dragging; onCarry: view.dragging.carryArtist(cell.artistId) }
                Ring { reachable: false; presses: false; shown: cell.GridView.isCurrentItem && grid.activeFocus }
            }
        }
        ScrollBar.vertical: ScrollBar { }
        ListKeys { view: grid; onActivated: grid.currentItem.open() }  // R6.9, R18.2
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
