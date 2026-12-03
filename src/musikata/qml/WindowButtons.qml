import QtQuick
import QtQuick.Controls.Basic
import "."

// The window's own buttons (R6.4), where it draws its own header (Linux and Windows,
// musikata.titlebar): minimize, maximize (restore while maximized) and close, at the window's top
// right, drawn as the mockups draw them, the muted glyphs with a hover behind each (close's in
// `err`). Each is reached by Tab and pressed by Enter or Space (Ring), and has its accessible name.
// What each does is the title bar's.
Row {
    id: buttons
    property var bar: null  // musikata.titlebar.TitleBar
    visible: bar !== null && bar.own

    component WindowButton: Rectangle {
        id: button
        property string icon
        property string name
        property bool danger: false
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
            size: 14
            lineWidth: 1.5
            color: hover.hovered ? (button.danger ? Theme.bg : Theme.text) : Theme.muted
        }
    }

    WindowButton {
        objectName: "minimizeWindow"
        icon: "minus"
        name: qsTr("Minimize")
        onClicked: buttons.bar.minimize()
    }
    WindowButton {
        objectName: "maximizeWindow"
        icon: buttons.bar !== null && buttons.bar.maximized ? "restore" : "maximize"
        name: buttons.bar !== null && buttons.bar.maximized ? qsTr("Restore") : qsTr("Maximize")
        onClicked: buttons.bar.toggleMaximized()
    }
    WindowButton {
        objectName: "closeWindow"
        icon: "close"
        name: qsTr("Close")
        danger: true
        onClicked: buttons.bar.close()
    }
}
