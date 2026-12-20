import QtQuick
import QtQuick.Controls.Basic
import "."

// Needs attention (R2.8, L09-needs-attention, L36-attention-values): the chips across the top, a
// word and its count each ("All (14)", a chip at 0 its word alone), what each lists in its tooltip:
// All, Copies, Names, Paths, Encoding, Unreadable, Extensions, Unnamed, Albums; after a gap,
// Suggestions and Ignored, on one line scrolled across as Albums' genre chips are; at the bar's right
// end, outside that scroll, the songs the chip chosen covers ("427 songs"). Then each problem a
// heading on a card: its glyph, its name and a short line (an album whose songs differ, its album a
// link to its page), its fixes as icons at its right edge, Ignore last (Restore under Ignored);
// under it the songs it is about, a row each with its checkbox, title, artist and album, folder or
// values: a folder a link to the file in Folders, drawn as Review…'s (ReviewRow), underlined under
// the pointer, its path in its tooltip; an album's songs' own values, those most of the album
// doesn't share in amber; the tag's value and the path's ("2012 → 2021"). Its first few, then
// "…and N more", which lists the rest in place. The list is one ListView, its rows made only as
// they scroll into view: a heading, a song or "…and N more" each, the card drawn across them.
// Songs are selected as Songs' are (a click, Ctrl/Cmd-click, Shift-click, the checkbox, the keys,
// Ctrl+A every song listed), all of it forwarded to the model, which decides; a double click opens
// the Problems panel on the song, which then follows the selection; a song's ▶, at its row's end
// under the pointer and on the current row, plays it alone, faded with its tooltip saying why on a
// file that can't play (`playNote`). The compact selection bar counts the
// selection, with the actions that fit it (musikata.attention's bar_actions) and ×. A song's row
// has the right-click menu a song has in Songs or Folders (SongMenu: Problems, Edit tags, Infer…,
// Album art…, Organize…, Show in folder, Move to trash, the queue and the playlists), the Menu key
// opening it on the current row (R18.2), the row's song or the selection it is in as the model's
// songs_at says. What each says and does is
// musikata.attention's;
// The Sync group (R20.23, L40-attention-sync): while the library is paired its chip, whose click opens
// a menu of the kinds (`syncMenu`); a row a problem, its song, the problem in words and a pill per
// computer, all of them under the chip, the first 3 under All after the headings.
// `loading` is what the tour waits on: the headings still being found. While the music root is
// read-only (R1.5.2, Library.writeNote), the actions that would change its files (`writes`) wait,
// saying why.
Item {
    id: view
    required property var library
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    required property var attention
    property var player: null       // the selection bar's Play
    property var removing: null     // Move to trash (R2.11): a song's menu's
    property var problems: null     // the Problems panel (R2.8.1): a song's menu's Problems
    property var edit: null         // the Edit tags panel: a song's menu's
    property var infer: null        // Infer…'s dialog (R3): a song's menu's
    property var art: null          // the Album art dialog (R5.2): a song's menu's
    property var organize: null     // Organize…'s dialog (R12.2): a song's menu's
    property var playlists: null    // Add to playlist and New playlist (R8): a song's menu's
    readonly property var model: view.library.attention
    readonly property bool loading: view.model.loading
    readonly property var previews: view.player !== null ? view.player.previewPlayers : null  // R7.11
    // the page left: its previews let go, one playing stopped (R7.11)
    onVisibleChanged: if (!visible && view.previews !== null) view.previews.release("attention")
    Component.onDestruction: if (view.previews !== null) view.previews.release("attention")
    focus: true
    activeFocusOnTab: true  // Tab reaches the list, whose keys move and select its rows (R6.9)

    component Cell: Text {  // a song's title, artist, or album or folder
        height: 36
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        color: Theme.cell
        font { family: Theme.sans; pixelSize: 14 }
    }

    function tapped(index, modifiers) {
        view.forceActiveFocus()
        view.model.click(index, (modifiers & Qt.ControlModifier) !== 0, (modifiers & Qt.ShiftModifier) !== 0)
    }
    function entered() {  // Enter: a sync problem's panel, else the songs selected played
        if (!view.model.openSelected() && view.player !== null)
            view.player.playSelection(view.model)
    }
    Keys.onReturnPressed: view.entered()
    Keys.onEnterPressed: view.entered()
    Keys.onPressed: (event) => {
        if (Theme.menuKey(event)) {  // the Menu key or Shift+F10: the current row's menu (R18.2)
            const at = view.model.currentRow()
            if (at >= 0) {
                songMenu.openFor(view.model, at, list.itemAtIndex(at))
                event.accepted = true
                return
            }
        }
        const row = view.model.press(event.key, event.modifiers, Math.max(1, Math.floor(list.height / 40)))
        event.accepted = row !== -2
        if (row >= 0)
            list.positionViewAtIndex(row, ListView.Contain)
    }

    Flickable {  // the chips on one line, scrolled across as Albums' genre chips are (#156)
        id: chips
        objectName: "attentionChips"
        x: 28
        y: 2
        width: view.width - 56 - (covered.visible ? covered.width + 16 : 0)
        height: 34
        contentWidth: chipRow.width
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        // the chip chosen scrolled into view, the least way: as it is chosen (a click, Back, the
        // tour), as the chips are laid out again and as the room for them changes (the text size)
        function reveal() {
            for (const c of chipRow.children) {
                if (c.chip === undefined || !c.chip.chosen)
                    continue
                const at = c.x + c.chip.x
                const most = Math.max(0, chips.contentWidth - chips.width)
                const near = Math.min(at, Math.max(chips.contentX, at + c.chip.width - chips.width))
                const x = Math.min(most, Math.max(0, near))
                if (Math.abs(x - chips.contentX) >= 0.5)  // only to move it: setting it ends a flick
                    chips.contentX = x
            }
        }
        onWidthChanged: Qt.callLater(chips.reveal)
        Row {
            id: chipRow
            spacing: 8
            onPositioningComplete: chips.reveal()
            Repeater {
                model: view.model.chips
                Row {
                    required property var modelData
                    readonly property alias chip: chip
                    spacing: 8
                    Rectangle {  // the gap before Suggestions: problems on its left, the rest on its right
                        visible: modelData.gap
                        width: 1
                        height: 20
                        anchors.verticalCenter: parent.verticalCenter
                        color: Theme.borderStrong
                    }
                    Chip {
                        id: chip
                        objectName: "attentionChip-" + modelData.name
                        label: modelData.label
                        tip: modelData.tip
                        chosen: modelData.chosen
                        menu: modelData.menu
                        onClicked: {
                            // Sync's opens its menu too; clicked while chosen, its menu alone, the
                            // kind chosen staying. Choosing makes the chips anew, this one gone, so
                            // it is last
                            if (modelData.menu)
                                Qt.callLater(view.openKinds)
                            if (!modelData.menu || !modelData.chosen)
                                view.model.choose(modelData.name)
                        }
                        onChosenChanged: if (chosen) Qt.callLater(chips.reveal)
                    }
                }
            }
        }
    }

    // Sync's kinds under its chip (R20.23): All and each kind that has a row, with its count
    function openKinds() {  // over the chips' bar: a kind picked makes the chips anew under it
        chipRow.forceLayout()  // made anew just now, not yet in their places
        chips.reveal()
        for (const c of chipRow.children)
            if (c.chip !== undefined && c.chip.menu)
                kinds.popup(chips, c.chip.mapToItem(chips, 0, 0).x, chips.height + 2)
    }
    RaisedMenu {
        id: kinds
        objectName: "syncKinds"
        Repeater {
            // a row a kind, made once and shown while it has a problem: rows made anew with every
            // count were still to be deleted as the window closed, and Qt crashed
            model: view.model.syncKinds
            RaisedItem {
                required property string modelData
                readonly property var shown: view.model.syncMenu[modelData]
                objectName: "syncKind-" + modelData
                visible: shown.listed
                height: visible ? implicitHeight : 0
                text: shown.label
                note: shown.count
                mark: shown.checked ? "check" : ""
                Accessible.checkable: true
                Accessible.checked: shown.checked
                onTriggered: view.model.chooseKind(modelData)
            }
        }
    }

    Text {  // the songs the chip chosen covers, at the bar's right end, outside the chips' scroll
        id: covered
        objectName: "attentionCovered"
        anchors.right: parent.right
        anchors.rightMargin: 28
        y: chips.y + (32 - height) / 2  // beside the chips
        visible: text !== ""
        text: view.model.coveredText
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13; features: { "tnum": 1 } }
    }

    ListView {
        id: list
        objectName: "attentionList"
        SmoothWheel { }  // R6.13
        x: 28
        y: chips.y + chips.height + 16
        width: view.width - 56
        height: view.height - y
        clip: true
        reuseItems: true
        boundsBehavior: Flickable.StopAtBounds
        bottomMargin: bar.visible ? bar.height + 36 : 12  // the last row clear of the bar
        model: view.model
        delegate: Item {
            id: row
            required property int index
            required property string type
            required property string title
            required property string line
            required property string icon
            required property string tone
            required property var actions
            required property string about
            required property bool first
            required property bool last
            required property int song
            required property string artist
            required property string where
            required property bool selected
            required property bool current
            required property string link
            required property var parts
            required property bool playable
            required property string playNote  // why a file that can't play doesn't (#156)
            required property int albumId
            required property string albumTitle
            required property string problem  // a sync problem's words, and its computers (R20.23)
            required property var pills
            readonly property bool sync: row.type === "sync"
            readonly property real lead: row.sync && row.first ? 8 : 0  // the card's top, with no heading
            readonly property bool head: row.type === "head"
            readonly property bool ringed: row.current && view.activeFocus && Theme.keyboard
            width: list.width
            height: (row.head ? 58 : row.sync && syncRow.over ? 58 : 40) + row.lead + (row.last ? 22 : 0)

            Item {  // the card, drawn across its rows: its top corners on the heading, its bottom
                // ones on its last row, and its sides between
                width: parent.width
                height: parent.height - (row.last ? 12 : 0)
                clip: true
                Rectangle {
                    y: row.first ? 0 : -14
                    width: parent.width
                    height: parent.height + (row.first ? 0 : 14) + (row.last ? 0 : 14)
                    radius: 12
                    color: Theme.surface
                    border.color: Theme.border
                }
            }

            // a heading: its glyph, name and line; its buttons at its right edge, Ignore last
            Item {
                visible: row.head
                width: parent.width
                height: 58
                Accessible.role: Accessible.Grouping
                Accessible.name: row.title + " " + row.line
                Icon {
                    id: glyph
                    x: 22
                    anchors.verticalCenter: parent.verticalCenter
                    name: row.icon || "attention"
                    size: 18
                    color: row.tone === "err" ? Theme.err : row.tone === "warn" ? Theme.warn : Theme.muted
                }
                Text {
                    id: headTitle
                    x: 52
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.min(implicitWidth, buttons.x - 16 - x)
                    elide: Text.ElideRight
                    text: row.title
                    color: row.tone === "" ? Theme.muted : Theme.text
                    font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
                }
                Row {  // its line: an album whose songs differ, its album first, a link to its page
                    x: headTitle.x + headTitle.width + 10
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.max(0, buttons.x - 16 - x)
                    clip: true
                    spacing: 0
                    Text {
                        visible: row.albumTitle !== ""
                        text: "· "
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                    Text {  // the album: a link to its page, drawn as Review…'s folders (ReviewRow)
                        objectName: "headingAlbum"
                        visible: row.albumTitle !== ""
                        width: Math.min(implicitWidth, parent.width * 0.6)
                        elide: Text.ElideRight
                        text: row.albumTitle
                        color: Theme.accentHi
                        font { family: Theme.sans; pixelSize: 13; underline: albumHover.hovered }
                        Accessible.role: Accessible.Link
                        Accessible.name: qsTr("Go to this album")
                        HoverHandler { id: albumHover; enabled: row.albumTitle !== ""; cursorShape: Qt.PointingHandCursor }
                        ToolTip.visible: albumHover.hovered
                        ToolTip.text: qsTr("Go to this album")
                        ToolTip.delay: 400
                        TapHandler { enabled: row.albumTitle !== ""; onTapped: view.library.openAlbum(row.albumId) }
                        Ring { reachable: row.albumTitle !== ""; onActivated: view.library.openAlbum(row.albumId) }
                    }
                    Text {
                        width: Math.max(0, parent.width - x)
                        elide: Text.ElideRight
                        text: row.line === "" ? "" : (row.albumTitle !== "" ? " · " : "· ") + row.line
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                }
                Row {
                    id: buttons
                    objectName: "headingActions"
                    anchors.right: parent.right
                    anchors.rightMargin: 14
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 8
                    Repeater {
                        model: row.head ? row.actions : []
                        Btn {  // an icon alone, its tooltip what it does, its name what a screen reader says (L35)
                            required property var modelData
                            objectName: "headingAction-" + modelData.name
                            label: ""
                            icon: modelData.icon
                            tip: modelData.tip
                            height: 36
                            quiet: modelData.name === "ignore"
                            Accessible.name: modelData.label
                            later: (modelData.writes ? view.library.writeNote : "") || modelData.later
                            onClicked: view.attention.act(row.index, modelData.name)
                        }
                    }
                }
                Rectangle { x: 14; y: 57; width: parent.width - 28; height: 1; color: Theme.border }
            }

            // a song under its heading: selected as Songs' are, highlighted wherever it is listed
            Rectangle {
                objectName: "attentionSong"
                visible: row.type === "song"
                x: 10
                y: 2
                width: parent.width - 20
                height: 36
                radius: 6
                color: row.selected ? Theme.sel : (songHover.hovered ? Theme.hover : "transparent")
                border.color: Theme.accent
                border.width: row.ringed ? 1.5 : 0
                Accessible.role: Accessible.ListItem
                Accessible.name: row.title
                Accessible.selected: row.selected
                HoverHandler { id: songHover }
                TapHandler {
                    id: songTap
                    enabled: row.type === "song"
                    gesturePolicy: TapHandler.ReleaseWithinBounds
                    onTapped: view.tapped(row.index, songTap.point.modifiers)
                    // a double click: the Problems panel on the song (#155), following the selection
                    onDoubleTapped: if (view.problems !== null) view.problems.openRow(view.model, row.index)
                }
                TapHandler {  // the songs' right-click menu, as Songs' rows have it
                    enabled: row.type === "song"
                    acceptedButtons: Qt.RightButton
                    onTapped: songMenu.openFor(view.model, row.index)
                }
                Check {
                    reachable: false  // the list's keys select its rows (Ctrl+A all), R6.9
                    x: 12
                    anchors.verticalCenter: parent.verticalCenter
                    mark: row.selected ? "all" : "none"
                    onToggled: view.model.toggle(row.index)
                }
                Cell { x: 52; width: parent.width * 0.3 - 8; text: row.title; color: Theme.text }
                Cell {  // its artist; a file with the wrong extension, what it is, amber when its new name is taken
                    x: 52 + parent.width * 0.3
                    width: parent.width * 0.22 - 8
                    text: row.artist
                    color: row.tone === "warn" ? Theme.warn : Theme.cell
                }
                Cell {  // its album, or its folder: a link to the file in Folders, as Review…'s (ReviewRow)
                    id: where
                    objectName: row.link !== "" ? "attentionFolder" : ""
                    x: 52 + parent.width * 0.52
                    width: Math.min(row.link !== "" ? implicitWidth : 100000, parent.width * 0.48 - 64)
                    visible: row.parts.length === 0
                    text: row.where
                    elide: row.link !== "" ? Text.ElideMiddle : Text.ElideRight
                    color: row.link !== "" ? Theme.accentHi : Theme.muted
                    font.underline: whereHover.hovered
                    Accessible.role: row.link !== "" ? Accessible.Link : Accessible.StaticText
                    Accessible.name: row.link !== "" ? qsTr("Show %1 in Folders").arg(row.title) : row.where
                    Item {  // the link: its press its own, not the row's (a Text's own handler loses it)
                        anchors.fill: parent
                        HoverHandler { id: whereHover; enabled: row.link !== ""; cursorShape: Qt.PointingHandCursor }
                        ToolTip.visible: whereHover.hovered
                        ToolTip.text: row.link
                        ToolTip.delay: 400
                        TapHandler {
                            enabled: row.link !== ""
                            gesturePolicy: TapHandler.ReleaseWithinBounds
                            onTapped: view.library.showFile(row.link)
                        }
                    }
                }
                Row {  // or its values (an album whose songs differ), or the tag's and the path's
                    objectName: row.parts.length > 0 ? "attentionValues" : ""
                    x: 52 + parent.width * 0.52
                    width: parent.width * 0.48 - 64
                    height: 36
                    clip: true
                    visible: row.parts.length > 0
                    Repeater {
                        model: row.type === "song" ? row.parts : []
                        Row {
                            required property var modelData
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 0
                            Text {
                                visible: modelData.joined
                                anchors.verticalCenter: parent.verticalCenter
                                text: " · "
                                color: Theme.muted
                                font { family: Theme.sans; pixelSize: 14 }
                            }
                            Rectangle {  // the song's own cover, ringed in amber when most of the album's differs
                                visible: modelData.pictured
                                anchors.verticalCenter: parent.verticalCenter
                                width: modelData.pictured ? 26 : 0
                                height: 26
                                radius: 5
                                color: Theme.raised
                                border.color: modelData.off ? Theme.warn : Theme.border
                                border.width: modelData.off ? 1.5 : 1
                                Image {
                                    anchors.fill: parent
                                    anchors.margins: modelData.off ? 2 : 1
                                    source: modelData.cover
                                    sourceSize: Qt.size(52, 52)
                                    fillMode: Image.PreserveAspectCrop
                                    asynchronous: true
                                    visible: modelData.cover !== ""
                                }
                                HoverHandler { id: coverHover; enabled: modelData.tip !== "" }
                                ToolTip.visible: coverHover.hovered
                                ToolTip.text: modelData.tip
                                ToolTip.delay: 400
                            }
                            Item { visible: modelData.pictured; width: 8; height: 1 }
                            Text {
                                visible: !modelData.pictured
                                anchors.verticalCenter: parent.verticalCenter
                                text: modelData.text
                                color: modelData.off ? Theme.warn : Theme.cell
                                font { family: Theme.sans; pixelSize: 14; weight: modelData.off ? Font.DemiBold : Font.Normal }
                                HoverHandler { id: valueHover; enabled: modelData.tip !== "" }
                                ToolTip.visible: valueHover.hovered
                                ToolTip.text: modelData.tip
                                ToolTip.delay: 400
                            }
                        }
                    }
                }
                PreviewButton {  // ▶ under the pointer and on the current row: the song alone, a preview
                    // (R7.11), kept shown while it plays or is paused partway; on a file that can't
                    // play, faded and not clickable, its tooltip saying why (#156)
                    objectName: "playAttentionSong"
                    x: parent.width - 40
                    anchors.verticalCenter: parent.verticalCenter
                    visible: songHover.hovered || row.current || held
                    previews: view.previews
                    key: "attention:" + row.index + ":" + row.about
                    song: row.song
                    name: row.title
                    playable: row.playable
                    note: row.playNote
                }
            }

            // a sync problem (R20.23, L40): its song, the problem and its computers on one line
            // where they fit, else the song over the problem; a click opens its panel
            Rectangle {
                id: syncRow
                objectName: "syncRow"
                readonly property bool named: row.title !== ""
                readonly property real room: width - 24 - pills.width - 16
                readonly property bool over: row.sync && syncRow.named
                                             && who.implicitWidth + by.implicitWidth + whole.advanceWidth + 2 > syncRow.room
                visible: row.sync
                x: 10
                y: 2 + row.lead
                width: parent.width - 20
                height: syncRow.over ? 54 : 36
                radius: 6
                color: row.selected ? Theme.sel : (syncHover.hovered ? Theme.hover : "transparent")
                border.color: Theme.accent
                border.width: row.selected ? (row.ringed ? 1.5 : 1) : 0
                Accessible.role: Accessible.ListItem
                Accessible.name: row.sync ? row.line : ""
                Accessible.selected: row.selected
                HoverHandler { id: syncHover }
                TapHandler {
                    enabled: row.sync
                    gesturePolicy: TapHandler.ReleaseWithinBounds
                    onTapped: view.tapped(row.index, 0)
                }
                Text {  // the song; what has no song, the problem's words alone
                    id: who
                    objectName: "syncSong"
                    x: 12
                    y: syncRow.over ? 7 : (parent.height - height) / 2
                    width: Math.min(implicitWidth, syncRow.room)
                    elide: Text.ElideRight
                    text: syncRow.named ? row.title : row.problem
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
                }
                Text {
                    id: by
                    objectName: "syncArtist"
                    visible: text !== ""
                    x: who.x + who.width
                    y: who.y
                    width: Math.max(0, Math.min(implicitWidth, syncRow.room - who.width))
                    elide: Text.ElideRight
                    text: row.sync && row.artist !== "" ? " · " + row.artist : ""
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 14 }
                }
                Text {
                    id: what
                    objectName: "syncProblem"
                    visible: syncRow.named
                    x: syncRow.over ? 12 : by.x + by.width
                    y: syncRow.over ? 28 : who.y
                    width: Math.min(implicitWidth, syncRow.room)
                    elide: Text.ElideRight
                    text: syncRow.named ? (syncRow.over ? "" : ": ") + row.problem : ""
                    color: Theme.cell
                    font { family: Theme.sans; pixelSize: 14 }
                }
                TextMetrics { id: whole; font: what.font; text: syncRow.named ? ": " + row.problem : "" }
                Row {
                    id: pills
                    objectName: "syncPills"
                    anchors.right: parent.right
                    anchors.rightMargin: 12
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    Repeater {
                        model: row.sync ? row.pills : []
                        ComputerPill {
                            required property var modelData
                            name: modelData.name
                            place: modelData.color
                        }
                    }
                }
            }
            Rectangle {  // between two problems
                visible: row.sync && !row.last
                x: 14
                y: parent.height - 1
                width: parent.width - 28
                height: 1
                color: Theme.border
            }

            // "…and N more": the rest of the heading's songs listed in its place
            Text {
                objectName: "attentionMore"
                visible: row.type === "more"
                x: row.about === "sync" ? 22 : 62  // under the rows it goes on
                height: 40
                verticalAlignment: Text.AlignVCenter
                text: row.title
                color: moreHover.hovered ? Theme.accentHi : Theme.accent
                font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold; underline: moreHover.hovered }
                Accessible.role: Accessible.Button
                Accessible.name: row.title
                HoverHandler { id: moreHover; enabled: row.type === "more"; cursorShape: Qt.PointingHandCursor }
                ToolTip.visible: moreHover.hovered
                ToolTip.text: row.about === "sync" ? qsTr("List the rest of Sync's problems here") : qsTr("List the rest of its songs here")
                ToolTip.delay: 400
                TapHandler { enabled: row.type === "more"; onTapped: view.model.expand(row.index) }
                Ring { reachable: row.type === "more"; onActivated: view.model.expand(row.index) }
            }
        }
        ScrollBar.vertical: ScrollBar { }
    }

    SongMenu { id: songMenu; problems: view.problems; player: view.player; edit: view.edit; infer: view.infer; art: view.art; organize: view.organize; reveal: view.attention; removing: view.removing; playlists: view.playlists; playlistList: view.library.playlists; writeNote: view.library.writeNote }

    SelectionBar {  // compact: "2 songs", the actions that fit them, each an icon alone, then ×
        id: bar
        objectName: "attentionSelectionBar"
        visible: view.model.selectionCount > 0
        anchors.horizontalCenter: list.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 16
        writeNote: view.library.writeNote  // its actions that change files (R1.5.2)
        text: view.model.selectionText
        playObjectName: "playAttentionSelection"
        playTip: qsTr("Play the songs selected, from the first")
        playKey: "playSelection"
        playNote: view.model.playNote
        laterActions: view.model.barActions
        onPlay: if (view.player !== null) view.player.playSelection(view.model)
        onAct: (action) => view.attention.actSelection(action)
        onClear: view.model.clearSelection()
    }

    Text {  // nothing needs attention, a chip lists nothing, or a search found nothing (R2.7)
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
    Connections {
        target: view.model
        // a selection the tour made: its first row brought into view
        function onRevealRow(row) { if (row >= 0) Qt.callLater(() => list.positionViewAtIndex(row, ListView.Contain)) }
    }
    KeepPlace {  // its scroll (its selection is its model's), for Back and Forward (R6.11)
        id: keep
        navigation: view.navigation
        flick: list
        waiting: view.library.searching
    }
}
