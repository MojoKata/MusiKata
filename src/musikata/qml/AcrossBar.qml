import QtQuick
import QtQuick.Controls.Basic

// A table's scrollbar across (R18.3), under the columns that scroll, shown while its rows are
// wider than it (musikata.narrow lays them out: `table`). It is the mouse's: the keys' ← and → keep
// seeking (R6.9). `shift` is how far it has scrolled the table, for its rows and heads (Across);
// `by` turns a wheel's turn (Shift+wheel, or a touchpad's sideways) into a scroll.
ScrollBar {
    id: bar
    required property var layout     // narrow.columns's: the rows' width, where the pinned end
    required property real span      // the table's own width, what shows of the rows
    readonly property real scrolled: Math.max(1, bar.layout.width - bar.layout.pinned)
    readonly property real shift: bar.layout.scrolls ? bar.position * bar.scrolled : 0
    objectName: "acrossBar"
    orientation: Qt.Horizontal
    visible: bar.layout.scrolls
    policy: bar.layout.scrolls ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
    size: bar.layout.scrolls ? Math.max(0, bar.span - bar.layout.pinned) / bar.scrolled : 1
    stepSize: 48 / bar.scrolled
    onSizeChanged: if (bar.position > 1 - bar.size) bar.position = Math.max(0, 1 - bar.size)
    Accessible.name: qsTr("Scroll the columns across")
    function by(delta) {  // a wheel's eighths of a degree: a notch (120) moves 48 px
        if (!bar.layout.scrolls || delta === 0)
            return
        bar.position = Math.max(0, Math.min(1 - bar.size, bar.position - delta / 120 * bar.stepSize))
    }
}
