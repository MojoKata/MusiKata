import QtQuick
import "."

// A group's heading over its rows (R11.4.3, R2.6.3): its name, then what it says of its rows, as
// the queue's Played and Coming up their songs' count and time (#161). The queue's groups, an
// album's discs on its page and in Folders' List (#166) each have one over their first row, and
// one held at the list's top as it scrolls (PinnedHeading).
Item {
    property string text
    property string count
    height: 28
    Text {
        id: headName
        x: 10
        y: 8
        width: Math.min(implicitWidth, parent.width - 20)
        elide: Text.ElideRight
        text: parent.text
        color: Theme.faint
        font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.4; capitalization: Font.AllUppercase }
    }
    Text {
        x: headName.x + headName.width + 6
        y: 7
        width: Math.max(0, parent.width - x - 10)
        elide: Text.ElideRight
        text: parent.count
        color: Theme.faint
        font { family: Theme.sans; pixelSize: 11; weight: Font.Medium }
    }
}
