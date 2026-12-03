import QtQuick
import QtQuick.Controls.Basic
import "."

// A genre's ⋯ menu (R9.4, G01-genres), on its tile and on its page: Play all, from its first song
// in its page's order (R7.1); Rename… and Merge into…, each opening its dialog over the window with
// the preview of the files that change (musikata.genres); and Select its songs, its page with every
// song of it selected. Each item its icon and its label, in the mini player's menu look (M02, #143)
// every menu takes. Rename… and Merge into… wait while the music root is read-only, saying why
// (Library.writeNote, R1.5.2).
RaisedMenu {
    id: menu
    required property var library
    required property var player
    required property var genres
    property string genre: ""
    signal shut()

    function openFor(name, parent, x, y) {
        menu.genre = name
        menu.popup(parent, x, y)
    }
    onClosed: menu.shut()

    RaisedItem {
        objectName: "genrePlayAll"
        text: qsTr("Play all")
        mark: "play"
        markInk: Theme.muted
        enabled: menu.library.playNote === ""  // the root isn't there (R2.10)
        onTriggered: menu.player.playGenre(menu.genre)
    }
    RaisedItem {
        objectName: "genreRename"
        text: qsTr("Rename…")
        mark: "genre"
        markInk: Theme.muted
        enabled: menu.library.available
        later: menu.library.writeNote
        onChosen: menu.genres.rename(menu.genre)
    }
    RaisedItem {
        objectName: "genreMerge"
        text: qsTr("Merge into…")
        mark: "merge"
        markInk: Theme.muted
        enabled: menu.library.available
        later: menu.library.writeNote
        onChosen: menu.genres.mergeInto(menu.genre)
    }
    RaisedItem {
        objectName: "genreSelect"
        text: qsTr("Select its songs")
        mark: "check"
        markInk: Theme.muted
        onTriggered: menu.library.selectGenre(menu.genre)
    }
}
