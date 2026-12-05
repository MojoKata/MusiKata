import QtQuick
import QtQuick.Controls.Basic
import "."

// The selection bar (R2.9.6, L06-folders-cards; L03-songs-bulk-edit), compact: what is selected,
// "2 folders · 21 songs", "4 songs"; then its actions, each an icon alone whose tooltip says what
// it does, then its key, never its name, which a screen reader says (R6.12, #155): its first, Play in Folders
// (the songs selected, from the first, R7.1; ▶) or Play next in Songs and a playlist's page (R7.2;
// its own icon, `playIcon`: a short list with a small ▶ on its top line); Edit tags (R4.2) and
// Infer… (R3.1), said by `act`, Edit tags left out while the panel already edits the selection
// (`editing`); Add to playlist, its menu of the playlists over the bar when the view gives it
// `playlists` (R8); Organize… (R12.2); those that don't fit left out from the last
// (L07-folders-list, the panel open beside it); and ✕, which clears it. An action that changes the
// music root's files (`writes`) waits while it is read-only, saying why (`writeNote`,
// Library.writeNote, R1.5.2).
Rectangle {
    id: bar
    signal play()
    signal clear()
    signal act(string action)          // an action of `laterActions` that has one: "edit", "infer"
    required property string text
    property string playLabel: qsTr("Play")
    property string playIcon: "play"   // Play next's own: a short list, a ▶ on its top line
    property string playTip: ""        // what Play does, before its key
    property string playKey: ""        // its key's name in Theme.tipKeys ("" for none)
    property string playObjectName: "playSelection"
    property var laterActions: []
    property bool editing: false       // the Edit tags panel is open
    property var playlists: null       // Add to playlist's bridge (musikata.playlists), and
    property var playlistList: null    // the playlists its menu lists (library.playlists),
    property var songs: null           // for the songs this list has selected
    property string writeNote: ""      // why its files can't be changed (Library.writeNote)
    readonly property real room: (parent ? parent.width - 32 : 100000) - 32
    // how many of `laterActions` fit, in order: the rest are left out
    readonly property int fits: {
        let used = said.width + playAction.width + clearButton.width + 2 * content.spacing
        let n = 0
        for (let i = 0; i < actions.count; i++) {
            const a = actions.itemAt(i)
            if (!a || a.byEdit)
                continue
            used += a.width + content.spacing
            if (used > bar.room)
                break
            n = i + 1
        }
        return n
    }
    width: Math.min(content.width + 32, parent ? parent.width - 32 : content.width + 32)
    height: 46
    radius: 12
    color: Theme.raised
    border.color: Theme.borderStrong
    property string playNote: ""  // why Play waits: the root isn't there (R2.10)
    Accessible.role: Accessible.ToolBar
    Accessible.name: bar.text
    // a click on the bar is its own: never the list's under it, whose click on no row clears the
    // selection (its actions take theirs alone too)
    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds }

    // an action: its icon alone, its name (`label`) said to a screen reader, its tooltip what it
    // does and its key (`tip`); faded, saying why, while it waits (`later`)
    component BarAction: Rectangle {
        id: action
        signal clicked()
        property string label
        property string icon
        property string tip: ""
        property string later: ""
        readonly property bool available: later === ""
        width: 32
        height: 32
        radius: 8
        color: actionHover.hovered && available ? Theme.hover : "transparent"
        opacity: available ? 1 : 0.45
        Accessible.role: Accessible.Button
        Accessible.name: label
        Accessible.description: later || tip
        HoverHandler { id: actionHover; cursorShape: action.available ? Qt.PointingHandCursor : Qt.ArrowCursor }
        TapHandler { enabled: action.available; gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: action.clicked() }
        Ring { reachable: action.available; onActivated: action.clicked() }
        ToolTip.visible: actionHover.hovered
        ToolTip.text: available ? tip : tip + " · " + later
        ToolTip.delay: 400
        Icon { anchors.centerIn: parent; name: action.icon; size: 16; color: Theme.accentHi }
    }
    // an action's tooltip: what it does, then its key ("Play the songs selected, from the first
    // (Enter)", R6.12); its name only for an action that says nothing more
    function tipOf(label, key, what) {
        return Theme.keyed(what || label, key || "")
    }

    Row {
        id: content
        x: 16
        anchors.verticalCenter: parent.verticalCenter
        spacing: 6
        Text {
            id: said
            objectName: "selectionText"
            anchors.verticalCenter: parent.verticalCenter
            // elided when the bar is narrow (a large text size, R18.3), Play and × kept whole
            width: Math.min(implicitWidth, Math.max(60, bar.room - playAction.width - clearButton.width - 2 * content.spacing))
            elide: Text.ElideRight
            rightPadding: 10
            text: bar.text
            color: Theme.text
            font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
        }
        BarAction {
            id: playAction
            objectName: bar.playObjectName
            label: bar.playLabel
            icon: bar.playIcon
            tip: bar.tipOf(bar.playLabel, bar.playKey, bar.playTip)
            later: bar.playNote
            onClicked: bar.play()
        }
        Repeater {
            id: actions
            model: bar.laterActions
            BarAction {
                id: barAction
                required property var modelData
                required property int index
                readonly property bool byEdit: modelData.action === "edit" && bar.editing
                objectName: modelData.action ? modelData.action + "Selection" : ""
                visible: !byEdit && index < bar.fits
                label: modelData.label
                icon: modelData.icon
                tip: bar.tipOf(modelData.label, modelData.key, modelData.tip)
                later: (modelData.writes ? bar.writeNote : "") || modelData.later
                onClicked: {
                    if (modelData.action === "playlist" && bar.playlists !== null)
                        addMenu.openFor(bar.songs, -1, barAction, 0, -addMenu.implicitHeight - 6)
                    else
                        bar.act(modelData.action || "")
                }
            }
        }
        Rectangle {
            id: clearButton
            objectName: "clearSelection"
            anchors.verticalCenter: parent.verticalCenter
            width: 28
            height: 28
            radius: 6
            color: clearHover.hovered ? Theme.hover : "transparent"
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Clear the selection")
            HoverHandler { id: clearHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: clearHover.hovered
            ToolTip.text: Theme.keyed(qsTr("Clear the selection"), "close")
            ToolTip.delay: 400
            TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: bar.clear() }
            Ring { onActivated: bar.clear() }
            Icon { anchors.centerIn: parent; name: "close"; size: 14; color: Theme.muted }
        }
    }
    AddToPlaylistMenu {
        id: addMenu
        objectName: "addToPlaylistMenu"
        playlists: bar.playlists
        list: bar.playlistList
    }
}
