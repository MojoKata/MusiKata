import QtQuick

// The part of a table's row, or of its heads, that scrolls across (R18.3): the columns after the
// pinned ones (the checkbox, the number, the title), each at its x in the whole row as
// musikata.narrow lays the table out (`layout`), moved left by how far the table is scrolled
// (`shift`, AcrossBar's) and clipped where the pinned ones end. The layout check
// (musikata.layout) takes what it hides across as scrolled out of view, not cut (`scrollsAcross`).
Item {
    id: across
    required property var layout     // narrow.columns's: the rows' width, where the pinned end
    property real shift: 0           // how far the table is scrolled across
    default property alias cells: inner.data
    readonly property bool scrollsAcross: true
    x: across.layout.pinned
    width: Math.max(0, (parent ? parent.width : 0) - x)
    height: parent ? parent.height : 0
    clip: true
    // Qt Quick's software renderer (offscreen, no GPU) doesn't clip a Shape (the stars, the icons):
    // there the columns are drawn into a layer of their own size, which cuts them as the clip does,
    // at the pixels the interface's scale (scaling.Zoom, the window's content's) gives them
    readonly property real pixels: (Window.window !== null ? Window.window.contentItem.scale : 1) * Screen.devicePixelRatio
    layer.enabled: GraphicsInfo.api === GraphicsInfo.Software && across.layout.scrolls
    layer.textureSize: Qt.size(Math.ceil(across.width * across.pixels), Math.ceil(across.height * across.pixels))
    Item {
        id: inner
        x: -across.layout.pinned - across.shift
        width: across.layout.width
        height: across.height
    }
}
