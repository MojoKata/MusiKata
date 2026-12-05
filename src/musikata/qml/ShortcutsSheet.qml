import QtQuick
import QtQuick.Controls.Basic
import "."

// The Keyboard shortcuts sheet (R6.9, X08-keyboard-shortcuts), over the window from F1 and ⋮ ›
// Keyboard shortcuts: every key MusiKata answers, grouped as docs/keyboard-shortcuts.md groups them,
// in two columns, each key a keycap. Its rows are musikata.shortcuts' (the page's are checked
// against the same), with the platform's keys. Close, ×, Escape, F1 again or a click beside it
// close it; its body scrolls, by the wheel or Up, Down, Page Up and Page Down, where the window is
// too short for it.
Item {
    id: dialog
    required property var sheet
    readonly property real pad: 28
    visible: dialog.sheet.opened
    onVisibleChanged: if (visible) card.forceActiveFocus()

    Rectangle {  // the scrim: the window behind, dimmed and out of reach
        anchors.fill: parent
        color: Theme.scrim
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onWheel: (wheel) => { wheel.accepted = true }
            onClicked: dialog.sheet.close()
        }
    }
    FocusScope {
        id: card
        objectName: "shortcutsSheet"
        width: Math.min(parent.width - 64, 960)
        height: Math.min(parent.height - 32, body.y + columns.height + 16 + foot.height)
        anchors.centerIn: parent
        Accessible.role: Accessible.Dialog
        Accessible.name: qsTr("Keyboard shortcuts")
        Keys.onEscapePressed: dialog.sheet.close()
        // the keys scroll it where it doesn't fit (a large Text size, R18.3)
        function scrollBy(dy) { body.contentY = Math.max(0, Math.min(body.contentHeight - body.height, body.contentY + dy)) }
        Keys.onUpPressed: card.scrollBy(-42)
        Keys.onDownPressed: card.scrollBy(42)
        Keys.onPressed: (event) => {
            if (event.key === Qt.Key_PageUp || event.key === Qt.Key_PageDown) {
                card.scrollBy((event.key === Qt.Key_PageUp ? -1 : 1) * (body.height - 40))
                event.accepted = true
            }
        }

        Rectangle {
            anchors.fill: parent
            radius: 16
            color: Theme.surface
            border.color: Theme.borderStrong
            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.AllButtons
                onWheel: (wheel) => { wheel.accepted = true }
            }
        }
        Text {
            id: heading
            objectName: "shortcutsTitle"
            x: dialog.pad
            y: 20
            width: close.x - x - 12
            elide: Text.ElideRight
            text: qsTr("Keyboard shortcuts")
            color: Theme.text
            font { family: Theme.sans; pixelSize: 20; weight: Font.Bold }
        }
        Text {
            id: lede
            x: dialog.pad
            anchors.top: heading.bottom
            anchors.topMargin: 4
            width: heading.width
            elide: Text.ElideRight
            text: qsTr("Every key MusiKata answers.")
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 13 }
        }
        Item {
            id: close
            objectName: "closeShortcuts"
            x: parent.width - 52
            y: 20
            width: 32
            height: 32
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Close Keyboard shortcuts")
            Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
            Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
            HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: closeHover.hovered
            ToolTip.text: Theme.keyed(qsTr("Close"), "close")
            ToolTip.delay: 400
            TapHandler { onTapped: dialog.sheet.close() }
            Ring { onActivated: dialog.sheet.close() }
        }

        Flickable {  // the two columns, scrolled where the window is too short for them
            id: body
            objectName: "shortcutsBody"
            SmoothWheel { }  // R6.13
            x: dialog.pad
            y: lede.y + lede.height + 16
            width: parent.width - 2 * dialog.pad
            height: foot.y - 8 - y
            clip: true
            contentHeight: columns.height
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: body.contentHeight > body.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
            Row {
                id: columns
                spacing: 0
                Repeater {
                    model: dialog.sheet.columns
                    Item {
                        id: column
                        required property int index
                        required property var modelData
                        width: body.width / 2
                        height: groups.height
                        Rectangle {  // the line between the columns
                            visible: column.index > 0
                            width: 1
                            height: parent.height
                            color: Theme.border
                        }
                        Column {
                            id: groups
                            x: column.index > 0 ? 16 : 0
                            width: parent.width - 16
                            spacing: 14
                            Repeater {
                                model: column.modelData
                                Group { required property var modelData; group: modelData; width: groups.width }
                            }
                        }
                    }
                }
            }
        }

        Rectangle { y: foot.y - 1; width: parent.width; height: 1; color: Theme.border }
        Item {  // Esc's note and Close
            id: foot
            x: dialog.pad
            y: parent.height - height
            width: parent.width - 2 * dialog.pad
            height: 60
            Row {
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                Cap { anchors.verticalCenter: parent.verticalCenter; text: "Esc" }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: qsTr("closes this sheet")
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
            }
            Btn {
                objectName: "shortcutsClose"
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                minWidth: 110
                height: 40
                primary: true
                label: qsTr("Close")
                onClicked: dialog.sheet.close()
            }
        }
    }

    // a group: its heading in small capitals, a muted line beside it, a sentence, then its rows
    component Group: Column {
        id: group
        property var group
        spacing: 0
        Row {
            spacing: 10
            height: 22
            Text {
                id: groupTitle
                anchors.top: parent.top
                text: group.group.title
                color: Theme.faint
                font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4; capitalization: Font.AllUppercase }
                Accessible.role: Accessible.Heading
                Accessible.name: group.group.title
            }
            Text {
                visible: group.group.aside !== ""
                anchors.baseline: groupTitle.baseline
                text: group.group.aside
                color: Theme.faint
                font { family: Theme.sans; pixelSize: 12 }
            }
        }
        Text {
            visible: group.group.note !== ""
            width: group.width
            bottomPadding: 4
            wrapMode: Text.WordWrap
            text: group.group.note
            color: Theme.text
            font { family: Theme.sans; pixelSize: 13 }
        }
        Repeater {
            model: group.group.rows
            Item {
                id: line
                objectName: "shortcutRow"
                required property var modelData
                width: group.width
                height: 21
                Accessible.role: Accessible.StaticText
                Accessible.name: line.modelData.text + ": " + line.modelData.caps.map((c) => c.text).join(" ")
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - keys.width - 12
                    elide: Text.ElideRight
                    text: line.modelData.text
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Row {
                    id: keys
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    Repeater {
                        model: line.modelData.caps
                        Item {
                            required property var modelData
                            width: modelData.key ? cap.width : word.implicitWidth
                            height: 18
                            Cap { id: cap; visible: parent.modelData.key; text: parent.modelData.text }
                            Text {
                                id: word
                                visible: !parent.modelData.key
                                anchors.verticalCenter: parent.verticalCenter
                                text: parent.modelData.text
                                color: Theme.faint
                                font { family: Theme.sans; pixelSize: 12 }
                            }
                        }
                    }
                }
            }
        }
    }

    // a key, as a keycap
    component Cap: Rectangle {
        id: keycap
        property string text
        width: capText.implicitWidth + 12
        height: 18
        radius: 4
        color: Theme.raised
        border.color: Theme.borderStrong
        Text {
            id: capText
            anchors.centerIn: parent
            text: keycap.text
            color: Theme.text
            font { family: Theme.sans; pixelSize: 11; weight: Font.DemiBold }
        }
    }
}
