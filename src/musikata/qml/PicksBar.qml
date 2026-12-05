import QtQuick
import "."

// The selection bar of the albums, artists or genres selected (R6.12.2, L01-albums): their count
// ("2 albums"), Play (their songs from the first, R7.1), Add to playlist (its menu of the
// playlists, R8.5), each an icon alone with its tooltip, and ×, which clears the selection; shown
// while any is selected. `picks` is the view's selection (musikata.picks), which says each.
SelectionBar {
    id: bar
    required property var picks
    required property var library
    required property var player
    text: bar.picks.text
    playTip: bar.picks.playTip
    playNote: bar.library.playNote  // R2.10
    laterActions: bar.picks.actions
    playlistList: bar.library.playlists
    songs: bar.picks
    visible: bar.picks.count > 0
    onPlay: bar.player.playSelection(bar.picks)
    onClear: bar.picks.clearSelection()
}
