import QtQuick
import QtQuick.Controls.Basic
import "."

// A genre in the Genres view (R9.1, G01-genres): a card tinted in the genre's own colour (one of
// Theme's, the same for the genre wherever it is shown), its name, its songs and albums, and three
// of its covers overlapping. As Folders' tiles (FolderTile, R6.12.2): a click selects it (`tapped`,
// with the keys held), a double click opens its page (`activated`); under the pointer, and while
// it is selected, a round checkbox sits at its bottom right, clear of its name and covers
// (`toggled`); selected, it is outlined in the accent. The ⋯ button, shown under the pointer or
// while its menu is open, opens its menu (R9.4).
Item {
    id: tile
    signal tapped(int modifiers)
    signal activated()
    signal toggled()
    signal menu(var button)
    required property string name
    required property string line
    required property var covers
    required property int tone
    property bool selected: false
    property bool menuOpen: false
    readonly property var tones: [Theme.accent, Theme.cyan, Theme.warn, Theme.pink, Theme.ok,
                                  Theme.err, Theme.accentHi, Theme.progress]
    readonly property color tint: tile.tones[tile.tone % tile.tones.length]
    readonly property bool loading: {
        for (let i = 0; i < pieces.count; i++)
            if (pieces.itemAt(i) && pieces.itemAt(i).loading) return true
        return false
    }
    height: 112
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

    Rectangle {
        anchors.fill: parent
        radius: 14
        border.width: tile.selected ? 2 : tile.menuOpen ? 1.6 : 1
        border.color: tile.selected || tile.menuOpen ? Theme.accent : Qt.rgba(tile.tint.r, tile.tint.g, tile.tint.b, 0.35)
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Qt.tint(Theme.bg, Qt.rgba(tile.tint.r, tile.tint.g, tile.tint.b, 0.30)) }
            GradientStop { position: 1; color: Qt.tint(Theme.bg, Qt.rgba(tile.tint.r, tile.tint.g, tile.tint.b, 0.06)) }
        }
    }
    Text {
        x: 18
        y: 14
        width: tile.width - 18 - 44
        elide: Text.ElideRight
        text: tile.name
        color: Theme.text
        font { family: Theme.sans; pixelSize: 17; weight: Font.Bold }
    }
    Text {
        x: 18
        y: 43
        width: tile.width - 36
        elide: Text.ElideRight
        text: tile.line
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 12 }
    }
    Repeater {  // three of its covers, overlapping
        id: pieces
        model: tile.covers
        Cover {
            required property int index
            required property string modelData
            x: 18 + index * 22
            y: tile.height - 38
            z: index
            width: 26
            height: 26
            radius: 0
            sourceSide: 64
            source: modelData
        }
    }
    Check {
        objectName: "genreCheck"
        reachable: false  // the grid's keys select its tiles (Ctrl+A all), R6.9
        x: tile.width - 14 - width
        y: tile.height - 14 - height
        round: true
        visible: hover.hovered || tile.selected
        mark: tile.selected ? "all" : "none"
        onToggled: tile.toggled()
    }
    Item {
        id: more
        objectName: "genreMore"
        x: tile.width - 36
        y: 10
        width: 28
        height: 28
        visible: hover.hovered || tile.menuOpen
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("More for %1").arg(tile.name)
        Rectangle { anchors.fill: parent; radius: 14; color: moreHover.hovered ? Theme.hover : "transparent" }
        Icon { anchors.centerIn: parent; name: "more"; size: 16; color: Theme.text }
        HoverHandler { id: moreHover }
        ToolTip.visible: moreHover.hovered
        ToolTip.text: qsTr("More for this genre")
        ToolTip.delay: 400
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: tile.menu(more) }  // its own: never the tile's click too
        Ring { onActivated: tile.menu(more) }
    }
}
