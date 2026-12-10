import QtQuick
import QtQuick.Controls.Basic
import "."

// Folders (R2.9, L04-folders to L08-folder-songs, L26, L27): the open folder's subfolders, then its
// files, from the one FolderModel every mode binds to (A2.7), in the mode the header's switch chose
// (R2.9.4), which governs songs as it does folders (#148): Large and Small images (covers, names and
// counts under them, a song a tile of a folder's size after the folders, told apart by its style),
// Cards (a song a plain card), and List (one table, a folder's row two rows tall). A folder that
// holds songs of its own is headed by a strip like an album's page (R2.9.7). One list draws every
// mode: in the image modes each row is a cell of the grid, the mode's one size with the room left at
// the row's end (musikata.narrow.grid, R2.6.2), the first of each line holding the line's height and
// the rest drawn beside it.
//
// A click selects (Ctrl/⌘-click adds, Shift-click takes the range), as does a cover's checkbox and
// List's, and a drag box in the image modes (R2.9.6); a double click or Enter opens a folder or
// plays a file and the files after it (R7.1); with Open on double-click off a click opens a folder
// (R6.12.2); the arrows step across the grid's columns (R6.9); a
// right click on a tile, a card or a row of List opens its menu, Play next, Add to queue (R7.2),
// Edit tags, Album art, Organize files… (R12.2) and Show in folder (R2.9.6); Alt+↑ (⌘↑ on
// macOS) or Backspace
// goes up; each folder opened is a step of the window's history, which Back and Forward go through
// (R6.11, Main.qml). Edit tags, on the selection bar and in the menu,
// opens the panel on the songs selected or beneath the folders (R2.9.6, R4.2); Infer from path, in
// the same places, its dialog on the same songs (R3.1); Album art opens its dialog (R5.2) on their
// album, offered on the bar and in the menu when they are one album. The strip has
// Play and a ⋮ (#143, L08, L19): a click on Play plays, a long press, a right click or the Menu key
// opens Play now, Play next and Add to queue; ⋮ opens Infer from path, Edit tags, Album art (on
// the album most of the songs are on), Add to playlist, Organize files… and Show in folder;
// each on the songs selected, else every song beneath the folder, saying which (FolderView.strip).
// Each folder shows every problem beneath it (R2.9.5, R2.8.2: a dot on its cover, amber, red where
// a file couldn't be read, its tooltip counting them) and its path-match chip on its card and its
// List row; a song with a problem its mark, its problems in its tooltip, a click opening the
// Problems panel (R2.8.1), and in List its path-match chip (R3.9); a folder that holds songs whose files differ from their path
// says how in a line under its strip (R2.9.7).
// A folder or file dragged, in every mode, carries its songs, or the selection's when it is in
// it, and gives a file manager the folders and files themselves (R2.9.6, R6.10).
// In List, a folder's songs on more than one disc are under a heading for each disc, "Disc 1 of 2"
// (R2.6.3), after its folders, held at the list's top as it scrolls as the queue's are
// (PinnedHeading, R11.4.3), the rows going out of sight under it; a heading is no row: the keys,
// clicks and drags go over it. The image modes have none (FolderModel.show_discs).
Item {
    id: view
    required property var library
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    required property var player
    property var coverBars: null  // the bars over the cover of what's playing (CoverBars.qml, R2.6.1)
    property var playlists: null  // Add to playlist and New playlist from selection (R8)
    property var edit: null
    property var art: null      // the Album art dialog's bridge (R5.2)
    property var infer: null    // Infer from path's dialog (R3)
    property var ratings: null  // a star clicked in a row rates its song (R10.2)
    property var dragging: null  // folders and files dragged: the selection when the row is in it
    property var organize: null  // Organize files' dialog (R12.2)
    property var tints: null    // Cards tinted with their covers' colours (R6.2.2)
    property var attention: null  // Show in file manager (R2.9.6), as Needs attention's Show in folder
    property var removing: null  // Move to trash and Ignore this folder (R2.11, R2.11.1); Delete's
    property var problems: null  // the Problems panel (R2.8.1): a mark's click, the menu's Problems
    readonly property var folders: library.folders
    readonly property var rowsModel: folders.model
    readonly property string mode: folders.mode
    readonly property bool stripShown: folders.stripShown  // R2.9.7: it holds songs of its own
    readonly property bool gridMode: mode !== "list"
    readonly property bool listMode: mode === "list"
    property int current: -1            // the row Enter acts on: the last clicked
    focus: true
    activeFocusOnTab: true  // Tab reaches the folders and files, whose keys move among them (R6.9)

    function tapped(index, modifiers) {
        view.forceActiveFocus()
        view.current = index
        // a folder opens instead with Open on double-click off (R6.12.2), as FolderView.tap decides
        view.folders.tap(index, (modifiers & Qt.ControlModifier) !== 0, (modifiers & Qt.ShiftModifier) !== 0, Theme.openOnDoubleClick)
    }
    function step(key) {  // an arrow key (R6.9): across the grid's real columns, or List's rows
        const n = view.library.narrow.gridStep(view.current, key, view.gridMode ? rows.columns : 1, rows.count)
        if (n < 0)
            return
        view.current = n
        view.rowsModel.click(n, false, false)
        held.reveal(n)  // clear of a disc's heading held at the top
    }

    // not behind a modal dialog (Main's `modal`)
    readonly property bool behindModal: view.Window.window !== null && view.Window.window.modal === true
    Shortcut { sequences: view.folders.upKeys; enabled: !view.behindModal; onActivated: view.folders.up() }
    Keys.onPressed: (event) => {  // the Menu key or Shift+F10: a list row's or a file's menu (R18.2)
        const item = view.current >= 0 ? rows.itemAtIndex(view.current) : null
        if (Theme.menuKey(event) && item !== null) {
            songMenu.openFor(view.rowsModel, view.current, item)
            event.accepted = true
        }
    }
    Keys.onReturnPressed: if (view.current >= 0) view.folders.activate(view.current)
    Keys.onEnterPressed: if (view.current >= 0) view.folders.activate(view.current)
    Keys.onDeletePressed: if (view.removing !== null && view.library.writeNote === "") view.removing.askSelection(view.rowsModel)
    // ← and → move the selection here, rather than seek (R6.9); Alt+← and Alt+→ stay Back and Forward
    Keys.onShortcutOverride: (event) => event.accepted = (event.key === Qt.Key_Left || event.key === Qt.Key_Right) && !(event.modifiers & Qt.AltModifier)
    Keys.onLeftPressed: view.step("left")
    Keys.onRightPressed: view.step("right")
    Keys.onUpPressed: view.step("up")
    Keys.onDownPressed: view.step("down")
    Connections {
        target: view.folders
        function onOpened() { view.current = -1 }
    }

    // ---------- the strip of a folder that holds songs (R2.9.7, L08, L27) ----------

    Item {
        id: strip
        objectName: "strip"
        visible: view.stripShown
        x: 28
        y: 8
        width: view.width - 56
        height: visible ? stripInfo.height + 16 + (pathLine.visible ? pathLine.height + 12 : 0) : 0

        Cover {
            id: stripArt
            width: 140
            height: 140
            radius: 12
            sourceSide: 256
            source: view.folders.cover
            emptyText: qsTr("No art")
            emptyIcon: "folder"
        }
        Item {
            id: stripInfo
            x: stripArt.width + 28
            width: strip.width - x
            // the cover's height, or more when its buttons wrap onto a second line (R18.3)
            height: Math.max(stripArt.height, stripButtons.y + stripButtons.height)
            Text {
                id: kicker
                y: 6
                width: parent.width
                elide: Text.ElideRight
                text: view.folders.kicker
                color: Theme.cell
                font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.6; capitalization: Font.AllUppercase }
            }
            Text {
                id: stripName
                anchors.top: kicker.bottom
                anchors.topMargin: 2
                width: parent.width
                elide: Text.ElideRight
                text: view.folders.title
                color: Theme.text
                font { family: Theme.sans; pixelSize: 32; weight: Font.Bold }
            }
            Text {
                id: artLine
                anchors.top: stripName.bottom
                width: parent.width
                elide: Text.ElideRight
                text: view.folders.artLine
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
            Flow {  // on two lines when they don't fit on one (a large text size, R18.3)
                id: stripButtons
                anchors.top: artLine.bottom
                anchors.topMargin: 14
                width: parent.width
                spacing: 10
                Btn {  // Play (#143, L19): a click plays; a long press, a right click or the Menu key its menu
                    id: playFolder
                    objectName: "playFolder"
                    label: qsTr("Play")
                    icon: "play"
                    primary: true
                    menus: true
                    later: view.library.playNote  // R2.10
                    tip: view.folders.strip.tip
                    onClicked: view.folders.playStrip()
                    onMenu: playMenu.popup(playFolder, 0, playFolder.height + 4)
                }
                Rectangle {  // ⋮ (#143, L19): plain, a box only under the pointer
                    id: folderMore
                    objectName: "folderMore"
                    width: 36
                    height: 36
                    radius: 8
                    color: moreHover.hovered || stripMenu.opened ? Theme.hover : "transparent"
                    Accessible.role: Accessible.ButtonMenu
                    Accessible.name: qsTr("More for this folder")
                    function open() { stripMenu.popup(folderMore, 0, folderMore.height + 4) }
                    HoverHandler { id: moreHover; cursorShape: Qt.PointingHandCursor }
                    ToolTip.visible: moreHover.hovered
                    ToolTip.text: qsTr("More for this folder")
                    ToolTip.delay: 400
                    TapHandler { onTapped: folderMore.open() }
                    Ring { onActivated: folderMore.open() }
                    Icon { anchors.centerIn: parent; name: "more"; size: 18; color: Theme.cell }
                }
                Repeater {
                    model: view.folders.chips
                    Item {  // the buttons' height, the chip centred on their line
                        required property var modelData
                        width: stripChip.width
                        height: 36
                        Chip {
                            id: stripChip
                            anchors.verticalCenter: parent.verticalCenter
                            label: parent.modelData.text
                            tone: parent.modelData.tone
                            tip: parent.modelData.tip || ""
                        }
                    }
                }
            }
        }
        Rectangle {  // how its files differ from their path (R2.9.7, L08)
            id: pathLine
            objectName: "pathLine"
            y: stripInfo.height + 12
            width: strip.width
            height: lineText.implicitHeight + 24
            radius: 10
            visible: view.folders.pathLine !== ""
            color: Qt.rgba(Theme.warn.r, Theme.warn.g, Theme.warn.b, 0.12)
            Accessible.role: Accessible.StaticText
            Accessible.name: lineText.text
            Icon { x: 14; y: 12; name: "attention"; size: 16; color: Theme.warn }
            Text {
                id: lineText
                x: 42
                y: 12
                width: parent.width - 56
                wrapMode: Text.WordWrap
                text: view.folders.pathLine
                color: Theme.warn
                font { family: Theme.sans; pixelSize: 14 }
            }
        }
    }

    // ---------- the columns' headers ----------

    // [x, width] of each column of List's table, as musikata.narrow lays them out: narrow, its rows
    // scroll across, the checkbox, # and name pinned (R18.3). Check, # (#165), name, artist, album
    // (or folder), genre, year, rating, time, from path
    readonly property var listLayout: view.library.narrow.columns("folderList", rows.width)
    readonly property var listColumns: listLayout.columns

    component Head: Text {  // a column's heading, at its column of `columns`
        required property var modelData    // [label, column, at right, indent]
        required property var columns
        readonly property var column: columns[modelData[1]] || [0, 0]
        x: column[0] + (modelData[3] || 0)
        width: column[1] - (modelData[3] || 0)
        height: 32
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: modelData[2] ? Text.AlignRight : Text.AlignLeft
        elide: Text.ElideRight
        text: modelData[0]
        color: Theme.faint
        font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4 }
    }
    component Heads: Item {
        id: heads
        property var layout: ({ columns: [], width: 0, pinned: 0, scrolls: false })  // narrow's
        property var labels: []             // [label, column, at right, indent]
        readonly property int pinned: 3     // the columns that stay as the rest scroll across
        height: 33
        Repeater {
            model: heads.labels.filter((l) => l[1] < heads.pinned)
            Head { columns: heads.layout.columns }
        }
        Across {
            layout: heads.layout
            shift: across.shift
            height: 32
            Repeater {
                model: heads.labels.filter((l) => l[1] >= heads.pinned)
                Head { columns: heads.layout.columns }
            }
        }
        Rectangle { y: 32; width: heads.width; height: 1; color: Theme.border }
    }

    Item {  // List's header, with the checkbox that selects every row or none
        id: listHead
        visible: view.listMode
        x: rowsArea.x
        y: view.stripShown ? strip.y + strip.height + 8 : 0
        width: rows.width
        height: visible ? 34 : 0
        Check {
            objectName: "selectAll"
            x: view.listColumns[0][0]
            y: 6
            mark: view.folders.selectionState
            onToggled: view.folders.selectionState === "none" ? view.rowsModel.selectAll() : view.rowsModel.clearSelection()
        }
        Heads {
            width: parent.width
            layout: view.listLayout
            labels: [["#", 1, true], [qsTr("NAME"), 2], [qsTr("ARTIST"), 3], [view.folders.thirdLabel === "FOLDER" ? qsTr("FOLDER") : qsTr("ALBUM"), 4],
                     [qsTr("GENRE"), 5], [qsTr("YEAR"), 6], [qsTr("RATING"), 7], [qsTr("TIME"), 8, true], [qsTr("FROM PATH"), 9]]
        }
    }

    // ---------- the rows, in every mode ----------

    Item {  // where the rows are: their top hidden under a disc's heading held there (List)
        id: rowsArea
        readonly property real listTop: view.listMode ? listHead.y + listHead.height : (view.stripShown ? strip.y + strip.height + 8 : 0)
        x: view.gridMode ? 28 : 20
        y: listTop + held.cut
        width: view.width - x - (view.gridMode ? 10 : 16)
        height: view.height - y
        clip: true
        ListView {
            id: rows
            objectName: "folderRows"
            readonly property bool large: view.mode === "large"
            readonly property bool cards: view.mode === "cards"
            // the grid of the image modes: the mode's one tile size, as many to a row as fit, the room
            // left at the row's end (musikata.narrow.grid, #148); columns, each cell's size, the tile
            readonly property var layout: view.library.narrow.grid(cards ? "cards" : large ? "large" : "small", width)
            readonly property int columns: layout.columns
            readonly property real cellWidth: layout.cellWidth
            readonly property real tile: layout.tileWidth
            readonly property real cellHeight: layout.cellHeight
            readonly property real gridTop: 8
            readonly property real folderRow: 66  // List's rows: a folder's two rows tall, a song's one
            readonly property real songRow: 38
            y: -held.cut
            width: rowsArea.width
            height: view.height - rowsArea.listTop
            clip: true
            interactive: false          // a drag draws the selection box; the wheel and the bar scroll
            boundsBehavior: Flickable.StopAtBounds
            topMargin: view.gridMode ? gridTop : 0
            bottomMargin: 80            // room above the selection bar
            // a line's tiles after its first are rows of no height at its foot: with the view's foot
            // across the line they lie past it, and a list draws no row past its edge, so the line
            // showed its first tile alone. The rows a line's height past the foot are drawn too (the
            // clip hides what of them lies past it).
            displayMarginEnd: view.gridMode ? rows.cellHeight : 0
            model: view.rowsModel
            ScrollBar.vertical: ScrollBar { }
            // Smooth scrolling on (R6.13): the wheel glides the rows, any key held while there is no
            // table to scroll across; Shift+wheel, and a touchpad's sideways, scroll a table's columns
            // across
            readonly property bool smooth: Theme.wheel !== null && Theme.wheel.on
            SmoothWheel { acceptedModifiers: across.visible ? Qt.NoModifier : Qt.KeyboardModifierMask }
            WheelHandler { target: null; acceptedModifiers: Qt.ShiftModifier; enabled: rows.smooth && across.visible; onWheel: (event) => across.by(event.angleDelta.y || event.angleDelta.x) }
            WheelHandler { target: null; orientation: Qt.Horizontal; enabled: rows.smooth && across.visible; onWheel: (event) => across.by(event.angleDelta.x) }
            WheelHandler {  // off: Folders' own steps, as before
                enabled: !rows.smooth
                onWheel: (event) => {
                    // Shift+wheel, and a touchpad's sideways, scroll a table's columns across
                    if (across.visible && ((event.modifiers & Qt.ShiftModifier) || event.angleDelta.y === 0)) {
                        across.by(event.angleDelta.y || event.angleDelta.x)
                        return
                    }
                    const most = Math.max(rows.originY - rows.topMargin, rows.contentHeight + rows.originY + rows.bottomMargin - rows.height)
                    rows.contentY = Math.max(rows.originY - rows.topMargin, Math.min(most, rows.contentY - event.angleDelta.y))
                }
            }
            TapHandler { onTapped: view.rowsModel.clearSelection() }

            delegate: Item {
                id: cell
                required property int index
                required property string kind
                required property string name
                required property string line
                required property string cover
                required property string track
                required property string artist
                required property string album
                required property string genre
                required property string year
                required property int rating
                required property string time
                required property string third
                required property var odd
                required property bool playing
                required property bool selected
                required property string dot
                required property string dotTip
                required property var pathChip
                required property string problem
                required property string mark
                required property bool dimmed
                required property string section
                required property bool first
                readonly property bool isFolder: kind === "folder"
                readonly property bool inGrid: view.gridMode  // folders, then songs, in one grid (#148)
                readonly property int column: inGrid ? index % rows.columns : 0
                // its disc's heading over it, the first of its disc (R2.6.3): List's alone
                readonly property real headed: !inGrid && first ? held.headHeight : 0
                width: rows.width
                height: inGrid ? (column === 0 ? rows.cellHeight : 0) : headed + (isFolder ? rows.folderRow : rows.songRow)
                z: inGrid ? 1 : 0

                Heading { visible: cell.headed > 0; width: cell.width; height: cell.headed; text: cell.section }
                Loader {
                    x: cell.inGrid ? cell.column * rows.cellWidth + (rows.cards ? 0 : 4) : 0
                    y: cell.inGrid && cell.column > 0 ? -rows.cellHeight : cell.headed
                    width: cell.inGrid ? rows.tile : rows.width
                    sourceComponent: view.listMode ? listRow : (rows.cards ? card : tile)
                    // the current one's ring while the keys are in use (R18.2)
                    Ring { reachable: false; presses: false; radius: 10; shown: cell.index === view.current && view.activeFocus }
                }
                Component {
                    id: tile
                    FolderTile {
                        large: rows.large
                        song: !cell.isFolder
                        problem: cell.problem
                        mark: cell.mark
                        dimmed: cell.dimmed
                        onProblems: if (view.problems !== null) view.problems.openRow(view.rowsModel, cell.index)
                        coverBars: view.coverBars
                        dot: cell.dot
                        dotTip: cell.dotTip
                        name: cell.name
                        line: cell.line
                        cover: cell.cover
                        playing: cell.playing
                        selected: cell.selected
                        onTapped: (modifiers) => view.tapped(cell.index, modifiers)
                        onActivated: view.folders.activate(cell.index)
                        onToggled: view.rowsModel.toggle(cell.index)
                        onPlay: view.folders.playRow(cell.index)
                        onMenu: songMenu.openFor(view.rowsModel, cell.index)
                        DragSource { dragging: view.dragging; onCarry: view.dragging.carry(view.rowsModel, cell.index) }
                    }
                }
                Component {
                    id: card
                    FolderCard {
                        song: !cell.isFolder
                        mark: cell.isFolder ? cell.dot : cell.mark
                        problem: cell.isFolder ? cell.dotTip : cell.problem
                        dimmed: cell.dimmed
                        onProblems: if (view.problems !== null) view.problems.openRow(view.rowsModel, cell.index)
                        tints: view.tints
                        coverBars: view.coverBars
                        pathChip: cell.pathChip
                        name: cell.name
                        line: cell.line
                        cover: cell.cover
                        playing: cell.playing
                        selected: cell.selected
                        onTapped: (modifiers) => view.tapped(cell.index, modifiers)
                        onActivated: view.folders.activate(cell.index)
                        onToggled: view.rowsModel.toggle(cell.index)
                        onMenu: songMenu.openFor(view.rowsModel, cell.index)
                        DragSource { dragging: view.dragging; onCarry: view.dragging.carry(view.rowsModel, cell.index) }
                    }
                }
                Component {
                    id: listRow
                    FolderListRow {
                        objectName: "folderListRow"
                        coverBars: view.coverBars
                        columns: view.listColumns
                        layout: view.listLayout
                        shift: across.shift
                        isFolder: cell.isFolder
                        pathChip: cell.pathChip
                        mark: cell.isFolder ? cell.dot : cell.mark
                        problem: cell.isFolder ? cell.dotTip : cell.problem
                        dimmed: cell.dimmed
                        onProblems: if (view.problems !== null) view.problems.openRow(view.rowsModel, cell.index)
                        name: cell.name
                        track: cell.track
                        line: cell.line
                        cover: cell.cover
                        artist: cell.artist
                        album: view.folders.thirdLabel === "FOLDER" ? cell.third : cell.album
                        genre: cell.genre
                        odd: cell.odd
                        year: cell.year
                        rating: cell.rating
                        time: cell.time
                        playing: cell.playing
                        selected: cell.selected
                        onTapped: (modifiers) => view.tapped(cell.index, modifiers)
                        onActivated: view.folders.activate(cell.index)
                        onToggled: view.rowsModel.toggle(cell.index)
                        onMenu: songMenu.openFor(view.rowsModel, cell.index)
                        rateLater: view.ratings !== null ? view.ratings.rateNote : ""
                        onRated: (star) => { if (view.ratings) view.ratings.rateRow(view.rowsModel, cell.index, star) }
                        DragSource { dragging: view.dragging; onCarry: view.dragging.carry(view.rowsModel, cell.index) }
                    }
                }
            }

            // the drag box (R2.9.6): the rows it covers, worked out from the grid's geometry
            DragHandler {
                id: band
                target: null
                enabled: view.gridMode
                property real startY: 0
                onActiveChanged: {
                    if (active) {
                        startY = centroid.pressPosition.y + rows.contentY
                        view.forceActiveFocus()
                    }
                }
                onCentroidChanged: if (active) view.rowsModel.selectRows(view.covered(), (centroid.modifiers & Qt.ControlModifier) !== 0)
            }
        }
    }
    PinnedHeading {  // a disc's heading held at List's top (R2.6.3)
        id: held
        x: rowsArea.x
        y: rowsArea.listTop
        width: rowsArea.width
        height: view.height - y
        list: rows
        ask: (top, into) => view.rowsModel.pinnedAt(top, into, rows.folderRow, rows.songRow, held.headHeight)
        reserve: 12  // the scroll bar's room
        headingName: "folderPinned"
    }
    AcrossBar {  // List's columns scrolled across
        id: across
        layout: view.listLayout
        span: rows.width
        visible: view.listLayout.scrolls && view.listMode
        x: rowsArea.x + view.listLayout.pinned
        width: rows.width - view.listLayout.pinned - 10
        anchors.bottom: rowsArea.bottom
    }
    Rectangle {  // the drag box itself
        visible: band.active
        readonly property real x0: Math.min(band.centroid.pressPosition.x, band.centroid.position.x)
        readonly property real y0: Math.min(band.startY - rows.contentY, band.centroid.position.y)
        x: rowsArea.x + x0
        y: rowsArea.y + y0
        width: Math.abs(band.centroid.position.x - band.centroid.pressPosition.x)
        height: Math.abs(band.centroid.position.y + rows.contentY - band.startY)
        color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.12)
        border.color: Theme.accent
    }
    // the rows under the drag box, in the content's coordinates
    function covered() {
        const left = Math.min(band.centroid.pressPosition.x, band.centroid.position.x)
        const right = Math.max(band.centroid.pressPosition.x, band.centroid.position.x)
        const y = band.centroid.position.y + rows.contentY
        const top = Math.min(band.startY, y), bottom = Math.max(band.startY, y)
        const out = []  // the folders, then the songs, in one grid (#148)
        for (let i = 0; i < rows.count; i++) {
            const cx = (i % rows.columns) * rows.cellWidth, cy = Math.floor(i / rows.columns) * rows.cellHeight
            if (cx < right && cx + rows.tile > left && cy < bottom && cy + rows.cellHeight - 22 > top)
                out.push(i)
        }
        return out
    }

    // the strip's menus (#143, L19), on what it acts on: the songs selected, else every song
    // beneath the folder (FolderView.strip), each entry saying so ("(3 selected)")
    // the tour's (A1.6): the menu L19-folder-menus draws open, once the strip is laid out
    readonly property string askedMenu: view.folders.menuShown
    onAskedMenuChanged: Qt.callLater(view.showAsked)
    Component.onCompleted: if (view.askedMenu !== "") Qt.callLater(view.showAsked)
    function showAsked() {
        if (view.askedMenu === "play")
            playMenu.popup(playFolder, 0, playFolder.height + 4)
        else if (view.askedMenu === "more")
            folderMore.open()
        else {
            playMenu.close()
            stripMenu.close()
        }
    }
    RaisedMenu {
        id: playMenu
        objectName: "playMenu"
        onClosed: view.folders.menuClosed()
        RaisedItem {
            objectName: "playNow"
            text: qsTr("Play now")
            detail: view.folders.strip.note
            later: view.library.playNote
            onChosen: view.folders.playStrip()
        }
        RaisedItem {
            objectName: "playNextFolder"
            text: qsTr("Play next")
            detail: view.folders.strip.note
            onChosen: view.player.playNext(view.folders.strip, -1)
        }
        RaisedItem {
            objectName: "addToQueueFolder"
            text: qsTr("Add to queue")
            detail: view.folders.strip.note
            onChosen: view.player.addToQueue(view.folders.strip, -1)
        }
    }
    RaisedMenu {
        id: stripMenu
        objectName: "stripMenu"
        onClosed: view.folders.menuClosed()
        RaisedItem {
            objectName: "inferFolder"
            text: qsTr("Infer…")
            tip: qsTr("Offer suggestions on tags from the files' paths")
            detail: view.folders.strip.note
            later: view.library.writeNote  // R1.5.2
            enabled: view.infer !== null
            onChosen: view.infer.openSelection(view.folders.strip)
        }
        RaisedItem {
            objectName: "editFolder"
            text: qsTr("Edit tags")
            detail: view.folders.strip.note
            later: view.library.writeNote
            onChosen: view.edit.editSelection(view.folders.strip)
        }
        RaisedItem {
            objectName: "folderArt"
            text: qsTr("Album art…")
            tip: qsTr("Change the album's cover and its other pictures")
            detail: view.folders.strip.note
            later: view.library.writeNote
            // the album most of the songs are on, else the songs themselves (R5.2)
            onChosen: view.art.openSongs(view.folders.strip.songs(), view.folders.title)
        }
        RaisedSeparator { }
        AddToPlaylistMenu {  // Add to playlist (R8.5): its playlists, then New playlist
            objectName: "stripPlaylists"
            detail: view.folders.strip.note
            enabled: view.playlists !== null
            playlists: view.playlists
            list: view.library.playlists
            songs: view.folders.strip
            row: -1
        }
        RaisedItem {
            objectName: "organizeFolder"
            text: qsTr("Organize…")
            tip: qsTr("Move and rename the files to match their tags")
            detail: view.folders.strip.note
            later: view.library.writeNote
            enabled: view.organize !== null
            onChosen: view.organize.openSelection(view.folders.strip)
        }
        RaisedItem {
            objectName: "revealFolder"
            text: qsTr("Show in folder")
            tip: qsTr("Show the first song selected, else this folder, in the file manager")
            detail: view.folders.strip.note
            enabled: view.attention !== null
            onChosen: view.attention.showRow(view.folders.strip, -1)
        }
    }

    SongMenu { id: songMenu; problems: view.problems; player: view.player; edit: view.edit; art: view.art; infer: view.infer; organize: view.organize; reveal: view.attention; removing: view.removing; playlists: view.playlists; playlistList: view.library.playlists; writeNote: view.library.writeNote }

    SelectionBar {
        objectName: "selectionBar"
        writeNote: view.library.writeNote  // its actions that change files (R1.5.2)
        text: view.folders.selectionText
        playKey: "playSelection"
        playTip: qsTr("Play the songs selected, from the first")
        laterActions: view.folders.laterActions
        playlists: view.playlists
        playlistList: view.library.playlists
        songs: view.rowsModel
        editing: view.edit !== null && view.edit.opened
        onAct: (action) => {
            if (action === "edit")
                view.edit.editSelection(view.rowsModel)
            else if (action === "art")
                view.art.openAlbum(view.folders.selectedAlbum)
            else if (action === "infer" && view.infer !== null)
                view.infer.openSelection(view.rowsModel)
            else if (action === "organize" && view.organize !== null)
                view.organize.openSelection(view.rowsModel)
        }
        playNote: view.library.playNote
        onPlay: view.folders.playSelection()
        onClear: view.rowsModel.clearSelection()
        visible: view.folders.selectionCount > 0
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 20
    }

    Text {  // the library empty, or a search that found nothing (R2.7)
        objectName: "empty"
        anchors.horizontalCenter: parent.horizontalCenter
        // under a folder's strip and the list's headings, never over them
        y: listHead.visible ? listHead.y + listHead.height + 24 : strip.visible ? strip.y + strip.height + 24 : 80
        width: Math.min(implicitWidth, view.width - 56)
        elide: Text.ElideRight
        visible: text !== ""
        text: view.library.emptyText
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 14 }
    }
    KeepPlace {  // its scroll and current row, for Back and Forward (R6.11)
        id: keep
        navigation: view.navigation
        flick: rows
        waiting: view.library.searching
        current: view.current
        onRestoreCurrent: (index) => view.current = index
    }
}
