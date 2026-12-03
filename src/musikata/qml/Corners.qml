import QtQuick
import QtQuick.Shapes
import "."

// Rounded corners over a picture: what lies outside a rounded rectangle of its size, filled with
// the colour behind it. Qt Quick's software renderer doesn't clip a Shape: there it is drawn into
// a layer of its own size, which the clips above it cut (as Icon.qml's icons are).
Shape {
    id: corners
    property real radius: 10
    property color matte: Theme.bg
    // at the pixels the interface's scale (scaling.Zoom, the window's content's) gives it; not in
    // a popup's own window (the mini player's menu), whose layers crashed Qt as it closed, and
    // which scrolls nothing past an edge
    readonly property real pixels: (Window.window !== null ? Window.window.contentItem.scale : 1) * Screen.devicePixelRatio
    readonly property bool inPopup: Window.window !== null && (Window.window.flags & Qt.Popup) === Qt.Popup
    layer.enabled: GraphicsInfo.api === GraphicsInfo.Software && !corners.inPopup
    layer.textureSize: Qt.size(Math.ceil(corners.width * corners.pixels), Math.ceil(corners.height * corners.pixels))
    preferredRendererType: Shape.CurveRenderer
    ShapePath {
        strokeColor: "transparent"
        fillColor: corners.matte
        fillRule: ShapePath.OddEvenFill
        PathSvg {
            readonly property real w: corners.width
            readonly property real h: corners.height
            readonly property real r: corners.radius
            path: `M0 0H${w}V${h}H0Z M${r} 0H${w - r}A${r} ${r} 0 0 1 ${w} ${r}V${h - r}`
                + `A${r} ${r} 0 0 1 ${w - r} ${h}H${r}A${r} ${r} 0 0 1 0 ${h - r}V${r}`
                + `A${r} ${r} 0 0 1 ${r} 0Z`
        }
    }
}
