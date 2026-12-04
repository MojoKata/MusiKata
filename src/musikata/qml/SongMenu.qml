import QtQuick
import QtQuick.Controls.Basic
import "."

// A song list's right-click menu (R7.2): Play next and Add to queue, for the row it was opened on
// (a folder's row stands for its songs), or in a list of songs for the whole selection when that
// row is in it (the model's songs_at decides); Edit tags (R4.2, R2.9.6), the same way, when the
// view gives it the panel; Infer from path (R3.1, R2.9.6), the same way, when the view gives it the
// dialog; and in Folders, Album art (R5.2, R2.9.6) when those songs are one album (the model's
// albumAt says which). With `playlists` (R8): Add to playlist, its submenu of the playlists, and
// New playlist (R8.3), a playlist of those songs, the same way; on a playlist's page
// (`inPlaylist`), Remove from playlist (R8.6). Organize files… (R12.2, R2.9.6), the same way, when
// the view gives it the dialog; and in Folders, Show in folder (R2.9.6), the row's folder or file
// shown in the file manager. Move to trash (R2.11), the same way, when the view gives it
// `removing`, asked first; and on a folder's row in Folders, Ignore this folder (R2.11.1). While
// the music root is read-only (R1.5.2, `writeNote`), what would change its files waits, saying why;
// and the playlists' changes while its playlists folder is under it (`playlists.editNote`). Edit
// tags, Remove from playlist and Move to trash show their keys at the right (R6.6: F2, Delete), the
// platform's. With `problems`, Problems opens the Problems panel on the row's song when it has a
// problem or a suggestion (R2.8.1). A label is a word or two, its tooltip saying the rest (R6.12).
RaisedMenu {
    id: menu
    required property var player
    property var edit: null           // the Edit tags panel's bridge
    property var infer: null          // Infer from path's dialog
    property var art: null            // the Album art dialog's bridge, in Folders
    property var organize: null       // Organize files' dialog (R12.2)
    property var reveal: null         // Show in folder (R2.9.6): Needs attention's bridge
    property var removing: null       // Move to trash and Ignore this folder (R2.11, R2.11.1)
    property var problems: null       // the Problems panel (R2.8.1)
    property var playlists: null      // the playlists' bridge (musikata.playlists)
    property var playlistList: null   // the playlists Add to playlist lists (library.playlists)
    property bool inPlaylist: false   // a playlist's page: Remove from playlist (R8.6)
    property var songs                 // the list's model: what a row's songs are
    property int row: -1
    property int album: -1             // the album the row's songs are on, -1 for none
    property string folder: ""         // the folder the row is in Folders, "" for a file's
    property string writeNote: ""      // why its files can't be changed (Library.writeNote)

    // at the pointer, or by the Menu key or Shift+F10 under the row `at` shows (R6.9, R18.2)
    function openFor(songs, row, at) {
        menu.songs = songs
        menu.row = row
        menu.album = menu.art !== null ? songs.albumAt(row) : -1
        menu.folder = menu.removing !== null ? menu.removing.folderAt(songs, row) : ""
        if (at)
            menu.popup(at, 40, at.height)
        else
            menu.popup()
    }

    RaisedItem {
        objectName: "playNext"
        text: qsTr("Play next")
        onTriggered: menu.player.playNext(menu.songs, menu.row)
    }
    RaisedItem {
        objectName: "addToQueue"
        text: qsTr("Add to queue")
        onTriggered: menu.player.addToQueue(menu.songs, menu.row)
    }
    AddToPlaylistMenu {
        id: addMenu
        objectName: "addToPlaylist"
        enabled: menu.playlists !== null
        playlists: menu.playlists
        list: menu.playlistList
        songs: menu.songs
        row: menu.row
    }
    RaisedItem {
        objectName: "newFromSelection"
        text: qsTr("New playlist")
        tip: qsTr("Make a playlist of the songs selected")
        visible: menu.playlists !== null
        height: visible ? implicitHeight : 0
        later: menu.playlists !== null ? menu.playlists.editNote : ""
        onChosen: menu.playlists.createFrom(menu.songs, menu.row)
    }
    RaisedItem {
        objectName: "removeFromPlaylist"
        text: qsTr("Remove from playlist")
        note: Theme.menuKeys.remove || ""
        visible: menu.playlists !== null && menu.inPlaylist
        height: visible ? implicitHeight : 0
        later: menu.playlists !== null ? menu.playlists.editNote : ""
        onChosen: menu.playlists.removeRow(menu.songs, menu.row)
    }
    RaisedItem {
        objectName: "editTags"
        text: qsTr("Edit tags")
        note: Theme.menuKeys.edit || ""
        visible: menu.edit !== null
        height: visible ? implicitHeight : 0
        later: menu.writeNote
        onChosen: menu.edit.editRow(menu.songs, menu.row)
    }
    RaisedItem {  // the Problems panel on its song, when it has something to show (R2.8.1)
        objectName: "problemsRow"
        text: qsTr("Problems")
        tip: Theme.keyed(qsTr("What needs attention in the song"), "problems")
        note: Theme.menuKeys.problems || ""
        visible: menu.problems !== null && menu.songs !== undefined && menu.songs !== null && menu.row >= 0
                 && menu.songs.problemsAt(menu.row)
        height: visible ? implicitHeight : 0
        onTriggered: menu.problems.openRow(menu.songs, menu.row)
    }
    RaisedItem {
        objectName: "inferRow"
        text: qsTr("Infer…")
        tip: qsTr("Offer suggestions on tags from the files' paths")
        visible: menu.infer !== null
        height: visible ? implicitHeight : 0
        later: menu.writeNote
        onChosen: menu.infer.openRow(menu.songs, menu.row)
    }
    RaisedItem {
        objectName: "organizeRow"
        text: qsTr("Organize…")
        tip: qsTr("Move and rename the files to match their tags")
        visible: menu.organize !== null
        height: visible ? implicitHeight : 0
        later: menu.writeNote
        onChosen: menu.organize.openRow(menu.songs, menu.row)
    }
    RaisedItem {
        objectName: "showInFileManager"
        text: qsTr("Show in folder")
        tip: qsTr("Show it in the file manager")
        visible: menu.reveal !== null
        height: visible ? implicitHeight : 0
        onTriggered: menu.reveal.showRow(menu.songs, menu.row)
    }
    RaisedItem {
        objectName: "albumArtRow"
        text: qsTr("Album art…")
        tip: qsTr("Change the album's cover and its other pictures")
        visible: menu.album >= 0
        height: visible ? implicitHeight : 0
        later: menu.writeNote
        onChosen: menu.art.openAlbum(menu.album)
    }
    RaisedItem {
        objectName: "ignoreFolderRow"
        text: qsTr("Exclude")
        tip: qsTr("Leave this folder out of the library; Settings lists what's excluded")
        visible: menu.folder !== ""
        height: visible ? implicitHeight : 0
        later: menu.writeNote
        onChosen: menu.removing.ignoreFolder(menu.folder)
    }
    RaisedItem {
        objectName: "trashRow"
        text: qsTr("Move to trash")
        note: menu.inPlaylist ? "" : Theme.menuKeys.remove || ""  // in a playlist, Delete removes
        visible: menu.removing !== null
        height: visible ? implicitHeight : 0
        later: menu.writeNote
        onChosen: menu.removing.askRow(menu.songs, menu.row)
    }
}
