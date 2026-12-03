import QtQuick

// How a view was left, for Back and Forward (R6.11, musikata.navigation): as the view is left it
// tells the window's history its scroll from the top and its current row (`current`, the grid's or
// list's; -1 where its lists' selections, Python's, hold it), and when a step goes back or forward
// to it, it takes them back: the current row at once, the scroll once its rows are there to
// scroll to (`waiting`: a search's or a long list's rows still to come). Only the view shown
// answers: one the Loader is letting go of is hidden.
Item {
    id: keep
    property var navigation: null
    property Flickable flick: null
    property int current: -1
    property bool waiting: false
    signal restoreCurrent(int index)
    property real target: -1  // the scroll still to reach, from the top; -1 for none

    function shown() { return keep.navigation !== null && keep.flick !== null && keep.flick.visible }
    function firstY() { return keep.flick.originY - keep.flick.topMargin }
    function save() {
        if (keep.shown())
            keep.navigation.keep(keep.flick.contentY - keep.firstY(), keep.current)
    }
    function take() {
        if (!keep.shown())
            return
        const kept = keep.navigation.take()
        if (kept.scroll === undefined)
            return
        if (kept.current >= 0)
            keep.restoreCurrent(kept.current)
        keep.target = kept.scroll
        keep.settle()
    }
    function settle() {
        if (keep.target < 0 || keep.flick === null)
            return
        if (keep.flick.forceLayout !== undefined)
            keep.flick.forceLayout()
        const most = Math.max(keep.firstY(), keep.flick.originY + keep.flick.contentHeight
                              + keep.flick.bottomMargin - keep.flick.height)
        keep.flick.contentY = Math.min(most, keep.firstY() + keep.target)
        if (!keep.waiting && keep.flick.height > 0)
            keep.target = -1
    }
    Connections {
        target: keep.navigation
        function onSaving() { keep.save() }
        function onRestoring() { keep.take() }
    }
    Connections {
        target: keep.flick
        function onContentHeightChanged() { keep.settle() }
        function onHeightChanged() { keep.settle() }
    }
    onWaitingChanged: keep.settle()
    Component.onCompleted: keep.take()
}
