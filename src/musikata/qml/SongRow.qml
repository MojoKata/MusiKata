import QtQuick
import QtQuick.Controls.Basic
import "."

// A row of the Songs list: its checkbox, then what the model gives, laid out in the view's columns;
// the song playing has its title in the accent. Selected, it is highlighted (R2.6, L03); the current
// row is outlined while the list has the focus (R6.9). A click asks for it to be selected (Ctrl/⌘
// and Shift as everywhere), its checkbox for it to be added or taken away, a double click for it to
// be played, a right click for its menu (SongMenu). Its columns after the title scroll across with
// the table's (Across, R18.3). Its mark (R2.8.2) sits in the narrow column before #, a click on
// it opening the Problems panel; a file that couldn't be read whose problem was ignored is dimmed.
Rectangle {
    id: row
    signal tapped(int modifiers)
    signal toggled()
    signal activated()
    signal menu()
    signal rated(int star)  // a star of its rating clicked (R10.2)
    signal problems()  // its mark clicked: the Problems panel on its song (R2.8.1)
    required property var columns       // [x, width] of each column, from SongsView
    property var layout: ({ width: width, pinned: width, scrolls: false })  // narrow.columns's
    property real shift: 0              // how far the table is scrolled across
    property string rateLater: ""      // why its rating waits (Ratings.rateNote, R1.5.2)
    required property string path
    required property bool playing
    required property bool selected
    required property bool current
    property bool focused: false        // the list has the keyboard focus: the current row outlined
    readonly property bool ringed: current && focused && Theme.keyboard  // R18.2: the keys in use
    required property string track
    required property string title
    required property string artist
    required property string album
    required property string genre
    required property string year
    required property int rating
    required property string plays
    required property string time
    required property string mark       // its mark (R2.8.2): "warn", "err" or ""
    required property string problem    // the mark's tooltip: its problems in words
    required property bool dimmed       // a file that couldn't be read, its problem ignored
    height: 36
    radius: 6
    color: row.selected ? Theme.sel : (hover.hovered ? Theme.hover : "transparent")
    border.color: Theme.accent
    border.width: row.ringed ? 1.5 : 0
    Accessible.role: Accessible.ListItem
    Accessible.name: row.title
    Accessible.selected: row.selected
    opacity: row.dimmed ? 0.5 : 1

    HoverHandler { id: hover }
    // a file that couldn't be read whose problem was ignored: why it is dimmed, under the pointer
    // (L34; its `problem` then says so, problems.Marks.tip)
    ToolTip.visible: hover.hovered && row.dimmed
    ToolTip.text: row.problem
    ToolTip.delay: 400
    TapHandler {
        id: tap
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: row.tapped(tap.point.modifiers)
        onDoubleTapped: row.activated()
    }
    TapHandler { acceptedButtons: Qt.RightButton; onTapped: row.menu() }

    Check {
        reachable: false  // the list's keys select its rows (Ctrl+A all), R6.9
        x: 12
        anchors.verticalCenter: parent.verticalCenter
        mark: row.selected ? "all" : "none"
        onToggled: row.toggled()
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

    ProblemMark {  // the narrow mark column, between the checkbox and # (L33)
        objectName: "rowMark"
        x: row.columns[0][0] - 22
        anchors.verticalCenter: parent.verticalCenter
        level: row.mark
        tip: row.problem
        onClicked: row.problems()
    }
    Cell { column: 0; text: row.track; color: Theme.muted; horizontalAlignment: Text.AlignRight }
    Cell { column: 1; text: row.title; color: row.playing ? Theme.accentHi : Theme.text }
    Across {
        layout: row.layout
        shift: row.shift
        Cell { column: 2; text: row.artist }
        Cell { column: 3; text: row.album }
        Cell { column: 4; text: row.genre }
        Cell { column: 5; text: row.year || "—"; color: row.year ? Theme.cell : Theme.faint }
        Stars {
            objectName: "rowStars"
            x: row.columns[6][0]
            anchors.verticalCenter: parent.verticalCenter
            rating: row.rating
            reachable: false  // Ctrl+1 to Ctrl+5 and Ctrl+Backspace rate the selection (R6.9)
            settable: true
            later: row.rateLater
            onClicked: (star) => row.rated(star)
        }
        Cell { column: 7; text: row.plays; horizontalAlignment: Text.AlignRight }
        Cell { column: 8; text: row.time; color: Theme.muted; horizontalAlignment: Text.AlignRight }
    }
}
