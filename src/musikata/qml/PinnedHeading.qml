import QtQuick
import "."

// The heading held at a list's top as it scrolls (R11.4.3, R2.6.3): the queue's (#161), and an
// album's discs on its page and in Folders' List (#166). Laid over the list, as big as it, it asks
// the list's model (`ask`: the row at the list's top and how far into it the top is) which
// heading is held there and where (its `pinnedAt`, musikata.listgroups.pinned_heading), and draws
// it there; the list's owner clips the list's top away to the heading's foot (`cut`), so the rows
// go out of sight under it, and the wheel over that strip still scrolls the list. `reveal` brings
// a row into view clear of it, as the arrow keys move.
Item {
    id: held
    required property var list            // the ListView it is held over
    property var ask: null                // (top row, into it) => { text, count, y }
    property real headHeight: 28
    property real reserve: 0              // room at its right left to the list's scroll bar
    property real wheelStep: 120          // how far a wheel's notch moves the list, smooth off
    property string headingName: ""       // the heading's objectName, to be found
    property var pin: ({ text: "", count: "", y: 0 })
    readonly property real cut: pin.text !== "" ? Math.max(0, pin.y + headHeight) : 0

    function pinNow() {
        const l = held.list
        let top = l.indexAt(10, l.contentY)
        if (top < 0 && l.spacing > 0)  // the list's top in the room between two rows: the next one
            top = l.indexAt(10, l.contentY + l.spacing)
        const item = top >= 0 ? l.itemAtIndex(top) : null
        held.pin = item !== null && held.ask !== null
            ? held.ask(top, l.contentY - item.y)
            : ({ text: "", count: "", y: 0 })
    }
    function reveal(index) {  // the row at `index` in view, not under the heading held at the top
        const l = held.list
        l.positionViewAtIndex(index, ListView.Contain)
        held.pinNow()
        const item = l.itemAtIndex(index)
        if (item === null || held.cut <= 0)
            return
        const under = l.contentY + held.cut - (item.y + (item.headed || 0))
        if (under > 0)
            l.contentY = Math.max(l.originY - l.topMargin, l.contentY - under)
    }
    Connections {
        target: held.list
        function onContentYChanged() { held.pinNow() }
        function onHeightChanged() { held.pinNow() }
        function onContentHeightChanged() { held.pinNow() }
        function onCountChanged() { Qt.callLater(held.pinNow) }
    }

    Item {  // the strip the heading held at the top hides: its wheel still scrolls the list
        width: held.width
        height: held.cut
        WheelHandler {
            acceptedModifiers: Qt.NoModifier
            onWheel: (event) => {
                const l = held.list
                const smooth = Theme.wheels.get(l)
                if (smooth !== undefined && smooth.enabled) {
                    smooth.take(event.angleDelta.y, event.pixelDelta.y, event.phase)
                } else {
                    const least = l.originY - l.topMargin
                    const most = Math.max(least, l.originY + l.contentHeight + l.bottomMargin - l.height)
                    l.contentY = Math.max(least, Math.min(most, l.contentY - event.angleDelta.y / 120 * held.wheelStep))
                }
            }
        }
    }
    Item {  // the heading, over the list: clicks go on to what is under it
        width: held.width - held.reserve
        height: held.height
        clip: true
        Heading {
            objectName: held.headingName
            visible: held.pin.text !== ""
            y: held.pin.y
            width: parent.width
            text: held.pin.text
            count: held.pin.count
        }
    }
}
