import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Shapes
import MusiKata
import "."

// The mini player (R15, M01-mini-players, M02-mini-player-menu, M05-mini-player-radial, M06): MusiKata's
// one window in mini-player mode (A1.8), shown in place of the full-size content, bound to the same
// Player bridge and models. The window is frameless then, its rounded card drawn inside a margin
// that holds its own shadow, in the design tokens of R6.2; the layout chosen (R15.3) is a component
// loaded into it. It is moved by dragging the strip where × and the pin sit, nothing marking it
// (miniplayer.drag_strip: startSystemMove), and resized from its edges (startSystemResize) within
// its layout's limits; its menu's Move and Size do the same by the arrow keys (R18.2); Stay on top
// is its pin (R15.2). Its menus, windows of their own, take their sizes at the interface's scale.
// Every layout has shuffle, previous, play/pause, next, repeat and ⋮ (its menu, as a right-click
// opens it), × (which closes MusiKata, as in full size) and the pin; no MusiKata icon: its menu, F6
// and Ctrl+Shift+M turn it back to full size. Cover's and Analyzer's, and their song, rest out of
// sight until the mouse moves or a key is pressed (R15.4, Fading). Disc's ring seeks (R11.2); the
// radial layouts, laid out as the Disc, have a radial analyzer in its place (R11.5; Radial cymatic
// a sand plate in the ring's place, its rays round it, R11.6) and a thin
// progress line that doesn't seek. The wheel over it changes the volume; Space, ← / → and Ctrl+→ /
// Ctrl+← work while it has focus (the window's F6, Ctrl+Shift+M, Ctrl+F6 and Ctrl+Q too,
// Main.qml's); no key chooses a layout, its menu and Ctrl+F6 do. Songs dropped onto it are added to
// the queue to play next, as on the bar's queue button (R7.2, R6.10). Its visuals are the full-size
// window's items at a smaller size (R15.5): they stop when it is hidden, minimized, covered as far
// as Qt can tell (`mini.exposed`), or paused. What every text says, where it is and what it keeps
// are miniplayer.py's.
Item {
    id: miniWin
    objectName: "miniPlayer"
    required property var mini         // miniplayer.MiniPlayer
    required property var player
    property var waveforms: null       // the Card's and Details' waveform (R11.2)
    property var tints: null           // the cover's colour (R6.2.2)
    property var ratings: null         // the Card's and Details' stars (R10.2)
    property var dragging: null        // songs dropped on it (R7.2)
    property var now: null             // the analyzer's bands and speed (R11.3.1)
    property bool buttonTip: false     // a button's tooltip shown (the pin's): the Remote's waits
    readonly property var host: Window.window  // the window it is the content of, as it is moved
    readonly property bool active: Window.active
    readonly property var words: mini.words
    readonly property var sleep: player.sleepTimer  // R7.10
    readonly property bool hasSong: mini.hasSong
    readonly property string cover: words.cover || ""
    readonly property string tintName: tints !== null && cover !== "" ? (tints.revision, tints.of(cover)) : ""
    readonly property color tint: tintName !== "" ? tintName : Theme.surface
    readonly property bool drawing: player.playing && mini.exposed  // R15.5
    readonly property int m: mini.margin
    // Cover's and Analyzer's song and controls: shown on a mouse move or key press, at rest two
    // seconds after the mouse stops (resting.controls_shown, R15.4)
    readonly property bool showing: mini.controls
    // its right-click menus' sizes at the interface's scale: windows of their own, which the
    // scale of its content doesn't reach (miniplayer.menu_sizes, R18.3)
    readonly property var sizes: mini.menu
    onVisibleChanged: if (!visible) { menu.close(); sleepMenu.close() }
    onActiveChanged: if (!active) mini.endKeys()  // Move or Size ends as the window is left

    // ---------- the shadow, the card, and what every layout shares ----------

    Repeater {  // its own shadow (R15.2): soft rings under the card, a little below it
        model: 6
        Rectangle {
            required property int index
            x: miniWin.m - index * 2
            y: miniWin.m - index * 2 + 3
            width: card.width + index * 4
            height: card.height + index * 4
            radius: card.radius + index * 2
            color: "transparent"
            border.width: 2
            border.color: Qt.rgba(0, 0, 0, 0.11 - index * 0.016)
        }
    }

    Rectangle {
        id: card
        objectName: "miniCard"
        x: miniWin.m
        y: miniWin.m
        width: miniWin.width - 2 * miniWin.m
        height: miniWin.height - 2 * miniWin.m
        radius: mini.layout === "cover" ? Math.min(width, height) * 0.0533 : mini.radius
        color: ({ card: Theme.surface, details: Theme.surface, analyzer: Theme.bg, cover: Theme.surface })[mini.layout] || Theme.side
        // a drag over it, or Move or Size on (R15.2): outlined in the accent
        border.color: miniWin.mini.keying !== "" || (miniWin.dragging !== null && miniWin.dragging.target === "queue:1") ? Theme.accent : Theme.borderStrong
        border.width: miniWin.mini.keying !== "" || (miniWin.dragging !== null && miniWin.dragging.target === "queue:1") ? 2 : 1
        Accessible.role: Accessible.Pane
        Accessible.name: qsTr("Mini player")
        MouseArea {  // anywhere not a control: the menu, the volume (R15.4)
            id: grip
            objectName: "miniGrip"
            anchors.fill: parent
            acceptedButtons: Qt.RightButton
            onPressed: (mouse) => miniWin.popupBy(menu, grip, mouse.x, mouse.y, 0, 0, 0, false, false)
            onWheel: (wheel) => miniWin.mini.wheel(wheel.angleDelta.y)
        }
        MouseArea {  // the strip where × and the pin sit: moved by dragging it (R15.2, M03), once
            // past the platform's distance, so a click on × or the pin is theirs; nothing marks it
            id: dragStrip
            objectName: "miniDragStrip"
            readonly property var box: (miniWin.mini.layout, miniWin.mini.dragStrip(card.width, card.height))
            property point from
            property bool moving: false
            x: box.x
            y: box.y
            width: box.width
            height: box.height
            Accessible.ignored: true
            onPressed: (mouse) => { dragStrip.from = Qt.point(mouse.x, mouse.y); dragStrip.moving = false }
            onPositionChanged: (mouse) => {
                if (!dragStrip.moving && miniWin.mini.moves(mouse.x - dragStrip.from.x, mouse.y - dragStrip.from.y)) {
                    dragStrip.moving = true
                    miniWin.mini.move()
                }
            }
            onWheel: (wheel) => miniWin.mini.wheel(wheel.angleDelta.y)
        }
        DropArea {  // songs dropped on it play next, as on the bar's queue button (R7.2)
            objectName: "miniDrop"
            anchors.fill: parent
            enabled: miniWin.dragging !== null
            onEntered: (drag) => drag.accepted = miniWin.dragging.enter("queue", 1, drag.getDataAsString(miniWin.dragging.mime), drag.urls)
            onExited: miniWin.dragging.leave("queue", 1)
            onDropped: (drop) => { if (miniWin.dragging.drop("queue", 1, drop.getDataAsString(miniWin.dragging.mime), drop.urls)) drop.accept(Qt.CopyAction) }
        }
        // each layout made the first time it is chosen and kept, shown while it is the one chosen:
        // a QML item of a Python type (the spectrum, the Disc, the waveform, the analyzers) is
        // never destroyed while its window lives, since PySide keeps its wrapper (A1.3)
        Repeater {
            model: [
                { name: "analyzer", layout: analyzerLayout }, { name: "card", layout: cardLayout },
                { name: "cover", layout: coverLayout }, { name: "details", layout: details },
                { name: "disc", layout: disc }, { name: "radial_breath", layout: radialBreath },
                { name: "radial_cymatic", layout: radialCymatic }, { name: "radial_ripple", layout: radialRipple }, { name: "radial_scope", layout: radialScope },
                { name: "radial_wave", layout: radialWave }, { name: "remote", layout: remote },
                { name: "strip", layout: strip }
            ]
            Loader {
                id: layoutLoader
                required property var modelData
                readonly property bool chosen: miniWin.mini.layout === modelData.name
                property bool made: false
                objectName: chosen ? "miniLayout" : ""
                anchors.fill: parent
                visible: chosen
                active: chosen || made
                onActiveChanged: if (active) made = true
                Component.onCompleted: if (active) made = true
                sourceComponent: modelData.layout
            }
        }
        Rectangle {  // the card's edge over what it holds
            anchors.fill: parent
            radius: card.radius
            color: "transparent"
            border.color: card.border.color
            border.width: card.border.width
        }
    }

    // resized from its edges within its layout's limits (R15.2): a grip straddling each edge and
    // corner, where the layout can change that way
    component ResizeEdge: MouseArea {
        property int edges
        property bool across: (edges & (Qt.LeftEdge | Qt.RightEdge)) !== 0
        property bool down: (edges & (Qt.TopEdge | Qt.BottomEdge)) !== 0
        enabled: (!across || miniWin.mini.limits.minimumWidth < miniWin.mini.limits.maximumWidth)
                 && (!down || miniWin.mini.limits.minimumHeight < miniWin.mini.limits.maximumHeight)
        cursorShape: across && down ? ((edges === (Qt.LeftEdge | Qt.TopEdge) || edges === (Qt.RightEdge | Qt.BottomEdge)) ? Qt.SizeFDiagCursor : Qt.SizeBDiagCursor)
                     : across ? Qt.SizeHorCursor : Qt.SizeVerCursor
        onPressed: miniWin.host.startSystemResize(edges)
    }
    ResizeEdge { edges: Qt.LeftEdge; x: miniWin.m - 5; y: miniWin.m + 10; width: 8; height: card.height - 20 }
    ResizeEdge { edges: Qt.RightEdge; x: miniWin.width - miniWin.m - 3; y: miniWin.m + 10; width: 8; height: card.height - 20 }
    ResizeEdge { edges: Qt.TopEdge; x: miniWin.m + 10; y: miniWin.m - 5; width: card.width - 20; height: 8 }
    ResizeEdge { edges: Qt.BottomEdge; x: miniWin.m + 10; y: miniWin.height - miniWin.m - 3; width: card.width - 20; height: 8 }
    ResizeEdge { edges: Qt.LeftEdge | Qt.TopEdge; x: miniWin.m - 5; y: miniWin.m - 5; width: 14; height: 14 }
    ResizeEdge { edges: Qt.RightEdge | Qt.TopEdge; x: miniWin.width - miniWin.m - 9; y: miniWin.m - 5; width: 14; height: 14 }
    ResizeEdge { edges: Qt.LeftEdge | Qt.BottomEdge; x: miniWin.m - 5; y: miniWin.height - miniWin.m - 9; width: 14; height: 14 }
    ResizeEdge { edges: Qt.RightEdge | Qt.BottomEdge; x: miniWin.width - miniWin.m - 9; y: miniWin.height - miniWin.m - 9; width: 14; height: 14 }

    // ---------- the parts ----------

    // a tooltip, a window of its own at the interface's scale (miniplayer.menu_sizes), placed on the
    // screen the window is on (miniplayer.MiniPlayer.tipAt): Qt holds such a window on the screen
    // under its top left corner, the primary one when none is (#148). Below what it tells of, `gap`
    // from it and their right ends met (above it where there's no room below); `beside` it, `top`
    // down it, left of it (right of it where there's no room at the left)
    component Tip: ToolTip {
        id: tip
        property bool beside: false
        property real top: 0
        property real gap: 4
        popupType: Popup.Window
        delay: 600
        font.pixelSize: miniWin.sizes.tip
        onAboutToShow: miniWin.placeTip(tip)
        onWidthChanged: if (visible) miniWin.placeTip(tip)
        onHeightChanged: if (visible) miniWin.placeTip(tip)
    }
    function placeTip(t) {
        const by = t.parent
        const from = by.mapToGlobal(0, t.beside ? t.top : 0)
        const to = by.mapToGlobal(by.width, t.beside ? t.top : by.height)
        const at = miniWin.mini.tipAt(from.x, from.y, to.x - from.x, to.y - from.y, t.width,
                                      t.height, t.gap * miniWin.mini.scale, t.beside)
        const local = by.mapFromGlobal(at.x, at.y)
        t.x = local.x
        t.y = local.y
    }
    // an icon button: × and the pin, previous and next, shuffle and repeat
    component Button: Item {
        id: button
        signal clicked()
        property string icon
        property string name
        property real size: 15
        property color tint: Theme.text
        property color tintOn: Theme.accentHi  // its colour while on
        property bool on: false
        property bool active: true
        property string tip: ""  // its tooltip (the pin's, naming its state: M04)
        width: Math.max(24, size + 10)
        height: width
        opacity: active ? 1 : 0.4
        Accessible.role: Accessible.Button
        Accessible.name: button.name
        Rectangle { anchors.fill: parent; radius: width / 2; color: hover.hovered && button.active ? Theme.hover : "transparent"; opacity: 0.8 }
        Icon { anchors.centerIn: parent; name: button.icon; size: button.size; color: button.on ? button.tintOn : button.tint }
        HoverHandler { id: hover; cursorShape: button.active ? Qt.PointingHandCursor : Qt.ArrowCursor }
        TapHandler { enabled: button.active; onTapped: button.clicked() }
        Ring { reachable: button.active; onActivated: button.clicked() }
        Tip {  // below it, right ends met, as the Remote's a window of its own (it reaches past the card)
            visible: hover.hovered && button.tip !== ""
            text: button.tip
        }
        onHoveredTipChanged: miniWin.buttonTip = hoveredTip
        readonly property bool hoveredTip: hover.hovered && button.tip !== ""
        // under the pointer, or given the focus by Tab (not by a click): Cover's and Analyzer's
        // stay (R15.4)
        readonly property bool holding: hover.hovered
                                        || (button.activeFocus && Theme.keyboard && Theme.tabbed === button)
        onHoldingChanged: miniWin.mini.hold(holding)
    }
    // play/pause: the light round button (M01)
    component PlayButton: Rectangle {
        id: play
        property real size: 34
        property bool overPicture: false  // over a cover: white in either theme (M01)
        objectName: "miniPlayPause"
        width: size
        height: size
        radius: size / 2
        color: overPicture ? Theme.picture : Theme.text
        opacity: miniWin.hasSong ? 1 : 0.4
        Accessible.role: Accessible.Button
        Accessible.name: miniWin.player.playing ? qsTr("Pause") : qsTr("Play")
        Icon {
            anchors.centerIn: parent
            anchors.horizontalCenterOffset: miniWin.player.playing ? 0 : 1
            name: miniWin.player.playing ? "pause" : "play"
            size: play.size * 0.44
            color: play.overPicture ? Theme.pictureInk : Theme.bar
        }
        HoverHandler { id: playHover; cursorShape: miniWin.hasSong ? Qt.PointingHandCursor : Qt.ArrowCursor }
        TapHandler { enabled: miniWin.hasSong; onTapped: miniWin.mini.playPause() }
        Ring { reachable: miniWin.hasSong; onActivated: miniWin.mini.playPause() }
        Tip {  // as a Button's
            visible: playHover.hovered
            text: Theme.keyed(miniWin.player.playing ? qsTr("Pause") : qsTr("Play"), "play")
        }
        onHoveredTipChanged: miniWin.buttonTip = hoveredTip  // the Remote's tooltip waits, as over a Button
        readonly property bool hoveredTip: playHover.hovered
        readonly property bool holding: playHover.hovered
                                        || (play.activeFocus && Theme.keyboard && Theme.tabbed === play)
        onHoldingChanged: miniWin.mini.hold(holding)
    }
    // Cover's and Analyzer's song and controls (R15.4): faded in as they show, out at rest, at
    // once with Reduce motion on (resting.fade_ms); gone at rest, so nothing hidden takes a
    // click or the focus
    component Fading: Item {
        id: fading
        anchors.fill: parent
        opacity: miniWin.showing ? 1 : 0
        visible: opacity > 0
        Behavior on opacity {
            NumberAnimation { duration: fading.opacity === 0 ? miniWin.mini.fade[0] : miniWin.mini.fade[1] }
        }
    }
    // shuffle, previous, play/pause, next, repeat, then ⋮ for its menu (R15.4, M01), at the
    // x-centres `xs` of its row, in that order
    component Controls: Item {
        id: controls
        property var xs: [0, 0, 0, 0, 0, 0]
        property real play: 34
        property real iconSize: 15
        property real sideSize: 15     // shuffle's, repeat's and ⋮'s
        property bool overPicture: false  // over a cover (Cover's): white in either theme (M01)
        property color tint: overPicture ? Theme.picture : Theme.text
        property color dim: overPicture ? Theme.pictureDim : Theme.muted  // shuffle, repeat and ⋮
        property color accent: overPicture ? Theme.pictureAccent : Theme.accentHi  // shuffle, repeat on
        height: play
        Button {
            objectName: "miniShuffle"
            anchors.verticalCenter: parent.verticalCenter
            x: controls.xs[0] - width / 2
            icon: "shuffle"
            name: miniWin.player.shuffleName
            tip: miniWin.player.shuffleName
            size: controls.sideSize
            tint: controls.dim
            tintOn: controls.accent
            on: miniWin.player.shuffle
            onClicked: miniWin.player.toggleShuffle()
        }
        Button {
            objectName: "miniPrevious"
            anchors.verticalCenter: parent.verticalCenter
            x: controls.xs[1] - width / 2
            icon: "prev"
            name: qsTr("Previous")
            tip: Theme.keyed(qsTr("Previous"), "previous")
            size: controls.iconSize
            tint: controls.tint
            active: miniWin.hasSong
            onClicked: miniWin.player.previous()
        }
        PlayButton {
            size: controls.play
            x: controls.xs[2] - width / 2
            anchors.verticalCenter: parent.verticalCenter
            overPicture: controls.overPicture
        }
        Button {
            objectName: "miniNext"
            anchors.verticalCenter: parent.verticalCenter
            x: controls.xs[3] - width / 2
            icon: "next"
            name: qsTr("Next")
            tip: miniWin.player.nextNote || Theme.keyed(qsTr("Next"), "next")  // as the bar's (R2.10)
            size: controls.iconSize
            tint: controls.tint
            active: miniWin.player.path !== "" && miniWin.player.nextNote === ""
            onClicked: miniWin.player.next()
        }
        Button {
            id: repeat
            objectName: "miniRepeat"
            anchors.verticalCenter: parent.verticalCenter
            x: controls.xs[4] - width / 2
            icon: "repeat"
            name: miniWin.player.repeatName
            tip: miniWin.player.repeatName
            size: controls.sideSize
            tint: controls.dim
            tintOn: controls.accent
            on: miniWin.player.repeat !== "off"
            onClicked: miniWin.player.cycleRepeat()
            Rectangle {  // repeat One's mark, as the bar's (R6.5)
                visible: miniWin.player.repeat === "one"
                x: repeat.width - 10
                y: 0
                width: 11
                height: 11
                radius: 5.5
                color: Theme.accentSoft
                Text {
                    anchors.centerIn: parent
                    text: "1"
                    color: Theme.accentHi
                    font { family: Theme.sans; pixelSize: 8; weight: Font.Bold }
                }
            }
        }
        Button {
            id: more
            objectName: "miniMore"
            anchors.verticalCenter: parent.verticalCenter
            x: controls.xs[5] - width / 2
            icon: "more"
            name: qsTr("More")
            tip: qsTr("More")
            size: controls.sideSize + 1
            tint: controls.dim
            Accessible.role: Accessible.ButtonMenu
            onClicked: miniWin.openMenu(more)
        }
    }
    // the pin (R15.2, M04): its four states' looks, its tooltip naming the state, a click the next
    component Pin: Button {
        objectName: "miniPin"
        icon: miniWin.mini.pinIcon
        name: miniWin.mini.pinTip
        tip: miniWin.mini.pinTip
        size: 13
        tint: Theme.muted
        on: miniWin.mini.pin !== "off"
        onClicked: miniWin.mini.cyclePin()
    }
    component Close: Button {  // MusiKata closes, as in full size (R15.1)
        objectName: "miniClose"
        icon: "close"
        name: qsTr("Close MusiKata")
        tip: Theme.keyed(qsTr("Close MusiKata"), "quit")
        size: 11
        tint: Theme.muted
        onClicked: miniWin.mini.quit()
    }
    // the progress as a line along the card's foot, inside its rounded corners
    component Progress: Item {
        id: line
        property real thick: 3
        property bool green: false
        objectName: "miniProgress"
        anchors.fill: parent
        Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: "transparent"
                fillColor: Qt.rgba(0, 0, 0, 0.4)
                PathSvg { path: miniWin.mini.progressPath(line.width, line.height, card.radius, line.thick, 1) }
            }
            ShapePath {
                strokeColor: "transparent"
                fillColor: line.green ? Theme.progress : "transparent"
                fillGradient: line.green ? null : sweep
                PathSvg { path: miniWin.mini.progressPath(line.width, line.height, card.radius, line.thick, miniWin.player.progress) }
            }
            LinearGradient {
                id: sweep
                x1: 0; y1: 0; x2: Math.max(1, line.width * miniWin.player.progress); y2: 0
                GradientStop { position: 0; color: Theme.cyan }
                GradientStop { position: 0.6; color: Theme.accent }
                GradientStop { position: 1; color: Theme.pink }
            }
        }
    }
    // the ten-bar spectrum (R15.3: R11.3's bands gathered into ten), a quiet bar a dot
    component Bars: CoverSpectrum {
        objectName: "miniSpectrum"
        width: 48
        height: 24
        bars: 10
        pad: 0
        gap: 2
        least: 4
        colours: [Theme.cyan, Theme.accent, Theme.pink]
        player: miniWin.player
        playing: miniWin.drawing
        Accessible.role: Accessible.Animation
        Accessible.name: qsTr("Spectrum")
    }
    component Time: Text {
        objectName: "miniTime"
        text: miniWin.player.positionText
        color: Theme.muted
        font { family: Theme.mono; pixelSize: 11; features: { "tnum": 1 } }
    }
    // a cover with its corners rounded by the cover provider (covers.py: the window's corners have
    // nothing behind them for Cover.qml's matte), or the empty tile; cut by the provider to its
    // box's shape first, so a crop here never cuts the corners off (Cover's, the Card's: #150),
    // `share` of its box's shorter side their radius
    component Art: Item {
        id: art
        property real share: 0.05
        property bool topOnly: false   // only its top corners rounded (the Card's)
        property int sourceSide: 256
        readonly property bool loading: image.status === Image.Loading
        readonly property string wide: (width / Math.max(1, height)).toFixed(3)
        Image {
            id: image
            anchors.fill: parent
            source: miniWin.cover !== "" ? miniWin.cover + (art.topOnly ? "?top=" : "?round=") + art.share
                                           + "&wide=" + art.wide : ""
            sourceSize: Qt.size(art.sourceSide, art.sourceSide)
            fillMode: Image.PreserveAspectCrop
            retainWhileLoading: true  // the one before kept as it is resized, never a blank
            asynchronous: true
            smooth: true
        }
        Rectangle {
            anchors.fill: parent
            visible: image.status !== Image.Ready && !art.loading
            radius: art.share * Math.min(width, height)
            color: Theme.raised
            border.color: Theme.borderStrong
            Icon { anchors.centerIn: parent; name: "album"; size: Math.min(28, art.width / 3); color: Theme.faint }
        }
    }
    component Title: Text {
        elide: Text.ElideRight
        color: Theme.text
        text: miniWin.words.title || ""
        font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
    }
    component Line: Text {
        elide: Text.ElideRight
        color: Theme.muted
        text: miniWin.words.line || ""
        font { family: Theme.sans; pixelSize: 12 }
    }

    // the pin and × at the top right, in the strip that moves the window (M01, M03)
    component Chrome: Item {
        anchors.fill: parent
        Pin { x: parent.width - 46 - width / 2; y: 19 - height / 2 }
        Close { x: parent.width - 20 - width / 2; y: 19 - height / 2 }
    }
    // the same over a picture (Cover, Card): white on a dark pill in either theme, the pin's states
    // told apart by their looks alone (M04)
    component ChromeOver: Rectangle {
        x: parent.width - 66
        y: 8
        width: 58
        height: 24
        radius: 12
        color: Qt.rgba(0, 0, 0, 0.45)
        Pin { anchors.verticalCenter: parent.verticalCenter; x: 16 - width / 2; tint: Theme.picture; tintOn: Theme.picture }
        Close { anchors.verticalCenter: parent.verticalCenter; x: 42 - width / 2; tint: Theme.picture }
    }

    // ---------- the right half of the Strip, and the Remote (R15.3) ----------

    component RightHalf: Item {
        width: 330
        height: 76
        Bars { x: 0; y: 16 }
        Time { x: 0; y: 44 }
        Controls { y: 38 - height / 2; xs: [84, 122, 162, 202, 240, 276]; play: 34 }
        Close { x: 310 - width / 2; y: 20 - height / 2 }
        Pin { x: 310 - width / 2; y: 54 - height / 2 }
    }
    Component {
        id: strip
        Item {
            objectName: "miniStrip"
            Cover { x: 10; y: 10; width: 56; height: 56; radius: 9; matte: card.color; source: miniWin.cover; sourceSide: 128; emptyText: "" }
            Title { objectName: "miniTitle"; x: 78; y: 15; width: right.x - 16 - x }
            Line { objectName: "miniLine"; x: 78; y: 37; width: right.x - 16 - x }
            RightHalf { id: right; x: parent.width - width }
            Progress { }
        }
    }
    Component {
        id: remote
        Item {
            objectName: "miniRemote"
            RightHalf { x: parent.width - width }
            Progress { }
            HoverHandler { id: remoteHover }
            Tip {  // the song it doesn't name (M02): left of it, 22 down
                objectName: "miniTooltip"
                visible: remoteHover.hovered && text !== "" && !miniWin.buttonTip  // not over the pin's
                beside: true
                top: 22
                gap: 12
                text: miniWin.words.tooltip || ""
            }
        }
    }

    // ---------- Cover (R15.3) ----------

    Component {
        id: coverLayout
        Item {
            id: coverItem
            objectName: "miniCoverLayout"
            Art { anchors.fill: parent; share: 0.0533; sourceSide: 512 }
            Rectangle {  // the dark gradient its words and controls show over
                y: parent.height * 0.3
                width: parent.width
                height: parent.height * 0.7
                radius: card.radius
                opacity: coverControls.opacity
                visible: opacity > 0
                gradient: Gradient {
                    GradientStop { position: 0; color: "transparent" }
                    GradientStop { position: 0.4; color: Qt.rgba(0, 0, 0, 0.55) }
                    GradientStop { position: 1; color: Qt.rgba(0, 0, 0, 0.88) }
                }
            }
            CoverSpectrum {  // bars over its lower part (as R11.4.3), as the playing covers' (R2.6.1)
                objectName: "miniCoverSpectrum"
                width: parent.width
                height: parent.height * 0.3
                y: parent.height - 8 - height
                // black or white as reads on the cover, each over a halo in the other (tints.shade)
                shade: miniWin.tints !== null && miniWin.cover !== ""
                       ? (miniWin.tints.revision, miniWin.tints.shade(miniWin.cover)) || "white" : "white"
                least: miniWin.hasSong ? 2 : 0  // paused, a stub each, still
                player: miniWin.player
                playing: miniWin.drawing
            }
            Progress { green: true }
            Fading {  // its song, its controls, × and the pin (R15.4)
                id: coverControls
                objectName: "miniCoverControls"
                ChromeOver { }
                Text {
                    objectName: "miniTitle"
                    x: 18
                    y: parent.height - 120
                    width: parent.width - 36
                    elide: Text.ElideRight
                    text: miniWin.words.title || ""
                    color: Theme.picture  // over the dark gradient, in either theme
                    font { family: Theme.sans; pixelSize: 18; weight: Font.Bold }
                }
                Text {
                    objectName: "miniLine"
                    x: 18
                    y: parent.height - 94
                    width: parent.width - 36
                    elide: Text.ElideRight
                    text: miniWin.words.line || ""
                    color: Theme.pictureDim
                    font { family: Theme.sans; pixelSize: 12 }
                }
                Controls {  // play/pause at the middle, the five a step apart, ⋮ at the right
                    // end (M01, R15.4): at M01's 300 wide ⋮ is a step after repeat; narrower,
                    // the row M01 draws at that width's share of it (#150)
                    readonly property real k: Math.min(1, parent.width / 300)
                    readonly property real c: parent.width / 2
                    readonly property real step: 42 * k
                    y: parent.height - 42 - height / 2
                    width: parent.width
                    xs: [c - 2 * step, c - step, c, c + step, c + 2 * step, parent.width - 24 * k]
                    play: 34 * k
                    iconSize: 15 * k
                    sideSize: 15 * k
                    overPicture: true
                }
            }
        }
    }

    // ---------- Card and Details (R15.3) ----------

    component Upright: Item {
        id: upright
        property bool art: true       // the Card's cover, edge to edge at its top
        // the cover as wide as the card and as tall as the room above its words: a square at
        // M01's 300 × 512, cut to the card's shape otherwise, so it is edge to edge at the top at
        // every size and the controls sit 44 above the card's foot, as Details' do (M01, #150)
        readonly property real artHeight: Math.max(120, height - 212)
        readonly property real wordsTop: art ? artHeight + 16 : 44
        Rectangle {  // the cover's colour from the top (R6.2.2)
            anchors.fill: parent
            radius: card.radius
            visible: miniWin.tintName !== ""
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(miniWin.tint.r, miniWin.tint.g, miniWin.tint.b, 0.32) }
                GradientStop { position: 0.7; color: "transparent" }
            }
        }
        Art {  // its top corners the card's
            objectName: "miniArt"
            visible: upright.art
            width: parent.width
            height: upright.artHeight
            topOnly: true
            share: card.radius / Math.max(1, Math.min(width, height))
            sourceSide: 512
        }
        Rectangle { visible: upright.art; y: upright.artHeight - 1; width: parent.width; height: 1; color: Qt.rgba(0, 0, 0, 0.4) }
        Loader {  // the pin and ×: over the cover, or plain in the top strip
            anchors.fill: parent
            sourceComponent: upright.art ? chromeOver : chrome
        }
        Component { id: chromeOver; Item { ChromeOver { } } }
        Component { id: chrome; Chrome { } }
        Text {
            objectName: "miniKicker"
            x: 16
            y: upright.wordsTop
            width: parent.width - 32
            elide: Text.ElideRight
            text: miniWin.words.kicker || ""
            color: Qt.tint(Theme.text, Qt.rgba(Theme.cyan.r, Theme.cyan.g, Theme.cyan.b, 0.3))
            font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; capitalization: Font.AllUppercase; letterSpacing: 0.3 }
        }
        Text {
            objectName: "miniTitle"
            x: 16
            y: upright.wordsTop + 16
            width: parent.width - 32 - 80
            elide: Text.ElideRight
            text: miniWin.words.title || ""
            color: Theme.text
            font { family: Theme.sans; pixelSize: 21; weight: Font.ExtraBold }
        }
        Stars {
            objectName: "miniRating"
            x: parent.width - 16 - width
            y: upright.wordsTop + 24
            visible: miniWin.hasSong
            rating: miniWin.player.rating
            size: 11
            spacing: 2.5
            settable: miniWin.ratings !== null && miniWin.player.path !== ""
            later: miniWin.ratings !== null ? miniWin.ratings.rateNote : ""  // R1.5.2
            onClicked: (star) => miniWin.ratings.ratePlaying(miniWin.player, star)
        }
        Text {
            objectName: "miniDetails"
            x: 16
            y: upright.wordsTop + 48
            width: parent.width - 32
            elide: Text.ElideRight
            text: miniWin.words.details || ""
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 12 }
        }
        Item {  // the waveform as the seek bar (R11.2)
            id: seek
            objectName: "miniSeek"
            x: 16
            y: upright.wordsTop + 78
            width: parent.width - 32
            height: 34
            enabled: miniWin.player.seekable
            readonly property bool loading: miniWin.waveforms !== null && miniWin.waveforms.loading
            Accessible.role: Accessible.Slider
            Accessible.name: miniWin.player.timeName
            Waveform {
                objectName: "miniWaveform"
                y: 4
                width: parent.width
                height: 26
                source: miniWin.waveforms
                progress: miniWin.player.progress
                barWidth: 2
                gap: 1.2
                playedFrom: Theme.cyan
                playedMid: Theme.accent
                playedTo: Theme.pink
                rest: Theme.borderStrong
            }
            Rectangle {
                visible: miniWin.player.path !== ""
                x: Math.round(miniWin.player.progress * (seek.width - width))
                width: 2
                height: seek.height
                radius: 1
                color: Theme.text
            }
            MouseArea {
                anchors.fill: parent
                preventStealing: true
                cursorShape: seek.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                onPressed: (mouse) => miniWin.player.seekTo(mouse.x / width)
                onPositionChanged: (mouse) => { if (pressed) miniWin.player.seekTo(mouse.x / width) }
            }
        }
        Time { x: 16; y: upright.wordsTop + 112 }
        Text {
            objectName: "miniLength"
            x: parent.width - 16 - width
            y: upright.wordsTop + 112
            text: miniWin.player.lengthText
            color: Theme.muted
            font { family: Theme.mono; pixelSize: 11; features: { "tnum": 1 } }
        }
        Controls {  // play/pause centred, ⋮ right after repeat, a step apart (M01, R15.4): a
            // step whose room between the buttons is the other layouts', the reason the layout is
            // no narrower than 300 (miniplayer.LAYOUTS)
            y: upright.wordsTop + 152 - height / 2
            width: parent.width
            readonly property real c: width / 2
            xs: [c - 84, c - 42, c, c + 42, c + 84, c + 126]
            play: 40
            iconSize: 17
            sideSize: 16
        }
    }
    Component { id: cardLayout; Upright { objectName: "miniCardLayout" } }
    Component { id: details; Upright { objectName: "miniDetailsLayout"; art: false } }

    // ---------- Analyzer (R15.3) ----------

    Component {
        id: analyzerLayout
        Item {
            id: an
            objectName: "miniAnalyzerLayout"
            readonly property color ground: Qt.tint(Theme.bg, Qt.rgba(Theme.accentSoft.r, Theme.accentSoft.g, Theme.accentSoft.b, 0.12))
            Rectangle {
                anchors.fill: parent
                radius: card.radius
                gradient: Gradient {
                    GradientStop { position: 0; color: Theme.bg }
                    GradientStop { position: 1; color: Qt.tint(Theme.bg, Qt.rgba(Theme.accentSoft.r, Theme.accentSoft.g, Theme.accentSoft.b, 0.25)) }
                }
            }
            Analyzer {  // a small 3D analyzer (R11.3)
                objectName: "miniAnalyzer"
                x: 12
                y: 14
                width: parent.width - 24
                height: parent.height - 24
                player: miniWin.player
                playing: miniWin.drawing
                bands: miniWin.now !== null ? miniWin.now.analyzerBands : 96
                seconds: miniWin.now !== null ? miniWin.now.analyzerSeconds : 3
                front: Theme.cyan
                back: Theme.accent
                background: an.ground
                Accessible.role: Accessible.Animation
                Accessible.name: qsTr("3D analyzer")
            }
            Progress { thick: 2 }
            Fading {  // the song, its controls, × and the pin over it (R15.4)
                objectName: "miniAnalyzerControls"
                Rectangle {  // the song's card, top left
                    x: 10
                    y: 10
                    width: Math.min(236, parent.width - 90)
                    height: 50
                    radius: 12
                    color: Qt.rgba(Theme.bar.r, Theme.bar.g, Theme.bar.b, 0.72)
                    border.color: Theme.border
                    Cover { x: 7; y: 7; width: 36; height: 36; radius: 6; matte: parent.color; source: miniWin.cover; sourceSide: 128; emptyText: "" }
                    Text {
                        objectName: "miniTitle"
                        x: 52
                        y: 7
                        width: parent.width - x - 10
                        elide: Text.ElideRight
                        text: miniWin.words.title || ""
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
                    }
                    Text {
                        objectName: "miniLine"
                        x: 52
                        y: 26
                        width: parent.width - x - 10
                        elide: Text.ElideRight
                        text: miniWin.words.line || ""
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 11 }
                    }
                }
                Pin { x: parent.width - 46 - width / 2; y: 20 - height / 2 }
                Close { x: parent.width - 20 - width / 2; y: 20 - height / 2 }
                Rectangle {  // the controls in a pill running to the right edge
                    x: parent.width - 12 - width
                    y: parent.height - 52
                    width: 212
                    height: 40
                    radius: 20
                    color: Qt.rgba(Theme.bar.r, Theme.bar.g, Theme.bar.b, 0.72)
                    border.color: Theme.border
                    Controls { y: 20 - height / 2; xs: [24, 58, 92, 126, 160, 192]; play: 30; iconSize: 14; sideSize: 14 }
                }
            }
        }
    }

    // ---------- Disc (R15.3) ----------

    Component {
        id: disc
        Item {
            objectName: "miniDiscLayout"
            Item {  // M01's 264 × 320, scaled to the card
                width: 264
                height: 320
                scale: Math.min(parent.width / 264, parent.height / 320)
                transformOrigin: Item.Top
                x: (parent.width - width) / 2
                Disc {  // the progress ring and the spectrum's rays
                    id: ring
                    objectName: "miniDisc"
                    x: 132 - 106
                    y: 116 - 106
                    width: 212
                    height: 212
                    player: miniWin.player
                    playing: miniWin.drawing
                    progress: miniWin.player.progress
                    colours: [Theme.cyan, Theme.accent, Theme.pink]
                    track: Theme.borderStrong
                    done: Theme.progress
                    hot: ringSeek.at >= 0 || ringSeek.pressed  // a little thicker under the pointer
                    Accessible.role: Accessible.Slider
                    Accessible.name: miniWin.player.timeName
                }
                Art { objectName: "miniArt"; x: 132 - 74; y: 116 - 74; width: 148; height: 148; share: 0.5; sourceSide: 256 }
                MouseArea {  // the ring seeks as the waveform seek bar does (R11.2, M03): a click
                    // jumps there, a drag scrubs round it, the time under the pointer in a tip
                    id: ringSeek
                    objectName: "miniRingSeek"
                    x: ring.x
                    y: ring.y
                    width: ring.width
                    height: ring.height
                    hoverEnabled: true
                    preventStealing: true
                    enabled: miniWin.player.seekable
                    readonly property real at: containsMouse ? ring.shareAt(mouseX, mouseY) : -1
                    cursorShape: at >= 0 || pressed ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onPressed: (mouse) => {
                        const share = ring.shareAt(mouse.x, mouse.y)
                        if (share < 0) {
                            mouse.accepted = false  // the disc's or the drag strip's
                            return
                        }
                        miniWin.player.seekTo(share)
                    }
                    onPositionChanged: (mouse) => { if (pressed) miniWin.player.seekTo(ring.angleAt(mouse.x, mouse.y)) }
                }
                Repeater {  // the disc's grooves
                    model: [0.55, 0.69, 0.83]
                    Rectangle {
                        required property real modelData
                        visible: miniWin.cover !== ""
                        x: 132 - width / 2
                        y: 116 - height / 2
                        width: 148 * modelData
                        height: width
                        radius: width / 2
                        color: "transparent"
                        border.color: Qt.rgba(0, 0, 0, 0.18)
                    }
                }
                Rectangle { x: 132 - 15; y: 101; width: 30; height: 30; radius: 15; color: Qt.rgba(0, 0, 0, 0.35) }
                Rectangle { x: 132 - 6; y: 110; width: 12; height: 12; radius: 6; color: Theme.side }
                Pin { x: 264 - 46 - width / 2; y: 19 - height / 2 }
                Close { x: 264 - 20 - width / 2; y: 19 - height / 2 }
                Text {
                    objectName: "miniTitle"
                    x: 12
                    y: 216
                    width: 240
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    text: miniWin.words.title || ""
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 16; weight: Font.Bold }
                }
                Text {
                    objectName: "miniLine"
                    x: 12
                    y: 242
                    width: 240
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    text: miniWin.words.line || ""
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12 }
                }
                Controls { y: 288 - height / 2; xs: [56, 92, 132, 172, 208, 242]; play: 36 }
                Rectangle {  // the time under the pointer, as the seek bar's (R11.2)
                    objectName: "miniRingTime"
                    visible: ringSeek.at >= 0 && !ringSeek.pressed
                    x: ring.x + ringSeek.mouseX - width - 6
                    y: ring.y + ringSeek.mouseY - 38
                    width: ringTime.implicitWidth + 20
                    height: 28
                    radius: 8
                    color: Theme.raised
                    border.color: Theme.borderStrong
                    Text {
                        id: ringTime
                        anchors.centerIn: parent
                        text: ringSeek.at >= 0 ? miniWin.player.timeAt(ringSeek.at) : ""
                        color: Theme.text
                        font { family: Theme.mono; pixelSize: 12; weight: Font.DemiBold; features: { "tnum": 1 } }
                    }
                }
            }
        }
    }

    // ---------- Radial breath, cymatic, ripple, scope and wave (R15.3, M05, M06) ----------

    // laid out as the Disc: in its place the radial analyzer of `kind` (R11.5) with 72 rays, its
    // ring 90 across in M05's 264 × 320 and its rays ending as the item's own rule has them (a
    // share of its square's side from its edge), all scaled to the card as the Disc's are; then
    // the title and its line, a thin progress line in the gradient (it doesn't seek), and the
    // controls, ⋮, × and the pin. Radial cymatic's (`plate`, M06) has no ring: in its place a sand
    // plate (Cymatic, cymaticitem.py, its disc and rim) half the whole's radius, its ring 96 across
    // so the rays start round the plate
    component RadialLayout: Item {
        id: radialLayout
        property string kind
        property bool plate: false
        property string title  // the analyzer's name, for a screen reader
        Item {  // M05's 264 × 320, scaled to the card
            width: 264
            height: 320
            scale: Math.min(parent.width / 264, parent.height / 320)
            transformOrigin: Item.Top
            x: (parent.width - width) / 2
            Radial {
                objectName: "miniRadial"
                x: 132 - 106
                y: 108 - 106
                width: 212
                height: 212
                kind: radialLayout.plate ? "plate" : radialLayout.kind
                across: radialLayout.plate ? 96 : 90
                bands: 72
                player: miniWin.player
                playing: miniWin.drawing
                colours: [Theme.cyan, Theme.accent, Theme.pink]
                Accessible.role: Accessible.Animation
                Accessible.name: radialLayout.title
            }
            Loader {  // Radial cymatic's sand plate, in the ring's place (made only for it)
                x: 132 - 47
                y: 108 - 47
                width: 94
                height: 94
                active: radialLayout.plate
                sourceComponent: Cymatic {
                    objectName: "miniCymatic"
                    disc: true
                    // Now Playing's Cycle pattern and Settings' Cymatic cycle (R11.6.5)
                    cycle: miniWin.now !== null && miniWin.now.cycle
                    cycleSeconds: miniWin.now !== null ? miniWin.now.cycleSeconds : 15
                    player: miniWin.player
                    playing: miniWin.drawing
                    colours: [Theme.cyan, Theme.accent, Theme.pink]
                    Accessible.ignored: true  // the analyzer above names the layout
                }
            }
            Pin { x: 264 - 46 - width / 2; y: 19 - height / 2 }
            Close { x: 264 - 20 - width / 2; y: 19 - height / 2 }
            Text {
                objectName: "miniTitle"
                x: 12
                y: 204
                width: 240
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                text: miniWin.words.title || ""
                color: Theme.text
                font { family: Theme.sans; pixelSize: 16; weight: Font.Bold }
            }
            Text {
                objectName: "miniLine"
                x: 12
                y: 230
                width: 240
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                text: miniWin.words.line || ""
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 12 }
            }
            Rectangle {  // the progress, a thin line in the gradient as Analyzer's (M05)
                objectName: "miniProgressLine"
                x: 28
                y: 261
                width: 208
                height: 2
                radius: 1
                color: Theme.borderStrong
                Rectangle {
                    objectName: "miniProgressDone"
                    width: parent.width * miniWin.player.progress
                    height: parent.height
                    radius: 1
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: Theme.cyan }
                        GradientStop { position: 0.6; color: Theme.accent }
                        GradientStop { position: 1; color: Theme.pink }
                    }
                }
            }
            Controls { y: 290 - height / 2; xs: [56, 92, 132, 172, 208, 242]; play: 36 }
        }
    }
    Component { id: radialBreath; RadialLayout { objectName: "miniRadialLayout"; kind: "breath"; title: qsTr("Radial breath") } }
    Component { id: radialCymatic; RadialLayout { objectName: "miniRadialLayout"; kind: "plate"; plate: true; title: qsTr("Radial cymatic") } }
    Component { id: radialRipple; RadialLayout { objectName: "miniRadialLayout"; kind: "ripple"; title: qsTr("Radial ripple") } }
    Component { id: radialScope; RadialLayout { objectName: "miniRadialLayout"; kind: "scope"; title: qsTr("Radial scope") } }
    Component { id: radialWave; RadialLayout { objectName: "miniRadialLayout"; kind: "wave"; title: qsTr("Radial wave") } }

    // ---------- the right-click menu (R15.4, M02) ----------

    RaisedMenu {  // M02's look, which every menu takes; a window of its own, its sizes at the scale
        id: menu
        objectName: "miniMenu"
        property var placedBy: null  // where it was asked to open (miniWin.place)
        onImplicitHeightChanged: if (visible && placedBy !== null) miniWin.place(menu)
        onWidthChanged: if (visible && placedBy !== null) miniWin.place(menu)
        // Cover's and Analyzer's controls stay while it is open, from before its window shows: the
        // pointer going into it is no leaving the window (resting.Rest.menu)
        onAboutToShow: miniWin.mini.menuHold(true)
        onClosed: miniWin.mini.menuHold(false)
        popupType: Popup.Window
        sizes: miniWin.sizes
        RaisedItem { heading: true; text: qsTr("Layout") }
        Instantiator {  // the layouts by name, in R15.3's order, the current one checked
            model: miniWin.mini.layouts.length
            delegate: RaisedItem {
                required property int index
                readonly property var layout: miniWin.mini.layouts[index]
                objectName: "miniLayout_" + layout.name
                text: layout.title
                mark: layout.checked ? "check" : ""
                Accessible.checkable: true
                Accessible.checked: layout.checked
                onTriggered: miniWin.mini.setLayout(layout.name)
            }
            // after the heading
            onObjectAdded: (index, object) => menu.insertItem(index + 1, object)
            onObjectRemoved: (index, object) => menu.removeItem(object)
        }
        RaisedSeparator { k: miniWin.mini.scale }
        RaisedItem {  // R7.10: the time left while one runs, and its choices beside the menu
            objectName: "miniSleep"
            text: qsTr("Sleep timer")
            mark: "moon"
            note: (miniWin.sleep.running ? miniWin.sleep.leftText + "  " : "") + "›"
            mono: true
            ink: miniWin.sleep.running ? Theme.accentHi : Theme.faint
            Accessible.role: Accessible.ButtonMenu
            Accessible.description: miniWin.sleep.tip
            onTriggered: miniWin.popupAtCard(sleepMenu)
        }
        RaisedItem {  // R15.2, R18.2: the arrow keys move it, Enter or Escape ends it
            objectName: "miniMove"
            text: qsTr("Move")
            mark: "move"
            Accessible.description: qsTr("Move it with the arrow keys, Shift for a pixel at a time; Enter or Escape ends it")
            onTriggered: miniWin.keysFor("move")
        }
        RaisedItem {  // R15.2, R18.2: the arrow keys resize it within its layout's limits
            objectName: "miniSize"
            text: qsTr("Size")
            mark: "resize"
            Accessible.description: qsTr("Resize it with the arrow keys, Shift for a pixel at a time; Enter or Escape ends it")
            onTriggered: miniWin.keysFor("size")
        }
        RaisedSeparator { k: miniWin.mini.scale }
        RaisedItem {  // R15.2: the pin's halves, each a checkbox (M02)
            objectName: "miniStayOnTop"
            text: qsTr("On top")
            mark: miniWin.mini.stayOnTop ? "check" : ""
            Accessible.checkable: true
            Accessible.checked: miniWin.mini.stayOnTop
            onTriggered: miniWin.mini.toggleStayOnTop()
        }
        RaisedItem {  // where the platform can (macOS, Linux on X11): All desktops on Linux
            objectName: "miniAllSpaces"
            text: miniWin.mini.allSpacesText
            visible: miniWin.mini.canAllSpaces
            height: visible ? implicitHeight : 0
            mark: miniWin.mini.allSpaces ? "check" : ""
            Accessible.checkable: true
            Accessible.checked: miniWin.mini.allSpaces
            onTriggered: miniWin.mini.toggleAllSpaces()
        }
        RaisedSeparator { k: miniWin.mini.scale }
        RaisedItem {  // the window back to full size (R15.1, R15.4)
            objectName: "miniFullSize"
            text: qsTr("Full-size mode")
            note: "F6"
            onTriggered: miniWin.mini.full()
        }
    }
    SleepMenu {  // Sleep timer's choices (R7.10); Custom… asks over the full-size window, turned back
        id: sleepMenu
        objectName: "miniSleepMenu"
        property var placedBy: null  // where it was asked to open (miniWin.place)
        onImplicitHeightChanged: if (visible && placedBy !== null) miniWin.place(sleepMenu)
        onWidthChanged: if (visible && placedBy !== null) miniWin.place(sleepMenu)
        popupType: Popup.Window
        sizes: miniWin.sizes
        sleep: miniWin.sleep
        onAboutToShow: miniWin.mini.menuHold(true)
        onClosed: miniWin.mini.menuHold(false)
        onChosen: (key) => { if (key === "custom") miniWin.mini.full() }
    }
    Connections {  // the tour's M02, and the Menu key: above the card's right end
        target: miniWin.mini
        function onMenuRequested() { miniWin.popupAtCard(menu) }
    }
    // ⋮: the same menu, above the button, its right end at the button's (M02)
    function openMenu(button) {
        miniWin.popupBy(menu, button, 0, 0, button.width, button.height, 6, true, true)
    }
    // a menu `m` by the box x, y, w × h of `item` (a right-click's a box of no size), `gap` from
    // it: above it or below, its right end at the box's or its left, flipped to fit the screen the
    // window is on (miniplayer.menu_place): Qt holds a menu that is a window of its own on the
    // screen under its top left corner, the primary one when none is (#148)
    function popupBy(m, item, x, y, w, h, gap, above, right) {
        const from = item.mapToGlobal(x, y)
        const to = item.mapToGlobal(x + w, y + h)
        m.placedBy = { box: [from.x, from.y, to.x - from.x, to.y - from.y], gap: gap, above: above, right: right }
        miniWin.place(m)
    }
    // above the card's right end, from the window's own place and size, which a layout just
    // chosen has before its content is laid out at it (the tour's M02 opens it at once)
    function popupAtCard(m) {
        const k = miniWin.mini.scale
        const inset = Math.round(miniWin.m * k)
        const w = miniWin.host
        m.placedBy = { box: [w.x + w.width - inset - 6 * k, w.y + inset, 0, 0], gap: 8, above: true, right: true }
        miniWin.place(m)
    }
    // the menu placed by its box, opened there, or moved there as its rows settle while it is open
    // (a row shown or hidden changes its height after it is asked to open)
    function place(m) {
        const by = m.placedBy
        const at = miniWin.mini.menuAt(by.box[0], by.box[1], by.box[2], by.box[3], m.width,
                                       m.implicitHeight, by.gap * miniWin.mini.scale, by.above, by.right)
        const local = miniWin.mapFromGlobal(at.x, at.y)
        if (m.visible) {
            m.x = local.x
            m.y = local.y
        } else {
            m.popup(miniWin, local.x, local.y)
        }
    }

    // ---------- Move and Size (R15.2, R18.2) ----------

    // the menu's Move or Size: the arrow keys move or resize it (Shift a pixel at a time) until
    // Enter or Escape, or the window is left; the window's own keys wait meanwhile
    function keysFor(mode) {
        miniWin.mini.startKeys(mode)
        Qt.callLater(() => keyer.forceActiveFocus())
    }
    Item {
        id: keyer
        objectName: "miniKeyer"
        readonly property var names: ({ [Qt.Key_Left]: "left", [Qt.Key_Right]: "right", [Qt.Key_Up]: "up", [Qt.Key_Down]: "down" })
        Accessible.ignored: true
        Keys.onShortcutOverride: (event) => event.accepted = miniWin.mini.keying !== ""
        Keys.onPressed: (event) => {
            if (miniWin.mini.keying === "")
                return
            const name = keyer.names[event.key]
            if (name !== undefined) {
                miniWin.mini.key(name, (event.modifiers & Qt.ShiftModifier) !== 0)
                event.accepted = true
            } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Escape) {
                miniWin.mini.endKeys()
                event.accepted = true
            }
        }
    }

    // ---------- the keys while it has focus (R15.4, R6.9) ----------

    // its own while the window is the mini player; the full-size window's otherwise (Main.qml's)
    Shortcut { sequence: "Space"; enabled: miniWin.visible; onActivated: miniWin.mini.playPause() }
    Shortcut { sequence: "Ctrl+Right"; enabled: miniWin.visible; onActivated: miniWin.player.next() }
    Shortcut { sequence: "Ctrl+Left"; enabled: miniWin.visible; onActivated: miniWin.player.previous() }
    Shortcut { sequence: "Left"; enabled: miniWin.visible && miniWin.mini.keying === ""; onActivated: miniWin.player.seekBack() }
    Shortcut { sequence: "Right"; enabled: miniWin.visible && miniWin.mini.keying === ""; onActivated: miniWin.player.seekAhead() }
    // the Menu key or Shift+F10: its right-click menu, as from the grip (R15.4, R18.2)
    Shortcut { sequences: Theme.keys !== null ? Theme.keys.menuSequences : []; enabled: miniWin.visible; onActivated: miniWin.mini.menuRequested() }
}
