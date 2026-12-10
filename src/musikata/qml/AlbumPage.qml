import QtQuick
import QtQuick.Controls.Basic
import "."

// An album's page (R2.6, L02-album), under the header (R6.4) with its way back and the search box,
// which filters its songs (R2.7): the cover, the line over the title, the title,
// the artist (a click opens their page), songs, length and format; Play and Shuffle, Edit tags (the
// panel for its songs, R4.2), Album art (its dialog, R5.2) and ⋯, whose Infer from path opens its
// dialog on the album's songs (R3.1), Look up tags… opens its dialog on the album (R16.5), Save
// cover writes the embedded cover as cover.jpg (R5.5) and Find lyrics looks up the
// lyrics of its songs that have none (R17.4); an image dropped on the cover opens Album art
// with it
// (R5.4); the album's state chips; and its songs. Play plays the album from its first song, Shuffle from one at random, the
// rest shuffled (R7.1, R7.3); a song's double click plays it and the rest after it, its right click
// opens its menu (R7.2). Its songs are selected as the Songs list's are (R2.6), clicks and keys
// forwarded to the model; Enter plays the selection from its first song, the rest of the album after
// it (R7.1), and the menu acts on the selection when the row is in it.
// A song dragged carries it, or the selection when it is in it (R6.10, DragSource). While the music
// root is read-only (R1.5.2, Library.writeNote), what would change its files waits, saying why.
// On more than one disc, its songs are under a heading for each disc, "Disc 1 of 2" (R2.6.3), held
// at the list's top as it scrolls as the queue's are (PinnedHeading, R11.4.3), the rows going out
// of sight under it; a heading is no row: the keys, clicks and drags go over it.
Item {
    id: page
    required property var library
    property var problems: null  // the Problems panel (R2.8.1): a mark's click, the menu's Problems
    property var navigation: null  // Back and Forward (R6.11): how the view was left, kept
    required property var player
    property var coverBars: null  // the bars over the cover of what's playing (CoverBars.qml, R2.6.1)
    property var playlists: null  // Add to playlist and New playlist (R8)
    property var edit: null
    property var ratings: null  // a star clicked in a row rates its song (R10.2)
    property var art: null  // the Album art dialog (R5.2)
    property var infer: null  // Infer from path's dialog (R3.1)
    property var lookup: null  // Look up tags' dialog (R16.5)
    property var organize: null  // Organize files' dialog (R12.2)
    property var removing: null  // Move to trash (R2.11): the ⋯ menu's, a row's, and Delete's
    property var lyrics: null  // Find lyrics (R17.4), the ⋯ menu's
    property var dragging: null  // a song dragged: the selection when it is in it (R6.10)
    property var tints: null  // the cover's colour, which Main tints the page with (R6.2.2)
    readonly property string tint: page.tints !== null ? (page.tints.revision, page.tints.of(page.album.cover)) : ""
    readonly property color shade: page.tint !== "" ? page.tint : Theme.bg
    readonly property var album: library.album
    readonly property var tracks: album.songs
    readonly property bool loading: art.loading
    focus: true
    activeFocusOnTab: true  // Tab reaches the list, whose keys move and select its rows (R6.9)

    function tapped(index, modifiers) {
        page.forceActiveFocus()
        page.tracks.click(index, (modifiers & Qt.ControlModifier) !== 0, (modifiers & Qt.ShiftModifier) !== 0)
    }
    Keys.onReturnPressed: page.player.playSelection(page.tracks)
    Keys.onEnterPressed: page.player.playSelection(page.tracks)
    Keys.onDeletePressed: if (page.removing !== null && page.library.writeNote === "") page.removing.askSelection(page.tracks)
    Keys.onPressed: (event) => {
        if (Theme.menuKey(event)) {  // the Menu key or Shift+F10: the current row's menu (R18.2)
            const at = page.tracks.currentRow()
            if (at >= 0) {
                songMenu.openFor(page.tracks, at, songs.itemAtIndex(at))
                event.accepted = true
                return
            }
        }
        const row = page.tracks.press(event.key, event.modifiers, Math.max(1, Math.floor(songs.height / 42)))
        event.accepted = row !== -2
        if (row >= 0)
            held.reveal(row)  // clear of a disc's heading held at the top
    }
    Connections {  // a song selected from outside (Ctrl+L, the tour): its row shown, once it has come
        target: page.tracks
        function onRevealRow(row) { if (row >= 0) Qt.callLater(() => songs.positionViewAtIndex(row, ListView.Center)) }
    }

    Cover {
        id: art
        x: 28
        y: 8
        width: 220
        height: 220
        radius: 12
        sourceSide: 512
        // its corners in the tint behind it, about where the cover lies in Main's gradient
        matte: Qt.tint(Theme.bg, Qt.rgba(page.shade.r, page.shade.g, page.shade.b, page.tint !== "" ? 0.45 : 0))
        source: page.album.cover
        takesImages: page.art !== null
        onImageDropped: (urls) => page.art.dropOnAlbum(page.album.id, urls)
        PlayingCover { coverBars: page.coverBars; playing: page.album.playing; source: page.album.cover; radius: art.radius }
    }

    Item {
        id: about
        x: art.x + art.width + 32
        y: art.y
        width: page.width - x - 28
        // the cover's height, or more when its buttons wrap onto a second line (R18.3)
        height: Math.max(art.height, chipRow.y + chipRow.height)

        Text {
            id: kicker
            y: 18
            width: about.width
            elide: Text.ElideRight
            text: page.album.kicker
            color: Theme.cell
            font { family: Theme.sans; pixelSize: 12; weight: Font.Bold; letterSpacing: 0.6; capitalization: Font.AllUppercase }
        }
        Text {
            id: title
            anchors.top: kicker.bottom
            anchors.topMargin: 4
            width: about.width
            elide: Text.ElideRight
            text: page.album.title
            color: Theme.text
            font { family: Theme.sans; pixelSize: 36; weight: Font.Bold }
        }
        Text {
            id: artist
            objectName: "artistName"
            anchors.top: title.bottom
            width: Math.min(implicitWidth, about.width)
            elide: Text.ElideRight
            text: page.album.artist
            color: artistHover.hovered ? Theme.accentHi : Theme.text
            font { family: Theme.sans; pixelSize: 17; weight: Font.DemiBold }
            Accessible.role: Accessible.Link
            Accessible.name: text
            HoverHandler { id: artistHover; cursorShape: Qt.PointingHandCursor; enabled: page.album.artistId >= 0 }
            ToolTip.visible: artistHover.hovered
            ToolTip.text: qsTr("Open the artist's page")
            ToolTip.delay: 400
            TapHandler { enabled: page.album.artistId >= 0; onTapped: page.library.openArtist(page.album.artistId) }
            Ring { reachable: page.album.artistId >= 0; onActivated: page.library.openArtist(page.album.artistId) }
        }
        Text {
            id: detail
            anchors.top: artist.bottom
            anchors.topMargin: 4
            width: Math.min(implicitWidth, about.width - (average.visible ? average.width + 12 : 0))
            elide: Text.ElideRight
            text: page.album.detail
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 13 }
        }
        Average {  // the average of its rated songs (R10.1)
            id: average
            objectName: "albumAverage"
            x: detail.width + 12
            anchors.verticalCenter: detail.verticalCenter
            value: page.album.average
        }
        Flow {  // its buttons, on two lines when they don't fit on one (a large text size, R18.3)
            id: buttons
            anchors.top: detail.bottom
            anchors.topMargin: 18
            width: about.width
            spacing: 10
            Btn {
                objectName: "play"
                label: qsTr("Play")
                icon: "play"
                primary: true
                later: page.library.playNote  // the root isn't there (R2.10)
                onClicked: page.player.playAlbum(page.album.id)
            }
            Btn {
                objectName: "shuffleAlbum"
                label: qsTr("Shuffle")
                icon: "shuffle"
                later: page.library.playNote
                onClicked: page.player.shuffleAlbum(page.album.id)
            }
            Btn {
                objectName: "editAlbum"
                label: qsTr("Edit tags")
                icon: "genre"
                later: page.library.writeNote  // the root read-only (R1.5.2)
                onClicked: page.edit.editAlbum(page.album.id, page.tracks)
            }
            Btn {
                objectName: "albumArt"
                label: qsTr("Album art…")
                tip: qsTr("Change the album's cover and its other pictures")
                icon: "image"
                later: page.library.playNote || page.library.writeNote  // R2.10, R1.5.2
                onClicked: page.art.openAlbum(page.album.id)
            }
            Btn {
                id: albumMore
                objectName: "albumMore"
                width: 36
                label: ""
                icon: "more"
                Accessible.name: qsTr("More for this album")
                onClicked: albumMenu.popup(albumMore, 0, albumMore.height)
                RaisedMenu {
                    id: albumMenu
                    RaisedItem {
                        objectName: "inferAlbum"
                        text: qsTr("Infer…")
                        tip: qsTr("Offer suggestions on tags from the files' paths")
                        enabled: page.infer !== null
                        later: page.library.writeNote
                        onChosen: page.infer.openAlbum(page.album.id)
                    }
                    RaisedItem {  // R16.5: looking up writes nothing, so a read-only root leaves it be
                        objectName: "lookUpAlbum"
                        text: qsTr("Look up…")
                        tip: qsTr("Look up the album's tags online")
                        enabled: page.lookup !== null
                        onChosen: page.lookup.openAlbum(page.album.id)
                    }
                    RaisedItem {
                        objectName: "organizeAlbum"
                        text: qsTr("Organize…")
                        tip: qsTr("Move and rename the files to match their tags")
                        enabled: page.organize !== null
                        later: page.library.writeNote
                        onChosen: page.organize.openAlbum(page.album.id)
                    }
                    RaisedItem {
                        objectName: "saveCoverToFolder"
                        text: qsTr("Save cover")
                        tip: qsTr("Save the embedded cover as an image beside the album's songs")
                        enabled: page.library.playNote === ""
                        later: page.library.writeNote
                        onChosen: page.art.saveToFolder(page.album.id)
                    }
                    RaisedItem {  // finding runs on a read-only root too; its Save waits (R1.5.2)
                        objectName: "findAlbumLyrics"
                        text: qsTr("Find lyrics…")
                        tip: qsTr("Look for lyrics online for the album's songs that have none")
                        enabled: page.lyrics !== null && page.library.playNote === ""
                        onChosen: page.lyrics.openAlbum(page.album.id)
                    }
                    RaisedItem {
                        objectName: "trashAlbum"
                        text: qsTr("Move to trash")
                        enabled: page.removing !== null && page.library.playNote === ""
                        later: page.library.writeNote
                        onChosen: page.removing.askAlbum(page.album.id)
                    }
                }
            }
        }
        Flow {
            id: chipRow
            anchors.top: buttons.bottom
            anchors.topMargin: 14
            width: about.width
            spacing: 8
            Repeater {
                model: page.album.chips
                Chip {
                    required property var modelData
                    label: modelData.text
                    tone: modelData.tone
                    tip: modelData.tip || ""
                }
            }
        }
    }

    Item {
        id: table
        x: 20
        y: about.y + about.height + 24
        width: page.width - 36
        height: page.height - y

        // [x, width] of each column: #, title, (unused), rating, plays, time, as musikata.narrow
        // lays them out ("album"): narrow, the rows scroll across, # and the title pinned (R18.3)
        readonly property var layout: page.library.narrow.columns("album", width)
        readonly property var columns: layout.columns
        readonly property real listTop: 38  // the songs' top, under the columns' heads

        Item {
            width: table.width
            height: 32
            Repeater {
                model: [["#", 0], [qsTr("TITLE"), 1]]
                HeadText { columns: table.columns }
            }
            Across {
                layout: table.layout
                shift: across.shift
                Repeater {
                    model: [[qsTr("RATING"), 3], [qsTr("PLAYS"), 4], [qsTr("TIME"), 5]]
                    HeadText { columns: table.columns }
                }
            }
        }
        Rectangle { y: 32; width: table.width; height: 1; color: Theme.border }

        Item {  // where the songs are: their top hidden under a disc's heading held there
            id: songsArea
            y: table.listTop + held.cut
            width: table.width
            height: table.height - y
            clip: true
            ListView {
                id: songs
                objectName: "albumSongs"
                SmoothWheel { }  // R6.13
                y: -held.cut
                width: table.width
                height: table.height - table.listTop
                clip: true
                reuseItems: true
                spacing: 2
                boundsBehavior: Flickable.StopAtBounds
                model: page.album.songs
                delegate: TrackRow {
                    required property int index
                    required property string section
                    required property bool first
                    width: songs.width
                    heading: first ? section : ""  // its disc's heading (R2.6.3)
                    columns: table.columns
                    layout: table.layout
                    shift: across.shift
                    focused: page.activeFocus
                    rateLater: page.ratings !== null ? page.ratings.rateNote : ""
                    onTapped: (modifiers) => page.tapped(index, modifiers)
                    onActivated: page.player.playFrom(page.tracks, index)
                    onMenu: songMenu.openFor(page.tracks, index)
                    onProblems: if (page.problems !== null) page.problems.openRow(page.tracks, index)
                    onRated: (star) => { if (page.ratings) page.ratings.rateRow(page.tracks, index, star) }
                    dragging: page.dragging  // the row, not its heading (R6.10)
                    onCarry: page.dragging.carry(page.tracks, index)
                }
                ScrollBar.vertical: ScrollBar { }
                bottomMargin: across.visible ? across.height : 0  // the last row clear of the bar across
                WheelHandler { target: null; acceptedModifiers: Qt.ShiftModifier; enabled: across.visible; onWheel: (event) => across.by(event.angleDelta.y || event.angleDelta.x) }
                WheelHandler { target: null; orientation: Qt.Horizontal; enabled: across.visible; onWheel: (event) => across.by(event.angleDelta.x) }
            }
        }
        PinnedHeading {  // a disc's heading held at the list's top (R2.6.3)
            id: held
            y: table.listTop
            width: table.width
            height: table.height - y
            list: songs
            ask: (top, into) => page.tracks.pinnedAt(top, into, 40 + songs.spacing, held.headHeight)
            reserve: 12  // the scroll bar's room
            headingName: "albumPinned"
        }
        AcrossBar {
            id: across
            layout: table.layout
            span: songs.width
            x: table.layout.pinned
            width: songs.width - table.layout.pinned - 10
            anchors.bottom: songsArea.bottom
        }
        Text {  // a search that found none of its songs (R2.7)
            objectName: "empty"
            anchors.horizontalCenter: parent.horizontalCenter
            y: table.listTop + 40
            width: Math.min(implicitWidth, table.width - 56)
            elide: Text.ElideRight
            visible: text !== ""
            text: page.library.emptyText
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 14 }
        }
    }
    SongMenu { id: songMenu; problems: page.problems; player: page.player; edit: page.edit; infer: page.infer; removing: page.removing; playlists: page.playlists; playlistList: page.library.playlists; writeNote: page.library.writeNote }
    KeepPlace {  // its scroll (its lists' selections are their models'), for Back and Forward (R6.11)
        id: keep
        navigation: page.navigation
        flick: songs
        waiting: page.library.searching
    }
}
