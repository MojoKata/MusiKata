import QtQuick

// The zoom keys (R13.8, R18.3): Ctrl++ (Ctrl+= too, the same key without Shift; the keypad's +
// as well) and Ctrl+− step Settings' Text size a step up and down (80, 90, 100, 110, 125, 150, 175,
// 200: settings.TEXT_STEPS), and Ctrl+0 sets it back to 100 %
// (⌘ on macOS: Qt's Ctrl). What they set, keep and say is the Zoom's (musikata.scaling). In the
// main window (Main.qml) and the first start's (FirstRun.qml), a dialog open or not: they change
// the size of everything the window shows and act on nothing behind it.
Item {
    id: keys
    property var zoom: null
    Shortcut {
        objectName: "zoomInKey"
        sequences: ["Ctrl++", "Ctrl+="]
        enabled: keys.zoom !== null
        onActivated: keys.zoom.step(1)
    }
    Shortcut {
        objectName: "zoomOutKey"
        sequence: "Ctrl+-"
        enabled: keys.zoom !== null
        onActivated: keys.zoom.step(-1)
    }
    Shortcut {
        objectName: "zoomResetKey"
        sequence: "Ctrl+0"
        enabled: keys.zoom !== null
        onActivated: keys.zoom.step(0)
    }
}
