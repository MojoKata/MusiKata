import QtQuick
import QtQuick.Controls.Basic
import "."

// A song on an album's or an artist's page (L02-album): its track number, or under the pointer a
// play button, or while it plays the playing mark; its title, the column the page adds (`extra`:
// the album, on an artist's page), its rating, its plays (R7.9) and length. A click on the play button or a double
// click plays it; a right click opens its menu (SongMenu). A click selects it (Ctrl/⌘ and Shift as
// everywhere, R2.6); selected, it is highlighted, and the current row is outlined while the list has
// the focus (R6.9). Its columns after the title scroll across with the page's table (Across,
// R18.3). Its mark (R2.8.2) sits in the narrow column before #, a click on it opening the
// Problems panel; a file that couldn't be read whose problem was ignored is dimmed.
// On an album's page, the first song of each disc has its disc's heading over it (`heading`,
// R2.6.3): no part of the row, it is never selected, and a click on it does nothing.
Item {
    id: row
    signal tapped(int modifiers)
    signal activated()
    signal menu()
    signal rated(int star)  // a star of its rating clicked (R10.2)
    signal problems()  // its mark clicked: the Problems panel on its song (R2.8.1)
    signal carry()  // a drag from it began: what it carries (DragSource), with `dragging` given
    property var dragging: null  // the drag bridge: the row itself is dragged, never its heading
    required property var columns       // [x, width] of each column: #, title, extra, rating, plays, time
    property var layout: ({ width: width, pinned: width, scrolls: false })  // narrow.columns's
    property real shift: 0              // how far the table is scrolled across
    property string rateLater: ""      // why its rating waits (Ratings.rateNote, R1.5.2)
    required property string path
    required property bool playing
    required property string track
    required property string title
    required property string album
    required property int rating
    required property string plays
    required property string time
    required property bool selected
    required property bool current
    property bool focused: false        // the list has the keyboard focus: the current row outlined
    readonly property bool ringed: current && focused && Theme.keyboard  // R18.2: the keys in use
    property bool showAlbum: false
    required property string mark       // its mark (R2.8.2): "warn", "err" or ""
    required property string problem    // the mark's tooltip: its problems in words
    required property bool dimmed       // a file that couldn't be read, its problem ignored
    property string heading: ""         // its disc's heading over it, the first of its disc (R2.6.3)
    property real headHeight: 28
    readonly property real headed: heading !== "" ? headHeight : 0
    readonly property real bodyHeight: 40
    height: headed + bodyHeight
    Accessible.role: Accessible.ListItem
    Accessible.name: row.title
    Accessible.selected: row.selected

    component Cell: Text {
        property int column
        x: row.columns[column][0]
        width: row.columns[column][1]
        height: row.bodyHeight
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        color: Theme.cell
        font { family: Theme.sans; pixelSize: 14; features: { "tnum": 1 } }
    }

    Heading { visible: row.headed > 0; width: row.width; height: row.headHeight; text: row.heading }
    Rectangle {  // the row itself, under its heading
        id: body
        y: row.headed
        width: row.width
        height: row.bodyHeight
        radius: 8
        color: row.selected ? Theme.sel : row.playing ? Theme.accentSoft : (hover.hovered ? Theme.hover : "transparent")
        border.color: Theme.accent
        border.width: row.ringed ? 1.5 : 0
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
        DragSource { dragging: row.dragging; onCarry: row.carry() }


        ProblemMark {  // the narrow mark column before # (L33)
            objectName: "rowMark"
            x: row.columns[0][0] - 24
            anchors.verticalCenter: parent.verticalCenter
            level: row.mark
            tip: row.problem
            onClicked: row.problems()
        }
        Cell {
            column: 0
            visible: !hover.hovered && !row.playing
            text: row.track
            color: Theme.muted
            horizontalAlignment: Text.AlignRight
        }
        Icon {
            x: row.columns[0][0] + row.columns[0][1] - size
            anchors.verticalCenter: parent.verticalCenter
            visible: row.playing && !hover.hovered
            name: "wave"
            size: 16
            color: Theme.accent
        }
        Item {
            x: row.columns[0][0] + row.columns[0][1] - 20
            width: 20
            height: row.bodyHeight
            visible: hover.hovered
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Play %1").arg(row.title)
            HoverHandler { id: playHover }
            ToolTip.visible: playHover.hovered
            ToolTip.text: qsTr("Play")
            ToolTip.delay: 400
            Icon { anchors.centerIn: parent; name: "play"; size: 14; color: Theme.text }
            TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: row.activated() }
        }
        Cell { column: 1; text: row.title; color: row.playing ? Theme.accentHi : Theme.text }
        Across {
            layout: row.layout
            shift: row.shift
            Cell { column: 2; visible: row.showAlbum; text: row.album; color: Theme.muted }
            Stars {
                x: row.columns[3][0]
                anchors.verticalCenter: parent.verticalCenter
                rating: row.rating
                size: 12
                reachable: false  // Ctrl+1 to Ctrl+5 and Ctrl+Backspace rate the selection (R6.9)
                settable: true
                later: row.rateLater
                onClicked: (star) => row.rated(star)
            }
            Cell { column: 4; text: row.plays; horizontalAlignment: Text.AlignRight }
            Cell { column: 5; text: row.time; color: Theme.muted; horizontalAlignment: Text.AlignRight }
        }
    }
}
