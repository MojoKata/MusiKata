import QtQuick
import QtQuick.Controls.Basic
import "."

// The row at the window's top right (R6.4): full size's pin (R15.2, #159), on every platform, then
// the window's own buttons where it draws its own header (Linux and Windows, musikata.titlebar):
// minimize, maximize (restore while maximized) and close; on macOS, whose own are at the window's
// left, the pin alone. Drawn as the mockups draw them, the muted glyphs with a hover behind each
// (close's in `err`); the pin as the mini player's (M04): its state's look, in the accent while on,
// its tooltip and name the state, a click the next. Each is reached by Tab and pressed by Enter or
// Space (Ring), and has its accessible name. What each does is the title bar's, the pin's the mini
// player's (`cycleFullPin`). The first start's window has no player, so no pin.
Row {
    id: buttons
    property var bar: null  // musikata.titlebar.TitleBar
    property var mini: null  // musikata.miniplayer.MiniPlayer: full size's pin
    readonly property bool own: bar !== null && bar.own
    readonly property bool shown: own || mini !== null  // whatever its opacity
    visible: shown

    component WindowButton: Rectangle {
        id: button
        property string icon
        property string name
        property bool danger: false
        property bool on: false  // the pin's, while on
        property real iconSize: 14
        signal clicked()
        width: 34
        height: 28
        radius: 6
        color: hover.hovered ? (button.danger ? Theme.err : Theme.hover) : "transparent"
        Accessible.role: Accessible.Button
        Accessible.name: button.name
        HoverHandler { id: hover }
        ToolTip.visible: hover.hovered
        ToolTip.text: button.name
        ToolTip.delay: 400
        TapHandler { onTapped: button.clicked() }
        Ring { onActivated: button.clicked() }
        Icon {
            anchors.centerIn: parent
            name: button.icon
            size: button.iconSize
            lineWidth: 1.5
            color: button.on ? Theme.accentHi
                             : hover.hovered ? (button.danger ? Theme.bg : Theme.text) : Theme.muted
        }
    }

    WindowButton {  // full size's pin (R15.2, M04, #159)
        objectName: "fullPin"
        visible: buttons.mini !== null
        icon: buttons.mini !== null ? buttons.mini.fullPinIcon : "pin"
        iconSize: 13
        name: buttons.mini !== null ? buttons.mini.fullPinTip : ""
        on: buttons.mini !== null && buttons.mini.fullPin !== "off"
        onClicked: buttons.mini.cycleFullPin()
    }
    WindowButton {
        objectName: "minimizeWindow"
        visible: buttons.own
        icon: "minus"
        name: qsTr("Minimize")
        onClicked: buttons.bar.minimize()
    }
    WindowButton {
        objectName: "maximizeWindow"
        visible: buttons.own
        icon: buttons.bar !== null && buttons.bar.maximized ? "restore" : "maximize"
        name: buttons.bar !== null && buttons.bar.maximized ? qsTr("Restore") : qsTr("Maximize")
        onClicked: buttons.bar.toggleMaximized()
    }
    WindowButton {
        objectName: "closeWindow"
        visible: buttons.own
        icon: "close"
        name: qsTr("Close")
        danger: true
        onClicked: buttons.bar.close()
    }
}
