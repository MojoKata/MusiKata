import QtQuick
import QtQuick.Controls.Basic
import "."

// The queue (R7.2, #161) as the Up next popup over the views (from the bar's queue button) and Now
// Playing (`full`, R11.4.1, R11.4.3) list it: just its songs, in three groups, every song played,
// dimmed, oldest first, then the song playing, then the songs coming up (those added with Play next
// or Add to queue first, then the rest of the list); each with its cover, title, artist and album,
// and length, under its group's heading, Played's and Coming up's with its songs' count and time
// (N01, N03-now-playing-queue, N08-up-next). No title, and no border: the popup on its own fill
// (its shadow and the point down to the queue button are Main.qml's), Now Playing's on the view
// itself. Only while the songs coming up can't play does a line above them say why (R2.10). A row
// under the pointer shows its drag handle, to reorder the songs to come, and its ×, to take it out;
// a double click plays it. Its rows are selected as every song list's are (R2.6), clicks and keys
// forwarded to the model: Enter plays the first song selected, Delete takes the selection out of
// the queue. Esc clears the selection, or with none closes the popup (a click anywhere outside it
// does too: Main.qml) or Now Playing (`escaped`). Songs dragged onto it from the views, or files
// from a file manager, play next (R6.10), the panel outlined and saying so while they are over it;
// its own rows are still moved by their handles, within it. Now Playing's has Save as playlist… (a
// playlist of the queue's songs, its name then edited in the sidebar) and Clear (every song out but
// the one playing) as icons at its top right. The list opens with the last song played just above
// the song playing (`home`), and goes back there when the song changes, unless it was scrolled by
// hand in the last `holdMs` (`settle`). A group's heading is held at the list's top as it scrolls,
// within the room its group takes (musikata.nowplaying.pinned_heading, #161): drawn over the list
// (`pin`), the rows going out of sight under it (`cut`, the list's top clipped away to its bottom
// edge).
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
    property int holdMs: 10000         // a scroll by hand holds the list this long (#161)
    property real scrolledAt: -1e15    // when the list was last scrolled by hand (Date.now())
    property bool placing: false       // the list moved by `home` or a reset, not by hand
    property int nowKey: -1            // the song playing's entry, as last placed
    property real keptY: 0             // where the list was before its rows were made anew
    property var pin: ({ text: "", count: "", y: 0 })  // the heading held at the list's top
    // the list's top hidden under the heading held there, to its bottom edge
    readonly property real cut: pin.text !== "" ? Math.max(0, pin.y + headHeight) : 0

    function pinNow() {
        const top = rows.indexAt(10, rows.contentY)
        const item = top >= 0 ? rows.itemAtIndex(top) : null
        panel.pin = item !== null
            ? panel.model.pinnedAt(top, rows.contentY - item.y, panel.rowHeight, panel.headHeight)
            : ({ text: "", count: "", y: 0 })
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
        const moved = panel.model.nowKey !== panel.nowKey
        if (moved && Date.now() - panel.scrolledAt >= panel.holdMs) {
            panel.home()
            return
        }
        panel.nowKey = panel.model.nowKey
        const most = Math.max(0, rows.contentHeight - rows.height)
        rows.contentY = rows.originY + Math.max(0, Math.min(most, panel.keptY))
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
    onVisibleChanged: if (visible) Qt.callLater(panel.home)
    Component.onCompleted: if (visible) Qt.callLater(panel.home)
    radius: 14
    color: full ? "transparent" : Theme.surface  // Now Playing's on the view itself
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

    PointerStop { }  // what the pointer does in the panel stays in it, off the view behind (#163)

    component IconButton: Rectangle {  // an icon alone, its tooltip saying what it does (R6.12)
        id: iconButton
        signal clicked()
        property string icon
        property string name
        property string tip
        property string later: ""  // why it can't act now
        width: 32
        height: 32
        radius: 8
        color: buttonHover.hovered && later === "" ? Theme.hover : "transparent"
        opacity: later === "" ? 1 : 0.45
        Accessible.role: Accessible.Button
        Accessible.name: iconButton.name
        Accessible.description: iconButton.later || iconButton.tip
        HoverHandler { id: buttonHover; cursorShape: iconButton.later === "" ? Qt.PointingHandCursor : Qt.ArrowCursor }
        ToolTip.visible: buttonHover.hovered
        ToolTip.text: iconButton.later || iconButton.tip
        ToolTip.delay: 400
        TapHandler { enabled: iconButton.later === ""; onTapped: iconButton.clicked() }
        Ring { reachable: iconButton.later === ""; onActivated: iconButton.clicked() }
        Icon { anchors.centerIn: parent; name: iconButton.icon; size: 17; color: buttonHover.hovered ? Theme.text : Theme.muted }
    }
    Row {  // Now Playing's queue: Save as playlist and Clear (R11.4.3), as icons
        id: actions
        objectName: "queueActions"
        visible: panel.full
        x: parent.width - width - 16
        y: 16
        spacing: 8
        IconButton {
            objectName: "saveQueue"
            icon: "playlist"
            name: qsTr("Save as playlist")
            tip: qsTr("Save the queue as a playlist")
            later: panel.playlists === null ? qsTr("Playlists aren't open") : panel.playlists.editNote
            onClicked: {
                panel.playlists.saveQueue(panel.player)
                panel.savedAsPlaylist()
            }
        }
        IconButton {
            objectName: "clearQueue"
            icon: "clearQueue"
            name: qsTr("Clear")
            tip: qsTr("Take every song out but the one playing")
            onClicked: panel.player.clearQueue()
        }
    }
    Text {  // why the songs coming up can't play now (R2.10), only then
        id: note
        objectName: panel.full ? "queueNote" : "upNextNote"
        visible: text !== ""
        x: 24
        y: panel.full ? 56 : 12
        width: parent.width - 48
        elide: Text.ElideRight
        text: panel.model.note
        color: Theme.err
        font { family: Theme.sans; pixelSize: 12 }
    }
    Item {  // where the list is; its top hidden under a heading held there (`cut`)
        id: listArea
        x: panel.full ? 14 : 10
        y: (panel.full ? 58 : 12) + (note.visible ? 24 : 0)
        width: parent.width - 2 * x
        height: parent.height - y - 10
    }

    Item {
        x: listArea.x
        y: listArea.y + panel.cut
        width: listArea.width
        height: listArea.height - panel.cut
        clip: true
        ListView {
            id: rows
            objectName: panel.full ? "queueRows" : "upNextRows"
            SmoothWheel { }  // R6.13
            y: -panel.cut
            width: listArea.width
            height: listArea.height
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
                required property string count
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

                Heading { visible: row.first; width: row.width; text: row.section; count: row.count }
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
            ScrollBar.vertical: ScrollBar {  // beside the list, whole, whatever is cut from its top
                parent: panel
                x: listArea.x + listArea.width - width
                y: listArea.y
                height: listArea.height
            }
        }
    }
    component Heading: Item {  // a group's heading: its name, then its songs' count and time (#161)
        property string text
        property string count
        height: panel.headHeight
        Text {
            id: headName
            x: 10
            y: 8
            width: Math.min(implicitWidth, parent.width - 20)
            elide: Text.ElideRight
            text: parent.text
            color: Theme.faint
            font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4; capitalization: Font.AllUppercase }
        }
        Text {
            x: headName.x + headName.width + 6
            y: 7
            width: Math.max(0, parent.width - x - 10)
            elide: Text.ElideRight
            text: parent.count
            color: Theme.faint
            font { family: Theme.sans; pixelSize: 11; weight: Font.Medium }
        }
    }
    Item {  // the strip a heading held at the list's top hides: its wheel still scrolls the list
        x: listArea.x
        y: listArea.y
        width: listArea.width
        height: panel.cut
        WheelHandler {
            acceptedModifiers: Qt.NoModifier
            onWheel: (event) => {
                const smooth = Theme.wheels.get(rows)
                if (smooth !== undefined && smooth.enabled) {
                    smooth.take(event.angleDelta.y, event.pixelDelta.y, event.phase)
                } else {
                    const most = rows.originY + Math.max(0, rows.contentHeight - rows.height)
                    rows.contentY = Math.max(rows.originY, Math.min(most, rows.contentY - event.angleDelta.y / 120 * 3 * panel.rowHeight))
                }
            }
        }
    }
    Item {  // the heading held at the list's top as it scrolls (#161): over the list, clicks to it
        x: listArea.x
        y: listArea.y
        width: listArea.width - 12  // the scroll bar's room
        height: listArea.height
        clip: true
        Heading {
            objectName: panel.full ? "queuePinned" : "upNextPinned"
            visible: panel.pin.text !== ""
            y: panel.pin.y
            width: parent.width
            text: panel.pin.text
            count: panel.pin.count
        }
    }
    Rectangle {  // where a dragged song lands
        visible: panel.dropRow >= 0
        readonly property var target: rows.itemAtIndex(Math.min(panel.dropRow, rows.count - 1))
        x: listArea.x + 10
        width: listArea.width - 20
        height: 2
        color: Theme.accent
        y: target ? listArea.y + target.y - rows.contentY + (panel.dropRow >= rows.count ? target.height : target.headed) : 0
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
        anchors.centerIn: listArea
        visible: text !== ""
        text: panel.model.emptyText
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13 }
    }
}
