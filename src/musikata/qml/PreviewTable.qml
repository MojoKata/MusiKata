import QtQuick
import QtQuick.Controls.Basic
import "."

// The preview of a change to many files' tags before it is saved (R3.7; T01-infer-from-path), as
// the Edit tags panel's bulk tools show it (R4.5) and Infer from path does (R3): a row per file with
// the columns the change fills, ▶ to preview its song (R7.11), and what the change notes under its
// name ("Doesn't fit the pattern", R3.4). A value that will change shows the old value struck through in red
// above the new one in green, "(empty)" in grey for none; each changed file has a checkbox, on at
// first, and unchecking it leaves the file alone; a file with no change is dimmed, unchecked. The
// unchanged files after the last change end in "+ 3 more files, unchanged". A dialog's own last
// column, which isn't a field, follows the fields' (Look up tags' "Length · on release",
// T05-look-up-tags), a row's pill in place of its text where it has one (Identify by sound's Match,
// R16.6: a word, the detail in its tooltip), a column of pills right after the file's, so it is
// never the one cut off. What it shows is the preview's (musikata.preview).
Rectangle {
    id: table
    required property var preview
    property var previews: null  // the preview players (R7.11): a row's ▶
    readonly property real fileX: 88  // the file's column: after the checkbox and ▶
    // closed: its previews let go, one playing stopped (R7.11)
    onVisibleChanged: if (!visible && table.previews !== null) table.previews.release("table")
    Component.onDestruction: if (table.previews !== null) table.previews.release("table")
    readonly property real fileWidth: Math.max(160, width * 0.26)
    readonly property real narrowWidth: 120  // a number's or a year's column
    readonly property bool extraFirst: table.preview.extraFirst  // its pills after the file's column
    readonly property real extraWidth: table.preview.extraHeading === "" ? 0 : table.extraFirst ? 130 : 200  // the dialog's own
    readonly property int wide: table.preview.columns.filter(c => !c.narrow).length
    readonly property real wideWidth: (table.width - table.fileX - 16 - table.fileWidth - table.extraWidth - table.narrowWidth * (table.preview.columns.length - table.wide)) / Math.max(1, table.wide)
    function columnWidth(c) { return c.narrow ? table.narrowWidth : Math.max(120, table.wideWidth) }
    // the rows' whole width: more than the table's when its columns can't all fit (many fields, a
    // narrow window or a large text size, R18.3), and the rows and their headings then scroll across
    readonly property real rowWidth: Math.max(table.width, table.fileX + table.fileWidth + table.extraWidth + 16
        + table.preview.columns.reduce((a, c) => a + table.columnWidth(c), 0))
    radius: 12
    color: Theme.surface
    border.color: Theme.border
    clip: true
    Accessible.role: Accessible.Table
    Accessible.name: qsTr("Preview")

    component ExtraHeading: Text {  // the dialog's own column's heading
        objectName: "previewExtraHeading"
        width: table.extraWidth
        height: 44
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        text: table.preview.extraHeading
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.5; capitalization: Font.AllUppercase }
    }
    component ExtraCell: Item {  // the dialog's own column (T05: the song's length beside its track's)
        id: extraCell
        required property string text
        required property var mark
        width: table.extraWidth
        Text {
            objectName: "previewExtra"
            anchors.fill: parent
            visible: !(extraCell.mark.word || "")
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
            text: extraCell.text
            color: Theme.cell
            font { family: Theme.mono; pixelSize: 14 }
        }
        Chip {  // a pill in its place: how sure a match is (R16.6), the detail in its tooltip
            objectName: "previewMark"
            anchors.verticalCenter: parent.verticalCenter
            visible: (extraCell.mark.word || "") !== ""
            label: extraCell.mark.word || ""
            tone: extraCell.mark.tone || "quiet"
            tip: extraCell.mark.tip || ""
        }
    }


    ListView {
        id: list
        objectName: "previewRows"
        SmoothWheel { }  // R6.13
        width: parent.width
        height: parent.height
        clip: true
        contentWidth: table.rowWidth
        flickableDirection: Flickable.AutoFlickIfNeeded
        boundsBehavior: Flickable.StopAtBounds
        model: table.preview.rows
        ScrollBar.vertical: ScrollBar { }
        ScrollBar.horizontal: ScrollBar { }
        // the headings: kept at the top as the rows scroll down, and scrolled across with them
        headerPositioning: ListView.OverlayHeader
        header: Rectangle {
            z: 2
            width: table.rowWidth
            height: 45
            color: Theme.surface
            Row {  // the headings, across as the rows are
                id: head
                x: table.fileX
                height: 44
                Text {
                    width: table.fileWidth
                    height: parent.height
                    verticalAlignment: Text.AlignVCenter
                    text: qsTr("File")
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.5; capitalization: Font.AllUppercase }
                }
                ExtraHeading { visible: table.extraWidth > 0 && table.extraFirst }
                Repeater {
                    model: table.preview.columns
                    Text {
                        required property var modelData
                        width: table.columnWidth(modelData)
                        height: head.height
                        verticalAlignment: Text.AlignVCenter
                        elide: Text.ElideRight
                        text: modelData.label
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.5; capitalization: Font.AllUppercase }
                    }
                }
                ExtraHeading { visible: table.extraWidth > 0 && !table.extraFirst }
            }
            Rectangle { y: 44; width: parent.width; height: 1; color: Theme.border }
        }
        delegate: Item {
            id: row
            required property int index
            required property string file
            required property string folder
            required property bool changed
            required property bool checked
            required property var cells
            required property string note
            required property string extra
            required property var mark
            required property var lines
            required property string path
            width: table.rowWidth
            height: 50
            Accessible.role: Accessible.Row
            Accessible.name: row.file
            Rectangle { x: 8; y: parent.height - 1; width: parent.width - 16; height: 1; color: Theme.border }
            Check {
                objectName: "previewCheck"
                x: 16
                // only on a row shown whole: its tick, a Shape, isn't held by the list's clip
                visible: row.y - list.contentY >= -1 && row.y - list.contentY + row.height <= list.height + 1
                anchors.verticalCenter: parent.verticalCenter
                mark: row.checked ? "all" : "none"
                opacity: row.changed ? 1 : 0.5
                Accessible.name: qsTr("Save %1").arg(row.file)
                onToggled: table.preview.toggle(row.index)
            }
            PreviewButton {  // ▶: the file previewed (R7.11)
                objectName: "previewPlay"
                x: 46
                anchors.verticalCenter: parent.verticalCenter
                // only on a row shown whole, as the checkbox: its ring, a Shape, isn't held by the clip
                visible: row.y - list.contentY >= -1 && row.y - list.contentY + row.height <= list.height + 1
                previews: table.previews
                key: "table:" + row.index + ":" + row.path
                path: row.path
                name: row.file
            }
            Row {
                x: table.fileX
                height: parent.height
                opacity: row.changed ? 1 : 0.55
                Column {
                    width: table.fileWidth
                    anchors.verticalCenter: parent.verticalCenter
                    Text {
                        width: parent.width
                        rightPadding: 12
                        elide: Text.ElideMiddle
                        text: row.file
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 14 }
                    }
                    Text {  // a field shown as a line, not a column (T05's MusicBrainz ids)
                        objectName: "previewLine"
                        width: parent.width
                        rightPadding: 12
                        visible: row.lines.length > 0
                        elide: Text.ElideRight
                        text: row.lines.map(l => "+ " + l.label).join("  ")
                        color: Theme.ok
                        font { family: Theme.sans; pixelSize: 12; weight: Font.DemiBold }
                        Accessible.role: Accessible.StaticText
                        Accessible.name: text
                        Accessible.description: row.lines.map(l => l.tip).join("\n\n")
                        HoverHandler { id: lineHover }
                        ToolTip.visible: lineHover.hovered && visible
                        ToolTip.text: Accessible.description
                        ToolTip.delay: 400
                    }
                    Text {
                        objectName: "previewNote"
                        width: parent.width
                        rightPadding: 12
                        visible: row.note !== ""
                        elide: Text.ElideRight
                        text: row.note
                        color: Theme.warn
                        font { family: Theme.sans; pixelSize: 12 }
                    }
                }
                ExtraCell { height: row.height; visible: table.extraWidth > 0 && table.extraFirst; text: row.extra; mark: row.mark }
                Repeater {
                    model: row.cells
                    Item {
                        id: cell
                        required property var modelData
                        required property int index
                        width: table.columnWidth(table.preview.columns[cell.index] || {})
                        height: row.height
                        Accessible.role: Accessible.Cell
                        Accessible.name: cell.modelData.changed ? qsTr("%1, was %2").arg(cell.modelData["new"]).arg(cell.modelData.old) : cell.modelData.old
                        Text {  // unchanged
                            visible: !cell.modelData.changed
                            width: parent.width - 12
                            height: parent.height
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                            text: cell.modelData.old
                            color: cell.modelData.oldEmpty ? Theme.faint : Theme.cell
                            font { family: Theme.sans; pixelSize: 14 }
                        }
                        Column {  // the old value struck through in red, the new one in green
                            visible: cell.modelData.changed === true
                            width: parent.width - 12
                            anchors.verticalCenter: parent.verticalCenter
                            Text {
                                width: parent.width
                                elide: Text.ElideRight
                                text: cell.modelData.old
                                color: cell.modelData.oldEmpty ? Theme.muted : Theme.err
                                font { family: Theme.sans; pixelSize: 12; strikeout: !cell.modelData.oldEmpty }
                            }
                            Text {
                                width: parent.width
                                elide: Text.ElideRight
                                text: cell.modelData["new"]
                                color: cell.modelData.newEmpty ? Theme.muted : Theme.ok
                                font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
                            }
                        }
                    }
                }
                ExtraCell { height: row.height; visible: table.extraWidth > 0 && !table.extraFirst; text: row.extra; mark: row.mark }
            }
        }
        footer: Text {
            objectName: "previewMore"
            x: table.fileX
            width: list.width - table.fileX - 16
            height: visible ? 44 : 0
            visible: text !== ""
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
            text: table.preview.more
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 13 }
        }
    }
}
