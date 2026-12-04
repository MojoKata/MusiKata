import QtQuick
import QtQuick.Controls.Basic
import "."

// A copy of a song in Review… (R2.12, L30-review-copies): ▶ to play it; its folder, a link
// underlined under the pointer, its full path in its tooltip, to show the file in Folders; the file
// name under it; its pill (Keep on the copy that takes the others' plays and highest rating, Exact
// or Likely on each other copy against it); its format and bit rate, its sample rate and length
// under them; its plays and rating; why it ranks where it does ("Lossless"); and two icon toggles,
// Trash (amber when on) and Delete (red when on), at most one on, neither keeping the copy. Where
// each column sits is the dialog's (`cols`, so the heads line up); a narrow row (a large text size,
// R18.3) puts why after the file name. What a click does is the bridge's (`play`, `show`,
// `toggle`).
Item {
    id: reviewRow
    required property var copy
    required property var cols
    signal play()
    signal show()
    signal toggle(string kind)
    height: 60
    Accessible.role: Accessible.ListItem
    Accessible.name: reviewRow.copy.path

    // a toggle of the row's end: its icon in a ring, filled in its tone while on (L30)
    component CopyToggle: Item {
        id: toggle
        signal clicked()
        property string icon
        property string label
        property string tip
        property bool on: false
        property color tone: Theme.warn
        width: 32
        height: 32
        Accessible.role: Accessible.CheckBox
        Accessible.name: toggle.label
        Accessible.description: toggle.tip
        Accessible.checked: toggle.on
        Rectangle {
            anchors.fill: parent
            radius: 16
            color: toggle.on ? Qt.rgba(toggle.tone.r, toggle.tone.g, toggle.tone.b, 0.16)
                 : toggleHover.hovered ? Theme.hover : "transparent"
            border.width: toggle.on ? 1.4 : 1
            border.color: toggle.on ? toggle.tone : Theme.borderStrong
        }
        Icon {
            anchors.centerIn: parent
            name: toggle.icon
            size: 15
            color: toggle.on ? toggle.tone : Theme.muted
        }
        HoverHandler { id: toggleHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: toggleHover.hovered
        ToolTip.text: toggle.tip
        ToolTip.delay: 400
        TapHandler { onTapped: toggle.clicked() }
        Ring { onActivated: toggle.clicked() }
    }

    Rectangle {  // between this copy and the one above
        width: parent.width
        height: 1
        color: Theme.border
        visible: reviewRow.y > 0
    }
    Item {  // ▶
        id: playCopy
        objectName: "playCopy"
        x: 4
        anchors.verticalCenter: parent.verticalCenter
        width: 32
        height: 32
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Play %1").arg(reviewRow.copy.name)
        Rectangle { anchors.fill: parent; radius: 16; color: playHover.hovered ? Theme.hover : "transparent" }
        Icon { anchors.centerIn: parent; name: "play"; size: 12; color: Theme.accentHi }
        HoverHandler { id: playHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: playHover.hovered
        ToolTip.text: qsTr("Play this copy")
        ToolTip.delay: 400
        TapHandler { onTapped: reviewRow.play() }
        Ring { onActivated: reviewRow.play() }
    }
    Text {  // its folder: a link to the file in Folders
        id: folder
        objectName: "copyFolder"
        x: reviewRow.cols.file
        y: 10
        width: Math.min(implicitWidth, reviewRow.cols.fileWidth)
        elide: Text.ElideMiddle
        text: reviewRow.copy.folder || qsTr("Music folder")
        color: Theme.accentHi
        font { family: Theme.sans; pixelSize: 14; underline: folderHover.hovered }
        Accessible.role: Accessible.Link
        Accessible.name: qsTr("Show %1 in Folders").arg(reviewRow.copy.name)
        HoverHandler { id: folderHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: folderHover.hovered
        ToolTip.text: reviewRow.copy.path
        ToolTip.delay: 400
        TapHandler { onTapped: reviewRow.show() }
        Ring { onActivated: reviewRow.show() }
    }
    Text {
        x: reviewRow.cols.file
        y: 33
        width: reviewRow.cols.fileWidth
        elide: reviewRow.cols.compact ? Text.ElideRight : Text.ElideMiddle
        text: reviewRow.cols.compact && reviewRow.copy.why ? reviewRow.copy.name + " · " + reviewRow.copy.why
                                                            : reviewRow.copy.name
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 12 }
    }
    Chip {
        objectName: "copyPill"
        x: reviewRow.cols.pill
        anchors.verticalCenter: parent.verticalCenter
        visible: reviewRow.copy.pill !== ""
        label: reviewRow.copy.pill
        tone: reviewRow.copy.pillTone
        tip: reviewRow.copy.pillTip
    }
    Text {
        x: reviewRow.cols.format
        y: 10
        width: reviewRow.cols.formatWidth
        elide: Text.ElideRight
        text: reviewRow.copy.rate
        color: Theme.text
        font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
    }
    Text {
        x: reviewRow.cols.format
        y: 33
        width: reviewRow.cols.formatWidth
        elide: Text.ElideRight
        text: reviewRow.copy.details
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 12 }
    }
    Text {
        x: reviewRow.cols.plays
        width: reviewRow.cols.playsWidth
        anchors.verticalCenter: parent.verticalCenter
        horizontalAlignment: Text.AlignRight
        elide: Text.ElideRight
        text: reviewRow.copy.plays
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13 }
    }
    Stars {
        x: reviewRow.cols.rating
        anchors.verticalCenter: parent.verticalCenter
        rating: reviewRow.copy.rating
        size: 12
    }
    Text {
        x: reviewRow.cols.why
        width: reviewRow.cols.whyWidth
        anchors.verticalCenter: parent.verticalCenter
        visible: !reviewRow.cols.compact
        elide: Text.ElideRight
        text: reviewRow.copy.why
        color: reviewRow.copy.whyKept ? Theme.ok : Theme.muted
        font { family: Theme.sans; pixelSize: 13; weight: reviewRow.copy.whyKept ? Font.DemiBold : Font.Normal }
    }
    CopyToggle {
        objectName: "trashToggle"
        x: reviewRow.width - 62 - width / 2
        anchors.verticalCenter: parent.verticalCenter
        icon: "trash"
        label: qsTr("Trash %1").arg(reviewRow.copy.name)
        tip: reviewRow.cols.trashTip
        on: reviewRow.copy.state === "trash"
        tone: Theme.warn
        onClicked: reviewRow.toggle("trash")
    }
    CopyToggle {
        objectName: "deleteToggle"
        x: reviewRow.width - 22 - width / 2
        anchors.verticalCenter: parent.verticalCenter
        icon: "fire"
        label: qsTr("Delete %1").arg(reviewRow.copy.name)
        tip: reviewRow.cols.deleteTip
        on: reviewRow.copy.state === "delete"
        tone: Theme.err
        onClicked: reviewRow.toggle("delete")
    }
}
