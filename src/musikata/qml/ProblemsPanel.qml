import QtQuick
import QtQuick.Controls.Basic
import "."

// The Problems panel (R2.8.1; L29, L31, L34, L35), docked on the right where Edit tags opens, one
// of the two at a time: its heading and ×; the song shown (its cover, title, artist and file), the
// one clicked last of the view's selection, and how many are selected; then each problem as a card,
// its glyph (amber, red for a file that couldn't be read), heading, a line or two, its rows and its
// buttons, its fixes opening their dialogs and Ignore acting at once, its tooltip saying what it
// covers; then the suggestions under their heading, drawn quieter, with no Ignore (L35). The copies
// of a song (L29) a row each: its pill (Keep, Exact, Likely), its folder cut in the middle, a link
// to the file underlined under the pointer, its path in the tooltip, and ▶ to play that copy; the
// song's own row first, highlighted only. A group problem's values (L31) a row each with its songs,
// each other row a link to its songs in Songs. A file that couldn't be read (L34): its error, to
// select, the copy icon inside its box's border at the upper right. Every button is an icon alone,
// its tooltip what it does without its name ("Choose the spelling you want for all 415 songs",
// #155), its name what a screen reader says; their row sits at the card's right edge, as a
// dialog's buttons do, Ignore (an ear with a slash through it) rightmost. Esc or the × closes it. What it shows and does is the bridge's (musikata.problems). While
// the music root is read-only (R1.5.2, `writeNote`) the fixes that change files wait, saying why.
// Where the window draws its own buttons (R6.4) they sit above its heading (`topRoom`).
Rectangle {
    id: panel
    required property var problems
    property string writeNote: ""  // why the root's files can't be changed (Library.writeNote)
    property real topRoom: 0  // the room the window's own buttons take above its heading (R6.4)
    readonly property real pad: 24
    readonly property real inner: width - 2 * pad
    color: Theme.side
    Accessible.role: Accessible.Pane
    Accessible.name: qsTr("Problems")
    Keys.onEscapePressed: panel.problems.hide()

    TapHandler { }  // a click inside the panel stays in it
    Rectangle { width: 1; height: parent.height; color: Theme.border }

    Text {
        objectName: "problemsHeading"
        x: panel.pad
        y: 26 + panel.topRoom
        width: close.x - x - 8
        elide: Text.ElideRight
        text: qsTr("Problems")
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13; weight: Font.Bold; letterSpacing: 0.5; capitalization: Font.AllUppercase }
    }
    Item {
        id: close
        objectName: "closeProblems"
        x: parent.width - 48
        y: 18 + panel.topRoom
        width: 32
        height: 32
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Close Problems")
        Rectangle { anchors.fill: parent; radius: 16; color: closeHover.hovered ? Theme.hover : "transparent" }
        Icon { anchors.centerIn: parent; name: "close"; size: 16; color: Theme.muted }
        HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: closeHover.hovered
        ToolTip.text: Theme.keyed(qsTr("Close"), "close")
        ToolTip.delay: 400
        TapHandler { onTapped: panel.problems.hide() }
        Ring { onActivated: panel.problems.hide() }
    }

    Flickable {
        id: scroll
        objectName: "problemsBody"
        SmoothWheel { }  // R6.13
        y: 66 + panel.topRoom
        width: parent.width
        height: parent.height - y - 8
        clip: true
        contentHeight: body.height + 16
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { }

        Column {
            id: body
            x: panel.pad
            width: panel.inner
            spacing: 14

            Item {  // the song shown (L29): its cover, title, and artist and file
                objectName: "problemsSong"
                width: parent.width
                height: 76
                visible: panel.problems.title !== ""
                Cover {
                    id: art
                    width: 64
                    height: 64
                    radius: 8
                    source: panel.problems.cover
                    emptyIcon: "song"
                    emptyText: ""
                }
                Column {
                    x: art.width + 14
                    width: parent.width - x
                    anchors.verticalCenter: art.verticalCenter
                    spacing: 3
                    Text {
                        objectName: "problemsTitle"
                        width: parent.width
                        elide: Text.ElideRight
                        text: panel.problems.title
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 17; weight: Font.Bold }
                    }
                    Text {
                        width: parent.width
                        elide: Text.ElideMiddle
                        text: panel.problems.line
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                    Text {
                        objectName: "problemsSelected"
                        width: parent.width
                        visible: text !== ""
                        elide: Text.ElideRight
                        text: panel.problems.selectedText
                        color: Theme.faint
                        font { family: Theme.sans; pixelSize: 12 }
                    }
                }
            }
            Text {
                objectName: "problemsEmpty"
                width: parent.width
                visible: text !== ""
                wrapMode: Text.WordWrap
                text: panel.problems.emptyText
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
            Repeater {
                model: panel.problems.problems
                ProblemCard { required property var modelData; card: modelData; width: body.width }
            }
            Text {  // the suggestions, under their heading (L35)
                objectName: "suggestionsHeading"
                visible: panel.problems.suggestions.length > 0
                text: qsTr("Suggestions")
                color: Theme.faint
                font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.5; capitalization: Font.AllUppercase }
            }
            Repeater {
                model: panel.problems.suggestions
                ProblemCard { required property var modelData; card: modelData; width: body.width }
            }
        }
    }

    // a problem or a suggestion (L29): drawn quieter when it is a suggestion
    component ProblemCard: Rectangle {
        id: box
        property var card: ({})
        readonly property bool quiet: card.level !== "problem"
        readonly property color ink: card.tone === "err" ? Theme.err : card.tone === "warn" ? Theme.warn : Theme.muted
        objectName: "problemCard-" + card.kind
        height: inside.height + 32
        radius: 12
        color: box.quiet ? "transparent" : Theme.surface
        border.color: card.tone === "err" ? Theme.err : Theme.border
        Accessible.role: Accessible.Grouping
        Accessible.name: card.heading

        Column {
            id: inside
            x: 16
            y: 16
            width: box.width - 32
            spacing: 10

            Row {
                spacing: 10
                width: parent.width
                Icon { anchors.verticalCenter: parent.verticalCenter; name: box.card.icon; size: 18; color: box.ink }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - 28
                    wrapMode: Text.WordWrap
                    text: box.card.heading
                    color: box.quiet ? Theme.muted : Theme.text
                    font { family: Theme.sans; pixelSize: 15; weight: box.quiet ? Font.Normal : Font.DemiBold }
                }
            }
            Text {
                x: 28
                width: parent.width - 28
                visible: text !== ""
                wrapMode: Text.WordWrap
                text: box.card.line
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
            Rectangle {  // the exact error of a file that couldn't be read (L34), to select or copy
                objectName: "problemError"
                width: parent.width
                height: Math.max(errorText.height + 20, 40)
                visible: box.card.error !== ""
                radius: 6
                color: Theme.input
                border.color: Theme.border
                TextEdit {
                    id: errorText
                    x: 10
                    y: 10
                    width: parent.width - 20 - copy.width - 4
                    readOnly: true
                    selectByMouse: true
                    wrapMode: TextEdit.WrapAnywhere
                    text: box.card.error
                    color: Theme.cell
                    selectionColor: Theme.sel
                    selectedTextColor: Theme.text
                    font { family: Theme.mono; pixelSize: 12 }
                    Accessible.role: Accessible.EditableText
                    Accessible.name: qsTr("Error")
                }
                Item {  // the copy icon, inside the box's border at its upper right
                    id: copy
                    objectName: "copyError"
                    x: parent.width - width - 4
                    y: 4
                    width: 28
                    height: 28
                    Accessible.role: Accessible.Button
                    Accessible.name: qsTr("Copy")
                    Rectangle { anchors.fill: parent; radius: 6; color: copyHover.hovered ? Theme.hover : "transparent" }
                    Icon { anchors.centerIn: parent; name: "copy"; size: 15; color: copyHover.hovered ? Theme.text : Theme.muted }
                    HoverHandler { id: copyHover; cursorShape: Qt.PointingHandCursor }
                    ToolTip.visible: copyHover.hovered
                    ToolTip.text: qsTr("Copy the error")
                    ToolTip.delay: 400
                    TapHandler { onTapped: { errorText.selectAll(); errorText.copy(); errorText.deselect() } }
                    Ring { onActivated: { errorText.selectAll(); errorText.copy(); errorText.deselect() } }
                }
            }
            Repeater {  // its copies (L29) or a group's values (L31)
                model: box.card.rows
                Item {
                    id: line
                    required property var modelData
                    readonly property bool caption: modelData.type === "caption"
                    readonly property bool link: !modelData.mine && (modelData.path !== "" || modelData.search !== "")
                    objectName: "problemRow"
                    width: inside.width
                    height: caption ? 22 : 40
                    Accessible.role: line.link ? Accessible.Link : Accessible.StaticText
                    Accessible.name: line.modelData.text + (line.modelData.count ? ", " + line.modelData.count : "")
                    Accessible.description: line.modelData.tip
                    Rectangle {
                        anchors.fill: parent
                        visible: !line.caption
                        radius: 8
                        color: line.modelData.mine ? Theme.sel : rowHover.hovered && line.link ? Theme.hover : "transparent"
                    }
                    Text {
                        visible: line.caption
                        anchors.bottom: parent.bottom
                        text: line.modelData.text
                        color: Theme.faint
                        font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; capitalization: Font.AllUppercase; letterSpacing: 0.4 }
                    }
                    Rectangle {  // Keep, Exact or Likely (L29)
                        id: pill
                        x: 8
                        anchors.verticalCenter: parent.verticalCenter
                        visible: line.modelData.pill !== ""
                        width: visible ? pillText.implicitWidth + 20 : 0
                        height: 24
                        radius: 12
                        readonly property color ink: line.modelData.tone === "ok" ? Theme.ok : line.modelData.tone === "warn" ? Theme.warn : Theme.accentHi
                        color: Qt.rgba(ink.r, ink.g, ink.b, 0.16)
                        Text { id: pillText; anchors.centerIn: parent; text: line.modelData.pill; color: pill.ink; font { family: Theme.sans; pixelSize: 12; weight: Font.DemiBold } }
                    }
                    Text {
                        id: rowText
                        x: pill.visible ? pill.x + pill.width + 10 : 12
                        width: Math.min(implicitWidth, (count.visible ? count.x : play.x) - x - 8)
                        anchors.verticalCenter: parent.verticalCenter
                        visible: !line.caption
                        elide: line.modelData.type === "copy" ? Text.ElideMiddle : Text.ElideRight
                        text: line.modelData.text
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 13; underline: linkHover.hovered && line.link }
                        HoverHandler { id: linkHover; enabled: line.modelData.type === "copy"; cursorShape: line.link ? Qt.PointingHandCursor : Qt.ArrowCursor }
                        ToolTip.visible: linkHover.hovered && line.modelData.tip !== ""
                        ToolTip.text: line.modelData.tip
                        ToolTip.delay: 400
                        TapHandler {
                            enabled: line.link && line.modelData.type === "copy"
                            onTapped: panel.problems.goToFile(line.modelData.path)
                        }
                    }
                    Text {
                        id: count
                        x: parent.width - width - (line.link ? 30 : 12)
                        anchors.verticalCenter: parent.verticalCenter
                        visible: line.modelData.count !== "" && !line.caption
                        text: line.modelData.count
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13; features: { "tnum": 1 } }
                    }
                    Icon {  // a value's link to its songs (L31)
                        x: parent.width - 24
                        anchors.verticalCenter: parent.verticalCenter
                        visible: line.link && line.modelData.type === "value"
                        name: "chevLeft"
                        rotation: 180
                        size: 14
                        color: Theme.muted
                    }
                    HoverHandler {
                        id: rowHover
                        enabled: line.modelData.type === "value"
                        cursorShape: line.link ? Qt.PointingHandCursor : Qt.ArrowCursor
                    }
                    ToolTip.visible: rowHover.hovered && line.modelData.tip !== ""
                    ToolTip.text: line.modelData.tip
                    ToolTip.delay: 400
                    TapHandler {
                        enabled: line.link && line.modelData.type === "value"
                        onTapped: panel.problems.showSongs(line.modelData.search)
                    }
                    Ring { reachable: line.link; onActivated: line.modelData.type === "copy" ? panel.problems.goToFile(line.modelData.path) : panel.problems.showSongs(line.modelData.search) }
                    Item {  // ▶: that copy played (L29)
                        id: play
                        objectName: "playCopy"
                        x: parent.width - 32
                        width: line.modelData.type === "copy" ? 28 : 0
                        height: parent.height
                        visible: line.modelData.type === "copy"
                        Accessible.role: Accessible.Button
                        Accessible.name: qsTr("Play this copy")
                        HoverHandler { id: playHover; cursorShape: Qt.PointingHandCursor }
                        ToolTip.visible: playHover.hovered
                        ToolTip.text: qsTr("Play this copy")
                        ToolTip.delay: 400
                        Icon { anchors.centerIn: parent; name: "play"; size: 14; color: playHover.hovered ? Theme.accentHi : Theme.accent }
                        TapHandler { onTapped: panel.problems.playCopy(line.modelData.song) }
                    }
                }
            }
            Item {  // its fixes, then Ignore rightmost, aligned to the card's right edge as a
                // dialog's buttons are (the owner's decision, Dec 4)
                width: parent.width
                height: actionRow.height
                visible: box.card.actions.length > 0 || box.card.ignorable === true
                Row {
                    id: actionRow
                    objectName: "problemActions"
                    anchors.right: parent.right
                    spacing: 10
                    Repeater {
                        model: box.card.actions
                        Btn {  // an icon alone, its tooltip what it does, its name what a screen reader says
                            required property var modelData
                            objectName: "problemAction-" + modelData.name
                            label: ""
                            icon: modelData.icon
                            tip: modelData.tip
                            Accessible.name: modelData.label
                            later: (modelData.writes ? panel.writeNote : "") || modelData.later
                            onClicked: panel.problems.act(box.card.index, modelData.name)
                        }
                    }
                    Btn {  // Ignore: an ear with a slash through it, what it covers in its tooltip; a
                        // suggestion has none
                        objectName: "problemIgnore"
                        visible: box.card.ignorable === true
                        label: ""
                        icon: box.card.ignoreIcon
                        quiet: true
                        tip: box.card.ignoreTip
                        Accessible.name: qsTr("Ignore")
                        onClicked: panel.problems.act(box.card.index, "ignore")
                    }
                }
            }
        }
    }
}
