import QtQuick
import QtQuick.Controls.Basic
import "."

// The sleep timer's choices (R7.10): 15, 30, 45 and 60 minutes, Custom…, End of this song, End of
// this album and Off, the one running checked (Off when none runs), on the raised surface of the
// mini player's menu (M02). It is the bar's moon's menu (R6.5) and the mini player's Sleep timer
// (R15.4); ⋮ › Sleep timer's submenu (R6.6, ViewHeader.qml) lists the same in the ⋮ menu's look.
// Custom… asks for its minutes in a sheet over the main window (SleepSheet.qml). What each says is
// musikata.sleeptimer's. As a window of its own (the mini player's), its sizes are given at the
// interface's scale (`sizes`, miniplayer.menu_sizes, R18.3).
Menu {
    id: menu
    property var sleep: null           // sleeptimer.SleepTimer
    // its sizes: at 100 % in the main window, whose scale reaches its popups
    property var sizes: ({ sleepWidth: 210, row: 30, side: 14, text: 13, mark: 13, markX: 26, radius: 10, rowRadius: 7, inset: 6 })
    readonly property real k: menu.sizes.row / 30  // the scale the sizes are at
    signal chosen(string key)
    width: menu.sizes.sleepWidth
    topPadding: 6 * menu.k
    bottomPadding: 6 * menu.k
    background: Rectangle {
        implicitWidth: menu.sizes.sleepWidth
        radius: menu.sizes.radius
        color: Theme.raised
        border.color: Theme.borderStrong
    }
    Repeater {
        model: menu.sleep !== null ? menu.sleep.choices : []
        MenuItem {
            id: item
            required property var modelData
            objectName: "sleep_" + modelData.key
            text: modelData.text
            implicitHeight: menu.sizes.row
            leftPadding: menu.sizes.side
            rightPadding: menu.sizes.side
            Accessible.role: Accessible.MenuItem
            Accessible.name: modelData.text
            Accessible.checkable: true
            Accessible.checked: modelData.checked
            contentItem: Item {
                implicitHeight: menu.sizes.row
                Icon {
                    anchors.verticalCenter: parent.verticalCenter
                    x: 1
                    visible: item.modelData.checked
                    name: "check"
                    size: menu.sizes.mark
                    color: Theme.accentHi
                    lineWidth: 2 * menu.k
                }
                Text {
                    x: menu.sizes.markX
                    width: parent.width - x
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: item.text
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: menu.sizes.text }
                }
            }
            background: Rectangle {
                x: menu.sizes.inset
                width: item.width - 2 * x
                radius: menu.sizes.rowRadius
                color: item.highlighted ? Theme.hover : "transparent"
            }
            onTriggered: {
                menu.sleep.choose(modelData.key)
                menu.chosen(modelData.key)
            }
        }
    }
}
