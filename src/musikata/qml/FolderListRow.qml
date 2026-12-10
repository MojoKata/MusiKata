import QtQuick
import QtQuick.Controls.Basic
import "."

// A row of Folders' List mode (R2.9.4, L07-folders-list, L26, L27), the one table of a folder's
// folders and songs: its checkbox; # (#165), a song's track number as an album's # shows it, its
// disc the heading over its disc's songs (R2.6.3, FoldersView); a folder two rows tall, its cover the row's full height, its name over its counts, then the artist, album and year its songs share and their total time; a
// song one row tall with its icon (its embedded cover when it has one), its name, artist, album,
// genre, year, rating and time, a value that differs from the rest of the folder marked (R2.9.7).
// FROM PATH ends the row: a song's path-match chip (R3.9: Match, Fixable or Untagged, how in its
// tooltip), a folder's state chip (R2.9.5: "Fixable" or "Untagged", how many files in its
// tooltip). Selected, it is highlighted. The folder holding the song playing has its cover carry
// the spectrum's bars and the progress line (PlayingCover, R2.6.1). Beside its checkbox, a song's
// mark (R2.8.2: a click opens the Problems panel) or a folder's of every song beneath it (R2.9.5);
// a file that couldn't be read whose problem was ignored is dimmed.
Rectangle {
    id: row
    signal tapped(int modifiers)
    signal activated()
    signal menu()  // a right click: its songs' menu (SongMenu)
    signal toggled()
    signal rated(int star)  // a star of a file's rating clicked (R10.2)
    signal problems()  // a song's mark clicked: the Problems panel on it (R2.8.1)
    required property var columns       // [x, width]: check, #, name, artist, album, genre, year, rating, time, from path
    property var layout: ({ width: width, pinned: width, scrolls: false })  // narrow.columns's
    property real shift: 0              // how far the table is scrolled across
    property string rateLater: ""      // why its rating waits (Ratings.rateNote, R1.5.2)
    required property bool isFolder
    required property string name
    property string track: ""           // a song's track number (#165), as an album's # shows it
    required property string line
    required property string cover
    required property string artist
    required property string album
    property string genre: ""
    required property string year
    required property int rating
    required property string time
    required property bool playing
    required property bool selected
    property var coverBars: null  // the window's bars for the cover of what's playing (R2.6.1)
    property var pathChip: ({})        // a folder's state chip (R2.9.5), a song's path-match chip (R3.9)
    property var odd: []                // a song's fields whose values differ from the folder's
    property string mark: ""            // a song's mark, a folder's dot (R2.8.2, R2.9.5): "warn", "err"
    property string problem: ""         // its tooltip: a song's problems, a folder's counted
    property bool dimmed: false         // a file that couldn't be read, its problem ignored
    property alias loading: art.loading
    height: isFolder ? 64 : 36
    radius: 8
    color: row.selected ? Theme.sel : (hover.hovered ? Theme.hover : "transparent")
    Accessible.role: Accessible.ListItem
    Accessible.name: row.name
    Accessible.selected: row.selected
    opacity: row.dimmed ? 0.5 : 1

    HoverHandler { id: hover }
    // a file that couldn't be read whose problem was ignored: why it is dimmed, under the pointer
    // (L34; its `problem` then says so, problems.Marks.tip)
    ToolTip.visible: hover.hovered && row.dimmed
    ToolTip.text: row.problem
    ToolTip.delay: 400
    TapHandler { acceptedButtons: Qt.RightButton; onTapped: row.menu() }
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
    ProblemMark {  // beside the checkbox: a song's mark, a folder's of every song beneath it (L33)
        objectName: "rowMark"
        x: row.columns[0][0] + 24
        anchors.verticalCenter: parent.verticalCenter
        level: row.mark
        tip: row.problem
        onClicked: if (!row.isFolder) row.problems()
    }
    Cell { column: 1; text: row.track; color: Theme.muted; horizontalAlignment: Text.AlignRight }  // #
    Cover {
        id: art
        x: row.columns[2][0]
        y: 4
        width: row.isFolder ? 56 : 0
        height: 56
        visible: row.isFolder
        radius: 6
        matte: row.color.a > 0 ? row.color : Theme.bg
        source: row.isFolder ? row.cover : ""
        emptyText: ""
        emptyIcon: "folder"
        PlayingCover { coverBars: row.coverBars; playing: row.playing && row.isFolder; source: row.cover; radius: art.radius }
    }
    Icon {
        x: row.columns[2][0] + 4
        anchors.verticalCenter: parent.verticalCenter
        visible: !row.isFolder && row.cover === ""
        name: "file"
        size: 15
        color: Theme.muted
    }
    Cover {  // a song's embedded cover, small, in its icon's place (L27)
        x: row.columns[2][0]
        anchors.verticalCenter: parent.verticalCenter
        width: 20
        height: 20
        radius: 3
        visible: !row.isFolder && row.cover !== ""
        matte: row.color.a > 0 ? row.color : Theme.bg
        source: row.isFolder ? "" : row.cover
        emptyText: ""
        emptyIcon: "song"
    }
    Text {
        x: row.columns[2][0] + (row.isFolder ? 72 : 30)
        y: row.isFolder ? 10 : 0
        width: row.columns[2][1] - (row.isFolder ? 72 : 30)
        height: row.isFolder ? 22 : row.height
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        text: row.name
        color: row.playing ? Theme.accentHi : Theme.text
        font { family: Theme.sans; pixelSize: row.isFolder ? 15 : 13; weight: row.isFolder ? Font.DemiBold : Font.Normal }
    }
    Text {
        id: counts
        x: row.columns[2][0] + 72
        y: 34
        width: Math.max(0, Math.min(implicitWidth, row.columns[2][1] - 72))
        height: 20
        verticalAlignment: Text.AlignVCenter
        visible: row.isFolder
        elide: Text.ElideRight
        text: row.line
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 12 }
    }
    Across {  // the columns after the pinned ones scroll across with the table's (R18.3)
        layout: row.layout
        shift: row.shift
        Cell {
            column: 3
            text: row.artist || "—"
            color: row.odd.indexOf("artist") >= 0 ? Theme.err : (row.artist ? Theme.cell : Theme.faint)
        }
        Cell { column: 4; text: row.album || "—"; color: row.album ? Theme.cell : Theme.faint }
        Cell {
            column: 5
            text: row.genre || "—"
            color: row.odd.indexOf("genre") >= 0 ? Theme.warn : (row.genre ? Theme.cell : Theme.faint)
        }
        Cell {
            column: 6
            text: row.year || "—"
            color: row.odd.indexOf("year") >= 0 ? Theme.warn : (row.year ? Theme.cell : Theme.faint)
        }
        Stars {
            x: row.columns[7][0]
            anchors.verticalCenter: parent.verticalCenter
            visible: !row.isFolder
            rating: row.rating
            reachable: false  // Ctrl+1 to Ctrl+5 and Ctrl+Backspace rate the selection (R6.9)
            settable: !row.isFolder
            later: row.rateLater
            onClicked: (star) => row.rated(star)
        }
        Cell { column: 8; text: row.time; color: Theme.muted; horizontalAlignment: Text.AlignRight }
        Chip {  // FROM PATH: a song's path-match chip, a folder's state chip
            objectName: row.isFolder ? "stateChip" : "pathChip"
            x: row.columns[9][0]
            anchors.verticalCenter: parent.verticalCenter
            visible: row.pathChip.text !== undefined
            label: row.pathChip.text || ""
            tone: row.pathChip.tone || "info"
            tip: row.pathChip.tip || ""
        }
    }
}
