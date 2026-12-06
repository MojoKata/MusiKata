import QtQuick
import QtQuick.Controls.Basic
import "."

// Up next (R7.2), the panel the bar's queue button opens: where the queue plays from, how many songs
// are left and how long they take; then the song playing, the songs to come (those added with Play
// next or Add to queue first, "Next · added by you", then the rest of the list, "Next from Glass
// Harbor"), and the songs played, dimmed, the latest first; each with its cover, title, artist and
// album, and length, under its heading (N03-now-playing-queue's rows). A row under the pointer shows
// its drag handle, to reorder the songs to come, and its ×, to take it out; a double click plays it.
// Its rows are selected as every song list's are (R2.6), clicks and keys forwarded to the model:
// Enter plays the first song selected, Delete takes the selection out of the queue. Esc clears the
// selection, or with none closes it, as the × at the top does. Songs dragged onto it from the views,
// or files from a file manager, play next (R6.10), the panel outlined and saying so while they are
// over it; its own rows are still moved by their handles, within it.
// `full`: the same queue at full size, as Now Playing shows it with Waveform and No visualization
// (R11.4.1, R11.4.3, N01, N03-now-playing-queue): headed Queue, and Save as
// playlist… (a playlist of the queue's songs, its name then edited in the sidebar) and Clear (every
// song out but the one playing) in place of the ×; Esc there closes Now Playing (`escaped`).
// There every song played is above the one playing, oldest first (#161): the list opens with the
// last of them just above the song playing (`home`), and goes back there when the song changes,
// unless it was scrolled by hand in the last `holdMs` (`settle`).
// In both, a group's heading is held at the list's top as it scrolls, within the room its group
// takes (musikata.nowplaying.pinned_heading, #161): drawn over the rows (`pin`), on the panel's
// colour as it shows over the window's background.
Rectangle {
    id: panel
    required property var player
    property var model: player.upNext  // the queue's list: Up next's, or Now Playing's (queueList)
    property bool full: false
    property var playlists: null       // Save as playlist… (R8.3), when full
    property int dropIndex: 1          // its place as a drop target: 1 Up next, 2 Now Playing's
    signal escaped()
    signal savedAsPlaylist()
    property int dropRow: -1           // where a dragged row would land, while one is dragged
    property var dragging: null        // songs dragged from the views onto it (musikata.dragging)
    readonly property real rowHeight: 48
    readonly property real headHeight: 28  // a group's heading, over its first row
    property int holdMs: 10000         // a scroll by hand holds the list where it is this long (#161)
    property real scrolledAt: -1e15    // when the list was last scrolled by hand (Date.now())
    property bool placing: false       // the list moved by `home` or a reset, not by hand
    property int nowKey: -1            // the song playing's entry, as last placed
    property real keptY: 0             // where the list was before its rows were made anew
    property var pin: ({ text: "", y: 0 })  // the heading held at the list's top

    function pinNow() {
        const top = rows.indexAt(10, rows.contentY)
        const item = top >= 0 ? rows.itemAtIndex(top) : null
        panel.pin = item !== null
            ? panel.model.pinnedAt(top, rows.contentY - item.y, panel.rowHeight, panel.headHeight)
            : ({ text: "", y: 0 })
    }
    function home() {  // the last song played just above the song playing, as far as the list goes
        panel.placing = true
        const r = panel.model.homeRow
        if (r < 0) {
            rows.positionViewAtBeginning()
        } else {
            rows.positionViewAtIndex(r, ListView.Beginning)
            const item = rows.itemAtIndex(r)
            if (item !== null) {
                const most = rows.originY + Math.max(0, rows.contentHeight - rows.height)
                rows.contentY = Math.max(rows.originY, Math.min(most, item.y - (panel.headHeight - item.headed)))
            }
        }
        panel.nowKey = panel.model.nowKey
        panel.placing = false
        panel.pinNow()
    }
    function settle() {  // after the rows were made anew: back home if the song changed, else kept
        if (panel.model.playedAbove) {
            const moved = panel.model.nowKey !== panel.nowKey
            if (moved && Date.now() - panel.scrolledAt >= panel.holdMs) {
                panel.home()
                return
            }
            panel.nowKey = panel.model.nowKey
            const most = Math.max(0, rows.contentHeight - rows.height)
            rows.contentY = rows.originY + Math.max(0, Math.min(most, panel.keptY))
        }
        panel.placing = false
        panel.pinNow()
    }
    Connections {
        target: panel.model
        function onModelAboutToBeReset() {
            panel.keptY = rows.contentY - rows.originY
            panel.placing = true
        }
        function onChanged() { Qt.callLater(panel.settle) }
    }
    onVisibleChanged: if (visible && panel.model.playedAbove) Qt.callLater(panel.home)
    Component.onCompleted: if (visible && panel.model.playedAbove) Qt.callLater(panel.home)
    radius: full ? 16 : 14
    color: full ? Qt.rgba(Theme.surface.r, Theme.surface.g, Theme.surface.b, 0.72) : Theme.surface
    border.color: full ? Theme.border : Theme.borderStrong
    focus: visible
    activeFocusOnTab: visible  // Tab reaches the list, whose keys move and select its rows (R6.9)
    Keys.onReturnPressed: panel.player.playSelectedOf(panel.model)
    Keys.onEnterPressed: panel.player.playSelectedOf(panel.model)
    Keys.onDeletePressed: panel.player.removeSelectedOf(panel.model)
    Keys.onPressed: (event) => {
        const row = panel.model.press(event.key, event.modifiers, Math.max(1, Math.floor(rows.height / 48)))
        if (row === -2 && event.key === Qt.Key_Escape && panel.full)
            panel.escaped()
        else if (row === -2 && event.key === Qt.Key_Escape)
            panel.player.closeUpNext()
        else
            event.accepted = row !== -2
        if (row >= 0)
            rows.positionViewAtIndex(row, ListView.Contain)
    }

    TapHandler { }  // a click inside the panel stays in it

    Text {
        id: heading
        x: panel.full ? 24 : 20
        y: panel.full ? 18 : 16
        width: (panel.full ? actions.x : parent.width - 56) - x - 20
        elide: Text.ElideRight
        text: panel.full ? qsTr("Queue") : qsTr("Up next")
        color: Theme.text
        font { family: Theme.sans; pixelSize: 18; weight: Font.Bold }
    }
    Text {
        objectName: panel.full ? "queueLine" : "upNextLine"
        x: heading.x
        anchors.top: heading.bottom
        anchors.topMargin: 2
        width: (panel.full ? actions.x : parent.width - 20) - x - 20
        elide: Text.ElideRight
        text: panel.model.note || panel.model.line  // why the songs up next can't play (R2.10)
        color: panel.model.note ? Theme.err : Theme.muted
        font { family: Theme.sans; pixelSize: 12 }
    }
    Row {  // Now Playing's queue: Save as playlist and Clear (R11.4.3)
        id: actions
        objectName: "queueActions"
        visible: panel.full
        x: parent.width - width - 24
        y: 22
        spacing: 8
        Btn {
            objectName: "saveQueue"
            label: qsTr("Save as playlist")
            tip: qsTr("Make a playlist of the queue, in its order")
            icon: "playlist"
            height: 32
            later: panel.playlists === null ? qsTr("Playlists aren't open") : panel.playlists.editNote
            onClicked: {
                panel.playlists.saveQueue(panel.player)
                panel.savedAsPlaylist()
            }
        }
        Btn {
            objectName: "clearQueue"
            label: qsTr("Clear")
            quiet: true
            height: 32
            onClicked: panel.player.clearQueue()
        }
    }
    Item {
        objectName: panel.full ? "" : "closeUpNext"
        visible: !panel.full
        x: parent.width - 44
        y: 14
        width: 28
        height: 28
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Close Up next")
        Rectangle { anchors.fill: parent; radius: 14; color: closeHover.hovered ? Theme.hover : "transparent" }
        Icon { anchors.centerIn: parent; name: "close"; size: 14; color: Theme.muted }
        HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: closeHover.hovered
        ToolTip.text: Theme.keyed(qsTr("Close Up next"), "close")
        ToolTip.delay: 400
        TapHandler { onTapped: panel.player.closeUpNext() }
        Ring { onActivated: panel.player.closeUpNext() }
    }

    ListView {
        id: rows
        objectName: panel.full ? "queueRows" : "upNextRows"
        SmoothWheel { }  // R6.13
        x: panel.full ? 14 : 10
        y: panel.full ? 82 : 72
        width: parent.width - 2 * x
        height: parent.height - y - 10
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: panel.model
        onContentYChanged: {
            if (!panel.placing)
                panel.scrolledAt = Date.now()
            panel.pinNow()
        }
        onHeightChanged: panel.pinNow()
        delegate: Item {
            id: row
            required property int index
            required property string kind
            required property string section
            required property bool first
            required property string title
            required property string line
            required property string time
            required property string cover
            required property bool selected
            required property bool current
            readonly property real headed: first ? panel.headHeight : 0
            width: rows.width
            height: headed + panel.rowHeight
            Accessible.role: Accessible.ListItem
            Accessible.name: row.title
            Accessible.selected: row.selected

            Text {
                visible: row.first
                x: 10
                y: 8
                width: row.width - 20
                elide: Text.ElideRight
                text: row.section
                color: Theme.faint
                font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4; capitalization: Font.AllUppercase }
            }
            Rectangle {
                id: body
                y: row.headed
                width: row.width
                height: 46
                radius: 10
                color: row.selected ? Theme.sel : row.kind === "now" ? Theme.accentSoft : (hover.hovered ? Theme.hover : "transparent")
                border.color: Theme.accent
                border.width: row.current && panel.activeFocus && Theme.keyboard ? 1.5 : 0
                opacity: row.kind === "played" ? 0.55 : 1

                HoverHandler { id: hover }
                TapHandler {
                    id: tap
                    gesturePolicy: TapHandler.ReleaseWithinBounds
                    onTapped: {
                        panel.forceActiveFocus()
                        panel.model.click(row.index, (tap.point.modifiers & Qt.ControlModifier) !== 0, (tap.point.modifiers & Qt.ShiftModifier) !== 0)
                    }
                    onDoubleTapped: panel.player.playRowOf(panel.model, row.index)
                }

                Item {  // the drag handle: a song to come is dropped where the line shows
                    objectName: "dragHandle"
                    x: 0
                    width: 22
                    height: body.height
                    visible: hover.hovered && row.kind === "next"
                    Accessible.role: Accessible.Button
                    Accessible.name: qsTr("Move %1").arg(row.title)
                    Icon { anchors.centerIn: parent; name: "drag"; size: 14; color: Theme.muted }
                    DragHandler {
                        id: drag
                        target: null
                        enabled: row.kind === "next"
                        yAxis.enabled: true
                        xAxis.enabled: false
                        onCentroidChanged: {
                            if (!active)
                                return
                            const at = body.mapToItem(rows.contentItem, 0, centroid.position.y)
                            const over = rows.indexAt(10, at.y)
                            panel.dropRow = over < 0 ? rows.count : over
                        }
                        onActiveChanged: {
                            if (!active && panel.dropRow >= 0) {
                                panel.player.moveRowOf(panel.model, row.index, panel.dropRow)
                                panel.dropRow = -1
                            }
                        }
                    }
                }
                Cover {
                    x: 24
                    y: 6
                    width: 34
                    height: 34
                    radius: 6
                    matte: body.color.a > 0 ? body.color : Theme.surface
                    source: row.cover
                    sourceSide: 128
                }
                Icon {  // the song playing
                    x: 24 + 9
                    y: 6 + 9
                    visible: row.kind === "now"
                    name: "wave"
                    size: 16
                    color: Theme.text
                }
                Text {
                    x: 70
                    y: 5
                    width: body.width - x - 90
                    elide: Text.ElideRight
                    text: row.title
                    color: row.kind === "now" ? Theme.accentHi : Theme.text
                    font { family: Theme.sans; pixelSize: 14; weight: row.kind === "now" ? Font.DemiBold : Font.Medium }
                }
                Text {
                    x: 70
                    y: 24
                    width: body.width - x - 90
                    elide: Text.ElideRight
                    text: row.line
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12 }
                }
                Text {
                    x: body.width - 82
                    width: 46
                    height: body.height
                    verticalAlignment: Text.AlignVCenter
                    horizontalAlignment: Text.AlignRight
                    text: row.time
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13; features: { "tnum": 1 } }
                }
                Item {  // ×: out of the queue
                    objectName: "removeRow"
                    x: body.width - 30
                    width: 24
                    height: body.height
                    visible: hover.hovered && row.kind !== "now"
                    Accessible.role: Accessible.Button
                    Accessible.name: qsTr("Remove %1 from the queue").arg(row.title)
                    HoverHandler { id: removeHover }
                    ToolTip.visible: removeHover.hovered
                    ToolTip.text: qsTr("Remove from the queue")
                    ToolTip.delay: 400
                    Icon { anchors.centerIn: parent; name: "close"; size: 13; color: Theme.muted }
                    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: panel.player.removeRowOf(panel.model, row.index) }
                }
            }
        }
        ScrollBar.vertical: ScrollBar { }
    }
    Item {  // the heading held at the list's top as it scrolls (#161): over the rows, clicks to them
        x: rows.x
        y: rows.y
        width: rows.width - 12  // the scroll bar's room
        height: rows.height
        clip: true
        Rectangle {
            objectName: panel.full ? "queuePinned" : "upNextPinned"
            visible: panel.pin.text !== ""
            y: panel.pin.y
            width: parent.width
            height: panel.headHeight
            color: panel.full ? Qt.tint(Theme.bg, panel.color) : panel.color  // as the panel shows
            property string text: panel.pin.text
            Text {
                x: 10
                y: 8
                width: parent.width - 20
                elide: Text.ElideRight
                text: parent.text
                color: Theme.faint
                font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4; capitalization: Font.AllUppercase }
            }
        }
    }
    Rectangle {  // where a dragged song lands
        visible: panel.dropRow >= 0
        readonly property var target: rows.itemAtIndex(Math.min(panel.dropRow, rows.count - 1))
        x: rows.x + 10
        width: rows.width - 20
        height: 2
        color: Theme.accent
        y: target ? rows.y + target.y - rows.contentY + (panel.dropRow >= rows.count ? target.height : target.headed) : 0
    }
    DropArea {  // songs dragged from a view, or files from a file manager: played next (R6.10)
        objectName: panel.full ? "queueDropArea" : "upNextDrop"
        anchors.fill: parent
        enabled: panel.dragging !== null
        onEntered: (drag) => drag.accepted = panel.dragging.enter("queue", panel.dropIndex, drag.getDataAsString(panel.dragging.mime), drag.urls)
        onExited: panel.dragging.leave("queue", panel.dropIndex)
        onDropped: (drop) => { if (panel.dragging.drop("queue", panel.dropIndex, drop.getDataAsString(panel.dragging.mime), drop.urls)) drop.accept(Qt.CopyAction) }
    }
    Rectangle {  // a drag over it: outlined, and named
        anchors.fill: parent
        radius: panel.radius
        color: "transparent"
        border.color: Theme.accent
        border.width: 2
        visible: panel.dragging !== null && panel.dragging.target === "queue:" + panel.dropIndex
        Rectangle {
            objectName: panel.full ? "queueDropLabel" : "upNextDropLabel"
            anchors.horizontalCenter: parent.horizontalCenter
            y: 76
            width: Math.min(dropLabel.implicitWidth + 24, parent.width - 40)
            height: 30
            radius: 6
            color: Theme.bar
            Text {
                id: dropLabel
                x: 12
                width: parent.width - 24
                anchors.verticalCenter: parent.verticalCenter
                elide: Text.ElideRight
                text: panel.dragging !== null ? panel.dragging.targetText : ""
                color: Theme.text
                font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
            }
        }
    }
    Text {
        anchors.centerIn: rows
        visible: text !== ""
        text: panel.model.emptyText
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13 }
    }
}
