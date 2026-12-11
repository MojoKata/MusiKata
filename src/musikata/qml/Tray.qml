import QtQml
import QtQuick
import Qt.labs.platform as Platform

// The tray icon (Windows, Linux) or menu bar icon (macOS) while Keep running when no window is
// open is on, or no window is (R20.8, A8.19): Qt Labs Platform's, native on each platform, in a
// QML engine of its own that lives as long as MusiKata does. What it shows and does is
// musikata.tray's; this only binds, a click on the icon handed to it (`activated`).
Platform.SystemTrayIcon {
    id: trayIcon
    required property var tray

    visible: tray.shownNow
    tooltip: tray.tip
    icon.source: tray.icon
    icon.mask: false
    Component.onCompleted: tray.available = trayIcon.available

    onActivated: function (reason) { trayIcon.tray.activated(reason) }

    menu: Platform.Menu {
        id: menu
        Instantiator {
            model: trayIcon.tray.menu
            delegate: Platform.MenuItem {
                required property var modelData
                text: modelData.text
                visible: modelData.visible
                onTriggered: trayIcon.tray.act(modelData.key)
            }
            onObjectAdded: function (index, object) { menu.insertItem(index, object) }
            onObjectRemoved: function (index, object) { menu.removeItem(object) }
        }
    }
}
