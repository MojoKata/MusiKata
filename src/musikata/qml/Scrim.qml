import QtQuick
import "."

// The window behind a dialog, a sheet or the Equalizer panel, dimmed and out of reach (R6.12.2,
// #163): what the pointer does over it, or over the dialog on it, stops here (PointerStop), as in
// a browser. It fills its parent. `beside` is a click on it that isn't on `card`, for a dialog that
// a click beside it closes.
Rectangle {
    id: scrim
    property Item card: null  // the dialog over it: a click there isn't `beside`
    signal beside()
    anchors.fill: parent
    color: Theme.scrim

    PointerStop {
        objectName: "scrimStop"
        onTapped: (at) => {
            if (scrim.card === null || !scrim.card.contains(scrim.card.mapFromItem(null, at.x, at.y)))
                scrim.beside()
        }
    }
}
