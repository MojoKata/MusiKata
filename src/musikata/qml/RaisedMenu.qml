import QtQuick
import QtQuick.Controls.Basic
import "."

// A menu in the mini player's look (M02, #143), the look every ⋮ menu takes: the raised surface
// with its strong border and round corners, rows of RaisedItem (a mark, the label, a muted detail
// after it, a note or a submenu's › at the right) on a rounded band under the pointer, and
// RaisedSeparator between groups. A RaisedMenu placed in it is a submenu, shown as one of its rows
// with its `title` and `detail`. Its sizes are those at 100 % in the main window, whose scale
// reaches its popups (R18.3); a menu in a window of its own gives them at the interface's scale
// (`sizes`, as miniplayer.menu_sizes). It is as wide as its widest row, and never narrower than
// `sizes.width`.
Menu {
    id: menu
    property var sizes: ({ width: 236, row: 30, heading: 22, pad: 8, side: 14, text: 13, note: 11, small: 10,
                           tip: 12, mark: 13, markX: 26, radius: 10, rowRadius: 7, inset: 6 })
    property string detail: ""        // as a submenu: what its row says after its title, muted
    readonly property real k: menu.sizes.row / 30  // the scale the sizes are at
    readonly property real widest: {  // its rows' widest: its label, detail and note whole
        let most = 0
        for (let i = 0; i < menu.count; i++) {
            const row = menu.itemAt(i)
            if (row !== null && row.visible)
                most = Math.max(most, row.implicitWidth)
        }
        return most
    }
    width: Math.max(menu.sizes.width, menu.widest + menu.leftPadding + menu.rightPadding)
    topPadding: menu.sizes.pad
    bottomPadding: menu.sizes.pad
    delegate: RaisedItem { }           // a submenu's row
    background: Rectangle {
        implicitWidth: menu.sizes.width
        radius: menu.sizes.radius
        color: Theme.raised
        border.color: Theme.borderStrong
    }
}
