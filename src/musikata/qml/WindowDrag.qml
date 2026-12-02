import QtQuick
import "."

// The window's title bar where nothing else takes the pointer (R6.4): the header's empty space,
// the sidebar's top, Now Playing's top row, the first start's top. Put under the controls there,
// it moves the window once a press is dragged past the platform's distance (the system moves it,
// and snaps it), and a double click maximizes or restores it (on macOS, does what the system's
// setting for a title bar's says); a click alone does nothing. What each does is the title bar's
// (musikata.titlebar).
MouseArea {
    id: drag
    property var bar: null  // musikata.titlebar.TitleBar
    property point from
    property bool moving: false
    enabled: bar !== null
    Accessible.ignored: true
    onPressed: (mouse) => { drag.from = Qt.point(mouse.x, mouse.y); drag.moving = false }
    onPositionChanged: (mouse) => {
        if (!drag.moving && drag.bar.moves(mouse.x - drag.from.x, mouse.y - drag.from.y)) {
            drag.moving = true
            drag.bar.move()
        }
    }
    onDoubleClicked: drag.bar.doubleClick()
}
