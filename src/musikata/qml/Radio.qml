import QtQuick
import "."

// A radio button with its label (R3.5's mode, R16.5.1's): chosen or not, as its dialog says; a
// click asks for it (`clicked`), and the dialog chooses.
Item {
    id: radio
    signal clicked()
    property string label
    property bool chosen
    width: radioRow.width
    height: 32
    Accessible.role: Accessible.RadioButton
    Accessible.name: radio.label
    Accessible.checked: radio.chosen
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    TapHandler { onTapped: radio.clicked() }
    Ring { onActivated: radio.clicked() }
    Row {
        id: radioRow
        anchors.verticalCenter: parent.verticalCenter
        spacing: 10
        Item {
            anchors.verticalCenter: parent.verticalCenter
            width: 22
            height: 22
            Rectangle {
                anchors.fill: parent
                radius: 11
                color: "transparent"
                border.width: 2
                border.color: radio.chosen ? Theme.accent : Theme.borderStrong
            }
            Rectangle {
                anchors.centerIn: parent
                width: 10
                height: 10
                radius: 5
                color: Theme.accent
                visible: radio.chosen
            }
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: radio.label
            color: Theme.text
            font { family: Theme.sans; pixelSize: 14; weight: radio.chosen ? Font.DemiBold : Font.Normal }
        }
    }
}
