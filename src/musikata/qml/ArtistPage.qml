import QtQuick
import QtQuick.Controls.Basic
import "."

// An artist's page (R2.6, L11-artist), under the header (R6.4) with its way back and the search box,
// which filters their albums and songs (R2.7): their mosaic, name, albums and songs; their albums,
// by year; then their songs on others' albums and on none, selected as the Songs list's are (R2.6),
// clicks and keys forwarded to the model: Enter plays the selection from its first song, the rest of
// the list after it (R7.1), and the right-click menu acts on the selection when the row is in it.
// Their albums are selected and opened as Albums' are (R6.12.2): a click selects, a double click
// opens, with their own selection bar (Play, Add to playlist, ×).
// An album dragged carries its songs; a song, it or the selection it is in (R6.10).
Item {
    id: page
    required property var library
    property var problems: null  // the Problems panel (R2.8.1): a mark's click, the menu's Problems
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    required property var player
    property var coverBars: null  // the bars over the cover of what's playing (CoverBars.qml, R2.6.1)
    property var playlists: null  // Add to playlist and New playlist from selection (R8)
    property var edit: null
    property var ratings: null  // a star clicked in a row rates its song (R10.2)
    property var art: null  // Album art (R5.4): an image dropped on an album's cover
    property var dragging: null  // an album or a song dragged (R6.10)
    property var removing: null  // Move to trash (R2.11): the menu's, and Delete's (R6.9)
    readonly property var artist: library.artist
    readonly property var others: artist.others
    focus: true
    activeFocusOnTab: true  // Tab reaches the list, whose keys move and select its rows (R6.9)

    function tapped(index, modifiers) {
        page.forceActiveFocus()
        page.others.click(index, (modifiers & Qt.ControlModifier) !== 0, (modifiers & Qt.ShiftModifier) !== 0)
    }
    Keys.onReturnPressed: page.player.playSelection(page.others)
    Keys.onEnterPressed: page.player.playSelection(page.others)
    Keys.onDeletePressed: if (page.removing !== null && page.library.writeNote === "") page.removing.askSelection(page.others)
    Keys.onPressed: (event) => {
        if (Theme.menuKey(event)) {  // the Menu key or Shift+F10: the current row's menu (R18.2)
            const at = page.others.currentRow()
            if (at >= 0) {
                songMenu.openFor(page.others, at, list.itemAtIndex(at))
                event.accepted = true
                return
            }
        }
        const row = page.others.press(event.key, event.modifiers, Math.max(1, Math.floor(list.height / 42)))
        event.accepted = row !== -2
        if (row >= 0)
            list.positionViewAtIndex(row, ListView.Contain)
    }
    Connections {  // a song selected from outside (Ctrl+L, the tour): its row shown, once it has come
        target: page.others
        function onRevealRow(row) { if (row >= 0) Qt.callLater(() => list.positionViewAtIndex(row, ListView.Center)) }
    }

    // [x, width] of the song columns: #, title, album, rating, plays, time, as musikata.narrow
    // lays them out ("songsOf"): narrow, the rows scroll across, # and the title pinned (R18.3)
    readonly property var layout: page.library.narrow.columns("songsOf", list.width)
    readonly property var columns: layout.columns

    ListView {
        id: list
        objectName: "artistSongs"
        SmoothWheel { }  // R6.13
        x: 20
        width: page.width - 36
        height: page.height
        clip: true
        reuseItems: true
        spacing: 2
        boundsBehavior: Flickable.StopAtBounds
        model: page.artist.others
        header: Item {
            id: head
            width: list.width
            height: albumsFlow.y + albumsFlow.height + (page.artist.othersTitle ? 76 : 24)

            Mosaic {
                id: art
                x: 8
                y: 8
                width: 160
                height: 160
                tiles: page.artist.tiles
            }
            Text {
                id: kicker
                x: art.x + art.width + 28
                y: art.y + 34
                text: qsTr("Artist")
                color: Theme.cell
                font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.6; capitalization: Font.AllUppercase }
            }
            Text {
                id: name
                x: kicker.x
                anchors.top: kicker.bottom
                anchors.topMargin: 4
                width: head.width - x - 12
                elide: Text.ElideRight
                text: page.artist.name
                color: Theme.text
                font { family: Theme.sans; pixelSize: 36; weight: Font.Bold }
            }
            Text {
                id: artistDetail
                x: kicker.x
                anchors.top: name.bottom
                anchors.topMargin: 2
                width: Math.min(implicitWidth, head.width - x - 12 - (average.visible ? average.width + 12 : 0))
                elide: Text.ElideRight
                text: page.artist.detail
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
            Average {  // the average of their rated songs (R10.1)
                id: average
                objectName: "artistAverage"
                x: artistDetail.x + artistDetail.width + 12
                anchors.verticalCenter: artistDetail.verticalCenter
                value: page.artist.average
            }

            Text {
                id: albumsTitle
                x: 8
                y: art.y + art.height + 28
                visible: albumsRepeater.count > 0
                text: qsTr("Albums")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 17; weight: Font.Bold }
            }
            Flow {
                id: albumsFlow
                x: 8
                y: albumsTitle.y + (albumsRepeater.count ? albumsTitle.height + 14 : 0)
                width: head.width - 16
                spacing: 22
                Repeater {
                    id: albumsRepeater
                    model: page.artist.albums
                    delegate: AlbumTile {
                        required property int index
                        required property int albumId
                        required property string dot
                        required property string dotTip
                        mark: dot
                        markTip: dotTip
                        width: 150
                        coverBars: page.coverBars
                        // as Albums' (R6.12.2): a click selects, or opens as the model decides
                        onTapped: (modifiers) => page.artist.albums.picks.tap(index, (modifiers & Qt.ControlModifier) !== 0, (modifiers & Qt.ShiftModifier) !== 0, Theme.openOnDoubleClick)
                        onActivated: page.artist.albums.picks.activate(index)
                        onToggled: page.artist.albums.picks.toggle(index)
                        onPlay: page.player.playAlbum(albumId)
                        onImageDropped: (urls) => { if (page.art) page.art.dropOnAlbum(albumId, urls) }
                        DragSource { dragging: page.dragging; onCarry: page.dragging.carryPicked(page.artist.albums.picks, albumId) }
                    }
                }
            }
            Text {
                id: othersTitle
                x: 8
                y: albumsFlow.y + albumsFlow.height + 24
                visible: text !== ""
                text: page.artist.othersTitle
                color: Theme.text
                font { family: Theme.sans; pixelSize: 17; weight: Font.Bold }
            }
            Item {  // the songs' column heads: those after the title scroll across with the rows
                y: othersTitle.y + othersTitle.height + 10
                width: parent.width
                height: 22
                visible: page.artist.othersTitle !== ""
                Repeater {
                    model: [["#", 0], [qsTr("TITLE"), 1]]
                    HeadText { columns: page.columns; height: 22 }
                }
                Across {
                    layout: page.layout
                    shift: across.shift
                    Repeater {
                        model: [[qsTr("ALBUM"), 2], [qsTr("RATING"), 3], [qsTr("PLAYS"), 4], [qsTr("TIME"), 5]]
                        HeadText { columns: page.columns; height: 22 }
                    }
                }
            }
        }
        delegate: TrackRow {
            required property int index
            width: list.width
            columns: page.columns
            layout: page.layout
            shift: across.shift
            showAlbum: true
            focused: page.activeFocus
            onTapped: (modifiers) => page.tapped(index, modifiers)
            onActivated: page.player.playFrom(page.others, index)
            onMenu: songMenu.openFor(page.others, index)
            onProblems: if (page.problems !== null) page.problems.openRow(page.others, index)
            rateLater: page.ratings !== null ? page.ratings.rateNote : ""
            onRated: (star) => { if (page.ratings) page.ratings.rateRow(page.others, index, star) }
            DragSource { dragging: page.dragging; onCarry: page.dragging.carry(page.others, index) }
        }
        ScrollBar.vertical: ScrollBar { }
        bottomMargin: across.visible ? across.height : 0  // the last row clear of the bar across
        WheelHandler { target: null; acceptedModifiers: Qt.ShiftModifier; enabled: across.visible; onWheel: (event) => across.by(event.angleDelta.y || event.angleDelta.x) }
        WheelHandler { target: null; orientation: Qt.Horizontal; enabled: across.visible; onWheel: (event) => across.by(event.angleDelta.x) }
    }
    AcrossBar {
        id: across
        layout: page.layout
        span: list.width
        x: list.x + page.layout.pinned
        width: list.width - page.layout.pinned - 10
        anchors.bottom: list.bottom
    }
    Text {  // a search that found none of their albums or songs (R2.7)
        objectName: "empty"
        anchors.horizontalCenter: parent.horizontalCenter
        y: 260
        width: Math.min(implicitWidth, page.width - 56)
        elide: Text.ElideRight
        visible: text !== ""
        text: page.library.emptyText
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 14 }
    }
    SongMenu { id: songMenu; problems: page.problems; player: page.player; edit: page.edit; removing: page.removing; playlists: page.playlists; playlistList: page.library.playlists; writeNote: page.library.writeNote }
    PicksBar {  // the albums selected (R6.12.2): Play, Add to playlist, ×
        objectName: "pageAlbumsBar"
        picks: page.artist.albums.picks
        library: page.library
        player: page.player
        playlists: page.playlists
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 20
    }
    KeepPlace {  // its scroll (its lists' selections are their models'), for Back and Forward (R6.11)
        id: keep
        navigation: page.navigation
        flick: list
        waiting: page.library.searching
    }
}
