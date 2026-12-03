import QtQuick
import "."

// An album in Albums' list mode: its cover small, title, artist, year, genre, songs and length. A
// click opens its page; an image dropped on its cover sets the album's art (R5.4). The playing
// album's cover carries the progress line (PlayingCover, R2.6.1: too small for the bars).
Rectangle {
    id: row
    signal open()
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
    property var coverBars: null  // the window's bars for the cover of what's playing (R2.6.1)
    property alias loading: art.loading
    height: 48
    radius: 6
    color: hover.hovered ? Theme.hover : "transparent"
    Accessible.role: Accessible.Button
    Accessible.name: row.title + ", " + row.artist

    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler { onTapped: row.open() }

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

    Cover {
        id: art
        x: row.columns[0][0]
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
    Cell { column: 1; text: row.title; color: row.playing ? Theme.accentHi : Theme.text; font.weight: Font.DemiBold }
    Cell { column: 2; text: row.artist }
    Cell { column: 3; text: row.year || "—"; color: row.year ? Theme.cell : Theme.faint }
    Cell { column: 4; text: row.genre }
    Cell { column: 5; text: row.songs; color: Theme.muted; horizontalAlignment: Text.AlignRight }
    Cell { column: 6; text: row.time; color: Theme.muted; horizontalAlignment: Text.AlignRight }
}
