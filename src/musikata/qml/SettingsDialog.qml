import QtQuick
import QtQuick.Controls.Basic
import "."

// The Settings dialog (R13.1, S01-settings-tags), a sheet over the main window as the app's
// dialogs are (R6.8): "Settings" and its ×, the groups down the left, the chosen group's title with
// the pill saying which settings file it is in (R13.9; on each row instead where a group's rows are
// in both), then its rows, each a name, the line saying what it does and its control: a choice of
// a few (S01's segments), a switch, a number, a text, a menu (the output device), buttons, the
// colour palettes' cards (S05, R13.8), each with a small waveform in its colours, or a
// list with Add, ↑, ↓ and × (Folders to skip, the articles, the user's path patterns). A change
// takes effect at once; there is no Save button. A row whose effect comes later carries a Later
// pill saying so. Genre list › Edit list… opens a sheet over it of the list, one genre a line
// (R9.6). Esc, the × or a click beside it closes it. On the first start's window (FirstRun.qml), a
// group of the music folder's says it waits for one in place of its rows (R13.1). What it shows and
// does is the bridge's (musikata.preferences).
Item {
    id: dialog
    required property var settings
    readonly property real pad: 28
    property string focusKey: ""        // the row whose control was used: it keeps the focus
    visible: dialog.settings.opened
    onVisibleChanged: if (visible) card.forceActiveFocus()

    component Switch: Rectangle {  // an on/off switch (S01's)
        id: sw
        property bool on: false
        property string name
        property string tip: ""  // what off or on does, where its line leaves it out (R6.12)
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
        Accessible.description: sw.tip
        Keys.onSpacePressed: sw.toggled(!sw.on)
        HoverHandler { id: swHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: swHover.hovered && sw.tip !== ""
        ToolTip.text: sw.tip
        ToolTip.delay: 400
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: sw.toggled(!sw.on) }  // its own, never the rows' Flickable's
        Rectangle { x: sw.on ? 20 : 3; y: 3; width: 16; height: 16; radius: 8; color: sw.on ? Theme.knobOn : Theme.knob }
    }

    component Button: Rectangle {  // a row's button (S01's Edit list…)
        id: button
        property string label
        property string tip: ""        // what its word or two leave out (R6.12); "" for none
        signal clicked()
        width: Math.max(92, buttonText.implicitWidth + 32)
        height: 34
        radius: 8
        opacity: enabled ? 1 : 0.45
        color: buttonHover.hovered ? Theme.hover : Theme.surface
        border.color: (Theme.keyboard && button.activeFocus) ? Theme.accentHi : Theme.borderStrong
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: button.label
        Keys.onSpacePressed: button.clicked()
        Keys.onReturnPressed: button.clicked()
        Accessible.description: button.tip
        HoverHandler { id: buttonHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: button.clicked() }
        ToolTip.visible: buttonHover.hovered && button.tip !== ""
        ToolTip.text: button.tip
        ToolTip.delay: 400
        Text {
            id: buttonText
            anchors.centerIn: parent
            text: button.label
            color: Theme.text
            font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
        }
    }

    component Field: TextField {  // a text or a number typed
        id: fieldBox
        property string name
        property bool mono: false
        height: 32
        leftPadding: 10
        rightPadding: 10
        color: Theme.text
        selectionColor: Theme.accentSoft
        selectedTextColor: Theme.text
        selectByMouse: true
        font { family: fieldBox.mono ? Theme.mono : Theme.sans; pixelSize: 13 }
        placeholderTextColor: Theme.faint
        Accessible.name: fieldBox.name
        background: Rectangle {
            radius: 8
            color: Theme.input
            border.color: fieldBox.activeFocus ? Theme.accent : Theme.border
        }
    }

    component SmallButton: Rectangle {  // a list item's ↑, ↓ or ×
        id: small
        property string icon
        property string name
        signal clicked()
        width: 26
        height: 26
        radius: 6
        opacity: enabled ? 1 : 0.35
        color: smallHover.hovered ? Theme.hover : "transparent"
        border.color: (Theme.keyboard && small.activeFocus) ? Theme.accentHi : "transparent"
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: small.name
        Keys.onSpacePressed: small.clicked()
        HoverHandler { id: smallHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: smallHover.hovered
        ToolTip.text: small.name
        ToolTip.delay: 400
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: small.clicked() }
        Text {  // a glyph, not an Icon: a Shape isn't clipped by the rows' Flickable
            anchors.centerIn: parent
            text: small.icon === "up" ? "↑" : small.icon === "down" ? "↓" : "×"
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 15 }
        }
    }

    Scrim {  // the window behind, dimmed and out of reach; a click on it closes the dialog
        card: card
        onBeside: dialog.settings.close()
    }
    FocusScope {
        id: card
        objectName: "settingsDialog"
        width: Math.min(parent.width - 64, Math.max(880, parent.width * 0.7), 1240)
        height: Math.min(parent.height - 48, Math.max(600, parent.height * 0.78), 900)
        anchors.centerIn: parent
        Accessible.role: Accessible.Dialog
        Accessible.name: qsTr("Settings")
        Keys.onEscapePressed: dialog.settings.genreSheet ? dialog.settings.closeGenres() : dialog.settings.close()

        Rectangle {
            anchors.fill: parent
            radius: 16
            color: Theme.side
            border.color: Theme.borderStrong
            TapHandler { }
        }
        Text {
            objectName: "settingsTitle"
            x: dialog.pad
            y: 22
            text: qsTr("Settings")
            color: Theme.text
            font { family: Theme.sans; pixelSize: 21; weight: Font.Bold }
        }
        Rectangle {  // ×
            objectName: "closeSettings"
            x: parent.width - 48
            y: 20
            width: 30
            height: 30
            radius: 15
            color: closeHover.hovered ? Theme.hover : "transparent"
            border.color: (Theme.keyboard && activeFocus) ? Theme.accentHi : "transparent"
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Close Settings")
            Keys.onSpacePressed: dialog.settings.close()
            HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: closeHover.hovered
            ToolTip.text: Theme.keyed(qsTr("Close"), "close")
            ToolTip.delay: 400
            TapHandler { onTapped: dialog.settings.close() }
            Icon { anchors.centerIn: parent; name: "close"; size: 14; color: Theme.muted }
        }

        // ---------- the groups, down the left ----------

        Column {
            id: groups
            objectName: "settingsGroups"
            x: dialog.pad - 12
            y: 72
            width: Math.min(220, card.width * 0.2)
            spacing: 4
            Repeater {
                model: dialog.settings.groups
                Rectangle {
                    id: groupRow
                    required property var modelData
                    objectName: "group_" + modelData.key
                    width: groups.width
                    height: 38
                    radius: 8
                    color: modelData.chosen ? Theme.sel : (groupHover.hovered ? Theme.hover : "transparent")
                    border.color: (Theme.keyboard && activeFocus) ? Theme.accentHi : "transparent"
                    activeFocusOnTab: true
                    Accessible.role: Accessible.PageTab
                    Accessible.name: modelData.name
                    Accessible.selected: modelData.chosen
                    Keys.onSpacePressed: dialog.settings.choose(modelData.key)
                    Keys.onReturnPressed: dialog.settings.choose(modelData.key)
                    HoverHandler { id: groupHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: dialog.settings.choose(groupRow.modelData.key) }
                    Icon {
                        x: 14
                        anchors.verticalCenter: parent.verticalCenter
                        name: groupRow.modelData.icon
                        size: 15
                        color: groupRow.modelData.chosen ? Theme.text : Theme.muted
                    }
                    Text {
                        x: 42
                        width: parent.width - 48
                        anchors.verticalCenter: parent.verticalCenter
                        elide: Text.ElideRight
                        text: groupRow.modelData.name
                        color: groupRow.modelData.chosen ? Theme.text : Theme.cell
                        font { family: Theme.sans; pixelSize: 14; weight: groupRow.modelData.chosen ? Font.DemiBold : Font.Normal }
                    }
                }
            }
        }
        Rectangle {  // the line between the groups and the rows
            id: divider
            x: groups.x + groups.width + 16
            y: 64
            width: 1
            height: card.height - 64 - 24
            color: Theme.border
        }

        // ---------- the chosen group's rows ----------

        Binding {  // a tour's S06: Sync's page scrolled down to its copies, or its inset to the shared folder
            target: pane
            property: "contentY"
            when: dialog.settings.scrollTo !== "" && syncLoader.item !== null
            value: syncLoader.item !== null && syncLoader.item.places[dialog.settings.scrollTo] !== undefined
                   ? Math.max(0, Math.min(pane.contentHeight - pane.height,
                                          syncLoader.y + syncLoader.item.places[dialog.settings.scrollTo] - 36))
                   : 0
        }

        Flickable {
            id: pane
            objectName: "settingsRows"
            SmoothWheel { }  // R6.13
            x: divider.x + 28
            y: 64
            width: card.width - x - dialog.pad
            height: card.height - y - 24
            contentHeight: rows.height + 24
            enabled: !dialog.settings.genreSheet  // the sheet over it: out of reach
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }
            Column {
                id: rows
                width: pane.width - 12
                Row {
                    spacing: 12
                    height: 44
                    Text {
                        objectName: "groupTitle"
                        anchors.verticalCenter: parent.verticalCenter
                        text: dialog.settings.title
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 18; weight: Font.Bold }
                    }
                    Chip {
                        objectName: "groupPill"
                        anchors.verticalCenter: parent.verticalCenter
                        visible: dialog.settings.pill.label !== ""
                        label: dialog.settings.pill.label || ""
                        tip: dialog.settings.pill.tip || ""
                        tone: dialog.settings.pill.tone || "quiet"
                    }
                }
                Text {  // why the root's settings can't be changed (R1.5.2)
                    objectName: "settingsLocked"
                    width: rows.width
                    visible: dialog.settings.locked !== "" && dialog.settings.pill.tone !== "quiet"
                    wrapMode: Text.WordWrap
                    bottomPadding: 8
                    text: dialog.settings.locked
                    color: Theme.warn
                    font { family: Theme.sans; pixelSize: 14 }
                }
                Text {  // a group of the music folder's, on the first start's window (R13.1)
                    objectName: "settingsWaiting"
                    width: rows.width
                    visible: dialog.settings.waiting !== ""
                    wrapMode: Text.WordWrap
                    topPadding: 13
                    bottomPadding: dialog.settings.rows.length > 0 ? 13 : 0
                    text: dialog.settings.waiting
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 15 }
                    Rectangle {  // the line under it, over General's rows that work (S04)
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: 1
                        color: Theme.border
                        visible: dialog.settings.rows.length > 0
                    }
                }
                Repeater {
                    model: dialog.settings.rows
                    Item {
                        id: row
                        required property var modelData
                        objectName: "row_" + modelData.key
                        readonly property bool below: modelData.kind === "list" || modelData.wide === true
                        readonly property real controlWidth: below ? 0 : control.width + 32
                        width: rows.width
                        height: Math.max(words.height, below ? 0 : control.height) + (below ? listBox.height + 12 : 0) + 26
                        Accessible.role: Accessible.Grouping
                        Accessible.name: modelData.name

                        Column {  // the name, what it does, what is wrong
                            id: words
                            x: row.modelData.indent ? 24 : 0
                            y: 13
                            width: row.width - x - row.controlWidth
                            spacing: 4
                            Row {
                                spacing: 10
                                width: parent.width
                                Text {
                                    id: rowName
                                    width: Math.min(implicitWidth, parent.width - (rowPill.visible ? rowPill.width + 10 : 0)
                                                    - (laterPill.visible ? laterPill.width + 10 : 0))
                                    elide: Text.ElideRight
                                    text: row.modelData.name
                                    color: Theme.text
                                    opacity: row.modelData.enabled ? 1 : 0.6
                                    font { family: Theme.sans; pixelSize: 15; weight: Font.DemiBold }
                                }
                                Chip {  // which file, where the group's rows are in both (R13.9)
                                    id: rowPill
                                    objectName: "pill_" + row.modelData.key
                                    visible: dialog.settings.pill.label === ""
                                    label: visible ? dialog.settings.rowPills[row.modelData.file].label : ""
                                    tip: visible ? dialog.settings.rowPills[row.modelData.file].tip : ""
                                    tone: visible ? dialog.settings.rowPills[row.modelData.file].tone : "quiet"
                                }
                                Chip {  // its effect comes in a later version
                                    id: laterPill
                                    objectName: "later_" + row.modelData.key
                                    visible: row.modelData.later !== ""
                                    label: qsTr("Later")
                                    tip: row.modelData.later
                                    tone: "quiet"
                                }
                            }
                            Text {
                                width: parent.width
                                wrapMode: Text.WordWrap
                                text: row.modelData.about
                                color: Theme.muted
                                font { family: Theme.sans; pixelSize: 13 }
                            }
                            Text {
                                objectName: "example_" + row.modelData.key
                                width: parent.width
                                visible: (row.modelData.example || "") !== "" && row.modelData.error === ""
                                wrapMode: Text.WrapAnywhere
                                text: qsTr("For example: %1").arg(row.modelData.example || "")
                                color: Theme.faint
                                font { family: Theme.mono; pixelSize: 12 }
                            }
                            Text {
                                objectName: "error_" + row.modelData.key
                                width: parent.width
                                visible: row.modelData.error !== ""
                                wrapMode: Text.WordWrap
                                text: row.modelData.error
                                color: Theme.err
                                font { family: Theme.sans; pixelSize: 12 }
                            }
                        }

                        Item {  // the control, on the right
                            id: control
                            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                            visible: !row.below
                            enabled: row.modelData.enabled
                            width: childrenRect.width
                            height: childrenRect.height

                            Rectangle {  // a choice of a few: segments
                                visible: row.modelData.kind === "choice"
                                width: visible ? segments.width + 6 : 0
                                height: visible ? 36 : 0
                                radius: 9
                                color: Theme.bg
                                border.color: Theme.border
                                opacity: control.enabled ? 1 : 0.45
                                Row {
                                    id: segments
                                    x: 3
                                    y: 3
                                    Repeater {
                                        model: row.modelData.kind === "choice" ? row.modelData.options : []
                                        Rectangle {
                                            id: segment
                                            required property var modelData
                                            readonly property bool chosen: modelData.value === row.modelData.value
                                            objectName: "choice_" + row.modelData.key + "_" + modelData.value
                                            width: segmentText.implicitWidth + 24
                                            height: 30
                                            radius: 7
                                            color: chosen ? Theme.raised : (segmentHover.hovered ? Theme.hover : "transparent")
                                            border.color: (Theme.keyboard && activeFocus) ? Theme.accentHi : (chosen ? Theme.borderStrong : "transparent")
                                            activeFocusOnTab: true
                                            Accessible.role: Accessible.RadioButton
                                            Accessible.name: modelData.label
                                            Accessible.checkable: true
                                            Accessible.checked: chosen
                                            Accessible.description: row.modelData.tip || ""
                                            // a row's tip, where it has one (Cymatic sand's: whose it is)
                                            ToolTip.visible: segmentHover.hovered && (row.modelData.tip || "") !== ""
                                            ToolTip.text: row.modelData.tip || ""
                                            ToolTip.delay: 400
                                            function pick() { dialog.focusKey = row.modelData.key; dialog.settings.set(row.modelData.key, segment.modelData.value) }
                                            Keys.onSpacePressed: pick()
                                            HoverHandler { id: segmentHover; cursorShape: Qt.PointingHandCursor }
                                            TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: segment.pick() }
                                            Text {
                                                id: segmentText
                                                anchors.centerIn: parent
                                                text: segment.modelData.label
                                                color: segment.chosen ? Theme.text : Theme.muted
                                                font { family: Theme.sans; pixelSize: 13; weight: segment.chosen ? Font.DemiBold : Font.Normal }
                                            }
                                        }
                                    }
                                }
                            }
                            Switch {
                                id: toggle
                                objectName: "switch_" + row.modelData.key
                                visible: row.modelData.kind === "switch"
                                width: visible ? 40 : 0
                                on: row.modelData.value === true
                                name: row.modelData.name
                                tip: row.modelData.tip || ""
                                onToggled: (on) => { dialog.focusKey = row.modelData.key; dialog.settings.set(row.modelData.key, on) }
                            }
                            Row {  // a number, and its unit
                                visible: row.modelData.kind === "number"
                                width: visible ? implicitWidth : 0
                                height: visible ? implicitHeight : 0
                                spacing: 10
                                Field {
                                    id: number
                                    objectName: "number_" + row.modelData.key
                                    width: 84
                                    name: row.modelData.name
                                    horizontalAlignment: TextInput.AlignRight
                                    text: row.modelData.kind === "number" ? String(row.modelData.value) : ""
                                    inputMethodHints: Qt.ImhFormattedNumbersOnly
                                    onEditingFinished: if (text !== String(row.modelData.value)) {
                                        dialog.focusKey = row.modelData.key
                                        dialog.settings.set(row.modelData.key, Number(text.replace(",", ".")))
                                    }
                                }
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    visible: (row.modelData.unit || "") !== ""
                                    text: row.modelData.unit || ""
                                    color: Theme.muted
                                    font { family: Theme.sans; pixelSize: 13 }
                                }
                            }
                            Field {
                                id: textBox
                                objectName: "text_" + row.modelData.key
                                visible: row.modelData.kind === "text"
                                width: visible ? Math.min(380, row.width * 0.45) : 0
                                name: row.modelData.name
                                mono: row.modelData.mono === true
                                text: row.modelData.kind === "text" ? row.modelData.value : ""
                                placeholderText: row.modelData.placeholder || ""
                                onEditingFinished: if (text !== row.modelData.value) {
                                    dialog.focusKey = row.modelData.key
                                    dialog.settings.set(row.modelData.key, text)
                                }
                            }
                            Row {  // buttons
                                visible: row.modelData.kind === "buttons"
                                width: visible ? implicitWidth : 0
                                height: visible ? implicitHeight : 0
                                spacing: 10
                                Repeater {
                                    model: row.modelData.kind === "buttons" ? row.modelData.actions : []
                                    Button {
                                        required property var modelData
                                        objectName: "action_" + row.modelData.key + "_" + modelData.value
                                        label: modelData.label
                                        onClicked: dialog.settings.act(row.modelData.key, modelData.value, -1, "")
                                    }
                                }
                            }
                            ComboBox {  // a menu: the output device (R7.7)
                                id: menu
                                objectName: "menu_" + row.modelData.key
                                visible: row.modelData.kind === "menu"
                                width: visible ? Math.min(320, row.width * 0.42) : 0
                                height: visible ? 34 : 0
                                model: row.modelData.kind === "menu" ? row.modelData.options : []
                                textRole: "label"
                                valueRole: "value"
                                currentIndex: row.modelData.kind === "menu" ? row.modelData.options.findIndex(o => o.value === row.modelData.value) : -1
                                Accessible.name: row.modelData.name
                                font { family: Theme.sans; pixelSize: 13 }
                                onActivated: (i) => { dialog.focusKey = row.modelData.key; dialog.settings.set(row.modelData.key, row.modelData.options[i].value) }
                                contentItem: Text {
                                    leftPadding: 14
                                    rightPadding: 30
                                    verticalAlignment: Text.AlignVCenter
                                    elide: Text.ElideRight
                                    text: menu.displayText
                                    color: Theme.text
                                    font: menu.font
                                }
                                background: Rectangle {
                                    radius: 10
                                    color: Theme.surface
                                    border.color: (Theme.keyboard && menu.activeFocus) ? Theme.accentHi : Theme.borderStrong
                                }
                            }
                        }

                        Column {  // a list: its items, then Add
                            id: listBox
                            objectName: "list_" + row.modelData.key
                            visible: row.below
                            x: words.x
                            anchors.top: words.bottom
                            anchors.topMargin: 12
                            width: Math.min(row.width - x, 720)
                            height: visible ? implicitHeight : 0
                            spacing: 6
                            enabled: row.modelData.enabled
                            Field {  // a long text, under its words: the Organize layout
                                id: wideBox
                                objectName: "wide_" + row.modelData.key
                                visible: row.modelData.kind === "text"
                                width: listBox.width
                                name: row.modelData.name
                                mono: row.modelData.mono === true
                                text: row.modelData.kind === "text" ? row.modelData.value : ""
                                placeholderText: row.modelData.placeholder || ""
                                onEditingFinished: if (text !== row.modelData.value) {
                                    dialog.focusKey = row.modelData.key
                                    dialog.settings.set(row.modelData.key, text)
                                }
                            }
                            Grid {  // the colour palettes, a card each (R6.2.3)
                                id: cards
                                visible: row.modelData.kind === "palette"
                                columns: width >= 600 ? 6 : width >= 400 ? 4 : 3
                                spacing: 10
                                width: listBox.width
                                function chosenCard() {
                                    const at = row.modelData.options.findIndex(o => o.value === row.modelData.value)
                                    return at < 0 ? null : cardOf.itemAt(at)
                                }
                                Repeater {
                                    id: cardOf
                                    model: row.modelData.kind === "palette" ? row.modelData.options : []
                                    Rectangle {
                                        id: swatch
                                        required property var modelData
                                        readonly property bool chosen: modelData.value === row.modelData.value
                                        readonly property var colours: Theme.dark ? modelData.dark : modelData.light
                                        objectName: "palette_" + modelData.value
                                        width: (cards.width - (cards.columns - 1) * cards.spacing) / cards.columns
                                        height: 70
                                        radius: 10
                                        color: cardHover.hovered ? Theme.hover : Theme.input
                                        border.width: chosen || (Theme.keyboard && activeFocus) ? 2 : 1
                                        border.color: (Theme.keyboard && activeFocus) ? Theme.accentHi : chosen ? Theme.accent
                                                      : cardHover.hovered ? Theme.borderStrong : Theme.border
                                        activeFocusOnTab: true
                                        Accessible.role: Accessible.RadioButton
                                        Accessible.name: modelData.label
                                        Accessible.checkable: true
                                        Accessible.checked: chosen
                                        Accessible.description: modelData.tip
                                        ToolTip.visible: cardHover.hovered
                                        ToolTip.text: modelData.tip
                                        ToolTip.delay: 400
                                        function pick() { dialog.focusKey = row.modelData.key; dialog.settings.set(row.modelData.key, swatch.modelData.value) }
                                        Keys.onSpacePressed: pick()
                                        HoverHandler { id: cardHover; cursorShape: Qt.PointingHandCursor }
                                        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: swatch.pick() }
                                        Item {  // the small waveform
                                            x: 12
                                            y: 8
                                            width: swatch.width - 24
                                            height: 30
                                            Repeater {
                                                model: row.modelData.bars
                                                Rectangle {
                                                    required property int index
                                                    required property real modelData
                                                    // on whole pixels, as the waveform's are, so each is as sharp as the next
                                                    x: Math.round(index * parent.width / row.modelData.bars.length)
                                                    y: 15 - height / 2
                                                    width: 2
                                                    height: 2 * Math.round(modelData * 15)
                                                    radius: 1
                                                    color: index < swatch.colours.length ? swatch.colours[index] : Theme.borderStrong
                                                }
                                            }
                                        }
                                        Text {
                                            x: 12
                                            y: 44
                                            width: swatch.width - x - (swatch.chosen ? 26 : 8)
                                            elide: Text.ElideRight
                                            text: swatch.modelData.label
                                            color: swatch.chosen || cardHover.hovered ? Theme.text : Theme.muted
                                            font { family: Theme.sans; pixelSize: 12; weight: Font.DemiBold }
                                        }
                                        Icon {
                                            visible: swatch.chosen
                                            x: swatch.width - 22
                                            y: 47
                                            name: "check"
                                            size: 12
                                            color: Theme.accentHi
                                        }
                                    }
                                }
                            }
                            Repeater {
                                model: row.modelData.kind === "list" ? row.modelData.items : []
                                Rectangle {
                                    id: item
                                    required property var modelData
                                    required property int index
                                    width: listBox.width
                                    height: 32
                                    radius: 6
                                    color: Theme.surface
                                    border.color: Theme.border
                                    Accessible.role: Accessible.ListItem
                                    Accessible.name: modelData.text
                                    Accessible.description: modelData.tip || ""
                                    ToolTip.visible: itemHover.hovered && (modelData.tip || "") !== ""
                                    ToolTip.text: modelData.tip || ""
                                    ToolTip.delay: 400
                                    HoverHandler { id: itemHover }
                                    Text {
                                        x: 14
                                        width: parent.width - x - tools.width - 18
                                        anchors.verticalCenter: parent.verticalCenter
                                        elide: Text.ElideMiddle
                                        text: item.modelData.text
                                        color: Theme.text
                                        font { family: row.modelData.key === "patterns.user" ? Theme.mono : Theme.sans; pixelSize: 13 }
                                    }
                                    Row {
                                        id: tools
                                        anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter }
                                        spacing: 2
                                        SmallButton {
                                            visible: row.modelData.reorder === true
                                            enabled: item.index > 0
                                            icon: "up"
                                            name: qsTr("Move %1 up").arg(item.modelData.text)
                                            onClicked: { dialog.focusKey = row.modelData.key; dialog.settings.act(row.modelData.key, "up", item.index, "") }
                                        }
                                        SmallButton {
                                            visible: row.modelData.reorder === true
                                            enabled: item.index < row.modelData.items.length - 1
                                            icon: "down"
                                            name: qsTr("Move %1 down").arg(item.modelData.text)
                                            onClicked: { dialog.focusKey = row.modelData.key; dialog.settings.act(row.modelData.key, "down", item.index, "") }
                                        }
                                        SmallButton {
                                            objectName: "remove_" + row.modelData.key + "_" + item.index
                                            icon: "remove"
                                            name: qsTr("Remove %1").arg(item.modelData.text)
                                            onClicked: { dialog.focusKey = row.modelData.key; dialog.settings.act(row.modelData.key, "remove", item.index, "") }
                                        }
                                    }
                                }
                            }
                            Row {
                                visible: row.modelData.kind === "list"
                                spacing: 10
                                Field {
                                    id: addBox
                                    objectName: "add_" + row.modelData.key
                                    width: listBox.width - addButton.width - 10
                                    name: qsTr("Add to %1").arg(row.modelData.name)
                                    mono: row.modelData.key === "patterns.user"
                                    placeholderText: row.modelData.placeholder || ""
                                    onAccepted: addButton.clicked()
                                }
                                Button {
                                    id: addButton
                                    label: row.modelData.add || qsTr("Add")
                                    height: 32
                                    onClicked: { dialog.focusKey = row.modelData.key; dialog.settings.act(row.modelData.key, "add", -1, addBox.text) }
                                }
                            }
                        }
                        Rectangle {  // the line under the row
                            anchors.bottom: parent.bottom
                            width: parent.width
                            height: 1
                            color: Theme.border
                        }
                        Component.onCompleted: {  // the control used keeps the focus as the rows are made again
                            if (dialog.focusKey !== modelData.key)
                                return
                            const used = modelData.kind === "switch" ? toggle : modelData.kind === "number" ? number
                                       : modelData.kind === "text" ? (row.below ? wideBox : textBox)
                                       : modelData.kind === "menu" ? menu
                                       : modelData.kind === "list" ? addBox
                                       : modelData.kind === "palette" ? cards.chosenCard() : null
                            if (used !== null)
                                Qt.callLater(() => used.forceActiveFocus())  // once it is in the scene
                        }
                    }
                }
                Loader {  // Sync's page (R13.12, S06), its own bridge's (musikata.sync)
                    id: syncLoader
                    objectName: "syncPage"
                    active: dialog.settings.opened && dialog.settings.group === "sync"
                            && dialog.settings.waiting === "" && dialog.settings.sync !== null
                    visible: active
                    width: rows.width
                    sourceComponent: SyncPage { width: rows.width; sync: dialog.settings.sync }
                }
                Text {  // what a change can't do, or the group's note
                    objectName: "settingsMessage"
                    width: rows.width
                    visible: dialog.settings.message !== ""
                    topPadding: 12
                    wrapMode: Text.WordWrap
                    text: dialog.settings.message
                    color: Theme.err
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Text {
                    objectName: "settingsNote"
                    width: rows.width
                    visible: dialog.settings.note !== ""
                    topPadding: 18
                    wrapMode: Text.WordWrap
                    text: dialog.settings.note
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
            }
        }

        // ---------- Genre list › Edit list… (R9.6) ----------

        Scrim {  // the dialog behind the sheet, dimmed and out of reach
            objectName: "genreSheet"
            radius: 16
            visible: dialog.settings.genreSheet
            onVisibleChanged: if (visible) {
                genreText.text = dialog.settings.genreText
                sameText.text = dialog.settings.sameText
                genreText.forceActiveFocus()
            }
            Rectangle {
                width: Math.min(parent.width - 120, 560)
                height: parent.height - 120
                anchors.centerIn: parent
                radius: 14
                color: Theme.side
                border.color: Theme.borderStrong
                Accessible.role: Accessible.Dialog
                Accessible.name: qsTr("Genre list")
                Text {
                    id: sheetTitle
                    x: 28
                    y: 24
                    text: qsTr("Genre list")
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 20; weight: Font.Bold }
                }
                Text {
                    id: sheetAbout
                    x: 28
                    anchors.top: sheetTitle.bottom
                    anchors.topMargin: 6
                    width: parent.width - 56
                    wrapMode: Text.WordWrap
                    text: qsTr("One genre a line, suggested while typing a genre.")
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 14 }
                }
                ScrollView {
                    id: genreView
                    x: 28
                    anchors.top: sheetAbout.bottom
                    anchors.topMargin: 14
                    anchors.bottom: sameAbout.top
                    anchors.bottomMargin: 16
                    width: parent.width - 56
                    TextArea {
                        id: genreText
                        objectName: "genreText"
                        color: Theme.text
                        selectionColor: Theme.accentSoft
                        selectedTextColor: Theme.text
                        selectByMouse: true
                        font { family: Theme.sans; pixelSize: 14 }
                        Accessible.name: qsTr("Genre list")
                        background: Rectangle { radius: 8; color: Theme.input; border.color: genreText.activeFocus ? Theme.accent : Theme.border }
                        TabOut { target: genreText }  // Tab goes on to the next control, never typed (R18.2)
                    }
                }
                SmoothWheel { view: genreView.contentItem; over: true }  // R6.13
                Text {  // the genres said to be the same (R9.5), offered for a merge
                    id: sameAbout
                    x: 28
                    anchors.bottom: sameBox.top
                    anchors.bottomMargin: 8
                    width: parent.width - 56
                    wrapMode: Text.WordWrap
                    text: qsTr("Genres that are the same, offered for a merge on the Genres page: a group a line, such as Electronic, Electronica.")
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 13 }
                }
                ScrollView {
                    id: sameBox
                    x: 28
                    height: 96
                    anchors.bottom: sheetButtons.top
                    anchors.bottomMargin: 16
                    width: parent.width - 56
                    TextArea {
                        id: sameText
                        objectName: "sameText"
                        color: Theme.text
                        selectionColor: Theme.accentSoft
                        selectedTextColor: Theme.text
                        selectByMouse: true
                        font { family: Theme.sans; pixelSize: 13 }
                        Accessible.name: qsTr("Genres that are the same")
                        background: Rectangle { radius: 8; color: Theme.input; border.color: sameText.activeFocus ? Theme.accent : Theme.border }
                        TabOut { target: sameText }  // Tab goes on to the next control, never typed (R18.2)
                    }
                }
                SmoothWheel { view: sameBox.contentItem; over: true }  // R6.13
                Row {
                    id: sheetButtons
                    anchors { right: parent.right; rightMargin: 28; bottom: parent.bottom; bottomMargin: 22 }
                    spacing: 10
                    Button { objectName: "genresBuiltIn"; label: qsTr("Use built-in"); tip: qsTr("Save the built-in genre list in place of this one"); onClicked: dialog.settings.resetGenres(sameText.text) }
                    Button { objectName: "genresCancel"; label: qsTr("Cancel"); onClicked: dialog.settings.closeGenres() }
                    Button { objectName: "genresSave"; label: qsTr("Save"); onClicked: dialog.settings.saveGenres(genreText.text, sameText.text) }
                }
            }
        }
    }
}
