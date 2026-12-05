import QtQuick
import "."

// Smooth scrolling by the wheel (R6.13), declared in the Flickable, ListView or GridView it
// scrolls. It lays itself over the whole view, under the view's content, so the content's own wheel
// users (a slider, a band's handle) still come first, and it comes before the view's own wheel. A
// ScrollView's text box takes the wheel itself: its SmoothWheel is declared beside the ScrollView,
// given its Flickable and laid over the text (`view: box.contentItem; over: true`), as a second
// item inside would leave the ScrollView without its content's size. Each wheel event and each
// frame of a glide go to musikata.scrolling (Theme.wheel, the Settings bridge's `scrolling`), which
// says where the view goes; this only feeds it and puts the view there. It takes the plain wheel,
// no key held (`acceptedModifiers`): Shift+wheel and sideways scrolling stay with a view's own
// handlers (a table's columns across), and keys, the scroll bar and a drag move the view as before
// (a glide stops where they put it). Off (Smooth scrolling off), or with a view whose content fits,
// it is disabled and the view scrolls as Qt has it. What a view can't take, at its end, goes on to
// the view it is inside, as Qt's own wheel goes on (each SmoothWheel is listed by its view in
// Theme.wheels, to be found).
Item {
    id: smooth
    property Flickable view: null  // the view it scrolls: the Flickable it was declared in
    property bool over: false  // laid over the view's content, not under it
    property bool placed: false
    property int acceptedModifiers: Qt.NoModifier
    readonly property var scrolling: Theme.wheel
    property var glide: ({})  // the view's glide, as musikata.scrolling keeps it
    anchors.fill: parent
    enabled: smooth.scrolling !== null && smooth.scrolling.on && smooth.view !== null
             && smooth.scrolling.scrolls(smooth.view.contentHeight, smooth.view.topMargin,
                                         smooth.view.bottomMargin, smooth.view.height)

    // a wheel's angle, a precise device's pixels and its phase, from here or a view inside
    function take(angle, pixels, phase) {
        const v = smooth.view
        const now = smooth.scrolling.tick(smooth.glide, { angle: angle, pixels: pixels, phase: phase },
                                          { y: v.contentY, origin: v.originY, top: v.topMargin,
                                            bottom: v.bottomMargin, content: v.contentHeight, height: v.height })
        smooth.glide = now
        if (now.y !== null && now.y !== undefined)
            v.contentY = now.y
        if (now.running)
            frames.start()
        else
            frames.stop()
        if (now.onward) {
            const outer = smooth.outer()
            if (outer !== null)
                outer.take(angle, pixels, phase)
        }
    }

    // the SmoothWheel of the nearest view this one is inside that takes the wheel, or null
    function outer() {
        for (let p = smooth.view.parent; p !== null; p = p.parent) {
            const found = Theme.wheels.get(p)
            if (found !== undefined && found.enabled)
                return found
        }
        return null
    }

    // declared in a Flickable, an item is its content's: it moves to the view itself, under the
    // content (musikata.scrolling's `under`, as QML can't reorder an item's children)
    function place() {
        if (smooth.placed || smooth.scrolling === null)
            return
        let p = smooth.view !== null ? smooth.view : smooth.parent
        while (p !== null && p.originY === undefined)
            p = p.parent
        if (p === null)
            return
        smooth.placed = true
        smooth.parent = p
        if (!smooth.over)
            smooth.scrolling.under(smooth, p.contentItem)
        smooth.view = p
        Theme.wheels.set(p, smooth)
    }
    Component.onCompleted: smooth.place()
    onScrollingChanged: smooth.place()
    onViewChanged: smooth.place()  // a ScrollView's Flickable, once it has made it
    Component.onDestruction: if (smooth.view !== null) Theme.wheels.delete(smooth.view)

    WheelHandler {
        target: null
        acceptedModifiers: smooth.acceptedModifiers
        onWheel: (event) => smooth.take(event.angleDelta.y, event.pixelDelta.y, event.phase)
    }

    FrameAnimation {
        id: frames
        onTriggered: {
            const now = smooth.scrolling.at(smooth.glide, smooth.view.contentY)
            smooth.glide = now
            if (now.y !== null && now.y !== undefined)
                smooth.view.contentY = now.y
            if (!now.running)
                frames.stop()
        }
    }
}
