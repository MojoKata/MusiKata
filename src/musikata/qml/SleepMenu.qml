import QtQuick
import QtQuick.Controls.Basic
import "."

// The sleep timer's choices (R7.10): 15, 30, 45 and 60 minutes, Custom…, End of this song, End of
// this album and Off, the one running checked (Off when none runs), in the mini player's menu look
// (M02) every menu takes. It is the bar's moon's menu (R6.5) and the mini player's Sleep timer
// (R15.4); ⋮ › Sleep timer's submenu (R6.6, ViewHeader.qml) lists the same. Custom… asks for its
// minutes in a sheet over the main window (SleepSheet.qml). What each says is
// musikata.sleeptimer's. As a window of its own (the mini player's), its sizes are given at the
// interface's scale (`sizes`, miniplayer.menu_sizes, R18.3).
RaisedMenu {
    id: menu
    property var sleep: null           // sleeptimer.SleepTimer
    // its sizes: at 100 % in the main window, whose scale reaches its popups (miniplayer.MENU's)
    sizes: ({ width: 236, sleepWidth: 210, row: 30, heading: 22, pad: 8, side: 14, text: 13, note: 11, small: 10,
              tip: 12, mark: 13, markX: 26, radius: 10, rowRadius: 7, inset: 6 })
    signal chosen(string key)
    width: Math.max(menu.sizes.sleepWidth, menu.widest + menu.leftPadding + menu.rightPadding)
    Repeater {
        model: menu.sleep !== null ? menu.sleep.choices : []
        RaisedItem {
            required property var modelData
            objectName: "sleep_" + modelData.key
            text: modelData.text
            mark: modelData.checked ? "check" : ""
            Accessible.checkable: true
            Accessible.checked: modelData.checked
            onTriggered: {
                menu.sleep.choose(modelData.key)
                menu.chosen(modelData.key)
            }
        }
    }
}
