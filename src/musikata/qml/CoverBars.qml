import QtQuick
import MusiKata
import "."

// The spectrum's bars over the cover of what's playing in the library's lists (R2.6.1): the
// window's one spectrum item (spectrumitem.CoverSpectrum), lent to the playing cover that shows
// them (PlayingCover.qml `claim`s it, and gives it back as it goes) and sized to it, the last to
// claim it having it. One, not one a playing cover: a QML item of a Python type is never let go
// while its window lives (PySide keeps its wrapper), and a list makes its rows again as it scrolls.
// Lent to none, it rests in this hidden item, where it neither draws nor asks for the analyzer's
// samples (A5.5); lent, it draws while its cover is shown and the song plays, and paused settles
// into stubs.
Item {
    id: lender
    objectName: "coverBars"
    required property var player   // the Player bridge: its analyzer, whether it plays, its progress
    property var tints: null       // the bars' shade by the cover (tints.shade)
    property var look: null        // playingcovers.PlayingCovers: a cover's shape, Reduce motion
    property bool covered: false   // what's over the lists hides them (Now Playing)
    property var hosts: []         // the covers' places for the bars that claimed them, in order
    readonly property Item host: hosts.length > 0 ? hosts[hosts.length - 1] : null
    visible: false

    function claim(item) {
        if (lender.hosts.indexOf(item) < 0)
            lender.hosts = lender.hosts.concat([item])
    }
    function release(item) {
        const at = lender.hosts.indexOf(item)
        if (at >= 0) {
            const left = lender.hosts.slice()
            left.splice(at, 1)
            lender.hosts = left
        }
    }

    CoverSpectrum {
        objectName: "playingCoverSpectrum"
        parent: lender.host !== null ? lender.host : lender
        width: parent !== null ? parent.width : 0
        height: parent !== null ? parent.height : 0
        bars: lender.host !== null ? lender.host.shape.bars : 28
        pad: lender.host !== null ? lender.host.shape.pad : 14
        gap: lender.host !== null ? lender.host.shape.gap : 3
        least: lender.host !== null ? lender.host.shape.least : 2
        shade: lender.host !== null ? lender.host.shade : "white"
        visible: !lender.covered
        player: lender.player
        playing: lender.player.playing
        Accessible.role: Accessible.Animation
        Accessible.name: qsTr("Spectrum")
    }
}
