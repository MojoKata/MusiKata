import QtQuick
import "."

// An album in Albums' list mode: its checkbox, its cover small, title, artist, year, genre, songs
// and length. As Folders' List rows (FolderListRow, R6.12.2): a click selects it (`tapped`, with the
// keys held), a double click opens its page (`activated`), its checkbox adds it to the selection or
// takes it away (`toggled`); selected, it is highlighted. An image dropped on its cover sets the
// album's art (R5.4). The playing album's cover carries the progress line (PlayingCover, R2.6.1: too
// small for the bars).
Rectangle {
    id: row
    signal tapped(int modifiers)
    signal activated()
    signal toggled()
    signal imageDropped(var urls)
    required property var columns       // [x, width] of each column, from AlbumsView
    required property int albumId
    required property string title
    required property string artist
    required property string year
    required property string genre
    required property string songs
    required property string time
    required property string cover
    required property bool playing
    required property bool selected
    property var coverBars: null  // the window's bars for the cover of what's playing (R2.6.1)
    property alias loading: art.loading
    height: 48
    radius: 6
    color: row.selected ? Theme.sel : (hover.hovered ? Theme.hover : "transparent")
    Accessible.role: Accessible.ListItem
    Accessible.name: row.title + ", " + row.artist
    Accessible.selected: row.selected

    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler {
        id: tap
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: row.tapped(tap.point.modifiers)
        onDoubleTapped: row.activated()
    }

    component Cell: Text {
        property int column
        x: row.columns[column][0]
        width: row.columns[column][1]
        height: row.height
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        color: Theme.cell
        font { family: Theme.sans; pixelSize: 13; features: { "tnum": 1 } }
    }

    Check {
        reachable: false  // the list's keys select its rows (Ctrl+A all), R6.9
        x: row.columns[0][0]
        anchors.verticalCenter: parent.verticalCenter
        mark: row.selected ? "all" : "none"
        onToggled: row.toggled()
    }
    Cover {
        id: art
        x: row.columns[1][0]
        y: 6
        width: 36
        height: 36
        radius: 5
        matte: row.color.a > 0 ? row.color : Theme.bg
        source: row.cover
        emptyText: ""
        takesImages: true
        onImageDropped: (urls) => row.imageDropped(urls)
        PlayingCover { coverBars: row.coverBars; playing: row.playing; source: row.cover; radius: art.radius }
    }
    Cell { column: 2; text: row.title; color: row.playing ? Theme.accentHi : Theme.text; font.weight: Font.DemiBold }
    Cell { column: 3; text: row.artist }
    Cell { column: 4; text: row.year || "—"; color: row.year ? Theme.cell : Theme.faint }
    Cell { column: 5; text: row.genre }
    Cell { column: 6; text: row.songs; color: Theme.muted; horizontalAlignment: Text.AlignRight }
    Cell { column: 7; text: row.time; color: Theme.muted; horizontalAlignment: Text.AlignRight }
}
