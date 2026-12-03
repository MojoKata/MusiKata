import QtQuick
import QtQuick.Controls.Basic
import "."

// About MusiKata (R6.6, X05-about), over the window from ⋮: the app's icon, name and version, its
// licence, the project's page, the release key's fingerprint once the key is made (no row before),
// and the third-party notices, opened in the system's viewer (faded, saying why, run from source).
// Close, ×, or Escape close it. What it shows and does is musikata.about's (About).
Item {
    id: dialog
    required property var about
    readonly property real pad: 28
    visible: dialog.about.opened
    onVisibleChanged: if (visible) card.forceActiveFocus()

    Rectangle {  // the scrim: the window behind, dimmed and out of reach
        anchors.fill: parent
        color: Theme.scrim
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onWheel: (wheel) => { wheel.accepted = true }
            onClicked: dialog.about.close()
        }
    }
    FocusScope {
        id: card
        objectName: "aboutDialog"
        width: Math.min(parent.width - 64, 560)
        height: Math.min(parent.height - 48, body.y + body.height + 24 + foot.height)
        anchors.centerIn: parent
        Accessible.role: Accessible.Dialog
        Accessible.name: qsTr("About MusiKata")
        Keys.onEscapePressed: dialog.about.close()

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
        Item {
            id: close
            objectName: "closeAbout"
            x: parent.width - 52
            y: 22
            width: 32
            height: 32
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Close About MusiKata")
            Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
            Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
            HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: closeHover.hovered
            ToolTip.text: Theme.keyed(qsTr("Close"), "close")
            ToolTip.delay: 400
            TapHandler { onTapped: dialog.about.close() }
            Ring { onActivated: dialog.about.close() }
        }

        Rectangle {  // the app's icon, as the first start's welcome draws it
            id: logo
            objectName: "aboutLogo"
            x: dialog.pad
            y: 28
            width: 64
            height: 64
            radius: 18
            gradient: Gradient {
                GradientStop { position: 0; color: Theme.cyan }
                GradientStop { position: 0.55; color: Theme.accent }
                GradientStop { position: 1; color: Theme.pink }
            }
            Accessible.role: Accessible.Graphic
            Accessible.name: qsTr("MusiKata's icon")
            Repeater {
                model: [13, 26, 37, 20, 30, 15]
                Rectangle {
                    required property int index
                    required property int modelData
                    x: 32 - 21 + index * 8 - 2
                    y: 32 - modelData / 2
                    width: 4
                    height: modelData
                    radius: 2
                    color: "#ffffff"
                }
            }
        }
        Text {
            id: name
            objectName: "aboutName"
            x: logo.x + logo.width + 18
            y: logo.y + 6
            width: close.x - x - 12
            elide: Text.ElideRight
            text: "MusiKata"
            color: Theme.text
            font { family: Theme.sans; pixelSize: 24; weight: Font.Bold }
        }
        Text {
            objectName: "aboutVersion"
            x: name.x
            anchors.top: name.bottom
            anchors.topMargin: 2
            width: name.width
            elide: Text.ElideRight
            text: dialog.about.version
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 14 }
        }

        Column {  // what it is, and its facts, each a label and its value
            id: body
            x: dialog.pad
            y: logo.y + logo.height + 22
            width: parent.width - 2 * dialog.pad
            spacing: 14
            Text {
                objectName: "aboutWhat"
                width: parent.width
                wrapMode: Text.WordWrap
                text: qsTr("Plays, tags and organizes your music. Free software: you may share and change it under its licence.")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 14 }
            }
            Fact {
                objectName: "aboutLicence"
                label: qsTr("Licence")
                value: dialog.about.licence
            }
            Fact {
                objectName: "aboutPage"
                label: qsTr("Project")
                value: dialog.about.page
                link: true
                onOpened: dialog.about.openPage()
            }
            Fact {
                objectName: "aboutKey"
                visible: dialog.about.fingerprint !== ""
                label: qsTr("Release key")
                value: dialog.about.fingerprint
                mono: true
            }
        }

        Rectangle { y: foot.y - 1; width: parent.width; height: 1; color: Theme.border }
        Item {  // the notices and Close
            id: foot
            x: dialog.pad
            y: parent.height - height
            width: parent.width - 2 * dialog.pad
            height: 74
            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 12
                Btn {
                    objectName: "aboutNotices"
                    height: 40
                    icon: "file"
                    label: qsTr("Third-party notices")
                    later: dialog.about.noticesLater
                    onClicked: dialog.about.openNotices()
                }
                Btn {
                    objectName: "aboutClose"
                    minWidth: 110
                    height: 40
                    primary: true
                    label: qsTr("Close")
                    onClicked: dialog.about.close()
                }
            }
        }
    }

    // a fact: its label in a column of its own, its value beside it, elided; a link is underlined
    // on hover, reached by Tab and opened by a click, Enter or Space
    component Fact: Item {
        id: fact
        signal opened()
        property string label
        property string value
        property bool link: false
        property bool mono: false
        width: parent ? parent.width : 0
        height: visible ? Math.max(factLabel.implicitHeight, factValue.implicitHeight) : 0
        Text {
            id: factLabel
            width: 110
            elide: Text.ElideRight
            text: fact.label
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 13 }
        }
        Text {
            id: factValue
            x: 120
            width: fact.mono ? parent.width - x : Math.min(implicitWidth, parent.width - x)
            wrapMode: fact.mono ? Text.WordWrap : Text.NoWrap  // a fingerprint: on two lines at most
            maximumLineCount: 2
            elide: Text.ElideRight
            text: fact.value
            color: fact.link ? Theme.accentHi : Theme.text
            font { family: fact.mono ? Theme.mono : Theme.sans; pixelSize: 13; underline: fact.link && valueHover.hovered }
            Accessible.role: fact.link ? Accessible.Link : Accessible.StaticText
            Accessible.name: fact.label + ": " + fact.value
            HoverHandler { id: valueHover; enabled: fact.link; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: valueHover.hovered && fact.link
            ToolTip.text: qsTr("Open in your browser")
            ToolTip.delay: 400
            TapHandler { enabled: fact.link; onTapped: fact.opened() }
            Ring { reachable: fact.link; onActivated: fact.opened() }
        }
    }
}
