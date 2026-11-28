import QtQuick
import QtQuick.Controls.Basic
import "."

// The sleep timer's choices (R7.10): 15, 30, 45 and 60 minutes, Custom…, End of this song, End of
// this album and Off, the one running checked (Off when none runs), on the raised surface of the
// mini player's menu (M02). It is the bar's moon's menu (R6.5) and the mini player's Sleep timer
// (R15.4); ⋮ › Sleep timer's submenu (R6.6, ViewHeader.qml) lists the same in the ⋮ menu's look.
// Custom… asks for its minutes in a sheet over the main window (SleepSheet.qml). What each says is
// musikata.sleeptimer's.
Menu {
    id: menu
    property var sleep: null           // sleeptimer.SleepTimer
    signal chosen(string key)
    width: 210
    topPadding: 6
    bottomPadding: 6
    background: Rectangle {
        implicitWidth: 210
        radius: 10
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
            implicitHeight: 30
            leftPadding: 14
            rightPadding: 14
            Accessible.role: Accessible.MenuItem
            Accessible.name: modelData.text
            Accessible.checkable: true
            Accessible.checked: modelData.checked
            contentItem: Item {
                implicitHeight: 30
                Icon {
                    anchors.verticalCenter: parent.verticalCenter
                    x: 1
                    visible: item.modelData.checked
                    name: "check"
                    size: 13
                    color: Theme.accentHi
                    lineWidth: 2
                }
                Text {
                    x: 26
                    width: parent.width - 26
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: item.text
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 13 }
                }
            }
            background: Rectangle {
                x: 6
                width: item.width - 12
                radius: 7
                color: item.highlighted ? Theme.hover : "transparent"
            }
            onTriggered: {
                menu.sleep.choose(modelData.key)
                menu.chosen(modelData.key)
            }
        }
    }
}
