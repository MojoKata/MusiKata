import QtQuick
import QtQuick.Controls.Basic
import "."

// A button of the pages (L02-album): an icon and a label, the primary one on the primary gradient
// (R6.2), a quiet one only its label in the accent (X02-root-unavailable's Choose another
// folder…), a destructive one solid alarm red with white words (R2.12's Clean up and Delete, what
// can't be undone). One that can't act now (`later`: its action comes with a later slice, or it waits on
// the root, R2.10) is drawn faded and says why in its
// tooltip, and does nothing. Otherwise its tooltip is `tip`, when it has one ("Play 3 selected").
// One with a menu (`menus`: a folder of songs' Play, #143) opens it (`menu`) by a long press,
// about half a second, a right click, or the Menu key or Shift+F10 while it has the focus; a click
// is its action.
Rectangle {
    id: btn
    signal clicked()
    signal menu()
    property bool menus: false
    property string tip: ""
    property string label
    property string icon
    property bool primary: false
    property bool quiet: false
    property bool destructive: false
    property string later: ""          // the tooltip of a button not built yet
    readonly property bool available: later === ""
    property real minWidth: 0
    // an icon alone (no label) is a square; its tooltip says what it does (R6.12)
    width: btn.label === "" && btn.icon !== "" ? btn.height : Math.max(btn.minWidth, row.width + 32)
    height: 36
    radius: 8
    color: btn.destructive ? Theme.alarm
           : btn.primary ? Theme.primaryA : (hover.hovered && btn.available ? Theme.hover
                                            : btn.quiet ? "transparent" : Theme.surface)
    border.color: btn.primary || btn.quiet || btn.destructive ? "transparent" : Theme.borderStrong
    gradient: btn.primary && !btn.destructive ? primaryGradient : null
    opacity: btn.available ? 1 : 0.45
    Accessible.role: Accessible.Button
    Accessible.name: btn.label
    Accessible.description: btn.later || btn.tip

    Gradient {
        id: primaryGradient
        orientation: Gradient.Horizontal
        GradientStop { position: 0; color: Theme.primaryA }
        GradientStop { position: 1; color: Theme.primaryB }
    }
    HoverHandler { id: hover; cursorShape: btn.available ? Qt.PointingHandCursor : Qt.ArrowCursor }
    TapHandler {
        enabled: btn.available
        longPressThreshold: btn.menus ? 0.5 : Application.styleHints.mousePressAndHoldInterval / 1000
        onTapped: btn.clicked()
        onLongPressed: btn.menu()
    }
    TapHandler { enabled: btn.available && btn.menus; acceptedButtons: Qt.RightButton; onTapped: btn.menu() }
    Keys.onPressed: (event) => {
        if (btn.menus && btn.available && Theme.menuKey(event)) {
            btn.menu()
            event.accepted = true
        }
    }
    Ring { reachable: btn.available; onActivated: btn.clicked() }
    ToolTip.visible: hover.hovered && (!btn.available || btn.tip !== "")
    ToolTip.text: btn.available ? btn.tip : btn.later
    ToolTip.delay: 400

    Row {
        id: row
        anchors.centerIn: parent
        spacing: 8
        Icon {
            anchors.verticalCenter: parent.verticalCenter
            name: btn.icon
            size: 16
            color: btn.destructive ? "#ffffff" : btn.primary ? Theme.primaryInk : btn.quiet ? Theme.accentHi : Theme.text
            visible: btn.icon !== ""
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: btn.label
            color: btn.destructive ? "#ffffff" : btn.primary ? Theme.primaryInk : btn.quiet ? Theme.accentHi : Theme.text
            font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
        }
    }
}
