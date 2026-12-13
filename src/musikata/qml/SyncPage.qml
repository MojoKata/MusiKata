import QtQuick
import QtQuick.Controls.Basic
import "."

// Settings › Sync (R13.12, R20.6, S06-settings-sync), its rows in R20.6's order: Sync on or off,
// with the line before it is first turned on (R20.5); Name and port, this computer's colour, name
// and port and its address, or why the port can't be opened (R20.4); Unpair this computer while
// the library is paired (R20.12), which asks first; Find computers and Add by address…, what Find
// computers found, each row picked to pair with it, "Paired" or "Added" its pill (R20.10), and the
// addresses added (R20.3); the list of copies, each with its colour and Unpair, which asks first,
// and the note on unpairing (R20.12), only while there are any, or in its place the notice of this
// computer unpaired or gone (S11), closed by its ×; Refused, a line per key refused with Pair
// again, Explain and Dismiss (A8.6), only while there are any; and the firewall help (R20.5), with
// the Public network's line (A8.5). A root that can't be written says so at the top, and Find
// computers and Add by address… wait (R20.1). The pairing panel and the questions are dialogs over
// the window (Main.qml). What it shows and does is the bridge's (musikata.sync); this only lays it
// out.
Column {
    id: page
    required property var sync
    readonly property var shown: page.sync.pageShown
    // where the copies and the shared folder's row start (a tour scrolls S06 and its inset there)
    readonly property var places: ({ copies: copiesBox.y, shared: sharedBox.y })
    spacing: 0
    Component.onDestruction: page.sync.stopFinding()  // the page left: nothing more is asked

    component Toggle: Rectangle {  // an on/off switch (S01's)
        id: sw
        property bool on: false
        property string name
        property string tip: ""
        signal toggled(bool on)
        width: 40
        height: 22
        radius: 11
        opacity: enabled ? 1 : 0.45
        color: sw.on ? Theme.accent : Theme.borderStrong
        border.color: (Theme.keyboard && sw.activeFocus) ? Theme.accentHi : "transparent"
        border.width: 2
        activeFocusOnTab: true
        Accessible.role: Accessible.CheckBox
        Accessible.name: sw.name
        Accessible.checkable: true
        Accessible.checked: sw.on
        Keys.onSpacePressed: sw.toggled(!sw.on)
        Accessible.description: sw.tip
        HoverHandler { id: swHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: swHover.hovered && sw.tip !== ""
        ToolTip.text: sw.tip
        ToolTip.delay: 400
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: sw.toggled(!sw.on) }
        Rectangle { x: sw.on ? 20 : 3; y: 3; width: 16; height: 16; radius: 8; color: Theme.knob }
    }

    component Box: TextField {  // a name, a port or an address typed
        id: box
        property string name
        property bool mono: false
        height: 32
        leftPadding: 10
        rightPadding: 10
        color: Theme.text
        selectionColor: Theme.accentSoft
        selectedTextColor: Theme.text
        selectByMouse: true
        font { family: box.mono ? Theme.mono : Theme.sans; pixelSize: 13 }
        placeholderTextColor: Theme.faint
        Accessible.name: box.name
        background: Rectangle {
            radius: 8
            color: Theme.input
            border.color: box.activeFocus ? Theme.accent : Theme.border
        }
    }

    component Swatch: Rectangle {  // a computer's colour in Sync's listings (R20.12): a click picks another
        id: swatch
        property int colour: 0
        property string tip: ""
        property string computer: ""  // whose colour: "" draws it only
        width: 14
        height: 14
        radius: 4
        color: Theme.computers[swatch.colour % Theme.computers.length]
        border.color: (Theme.keyboard && swatch.activeFocus) ? Theme.accentHi : Qt.rgba(1, 1, 1, 0.25)
        activeFocusOnTab: swatch.computer !== "" && page.shown.paired
        Accessible.role: swatch.computer !== "" ? Accessible.Button : Accessible.Graphic
        Accessible.name: swatch.tip
        function pick() {
            if (swatch.computer === "" || !page.shown.paired)
                return
            picker.computer = swatch.computer
            picker.chosen = swatch.colour
            picker.parent = swatch
            picker.open()
        }
        Keys.onSpacePressed: swatch.pick()
        Keys.onReturnPressed: swatch.pick()
        HoverHandler { id: swatchHover; cursorShape: swatch.computer !== "" && page.shown.paired ? Qt.PointingHandCursor : Qt.ArrowCursor }
        TapHandler { onTapped: swatch.pick() }
        ToolTip.visible: swatchHover.hovered && swatch.tip !== "" && !picker.visible
        ToolTip.text: swatch.tip
        ToolTip.delay: 400
    }

    Popup {  // a swatch's picker (R20.12, S06): the palette's colours, two rows of four, the one chosen checked
        id: picker
        objectName: "syncColourPicker"
        property string computer: ""
        property int chosen: 0
        x: -12
        y: 20
        padding: 12
        modal: false
        focus: true
        background: Rectangle { radius: 10; color: Theme.raised; border.color: Theme.borderStrong }
        contentItem: Grid {
            columns: 4
            spacing: 8
            Repeater {
                model: Theme.computers.length
                Rectangle {
                    id: choice
                    required property int index
                    width: 24
                    height: 24
                    radius: 6
                    color: Theme.computers[choice.index]
                    border.color: choiceHover.hovered || choice.activeFocus ? Theme.text : Qt.rgba(1, 1, 1, 0.25)
                    border.width: choiceHover.hovered || choice.activeFocus ? 2 : 1
                    activeFocusOnTab: true
                    Accessible.role: Accessible.Button
                    Accessible.name: page.shown.palette[choice.index] || ""
                    Accessible.checkable: true
                    Accessible.checked: choice.index === picker.chosen
                    function choose() { page.sync.setColour(picker.computer, choice.index); picker.close() }
                    Keys.onSpacePressed: choice.choose()
                    Keys.onReturnPressed: choice.choose()
                    Icon {
                        anchors.centerIn: parent
                        visible: choice.index === picker.chosen
                        name: "check"
                        size: 14
                        color: "#0b0d11"
                    }
                    HoverHandler { id: choiceHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: choice.choose() }
                    ToolTip.visible: choiceHover.hovered
                    ToolTip.text: page.shown.palette[choice.index] || ""
                    ToolTip.delay: 400
                }
            }
        }
    }

    component Line: Text {  // a line of words under a row
        width: page.width
        wrapMode: Text.WordWrap
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13 }
        visible: text !== ""
    }

    component Caps: Text {  // COPIES, REFUSED
        topPadding: 14
        bottomPadding: 6
        color: Theme.faint
        font { family: Theme.sans; pixelSize: 11; weight: Font.Bold; letterSpacing: 0.5 }
    }

    component Rule: Rectangle { width: page.width; height: 1; color: Theme.border }

    Line {  // R20.1: this root can't sync
        objectName: "syncBlocked"
        text: page.shown.blocked
        color: Theme.warn
        bottomPadding: 8
        font.pixelSize: 14
    }

    // ---------- Sync, on or off ----------

    Item {
        objectName: "syncRow"
        width: page.width
        height: syncWords.height + 26
        Accessible.role: Accessible.Grouping
        Accessible.name: qsTr("Sync")
        Column {
            id: syncWords
            y: 13
            width: parent.width - 72
            spacing: 4
            Text {
                text: qsTr("Sync")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: qsTr("Keep this library in step on your other computers.")
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
            Text {  // R20.5: until sync is first turned on
                objectName: "syncFirstLine"
                width: parent.width
                visible: text !== ""
                wrapMode: Text.WordWrap
                text: page.shown.firstLine
                color: Theme.faint
                font { family: Theme.sans; pixelSize: 12 }
            }
        }
        Toggle {
            objectName: "syncSwitch"
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            enabled: page.shown.canSync
            on: page.shown.on
            name: qsTr("Sync")
            tip: page.shown.on ? qsTr("Off: nothing listens or is announced, and every connection closes")
                               : qsTr("On: this computer is found by, and connects to, your other computers")
            onToggled: (on) => page.sync.setOn(on)
        }
        Rule { anchors.bottom: parent.bottom }
    }

    // ---------- Name and port ----------

    Item {
        objectName: "nameRow"
        width: page.width
        height: Math.max(nameWords.height, 32) + 26
        Accessible.role: Accessible.Grouping
        Accessible.name: qsTr("Name and port")
        Column {
            id: nameWords
            y: 13
            width: parent.width - nameControls.width - 24
            spacing: 4
            Text {
                text: qsTr("Name and port")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
            }
            Text {
                objectName: "syncAddress"
                width: parent.width
                wrapMode: Text.WordWrap
                text: page.shown.address
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
            Text {  // R20.4: the port in use, never moved on its own
                objectName: "syncPortProblem"
                width: parent.width
                visible: text !== ""
                wrapMode: Text.WordWrap
                text: page.shown.portProblem
                color: Theme.warn
                font { family: Theme.sans; pixelSize: 13 }
            }
            Btn {  // its offer to change it: the port's box takes the focus
                objectName: "syncChangePort"
                visible: page.shown.portProblem !== ""
                quiet: true
                height: 26
                label: qsTr("Change port")
                tip: qsTr("Type another port, then use it on your other computers too")
                onClicked: portBox.forceActiveFocus()
            }
            Text {
                objectName: "syncNameError"
                width: parent.width
                visible: text !== ""
                wrapMode: Text.WordWrap
                text: page.shown.nameError || page.shown.portError
                color: Theme.err
                font { family: Theme.sans; pixelSize: 12 }
            }
        }
        Row {
            id: nameControls
            anchors { right: parent.right; top: parent.top; topMargin: 13 }
            spacing: 8
            Swatch {
                objectName: "syncSwatch"
                anchors.verticalCenter: parent.verticalCenter
                colour: page.shown.colour
                computer: page.shown.computer
                tip: qsTr("Colour in Sync's listings")
            }
            Box {
                id: nameBox
                objectName: "syncName"
                width: 150
                name: qsTr("This computer's name")
                text: page.shown.name
                ToolTip.visible: hovered && !activeFocus
                ToolTip.text: qsTr("This computer's name, as your other computers show it")
                ToolTip.delay: 400
                onEditingFinished: if (text !== page.shown.name) page.sync.setName(text)
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                leftPadding: 8
                text: qsTr("Port")
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 12 }
            }
            Box {
                id: portBox
                objectName: "syncPort"
                width: 82
                mono: true
                name: qsTr("Port")
                text: page.shown.port
                inputMethodHints: Qt.ImhDigitsOnly
                onEditingFinished: if (text !== page.shown.port) page.sync.setPort(text)
            }
        }
        Rule { anchors.bottom: parent.bottom }
    }

    // ---------- Unpair this computer (R20.12), while paired ----------

    Item {
        objectName: "leaveRow"
        visible: page.shown.leave
        width: page.width
        height: visible ? Math.max(leaveWords.height, 36) + 26 : 0
        Accessible.role: Accessible.Grouping
        Accessible.name: qsTr("Unpair this computer")
        Column {
            id: leaveWords
            y: 13
            width: parent.width - leaveButton.width - 24
            spacing: 4
            Text {
                text: qsTr("Unpair this computer")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: page.shown.leaveLine
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
        }
        Btn {
            id: leaveButton
            objectName: "syncLeave"
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            height: 34
            label: qsTr("Unpair")
            tip: qsTr("Take this computer out of sync on every copy; it asks first")
            onClicked: page.sync.askLeave()
        }
        Rule { anchors.bottom: parent.bottom }
    }

    // ---------- Find computers and Add by address… ----------

    Item { width: 1; height: 14 }
    Row {
        spacing: 10
        Btn {
            objectName: "syncFind"
            primary: true
            icon: "search"
            height: 34
            label: qsTr("Find computers")
            tip: page.shown.findTip
            later: page.shown.findEnabled ? "" : page.shown.blocked
            onClicked: page.sync.find()
        }
        Btn {
            objectName: "syncAdd"
            icon: "plus"
            height: 34
            label: qsTr("Add by address…")
            tip: qsTr("Reach a computer by its address and port, over a VPN or another network")
            later: page.shown.addEnabled ? "" : page.shown.blocked
            onClicked: page.sync.openAdd(!page.shown.adding)
        }
    }
    Line {  // A8.5: Find computers on a Public network
        objectName: "syncFindPublic"
        topPadding: 8
        text: page.shown.findPublic
        color: Theme.warn
    }
    Line {
        objectName: "syncFindStatus"
        topPadding: 8
        text: page.shown.findStatus
    }
    Item { width: 1; height: 10; visible: page.shown.found.length > 0 }
    Rectangle {  // what Find computers found (R20.10), each row picked to pair with it
        objectName: "syncFoundList"
        visible: page.shown.found.length > 0
        width: page.width
        height: foundColumn.height + 2
        radius: 10
        color: Theme.surface
        border.color: Theme.border
        Column {
            id: foundColumn
            y: 1
            width: parent.width
            Repeater {
                objectName: "syncFound"
                model: page.shown.found
                Rectangle {
                    id: foundRow
                    required property var modelData
                    required property int index
                    objectName: "syncFound_" + foundRow.index
                    width: foundColumn.width
                    height: 40
                    radius: 10
                    color: foundHover.hovered ? Theme.hover : "transparent"
                    Accessible.role: Accessible.Button
                    Accessible.name: foundRow.modelData.text
                    Accessible.description: [foundRow.modelData.pill, qsTr("Pair with this computer")].filter(t => t).join(" · ")
                    HoverHandler { id: foundHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: page.sync.pick(foundRow.modelData.key) }
                    Ring { onActivated: page.sync.pick(foundRow.modelData.key) }
                    ToolTip.visible: foundHover.hovered
                    ToolTip.text: qsTr("Pair with this computer")
                    ToolTip.delay: 400
                    Rectangle { visible: foundRow.index > 0; x: 12; width: parent.width - 24; height: 1; color: Theme.border }
                    Icon {
                        id: foundIcon
                        x: 16
                        anchors.verticalCenter: parent.verticalCenter
                        name: "computer"
                        size: 16
                        color: Theme.muted
                    }
                    Text {
                        id: foundName
                        anchors { left: foundIcon.right; leftMargin: 10; verticalCenter: parent.verticalCenter }
                        text: foundRow.modelData.name
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
                    }
                    Text {
                        anchors { left: foundName.right; right: foundPill.left; rightMargin: 10; baseline: foundName.baseline }
                        elide: Text.ElideRight
                        text: " · " + foundRow.modelData.address
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                    Chip {
                        id: foundPill
                        anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
                        visible: foundRow.modelData.pill !== ""
                        tone: foundRow.modelData.paired ? "quiet" : "accent"
                        label: foundRow.modelData.pill
                        tip: foundRow.modelData.pillTip
                    }
                }
            }
        }
    }
    Column {  // Add by address…'s field
        objectName: "syncAddBox"
        visible: page.shown.adding
        topPadding: 10
        spacing: 6
        Row {
            spacing: 10
            Box {
                id: addBox
                objectName: "syncAddText"
                width: Math.min(360, page.width - 200)
                mono: true
                name: qsTr("Address and port")
                placeholderText: "192.168.1.37:22718"
                text: page.shown.addText
                onAccepted: page.sync.addAddress(text)
                onVisibleChanged: if (visible) forceActiveFocus()
            }
            Btn {
                objectName: "syncAddDone"
                height: 32
                label: qsTr("Add")
                tip: qsTr("Try this address now, and again while it can't be reached")
                onClicked: page.sync.addAddress(addBox.text)
            }
            Btn {
                height: 32
                quiet: true
                label: qsTr("Cancel")
                onClicked: page.sync.openAdd(false)
            }
        }
        Text {
            objectName: "syncAddError"
            visible: text !== ""
            text: page.shown.addError
            color: Theme.err
            font { family: Theme.sans; pixelSize: 12 }
        }
    }
    Repeater {  // the addresses added (R20.3)
        objectName: "syncAddresses"
        model: page.shown.addresses
        Item {
            id: added
            required property var modelData
            width: page.width
            height: 30
            Accessible.role: Accessible.ListItem
            Accessible.name: added.modelData.text
            Accessible.description: added.modelData.status
            Text {
                id: addedText
                x: 4
                anchors.verticalCenter: parent.verticalCenter
                text: added.modelData.text
                color: Theme.text
                font { family: Theme.mono; pixelSize: 13 }
            }
            Text {
                anchors { left: addedText.right; leftMargin: 10; right: removeAdded.left; rightMargin: 8; verticalCenter: parent.verticalCenter }
                elide: Text.ElideRight
                text: added.modelData.status
                color: added.modelData.warn ? Theme.warn : Theme.muted
                font { family: Theme.sans; pixelSize: 12 }
            }
            Btn {
                id: removeAdded
                objectName: "syncRemove_" + added.modelData.index
                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                height: 26
                quiet: true
                icon: "close"
                label: ""
                tip: qsTr("Remove %1").arg(added.modelData.text)
                Accessible.name: qsTr("Remove %1").arg(added.modelData.text)
                onClicked: page.sync.removeAddress(added.modelData.index)
            }
        }
    }

    // ---------- the copies (R20.12) ----------

    Caps {
        visible: page.shown.copies.length > 0 || page.shown.notice.shown
        text: qsTr("COPIES")
        Accessible.ignored: true
    }
    Rectangle {  // why this computer is out, in the list's place (S11), until its × closes it
        objectName: "syncNotice"
        visible: page.shown.notice.shown
        width: page.width
        height: noticeWords.height + 28
        radius: 10
        color: Theme.warnSoft
        border.color: Qt.rgba(Theme.warn.r, Theme.warn.g, Theme.warn.b, 0.6)
        Accessible.role: Accessible.AlertMessage
        Accessible.name: page.shown.notice.line
        Accessible.description: page.shown.notice.detail
        Icon {
            x: 16
            y: 16
            name: "attention"
            size: 18
            color: Theme.warn
        }
        Column {
            id: noticeWords
            x: 46
            y: 14
            width: parent.width - x - 52
            spacing: 4
            Text {
                objectName: "syncNoticeLine"
                width: parent.width
                wrapMode: Text.WordWrap
                text: page.shown.notice.line
                color: Theme.text
                font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: page.shown.notice.detail
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
        }
        Item {
            objectName: "syncNoticeClose"
            anchors { right: parent.right; rightMargin: 8; top: parent.top; topMargin: 8 }
            width: 28
            height: 28
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Close")
            Rectangle { anchors.fill: parent; radius: 14; color: noticeCloseHover.hovered ? Theme.hover : "transparent" }
            Icon { anchors.centerIn: parent; name: "close"; size: 14; color: Theme.muted }
            HoverHandler { id: noticeCloseHover; cursorShape: Qt.PointingHandCursor }
            TapHandler { onTapped: page.sync.closeNotice() }
            Ring { onActivated: page.sync.closeNotice() }
            ToolTip.visible: noticeCloseHover.hovered
            ToolTip.text: qsTr("Close")
            ToolTip.delay: 400
        }
    }
    Rectangle {
        id: copiesBox
        objectName: "syncCopies"
        visible: page.shown.copies.length > 0
        width: page.width
        height: copiesColumn.height
        radius: 10
        color: Theme.surface
        border.color: Theme.border
        Column {
            id: copiesColumn
            width: parent.width
            Repeater {
                model: page.shown.copies
                Item {
                    id: copyRow
                    required property var modelData
                    required property int index
                    width: copiesColumn.width
                    height: copyRow.modelData.hint ? 56 : 40
                    Accessible.role: Accessible.ListItem
                    Accessible.name: copyRow.modelData.name
                    Accessible.description: [copyRow.modelData.status, copyRow.modelData.behind, copyRow.modelData.detail, copyRow.modelData.hint].filter(t => t).join(" · ")
                    Rectangle { visible: copyRow.index > 0; x: 12; width: parent.width - 24; height: 1; color: Theme.border }
                    Icon {
                        x: 14
                        y: 13
                        visible: copyRow.modelData.warn
                        name: "attention"
                        size: 14
                        color: Theme.warn
                    }
                    Rectangle {
                        x: 17
                        y: 16
                        visible: !copyRow.modelData.warn
                        width: 8
                        height: 8
                        radius: 4
                        color: copyRow.modelData.online ? Theme.ok : Theme.faint
                    }
                    Swatch {
                        objectName: "syncCopySwatch_" + copyRow.index
                        x: 36
                        y: 13
                        colour: copyRow.modelData.colour
                        computer: copyRow.modelData.computer
                        tip: qsTr("Colour in Sync's listings")
                    }
                    Text {  // the name, then its state, as S06 draws them
                        id: copyName
                        x: 58
                        y: 10
                        text: copyRow.modelData.name
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
                    }
                    Text {
                        id: copyStatus
                        anchors { left: copyName.right; baseline: copyName.baseline }
                        text: " · " + copyRow.modelData.status + (copyRow.modelData.behind ? " · " + copyRow.modelData.behind : "")
                              + (copyRow.modelData.detail ? " · " : "")
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                    Text {  // what needs a look, in amber
                        objectName: "syncCopyDetail"
                        anchors { left: copyStatus.right; right: unpair.left; rightMargin: 10; baseline: copyName.baseline }
                        visible: copyRow.modelData.detail !== ""
                        elide: Text.ElideRight
                        text: copyRow.modelData.detail
                        color: Theme.warn
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                    Text {  // where to see why it refused this computer (S08)
                        objectName: "syncCopyHint"
                        x: 58
                        y: 31
                        width: parent.width - x - unpair.width - 20
                        visible: copyRow.modelData.hint !== ""
                        elide: Text.ElideRight
                        text: copyRow.modelData.hint
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 12 }
                    }
                    Row {
                        id: unpair
                        anchors { right: parent.right; rightMargin: 10; top: parent.top; topMargin: 6 }
                        spacing: 8
                        Btn {  // S08: a copy that refused this computer as having a new key
                            objectName: "syncCopyPair_" + copyRow.index
                            visible: copyRow.modelData.pair === true
                            height: 28
                            label: qsTr("Pair")
                            tip: qsTr("Pair with this computer again, under its new key")
                            onClicked: page.sync.pairAgain(copyRow.modelData.key)
                        }
                        Btn {
                            objectName: "syncCopyUnpair_" + copyRow.index
                            height: 28
                            label: qsTr("Unpair")
                            tip: qsTr("Take this computer out of sync on every copy; it asks first")
                            onClicked: page.sync.askUnpair(copyRow.modelData.computer)
                        }
                    }
                }
            }
        }
    }
    Line {
        objectName: "syncUnpairNote"
        topPadding: 8
        text: page.shown.unpairNote
        color: Theme.faint
    }

    // ---------- Refused (A8.6) ----------

    Caps {
        visible: page.shown.refusals.length > 0
        text: qsTr("REFUSED")
        Accessible.ignored: true
    }
    Rectangle {
        objectName: "syncRefused"
        visible: page.shown.refusals.length > 0
        width: page.width
        height: refusedColumn.height
        radius: 10
        color: Theme.surface
        border.color: Theme.border
        Column {
            id: refusedColumn
            width: parent.width
            Repeater {
                model: page.shown.refusals
                Item {
                    id: refusal
                    required property var modelData
                    required property int index
                    width: refusedColumn.width
                    height: 56
                    Accessible.role: Accessible.ListItem
                    Accessible.name: refusal.modelData.text
                    Accessible.description: refusal.modelData.tries
                    Rectangle { visible: refusal.index > 0; x: 12; width: parent.width - 24; height: 1; color: Theme.border }
                    Text {
                        x: 16
                        y: 8
                        width: parent.width - 32
                        elide: Text.ElideRight
                        text: refusal.modelData.text
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 13 }
                    }
                    Text {
                        x: 16
                        y: 30
                        text: refusal.modelData.tries
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 12 }
                    }
                    Row {
                        anchors { right: parent.right; rightMargin: 10; bottom: parent.bottom; bottomMargin: 6 }
                        spacing: 8
                        Btn {
                            objectName: "syncPairAgain_" + refusal.index
                            visible: refusal.modelData.pairAgain
                            height: 24
                            label: qsTr("Pair again")
                            tip: qsTr("Pair with this computer again, under its new key")
                            onClicked: page.sync.pairAgain(refusal.modelData.fingerprint)
                        }
                        Chip {  // Explain's time left, in its place
                            visible: refusal.modelData.explaining !== ""
                            tone: "accent"
                            label: refusal.modelData.explaining
                            tip: qsTr("That computer is told why it was refused")
                        }
                        Btn {
                            objectName: "syncExplain_" + refusal.index
                            visible: refusal.modelData.explaining === ""
                            height: 24
                            label: qsTr("Explain")
                            tip: qsTr("Tell that computer why for the next 10 minutes")
                            later: refusal.modelData.canExplain ? "" : qsTr("Its key didn't check out, so it can't be told")
                            onClicked: page.sync.explain(refusal.modelData.fingerprint)
                        }
                        Btn {
                            objectName: "syncDismiss_" + refusal.index
                            height: 24
                            label: qsTr("Dismiss")
                            tip: qsTr("Take this line off; a later try lists it again")
                            onClicked: page.sync.dismiss(refusal.modelData.key)
                        }
                    }
                }
            }
        }
    }

    // ---------- Sending and receiving, the speed limit (R20.19), the shared folder (R20.20) ----------

    Item { width: 1; height: page.shown.sending.shown || page.shown.shared.shown ? 16 : 0 }
    Rule { visible: page.shown.sending.shown || page.shown.shared.shown }
    Item {
        objectName: "sendingRow"
        visible: page.shown.sending.shown
        width: page.width
        height: visible ? Math.max(sendingWords.height, 36) + 26 : 0
        Accessible.role: Accessible.Grouping
        Accessible.name: qsTr("Sending and receiving")
        Column {
            id: sendingWords
            y: 13
            width: parent.width - pauseButton.width - 24
            spacing: 4
            Text {
                text: qsTr("Sending and receiving")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
            }
            Text {
                objectName: "syncSendingLine"
                width: parent.width
                wrapMode: Text.WordWrap
                textFormat: Text.StyledText
                // "Paused." in amber, then what Resume does (S06); else what the card says
                text: (page.shown.sending.lead ? "<font color=\"" + Theme.warn + "\">" + page.shown.sending.lead + "</font> " : "")
                      + page.shown.sending.line.replace(/&/g, "&amp;").replace(/</g, "&lt;")
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
            Repeater {  // a linked folder whose drive is away (R20.16)
                model: page.shown.sending.away
                Text {
                    required property var modelData
                    width: sendingWords.width
                    wrapMode: Text.WordWrap
                    text: modelData
                    color: Theme.warn
                    font { family: Theme.sans; pixelSize: 13 }
                }
            }
        }
        Btn {
            id: pauseButton
            objectName: "syncPause"
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            height: 34
            icon: page.shown.sending.paused ? "play" : "pause"
            label: page.shown.sending.button
            tip: page.shown.sending.tip
            onClicked: page.sync.setPaused(!page.shown.sending.paused)
        }
        Rule { anchors.bottom: parent.bottom }
    }
    Item {
        objectName: "limitRow"
        visible: page.shown.limit.shown
        width: page.width
        height: visible ? Math.max(limitWords.height, 36) + 26 : 0
        Accessible.role: Accessible.Grouping
        Accessible.name: qsTr("Speed limit")
        Column {
            id: limitWords
            y: 13
            width: parent.width - limitControls.width - 24
            spacing: 4
            Text {
                text: qsTr("Speed limit")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: qsTr("Off, or how fast this computer sends and receives, together.")
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
            Text {
                objectName: "syncLimitError"
                width: parent.width
                visible: text !== ""
                wrapMode: Text.WordWrap
                text: page.shown.limit.error
                color: Theme.warn
                font { family: Theme.sans; pixelSize: 13 }
            }
        }
        Row {
            id: limitControls
            anchors { right: parent.right; top: parent.top; topMargin: 13 }
            spacing: 10
            Box {
                objectName: "syncLimit"
                width: 72
                height: 34
                name: qsTr("Speed limit in MB/s")
                enabled: !page.shown.limit.off
                text: page.shown.limit.text
                placeholderText: page.shown.limit.off ? "" : "5"
                inputMethodHints: Qt.ImhFormattedNumbersOnly
                ToolTip.visible: hovered && !activeFocus
                ToolTip.text: page.shown.limit.tip
                ToolTip.delay: 400
                onEditingFinished: if (text !== page.shown.limit.text) page.sync.setLimit(text)
            }
            ComboBox {  // Off or MB/s (S06)
                id: unitMenu
                objectName: "syncLimitUnit"
                width: 124
                height: 34
                model: page.shown.limit.units
                currentIndex: page.shown.limit.units.indexOf(page.shown.limit.unit)
                Accessible.name: qsTr("Speed limit")
                font { family: Theme.sans; pixelSize: 13 }
                onActivated: (i) => page.sync.setLimitUnit(page.shown.limit.units[i])
                ToolTip.visible: hovered && !popup.visible
                ToolTip.text: page.shown.limit.tip
                ToolTip.delay: 400
                contentItem: Text {
                    leftPadding: 14
                    rightPadding: 34
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    text: unitMenu.displayText
                    color: Theme.text
                    font: unitMenu.font
                }
                background: Rectangle {
                    radius: 10
                    color: Theme.surface
                    border.color: (Theme.keyboard && unitMenu.activeFocus) ? Theme.accentHi : Theme.borderStrong
                }
            }
        }
        Rule { anchors.bottom: parent.bottom }
    }
    Item {
        id: sharedBox
        objectName: "sharedRow"
        visible: page.shown.shared.shown
        width: page.width
        height: visible ? Math.max(sharedWords.height, 36) + 26 : 0
        Accessible.role: Accessible.Grouping
        Accessible.name: qsTr("Shared folder")
        Column {
            id: sharedWords
            y: 13
            width: parent.width - takeButton.width - 24
            spacing: 4
            Text {
                text: qsTr("Shared folder")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
            }
            Text {
                objectName: "syncSharedLine"
                width: parent.width
                wrapMode: Text.WordWrap
                text: page.shown.shared.lead + " " + page.shown.shared.line
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 13 }
            }
        }
        Btn {
            id: takeButton
            objectName: "syncFromHere"
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            height: 34
            label: qsTr("Sync here")  // R20.20's Sync from this computer, in a button's two words
            tip: page.shown.shared.tip
            onClicked: page.sync.syncFromHere()
        }
        Rule { anchors.bottom: parent.bottom }
    }

    // ---------- the firewall (R20.5) ----------

    Item { width: 1; height: page.shown.sending.shown || page.shown.shared.shown ? 0 : 16 }
    Rule { visible: !page.shown.sending.shown && !page.shown.shared.shown }
    Column {
        objectName: "syncFirewall"
        width: page.width
        topPadding: 13
        spacing: 6
        Text {
            text: qsTr("Firewall")
            color: Theme.text
            font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
        }
        Line { objectName: "syncPublic"; text: page.shown.public; color: Theme.warn }
        Line { objectName: "syncBlocking"; text: page.shown.blocking; color: Theme.warn }
        Line { objectName: "syncFirewallText"; text: page.shown.firewallText }
        Repeater {
            model: page.shown.commands
            Rectangle {
                id: command
                required property var modelData
                required property int index
                width: page.width
                height: 36
                radius: 8
                color: Theme.input
                border.color: Theme.border
                Accessible.role: Accessible.StaticText
                Accessible.name: command.modelData
                Text {
                    x: 12
                    width: parent.width - 60
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: command.modelData
                    color: Theme.text
                    font { family: Theme.mono; pixelSize: 13 }
                }
                Btn {
                    objectName: "syncCopy_" + command.index
                    anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter }
                    height: 28
                    quiet: true
                    icon: "copy"
                    label: ""
                    tip: qsTr("Copy the command")
                    Accessible.name: qsTr("Copy the command")
                    onClicked: page.sync.copy(command.modelData)
                }
            }
        }
        Line { objectName: "syncFirewallNote"; text: page.shown.firewallNote }
        Repeater {  // what keeps sync from running, or went wrong
            model: page.shown.problems
            Line {
                required property var modelData
                text: modelData
                color: Theme.err
            }
        }
    }
}
