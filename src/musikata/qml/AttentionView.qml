import QtQuick
import QtQuick.Controls.Basic
import "."

// Needs attention (R2.8, L09-needs-attention): the chips across the top, All and a chip per group
// with its count; then each group, a line folded with its count and its first entries and the
// group's own action (Fix encoding… on its first entry; Find covers online on every album of the
// Covers group, R16.4.1), or open, its heading and note over its entries, the group's own action
// beside them, each entry with the action that fixes it and Ignore. A group's line opens or folds it.
// A group of copies (R2.12, L09's Same song twice) is drawn whole: its cover, title, artist and
// lengths, Exact copies or Likely, Review… and Ignore, and a row per copy with Keep (a radio
// button), Trash (a checkbox), its format, path, plays and rating, and why the copy proposed is
// kept; the selection bar below counts the copies checked, with Move to trash, which asks first
// (musikata.duplicates), and ✕, which unchecks them.
// What each says and does is musikata.attention's; `loading` is what the tour waits on: the
// entries still being found. While the music root is read-only (R1.5.2, Library.writeNote), the
// actions that would change its files (`writes`) and the move to the trash wait, saying why.
Item {
    id: view
    required property var library
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    required property var attention
    required property var copies
    readonly property var model: view.library.attention
    readonly property bool loading: view.model.loading

    Flow {
        id: chips
        objectName: "attentionChips"
        x: 28
        y: 2
        width: view.width - 56
        spacing: 8
        Repeater {
            model: view.model.chips
            Chip {
                required property var modelData
                objectName: "attentionChip-" + modelData.name
                label: modelData.label
                chosen: modelData.chosen
                onClicked: view.model.choose(modelData.name)
            }
        }
    }

    ListView {
        id: list
        objectName: "attentionList"
        x: 28
        y: chips.y + chips.height + 18
        width: view.width - 56
        height: view.height - y - (trashBar.visible ? trashBar.height + 24 : 0)
        clip: true
        spacing: 8
        reuseItems: true
        boundsBehavior: Flickable.StopAtBounds
        model: view.model
        delegate: Item {
            id: row
            required property int index
            required property string type
            required property string group
            required property string kind
            required property string badge
            required property string badgeTip
            required property var copies
            required property string title
            required property string detail
            required property string cover
            required property string icon
            required property var actions
            required property bool open
            required property string summary
            required property string note
            required property int count
            required property string tone
            required property string error
            readonly property bool same: row.type === "entry" && row.kind === "same-song"
            width: list.width
            height: row.same ? 72 + 52 * row.copies.length
                    : row.type === "entry" ? (row.error !== "" ? 94 : 68) : row.open ? 40 : 64

            // an open group's heading and note (L09's SAME SONG MORE THAN ONCE)
            Item {
                anchors.fill: parent
                visible: row.type === "group" && row.open
                Accessible.role: Accessible.Button
                Accessible.name: row.title
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: view.model.toggle(row.group) }
                Ring { onActivated: view.model.toggle(row.group) }
                Icon {
                    id: openChev
                    y: 14
                    name: "chevDown"
                    size: 14
                    color: Theme.faint
                }
                Text {
                    id: heading
                    x: openChev.width + 8
                    y: 10
                    height: 22
                    verticalAlignment: Text.AlignVCenter
                    text: row.detail
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.4 }
                }
                Text {
                    x: heading.x + heading.implicitWidth + 24
                    y: 10
                    width: (openActions.width ? openActions.x - 16 : row.width) - x
                    height: 22
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    text: row.note
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Row {  // the group's own action, open as folded (Find covers online, Identify by sound)
                    id: openActions
                    anchors.right: parent.right
                    y: 3
                    spacing: 8
                    Repeater {
                        model: row.type === "group" && row.open ? row.actions.filter(a => a.name === "online" || a.name === "identify") : []
                        Btn {
                            required property var modelData
                            objectName: "attentionOpenGroup-" + modelData.name
                            label: modelData.label
                            tip: modelData.tip || ""
                            later: (modelData.writes ? view.library.writeNote : "") || modelData.later
                            height: 32
                            onClicked: view.attention.act(row.index, modelData.name)
                        }
                    }
                }
            }

            // a folded group's line (L09's Wrong encoding, Album in one file)
            Rectangle {
                anchors.fill: parent
                visible: row.type === "group" && !row.open
                radius: 12
                color: foldHover.hovered ? Theme.raised : Theme.surface
                border.color: Theme.border
                Accessible.role: Accessible.Button
                Accessible.name: row.title + ", " + row.summary
                HoverHandler { id: foldHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: view.model.toggle(row.group) }
                Ring { onActivated: view.model.toggle(row.group) }
                Icon {
                    id: chev
                    x: 18
                    anchors.verticalCenter: parent.verticalCenter
                    name: "chevDown"
                    rotation: -90
                    size: 14
                    color: Theme.muted
                }
                Text {
                    id: groupTitle
                    x: 44
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.title
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
                }
                Text {
                    x: groupTitle.x + groupTitle.implicitWidth + 14
                    width: groupActions.x - 16 - x
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: row.summary
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Row {
                    id: groupActions
                    anchors.right: parent.right
                    anchors.rightMargin: 16
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 8
                    Repeater {
                        model: row.type === "group" ? row.actions : []
                        Btn {
                            required property var modelData
                            objectName: "attentionGroup-" + modelData.name
                            label: modelData.label
                            tip: modelData.tip || ""
                            later: (modelData.writes ? view.library.writeNote : "") || modelData.later
                            height: 34
                            onClicked: view.attention.act(row.index, modelData.name)
                        }
                    }
                }
            }

            // a group of copies (L09's Signal Fires and Moonpull)
            Rectangle {
                anchors.fill: parent
                visible: row.same
                radius: 12
                color: Theme.surface
                border.color: Theme.border
                Accessible.role: Accessible.Grouping
                Accessible.name: row.title + ", " + row.badgeTip
                Cover {
                    x: 16
                    y: 14
                    width: 36
                    height: 36
                    radius: 6
                    sourceSide: 64
                    matte: Theme.surface
                    emptyText: ""
                    visible: row.same
                    source: row.same ? row.cover : ""
                }
                Text {
                    id: copiesTitle
                    x: 64
                    y: 14
                    width: Math.min(implicitWidth, copiesActions.x - 16 - x - copiesBadge.width - 24 - copiesDetail.implicitWidth)
                    height: 36
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    text: row.title
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 16; weight: Font.DemiBold }
                }
                Text {
                    id: copiesDetail
                    x: copiesTitle.x + copiesTitle.width + 12
                    y: 14
                    width: Math.max(0, Math.min(implicitWidth, copiesActions.x - 16 - x - copiesBadge.width - 12))
                    height: 36
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    text: row.detail
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Chip {
                    id: copiesBadge
                    objectName: "copiesBadge"
                    x: copiesDetail.x + copiesDetail.width + 12
                    y: 19
                    label: row.badge
                    tone: row.badge === "Likely" ? "warn" : "ok"
                    tip: row.badgeTip
                }
                Row {
                    id: copiesActions
                    anchors.right: parent.right
                    anchors.rightMargin: 14
                    y: 16
                    spacing: 6
                    Repeater {
                        model: row.same ? row.actions : []
                        Btn {
                            required property var modelData
                            objectName: "attentionAction-" + modelData.name
                            // Retry, Show in folder and Ignore an icon alone; one opening a dialog
                            // its words (R2.8)
                            label: modelData.icon ? "" : modelData.label
                            icon: modelData.icon || ""
                            tip: modelData.tip || ""
                            Accessible.name: modelData.label
                            quiet: modelData.name === "ignore" || !!modelData.icon
                            later: (modelData.writes ? view.library.writeNote : "") || modelData.later
                            height: 32
                            onClicked: view.attention.act(row.index, modelData.name)
                        }
                    }
                }
                Rectangle { x: 14; y: 63; width: parent.width - 28; height: 1; color: Theme.border }
                Column {
                    x: 14
                    y: 64
                    width: parent.width - 28
                    Repeater {
                        model: row.same ? row.copies : []
                        CopyRow {
                            required property var modelData
                            width: parent.width
                            copy: modelData
                            onKeep: view.model.keepCopy(row.index, modelData.song)
                            onToggle: view.model.toggleCopy(row.index, modelData.song)
                        }
                    }
                }
            }

            // an entry: its cover or icon, what it is, why, and its actions
            Rectangle {
                anchors.fill: parent
                visible: row.type === "entry" && !row.same
                radius: 12
                color: Theme.surface
                border.color: Theme.border
                Accessible.role: Accessible.ListItem
                Accessible.name: row.title + ", " + row.detail
                Cover {
                    id: art
                    x: 14
                    anchors.verticalCenter: parent.verticalCenter
                    width: 40
                    height: 40
                    radius: 6
                    sourceSide: 64
                    matte: Theme.surface
                    emptyText: ""
                    visible: row.type === "entry" && row.icon === "album"
                    source: row.cover
                }
                Rectangle {
                    x: 14
                    anchors.verticalCenter: parent.verticalCenter
                    width: 40
                    height: 40
                    radius: 8
                    visible: row.type === "entry" && row.icon !== "album"
                    color: row.tone === "err" ? Theme.errSoft : Theme.raised
                    Icon {
                        anchors.centerIn: parent
                        name: row.icon || "file"
                        size: 18
                        color: row.tone === "err" ? Theme.err : Theme.accentHi
                    }
                }
                Text {
                    id: entryTitle
                    x: 68
                    y: 13
                    width: entryActions.x - 16 - x
                    elide: Text.ElideRight
                    text: row.title
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
                }
                Text {
                    x: 68
                    y: 36
                    width: entryTitle.width
                    elide: Text.ElideRight
                    text: row.detail
                    color: row.tone === "err" ? Theme.err : Theme.muted
                    font { family: Theme.sans; pixelSize: 12 }
                }
                // a file that couldn't be read: the exact error in a box under its sentence, to
                // select, or copy whole by the icon at the box's upper right (R2.8)
                Rectangle {
                    id: errorBox
                    objectName: "attentionErrorBox"
                    x: 68
                    y: 56
                    width: Math.min(exactError.implicitWidth + 44, entryTitle.width)
                    height: 26
                    radius: 6
                    visible: row.error !== ""
                    color: "transparent"
                    border.color: Theme.border
                    TextEdit {
                        id: exactError
                        objectName: "attentionError"
                        x: 8
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 8 - copyError.width - 8
                        height: 18
                        clip: true
                        text: row.error
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.NoWrap
                        color: Theme.muted
                        selectionColor: Theme.accent
                        selectedTextColor: Theme.text
                        font { family: Theme.mono; pixelSize: 12 }
                        Accessible.role: Accessible.StaticText
                        Accessible.name: row.error
                    }
                    Item {
                        id: copyError
                        objectName: "attentionCopyError"
                        anchors.right: parent.right
                        anchors.rightMargin: 3
                        anchors.top: parent.top
                        anchors.topMargin: 3
                        width: 20
                        height: 20
                        Accessible.role: Accessible.Button
                        Accessible.name: qsTr("Copy the error")
                        Rectangle { anchors.fill: parent; radius: 4; color: copyHover.hovered ? Theme.hover : "transparent" }
                        Icon { anchors.centerIn: parent; name: "copy"; size: 14; color: Theme.muted }
                        HoverHandler { id: copyHover; cursorShape: Qt.PointingHandCursor }
                        ToolTip.visible: copyHover.hovered
                        ToolTip.text: qsTr("Copy the error")
                        ToolTip.delay: 400
                        TapHandler { onTapped: view.attention.copyError(row.index) }
                        Ring { onActivated: view.attention.copyError(row.index) }
                    }
                }
                Row {
                    id: entryActions
                    anchors.right: parent.right
                    anchors.rightMargin: 14
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    Repeater {
                        model: row.type === "entry" && !row.same ? row.actions : []
                        Btn {
                            required property var modelData
                            objectName: "attentionAction-" + modelData.name
                            // Retry, Show in folder and Ignore an icon alone; one opening a dialog
                            // its words (R2.8)
                            label: modelData.icon ? "" : modelData.label
                            icon: modelData.icon || ""
                            tip: modelData.tip || ""
                            Accessible.name: modelData.label
                            quiet: modelData.name === "ignore" || !!modelData.icon
                            later: (modelData.writes ? view.library.writeNote : "") || modelData.later
                            height: 32
                            onClicked: view.attention.act(row.index, modelData.name)
                        }
                    }
                }
            }
        }
        ScrollBar.vertical: ScrollBar { }
    }

    Rectangle {  // L09's selection bar: the copies checked for the trash, Move to trash, ✕
        id: trashBar
        objectName: "trashBar"
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 16
        visible: view.model.checkedCount > 0 && !view.copies.moving
        width: Math.min(barRow.width + 40, view.width - 56)
        height: 50
        radius: 12
        color: Theme.raised
        border.color: Theme.borderStrong
        Accessible.role: Accessible.ToolBar
        Accessible.name: view.model.barText
        // what the bar's row may take; its text is elided, and the hint left out, to keep its
        // button and × whole on a narrow view (a large text size, R18.3)
        readonly property real room: view.width - 56 - 40
        readonly property real kept: moveChecked.width + clearChecked.width + 2 * barRow.spacing
        Row {
            id: barRow
            x: 20
            anchors.verticalCenter: parent.verticalCenter
            spacing: 16
            Text {
                id: barText
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, Math.max(60, trashBar.room - trashBar.kept))
                elide: Text.ElideRight
                text: view.model.barText
                color: Theme.text
                font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: qsTr("plays and rating go to the kept copy")
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
                visible: barText.implicitWidth + implicitWidth + barRow.spacing + trashBar.kept <= trashBar.room
            }
            Btn {
                id: moveChecked
                objectName: "moveChecked"
                anchors.verticalCenter: parent.verticalCenter
                label: view.model.moveLabel
                tip: view.model.moveTip
                quiet: true
                height: 34
                later: view.library.writeNote  // the root read-only (R1.5.2)
                onClicked: view.copies.moveChecked()
            }
            Item {
                id: clearChecked
                objectName: "clearChecked"
                anchors.verticalCenter: parent.verticalCenter
                width: 28
                height: 28
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Uncheck the copies")
                Rectangle { anchors.fill: parent; radius: 14; color: clearHover.hovered ? Theme.hover : "transparent" }
                Icon { anchors.centerIn: parent; name: "close"; size: 14; color: Theme.muted }
                HoverHandler { id: clearHover; cursorShape: Qt.PointingHandCursor }
                ToolTip.visible: clearHover.hovered
                ToolTip.text: qsTr("Uncheck the copies")
                ToolTip.delay: 400
                TapHandler { onTapped: view.model.clearChecked() }
                Ring { onActivated: view.model.clearChecked() }
            }
        }
    }

    Text {  // nothing needs attention, or a search found nothing (R2.7)
        objectName: "empty"
        anchors.horizontalCenter: parent.horizontalCenter
        y: list.y + 72
        width: Math.min(implicitWidth, view.width - 56)
        elide: Text.ElideRight
        visible: text !== ""
        text: view.library.emptyText
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 14 }
    }
    KeepPlace {  // its scroll (its lists' selections are their models'), for Back and Forward (R6.11)
        id: keep
        navigation: view.navigation
        flick: list
        waiting: view.library.searching
    }
}
