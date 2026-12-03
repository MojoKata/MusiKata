import QtQuick
import QtQuick.Controls.Basic
import "."

// The line between a RaisedMenu's groups (M02's look, #143), at its menu's scale (`k`, the menu's).
MenuSeparator {
    id: line
    property real k: 1
    topPadding: 4 * line.k
    bottomPadding: 4 * line.k
    leftPadding: 6 * line.k
    rightPadding: 6 * line.k
    contentItem: Rectangle { implicitHeight: Math.max(1, Math.round(line.k)); color: Theme.borderStrong }
}
