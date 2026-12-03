import QtQuick
import QtQuick.Shapes
import "."
import "Icons.js" as Icons

// One of the mockups' icons (Icons.js), drawn at `size` px in `color`.
// Qt Quick's software renderer (offscreen, the tour's, and where there is no GPU) doesn't clip a
// Shape: an icon in a list or a panel scrolled past its edge was drawn over what lies beside it
// (the sidebar's playlists over its root's card at 150 %). There the icon is drawn into a layer
// of its own size, which the clips above it cut as they cut a picture (musikata.layout checks it).
Item {
    id: icon
    property string name
    property color color: Theme.muted
    property real size: 18
    property real lineWidth: 1.7
    width: size
    height: size
    // at the pixels the interface's scale (scaling.Zoom, the window's content's) gives it; not in
    // a popup's own window (the mini player's menu), whose layers crashed Qt as it closed, and
    // which scrolls nothing past an edge
    readonly property real pixels: (Window.window !== null ? Window.window.contentItem.scale : 1) * Screen.devicePixelRatio
    readonly property bool inPopup: Window.window !== null && (Window.window.flags & Qt.Popup) === Qt.Popup
    layer.enabled: GraphicsInfo.api === GraphicsInfo.Software && !icon.inPopup
    layer.textureSize: Qt.size(Math.ceil(icon.size * icon.pixels), Math.ceil(icon.size * icon.pixels))

    Shape {
        width: 20
        height: 20
        scale: icon.size / 20
        transformOrigin: Item.TopLeft
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: icon.color
            strokeWidth: icon.lineWidth * 20 / icon.size
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: Icons.stroke(icon.name) }
        }
        ShapePath {
            strokeColor: "transparent"
            fillColor: icon.color
            PathSvg { path: Icons.fill(icon.name) }
        }
    }
}
