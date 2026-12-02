import QtQuick
import "."

// A button MusiKata draws itself (a Rectangle or an Item with a TapHandler) made one the keyboard
// reaches (R6.9, R18.2): put inside it, it puts its parent in the Tab order, has Enter and Space
// press it (`activated`), the window's shortcuts for those keys (Space plays and pauses) left
// alone while it has the focus, and draws its ring round it while it has the focus and the
// keyboard is the input in use (Theme.keyboard, musikata.lastinput). The parent keeps its own
// accessible name and role, so a screen reader says what has the focus.
Rectangle {
    id: ring
    signal activated()
    property bool reachable: true      // in the Tab order: off while it can't be used
    property bool presses: true        // Enter and Space press it
    property real inset: -3            // the ring's gap from the parent's edge (out, below 0)
    readonly property Item target: parent
    property bool shown: target !== null && target.activeFocus  // a list's current tile: its own
    anchors.fill: parent
    anchors.margins: inset
    radius: (target && target.radius !== undefined ? target.radius : 6) - inset
    color: "transparent"
    border.color: Theme.accentHi
    border.width: 2
    visible: Theme.keyboard && ring.shown
    Accessible.ignored: true

    function pressed(event) {
        if (!ring.presses || !ring.target.enabled)
            return
        if (Theme.activates(event)) {
            event.accepted = true
            ring.activated()
        }
    }
    function overridden(event) {
        if (ring.presses && Theme.activates(event))
            event.accepted = true
    }
    Component.onCompleted: {
        ring.target.activeFocusOnTab = Qt.binding(() => ring.reachable && ring.target.visible && ring.target.enabled)
        ring.target.Keys.pressed.connect(ring.pressed)
        ring.target.Keys.shortcutOverride.connect(ring.overridden)
    }
}
