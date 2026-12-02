import QtQuick
import "."

// A column's heading over a table's rows ("#", "TITLE", "TIME"): `modelData` is its label and its
// column, at that column's place in `columns`; numbers and times are aligned right.
Text {
    required property var modelData    // [label, column]
    required property var columns      // [x, width] of each column
    property int rightFrom: 4          // the columns from here on are aligned right, and the first
    x: columns[modelData[1]][0]
    width: columns[modelData[1]][1]
    height: 32
    verticalAlignment: Text.AlignVCenter
    horizontalAlignment: modelData[1] === 0 || modelData[1] >= rightFrom ? Text.AlignRight : Text.AlignLeft
    elide: Text.ElideRight
    text: modelData[0]
    color: Theme.faint
    font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4 }
}
