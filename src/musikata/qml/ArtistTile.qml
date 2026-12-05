import QtQuick
import QtQuick.Controls.Basic
import "."

// An artist in the Artists grid (R2.6): a mosaic of their covers, their name, and their albums and
// songs. As Folders' tiles (FolderTile, R6.12.2): a click selects them (`tapped`, with the keys
// held), a double click opens their page (`activated`); under the pointer, and while they are
// selected, a round checkbox sits at the mosaic's top left (`toggled`); selected, the mosaic is
// outlined.
Item {
    id: tile
    signal tapped(int modifiers)
    signal activated()
    signal toggled()
    required property string name
    required property string line
    required property var tiles
    property bool selected: false
    property alias loading: art.loading
    height: width + 56
    Accessible.role: Accessible.ListItem
    Accessible.name: tile.name + ", " + tile.line
    Accessible.selected: tile.selected

    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler {
        id: tap
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: tile.tapped(tap.point.modifiers)
        onDoubleTapped: tile.activated()
    }

    Rectangle {  // the outline, selected
        x: -4
        y: -4
        width: tile.width + 8
        height: tile.width + 8
        radius: 13
        color: "transparent"
        border.color: Theme.accent
        border.width: 2
        visible: tile.selected
    }
    Mosaic {
        id: art
        width: tile.width
        height: tile.width
        tiles: tile.tiles
    }
    Check {
        objectName: "artistCheck"
        reachable: false  // the grid's keys select its tiles (Ctrl+A all), R6.9
        x: 10
        y: 10
        round: true
        overImage: true
        visible: hover.hovered || tile.selected
        mark: tile.selected ? "all" : "none"
        onToggled: tile.toggled()
    }
    Text {
        y: tile.width + 10
        width: tile.width
        elide: Text.ElideRight
        text: tile.name
        color: hover.hovered ? Theme.accentHi : Theme.text
        font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
    }
    Text {
        y: tile.width + 31
        width: tile.width
        elide: Text.ElideRight
        text: tile.line
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 12 }
    }
}
