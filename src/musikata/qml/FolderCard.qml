import QtQuick
import QtQuick.Controls.Basic
import "."

// A folder or a song in Folders' Cards mode (R2.9.4, L06-folders-cards, L26, L27), the one size
// for both (#148). A folder: a wide card with its cover at the left, its name and counts, and its
// state chip (R2.9.5: "Fixable" or "Untagged", how many files in its tooltip); tinted with its
// cover's colour (R6.2.2, `tints`), strongest on the left, by the cover. A song (`song`): the card
// untinted, its embedded cover (else a note) with a note badge, its name in the regular weight and
// its time. A song's mark (R2.8.2: amber, red for a file that couldn't be read, its problems in its
// tooltip, a click opening the Problems panel) and a folder's, of every song beneath it with its
// counts (R2.9.5), at its top right; a file that couldn't be read whose problem was ignored is
// dimmed, saying so under the pointer. A selected one is outlined, its check at the top right; a right click opens
// its menu (R2.9.6). The folder holding the song playing, or the song, is outlined, its cover
// carrying the spectrum's bars and the progress line (PlayingCover, R2.6.1).
Rectangle {
    id: card
    signal tapped(int modifiers)
    signal activated()
    signal toggled()
    signal menu()  // a right click: its songs' menu (SongMenu)
    signal problems()  // a song's mark clicked: the Problems panel on it (R2.8.1)
    required property string name
    required property string line
    required property string cover
    required property bool playing
    required property bool selected
    property var pathChip: ({})        // R2.9.5: its chip's text, tone and tip, {} for none
    property bool song: false           // a song's card, not a folder's (#148)
    property string mark: ""            // a song's mark, a folder's (R2.8.2, R2.9.5): "warn", "err", ""
    property string problem: ""         // its tooltip: a song's problems, a folder's counted
    property bool dimmed: false         // a file that couldn't be read, its problem ignored
    property alias loading: art.loading
    property var tints: null
    property var coverBars: null  // the window's bars for the cover of what's playing (R2.6.1)
    // a song's card is untinted (#148)
    readonly property string tint: card.tints !== null && !card.song ? (card.tints.revision, card.tints.of(card.cover)) : ""
    readonly property color base: hover.hovered ? Theme.raised : Theme.surface
    readonly property color shade: card.tint !== "" ? card.tint : card.base
    readonly property color leftShade: Qt.tint(card.base, Qt.rgba(card.shade.r, card.shade.g, card.shade.b, 0.7))
    readonly property color rightShade: Qt.tint(card.base, Qt.rgba(card.shade.r, card.shade.g, card.shade.b, 0.3))
    height: 96
    radius: 12
    color: card.base
    gradient: Gradient {
        orientation: Gradient.Horizontal
        GradientStop { position: 0; color: card.leftShade }
        GradientStop { position: 1; color: card.rightShade }
    }
    border.color: card.selected || card.playing ? Theme.accent : Theme.border
    border.width: card.selected ? 2 : 1
    Accessible.role: Accessible.ListItem
    Accessible.name: card.name + ", " + card.line
    Accessible.selected: card.selected
    opacity: card.dimmed ? 0.5 : 1
    HoverHandler { id: dimHover; enabled: card.dimmed }
    ToolTip.visible: dimHover.hovered
    ToolTip.text: qsTr("File cannot be read; its problem is ignored")
    ToolTip.delay: 400

    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler { acceptedButtons: Qt.RightButton; onTapped: card.menu() }
    TapHandler {
        id: tap
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: card.tapped(tap.point.modifiers)
        onDoubleTapped: card.activated()
    }

    Rectangle {  // a song with no embedded cover: a note in its picture's place
        x: art.x
        y: art.y
        width: art.width
        height: art.height
        radius: art.radius
        visible: card.song && card.cover === ""
        color: Theme.raised
        border.color: Theme.border
        Icon { anchors.centerIn: parent; name: "song"; size: 24; color: Theme.faint }
        PlayingCover { coverBars: card.coverBars; playing: card.playing && card.song && card.cover === ""; radius: art.radius }
    }
    Cover {
        id: art
        x: 12
        y: 12
        width: 72
        height: 72
        radius: 8
        visible: !card.song || card.cover !== ""
        matte: card.leftShade
        source: card.cover
        emptyText: ""
        emptyIcon: "folder"
        PlayingCover { coverBars: card.coverBars; playing: card.playing && art.visible; source: card.cover; radius: art.radius }
    }
    Rectangle {  // a song's badge: a note on a small disc at its picture's corner (#148)
        objectName: "songBadge"
        x: art.x + art.width - 14
        y: art.y + art.height - 14
        width: 20
        height: 20
        radius: 10
        visible: card.song
        color: Theme.raised
        border.color: Theme.borderStrong
        Icon { anchors.centerIn: parent; name: "song"; size: 11; color: Theme.muted }
    }
    Text {
        x: art.x + art.width + 16
        y: 16
        width: card.width - x - 44
        elide: Text.ElideRight
        text: card.name
        color: card.song && card.playing ? Theme.accentHi : Theme.text
        font { family: Theme.sans; pixelSize: 16; weight: card.song ? Font.Normal : Font.Bold }
    }
    Text {
        x: art.x + art.width + 16
        y: 42
        width: card.width - x - 16
        elide: Text.ElideRight
        text: card.line
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13; features: { "tnum": 1 } }
    }
    Chip {
        objectName: "stateChip"
        x: art.x + art.width + 16
        y: 64
        visible: !card.song && card.pathChip.text !== undefined
        label: card.pathChip.text || ""
        tone: card.pathChip.tone || "info"
        tip: card.pathChip.tip || ""
    }
    Rectangle {  // its mark (R2.8.2, R2.9.5), on a disc of the ground
        x: card.width - 12 - width - (check.visible ? 30 : 0)
        y: 12
        width: 20
        height: 20
        radius: 10
        visible: card.mark !== ""
        color: Theme.bg
        ProblemMark {
            objectName: "problemMark"
            anchors.centerIn: parent
            level: card.mark
            tip: card.problem
            onClicked: if (card.song) card.problems()
        }
    }
    Check {
        id: check
        reachable: false  // the list's keys select its rows (Ctrl+A all), R6.9
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 12
        round: true
        visible: hover.hovered || card.selected
        mark: card.selected ? "all" : "none"
        onToggled: card.toggled()
    }
}
