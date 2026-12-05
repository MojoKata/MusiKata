import QtQuick
import "."

// Makes `view`, a GridView or ListView of tiles or rows that open (albums, artists, genres), one
// the keyboard reaches (R6.9, R18.2): Tab gives it the focus, the first tile current when none
// was; the arrows move the current tile, Enter or Space opens it (`activated`), and the Menu key or
// Shift+F10 opens its menu (`menu`), the window's shortcuts for those keys (← → seek, Space plays)
// left alone meanwhile. With the view's selection (`picks`, musikata.picks, R6.12.2) the arrows
// move across its `columns` and select the tile they reach, with Shift the range, Ctrl+A selects
// every tile and Esc clears the selection, as the model decides; without, the arrows are the view's
// own key navigation. Each tile rings itself while it is the current one and the view has the focus
// (a Ring's `shown`).
QtObject {
    id: keys
    required property Item view
    property var picks: null  // the view's selection, whose keys the arrows, Ctrl+A and Esc are
    property int columns: 1   // the tiles to a line, for ↑ and ↓
    signal activated(int index)
    signal menu(int index)
    readonly property var arrows: [Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down]

    function pressed(event) {
        if (keys.picks !== null) {
            const row = keys.picks.press(event.key, event.modifiers, keys.columns, keys.view.currentIndex)
            if (row !== -2) {  // selection.NOT_MINE: a key the selection doesn't take
                event.accepted = true
                if (row >= 0) {
                    keys.view.currentIndex = row
                    keys.view.positionViewAtIndex(row, ListView.Contain)
                }
                return
            }
        }
        if (keys.view.currentIndex < 0)
            return
        if (Theme.activates(event)) {
            event.accepted = true
            keys.activated(keys.view.currentIndex)
        } else if (Theme.menuKey(event)) {
            event.accepted = true
            keys.menu(keys.view.currentIndex)
        }
    }
    function overridden(event) {
        const arrow = keys.arrows.indexOf(event.key) >= 0
        if (Theme.activates(event) || (arrow && (event.modifiers === Qt.NoModifier || (keys.picks !== null && event.modifiers === Qt.ShiftModifier))))
            event.accepted = true
    }
    function focused() {
        if (keys.view.activeFocus && keys.view.currentIndex < 0 && keys.view.count > 0)
            keys.view.currentIndex = 0
    }
    Component.onCompleted: {
        keys.view.activeFocusOnTab = true
        keys.view.Keys.pressed.connect(keys.pressed)
        keys.view.Keys.shortcutOverride.connect(keys.overridden)
        keys.view.activeFocusChanged.connect(keys.focused)
    }
}
