import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import MusiKata
import "."

// The Equalizer panel (R19.2), floating over the view above the now-playing bar while the music
// plays: opened from Now Playing's Equalizer button and ⋮ › Equalizer… (R6.6); × or Esc closes it,
// and nothing else: not a click on it, its preset picker included, nor one beside it (#161). Drawn
// as N05-equalizer (parametric) and N06-equalizer-graphic draw it: the on/off switch; the preset
// picker, its pill (one word, R19.4's words in its tooltip) and its menu of presets and actions;
// the Parametric / Graphic switch (R19.6) and the preset's actions (R19.3, R19.7); the graph with
// its numbered handles and the selected band in four columns, or the preamp and ten sliders with
// the curve across them; the level held down under the preamp (R19.1); and Choose by genre with
// Genres…'s table (R19.4). What every part says and does is the bridge's (equalizer.py); the curve
// is one image (curveitem.py). No instructions for the mouse are shown: every handle, slider and
// field takes the keyboard (R18.2), Tab moving between them.
Item {
    id: panel
    required property var eq
    signal closed()                    // the focus goes back to what it was over
    visible: panel.eq.opened
    onVisibleChanged: visible ? card.forceActiveFocus() : panel.closed()

    readonly property bool parametric: panel.eq.kind === "parametric"

    Rectangle {  // the view behind, dimmed; a click there reaches nothing and closes nothing (#161)
        objectName: "equalizerScrim"
        anchors.fill: parent
        color: Theme.scrim
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }
        WheelHandler { }
    }

    // ---------- the parts ----------

    component Switch: Rectangle {  // an on/off switch (N05's)
        id: sw
        property bool on: false
        property string name
        property string tip: ""  // what a click does, where no label beside it says it
        signal toggled(bool on)
        width: 36
        height: 20
        radius: 10
        color: sw.on ? Theme.accent : Theme.borderStrong
        border.color: (Theme.keyboard && sw.activeFocus) ? Theme.accentHi : "transparent"
        activeFocusOnTab: true
        Accessible.role: Accessible.CheckBox
        Accessible.name: sw.name
        Accessible.checkable: true
        Accessible.checked: sw.on
        Keys.onSpacePressed: sw.toggled(!sw.on)
        HoverHandler { id: swHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: sw.toggled(!sw.on) }
        ToolTip.visible: swHover.hovered && sw.tip !== ""
        ToolTip.text: sw.tip
        ToolTip.delay: 400
        Rectangle { x: sw.on ? 18 : 2; y: 2; width: 16; height: 16; radius: 8; color: Theme.text }
    }

    component Button: Rectangle {  // a quiet button of the panel's (N05's Duplicate, Import…)
        id: button
        property string label
        property string icon
        property bool primary: false
        signal clicked()
        width: buttonRow.width + 36
        height: 34
        radius: 10
        color: button.primary ? Theme.primaryB : (buttonHover.hovered ? Theme.hover : Theme.surface)
        border.color: (Theme.keyboard && button.activeFocus) ? Theme.accentHi : (button.primary ? "transparent" : Theme.borderStrong)
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: button.label
        Keys.onSpacePressed: button.clicked()
        Keys.onReturnPressed: button.clicked()
        HoverHandler { id: buttonHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: button.clicked() }
        Row {
            id: buttonRow
            anchors.centerIn: parent
            spacing: 8
            Icon { anchors.verticalCenter: parent.verticalCenter; visible: button.icon !== ""; name: button.icon; size: 15; color: Theme.text }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: button.label
                color: Theme.text
                font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
            }
        }
    }

    component Field: Rectangle {  // a value shown and typed into (N05's "4.00 kHz")
        id: field
        property string value
        property string name
        signal typed(string text)
        width: 80
        height: 28
        radius: 7
        color: Theme.input
        border.color: input.activeFocus ? Theme.accent : Theme.border
        TextInput {
            id: input
            anchors.fill: parent
            anchors.leftMargin: 6
            anchors.rightMargin: 6
            verticalAlignment: TextInput.AlignVCenter
            horizontalAlignment: TextInput.AlignHCenter
            text: field.value
            color: Theme.text
            selectByMouse: true
            selectionColor: Theme.sel
            clip: true
            font { family: Theme.mono; pixelSize: 12 }
            activeFocusOnTab: true
            Accessible.role: Accessible.EditableText
            Accessible.name: field.name
            onActiveFocusChanged: if (activeFocus) selectAll()
            onEditingFinished: {
                field.typed(text)
                text = Qt.binding(() => field.value)
            }
            Keys.onEscapePressed: { text = Qt.binding(() => field.value); card.forceActiveFocus() }
        }
    }

    component Track: Item {  // a horizontal slider's track, its knob and its fill from `zero`
        id: track
        property real at: 0
        property real zero: 0
        property string name
        property string value
        signal moved(real at)
        signal stepped(int direction)
        height: 20
        activeFocusOnTab: true
        Accessible.role: Accessible.Slider
        Accessible.name: track.name
        Accessible.description: track.value
        Keys.onShortcutOverride: (event) => event.accepted = event.key === Qt.Key_Left || event.key === Qt.Key_Right
        Keys.onLeftPressed: track.stepped(-1)
        Keys.onRightPressed: track.stepped(1)
        Keys.onDownPressed: track.stepped(-1)
        Keys.onUpPressed: track.stepped(1)
        Rectangle { y: 8; width: parent.width; height: 4; radius: 2; color: Theme.borderStrong }
        Rectangle {
            x: Math.min(track.zero, track.at) * track.width
            y: 8
            width: Math.max(2, Math.abs(track.at - track.zero) * track.width)
            height: 4
            radius: 2
            color: Theme.accent
        }
        Rectangle {
            visible: track.zero > 0 && track.zero < 1
            x: track.zero * track.width - 0.5
            y: 2
            width: 1
            height: 16
            color: Theme.borderStrong
        }
        Rectangle {
            x: track.at * track.width - 8
            y: 2
            width: 16
            height: 16
            radius: 8
            color: Theme.text
            border.color: (Theme.keyboard && track.activeFocus) ? Theme.accent : "transparent"
            border.width: 2
        }
        MouseArea {
            anchors.fill: parent
            anchors.margins: -6
            preventStealing: true
            onPressed: (mouse) => { track.forceActiveFocus(); track.moved((mouse.x - 6) / track.width) }
            onPositionChanged: (mouse) => { if (pressed) track.moved((mouse.x - 6) / track.width) }
        }
    }

    component Slider: Item {  // N05's slider: its name, its value's field above its right end, its track
        id: slider
        property string label
        property string field          // the bridge's name of what it sets
        property var value: ({})       // {text, at}
        property real zero: 0
        property bool usable: true
        width: 250
        height: 56
        opacity: slider.usable ? 1 : 0.45
        enabled: slider.usable
        Text {
            height: 28
            verticalAlignment: Text.AlignVCenter
            text: slider.label
            color: Theme.muted
            font { family: Theme.sans; pixelSize: 12; weight: Font.DemiBold }
        }
        Field {
            objectName: slider.field + "Field"
            x: slider.width - width
            value: slider.value.text || ""
            name: slider.label
            onTyped: (text) => panel.eq.setField(slider.field, text)
        }
        Track {
            objectName: slider.field + "Slider"
            x: 8
            y: 36
            width: slider.width - 16
            at: slider.value.at || 0
            zero: slider.zero
            name: slider.label
            value: slider.value.text || ""
            onMoved: (at) => panel.eq.setFraction(slider.field, at)
            onStepped: (direction) => panel.eq.step(slider.field, direction)
        }
    }

    // ---------- the card ----------

    Flickable {  // the card, scrolled when the window is too short for it (a large text size, R18.3)
        id: cardArea
        objectName: "equalizerArea"
        SmoothWheel { }  // R6.13
        x: Math.round((parent.width - width) / 2)
        y: Math.min(56, Math.max(8, parent.height - card.height - 16))
        width: card.width
        height: Math.min(card.height, parent.height - y - 8)
        contentWidth: card.width
        contentHeight: card.height
        interactive: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        ScrollBar.vertical: ScrollBar { }
        FocusScope {
            id: card
            objectName: "equalizerPanel"
            width: 820
            height: panel.parametric ? 568 : 476
            Accessible.role: Accessible.Dialog
            Accessible.name: qsTr("Equalizer")
            Keys.onEscapePressed: panel.eq.close()
            // Space and Enter act on the panel's control that has the focus, not the window's
            // play and pause (R18.2)
            Keys.onShortcutOverride: (event) => event.accepted = [Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter].indexOf(event.key) >= 0

            Rectangle {
                anchors.fill: parent
                radius: 16
                color: Theme.surface
                border.color: Theme.borderStrong
                TapHandler { }  // a click on it stays in it
            }
            Text {
                id: title
                x: 28
                y: 17
                text: qsTr("Equalizer")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 18; weight: Font.Bold }
            }
            Switch {
                objectName: "equalizerOn"
                x: 140
                y: 24
                on: panel.eq.on
                name: qsTr("Equalizer on")
                tip: panel.eq.on ? qsTr("Turn the equalizer off") : qsTr("Turn the equalizer on")
                onToggled: (on) => panel.eq.setOn(on)
            }
            Rectangle {  // ×
                objectName: "closeEqualizer"
                x: parent.width - 28 - 22
                y: 19
                width: 28
                height: 28
                radius: 8
                color: closeHover.hovered ? Theme.hover : "transparent"
                border.color: (Theme.keyboard && activeFocus) ? Theme.accentHi : "transparent"
                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Close the equalizer")
                Keys.onSpacePressed: panel.eq.close()
                HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
                ToolTip.visible: closeHover.hovered
                ToolTip.text: Theme.keyed(qsTr("Close"), "close")
                ToolTip.delay: 400
                TapHandler { onTapped: panel.eq.close() }
                Icon { anchors.centerIn: parent; name: "close"; size: 14; color: Theme.muted }
            }

            // ---------- the preset, its kind and its actions ----------

            Rectangle {
                id: picker
                objectName: "presetPicker"
                x: 28
                y: 62
                width: 262
                height: 34
                radius: 10
                color: presetMenu.visible ? Theme.accentSoft : (pickerHover.hovered ? Theme.hover : Theme.input)
                border.color: presetMenu.visible || (Theme.keyboard && picker.activeFocus) ? Theme.accent : Theme.border
                activeFocusOnTab: true
                Accessible.role: Accessible.ComboBox
                Accessible.name: qsTr("Preset: %1").arg(panel.eq.name)
                Accessible.description: panel.eq.pillTip
                Keys.onSpacePressed: presetMenu.popup(picker, 0, picker.height + 6)
                HoverHandler { id: pickerHover; cursorShape: Qt.PointingHandCursor }
                ToolTip.visible: pickerHover.hovered
                ToolTip.text: qsTr("Choose a preset")
                ToolTip.delay: 400
                TapHandler { onTapped: presetMenu.popup(picker, 0, picker.height + 6) }
                Icon { x: 12; anchors.verticalCenter: parent.verticalCenter; name: "eq"; size: 15; color: Theme.accentHi }
                Text {
                    id: presetName
                    objectName: "presetName"
                    x: 38
                    width: Math.min(implicitWidth, picker.width - 38 - 34 - (pill.visible ? pill.width + 8 : 0))
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: panel.eq.name
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
                }
                Chip {  // why it plays: one word, R19.4's words in its tooltip
                    id: pill
                    objectName: "presetPill"
                    x: presetName.x + presetName.width + 8
                    anchors.verticalCenter: parent.verticalCenter
                    visible: panel.eq.pill !== ""
                    label: panel.eq.pill
                    tip: panel.eq.pillTip
                    tone: "accent"
                    height: 22
                }
                Icon { x: parent.width - 26; anchors.verticalCenter: parent.verticalCenter; name: "chevDown"; size: 14; color: Theme.muted }
            }
            RaisedMenu {
                id: presetMenu
                objectName: "presetMenu"
                width: Math.max(picker.width, presetMenu.widest + presetMenu.leftPadding + presetMenu.rightPadding)
                Repeater {
                    model: panel.eq.presets
                    RaisedItem {
                        required property var modelData
                        text: modelData.name
                        mark: modelData.checked ? "check" : ""
                        Accessible.checkable: true
                        Accessible.checked: modelData.checked
                        onTriggered: panel.eq.choose(modelData.name)
                    }
                }
                RaisedSeparator { }
                Repeater {
                    model: panel.eq.menuActions
                    RaisedItem {
                        required property var modelData
                        text: modelData.label
                        onTriggered: panel.act(modelData.id)
                    }
                }
            }
            Rectangle {  // Parametric / Graphic (R19.6)
                id: kinds
                objectName: "kindSwitch"
                x: 28 + 274
                y: 62
                width: kindRow.width + 6
                height: 34
                radius: 9
                color: Theme.input
                border.color: Theme.border
                Row {
                    id: kindRow
                    x: 3
                    y: 3
                    Repeater {
                        model: [{"kind": "parametric", "name": qsTr("Parametric")}, {"kind": "graphic", "name": qsTr("Graphic")}]
                        Rectangle {
                            required property var modelData
                            objectName: "kind_" + modelData.kind
                            readonly property bool chosen: panel.eq.kind === modelData.kind
                            width: kindText.implicitWidth + 24
                            height: 28
                            radius: 7
                            color: chosen ? Theme.hover : "transparent"
                            border.color: (Theme.keyboard && activeFocus) ? Theme.accentHi : "transparent"
                            activeFocusOnTab: true
                            Accessible.role: Accessible.RadioButton
                            Accessible.name: modelData.name
                            Accessible.checkable: true
                            Accessible.checked: chosen
                            Keys.onSpacePressed: panel.eq.setKind(modelData.kind)
                            HoverHandler { cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: panel.eq.setKind(modelData.kind) }
                            Text {
                                id: kindText
                                anchors.centerIn: parent
                                text: modelData.name
                                color: parent.chosen ? Theme.text : Theme.muted
                                font { family: Theme.sans; pixelSize: 12; weight: Font.DemiBold }
                            }
                        }
                    }
                }
            }
            Row {  // the preset's actions (R19.3, R19.7)
                objectName: "presetActions"
                x: parent.width - 28 - width
                y: 62
                spacing: 6
                Repeater {
                    model: panel.eq.actions
                    Button {
                        required property var modelData
                        objectName: "action_" + modelData.id
                        label: modelData.label
                        onClicked: panel.act(modelData.id)
                    }
                }
            }

            // ---------- Parametric (N05) ----------

            Item {
                id: params
                objectName: "parametricView"
                anchors.fill: parent
                visible: panel.parametric

                Repeater {  // the dB down the graph's left
                    model: panel.eq.gridDb
                    Text {
                        required property var modelData
                        x: 22
                        y: graph.y + graph.height / 2 - modelData.level * (graph.height / 2 - 12) - 9
                        width: 40
                        height: 18
                        horizontalAlignment: Text.AlignRight
                        verticalAlignment: Text.AlignVCenter
                        text: modelData.text
                        color: Theme.faint
                        font { family: Theme.mono; pixelSize: 11 }
                    }
                }
                Repeater {  // and the frequencies under it
                    model: panel.eq.gridFreqs
                    Text {
                        required property var modelData
                        x: graph.x + 10 + modelData.at * (graph.width - 20) - 24
                        y: graph.y + graph.height + 4
                        width: 48
                        horizontalAlignment: Text.AlignHCenter
                        text: modelData.text
                        color: Theme.faint
                        font { family: Theme.mono; pixelSize: 11 }
                    }
                }
                Rectangle {
                    id: graph
                    objectName: "graph"
                    x: 68
                    y: 112
                    width: 724
                    height: 200
                    radius: 10
                    color: Theme.input
                    border.color: Theme.border
                    Accessible.role: Accessible.Graphic
                    Accessible.name: qsTr("The equalizer's response, from 20 Hz to 20 kHz")
                    Repeater {
                        model: panel.eq.gridDb
                        Rectangle {
                            required property var modelData
                            x: 1
                            y: graph.height / 2 - modelData.level * (graph.height / 2 - 12)
                            width: graph.width - 2
                            height: 1
                            color: modelData.level === 0 ? Theme.borderStrong : Theme.border
                        }
                    }
                    Repeater {
                        model: panel.eq.gridFreqs
                        Rectangle {
                            required property var modelData
                            visible: modelData.at > 0 && modelData.at < 1
                            x: 10 + modelData.at * (graph.width - 20)
                            y: 1
                            width: 1
                            height: graph.height - 2
                            color: Theme.border
                        }
                    }
                    HoverHandler { id: graphHover }
                    ToolTip.visible: graphHover.hovered && graphHover.point.pressedButtons === Qt.NoButton  // not while a band is dragged
                    ToolTip.text: qsTr("Double-click to add a band")
                    ToolTip.delay: 400
                    MouseArea {  // a double-click where there's no handle adds a bell there (R19.2)
                        anchors.fill: parent
                        onDoubleClicked: (mouse) => panel.eq.addBand((mouse.x - 10) / (graph.width - 20),
                                                                     (graph.height / 2 - mouse.y) / (graph.height / 2 - 12))
                    }
                    EqCurve {
                        objectName: "curve"
                        anchors.fill: parent
                        values: panel.eq.curve
                        own: panel.eq.own
                        compare: panel.eq.compare
                        padX: 10
                        padY: 12
                        span: 12
                        lineFrom: Theme.cyan
                        lineMid: Theme.accent
                        lineTo: Theme.pink
                        accent: Theme.accent
                        ownColour: Qt.rgba(Theme.accentHi.r, Theme.accentHi.g, Theme.accentHi.b, 0.55)
                        compareColour: Theme.text
                    }
                    Repeater {  // the bands' handles, numbered (R19.2): by count, so a drag keeps its handle
                        model: panel.eq.handles.length
                        Item {
                            id: handle
                            required property int index
                            readonly property var band: panel.eq.handles[index] || ({})
                            readonly property bool chosen: band.selected === true
                            objectName: "handle" + (index + 1)
                            x: 10 + (band.at || 0) * (graph.width - 20) - 15
                            y: graph.height / 2 - (band.level || 0) * (graph.height / 2 - 12) - 15
                            width: 30
                            height: 30
                            z: chosen ? 2 : 1
                            activeFocusOnTab: true
                            Accessible.role: Accessible.Slider
                            Accessible.name: band.name || ""
                            onActiveFocusChanged: if (activeFocus) panel.eq.select(index)
                            Keys.onShortcutOverride: (event) => event.accepted = [Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_Delete, Qt.Key_Backspace, Qt.Key_Home, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Insert].indexOf(event.key) >= 0
                            Keys.onPressed: (event) => {
                                const keys = {}
                                keys[Qt.Key_Left] = "left"; keys[Qt.Key_Right] = "right"; keys[Qt.Key_Up] = "up"
                                keys[Qt.Key_Down] = "down"; keys[Qt.Key_PageUp] = "pageUp"; keys[Qt.Key_PageDown] = "pageDown"
                                keys[Qt.Key_Home] = "home"; keys[Qt.Key_Delete] = "delete"; keys[Qt.Key_Backspace] = "delete"
                                keys[Qt.Key_Insert] = "insert"
                                if (keys[event.key] !== undefined) {
                                    panel.eq.nudge(index, keys[event.key])
                                    event.accepted = true
                                }
                            }
                            Rectangle {  // the selected one's halo
                                anchors.fill: parent
                                radius: 15
                                visible: handle.chosen
                                color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.25)
                            }
                            Rectangle {
                                x: 5
                                y: 5
                                width: 20
                                height: 20
                                radius: 10
                                color: handle.chosen ? Theme.accent : Theme.surface
                                border.color: (Theme.keyboard && handle.activeFocus) ? Theme.text : (handle.chosen ? Theme.accentHi : Theme.text)
                                border.width: (Theme.keyboard && handle.activeFocus) ? 2.4 : 1.6
                                Text {
                                    anchors.centerIn: parent
                                    text: handle.index + 1
                                    color: Theme.text
                                    font { family: Theme.sans; pixelSize: 11; weight: Font.Bold }
                                }
                            }
                            MouseArea {
                                anchors.fill: parent
                                preventStealing: true
                                cursorShape: Qt.SizeAllCursor
                                onPressed: { handle.forceActiveFocus(); panel.eq.select(handle.index) }
                                onPositionChanged: (mouse) => {
                                    if (!pressed)
                                        return
                                    const p = mapToItem(graph, mouse.x, mouse.y)
                                    panel.eq.dragBand(handle.index, (p.x - 10) / (graph.width - 20),
                                                      (graph.height / 2 - p.y) / (graph.height / 2 - 12))
                                }
                                onDoubleClicked: panel.eq.resetGain(handle.index)
                                onWheel: (wheel) => panel.eq.wheelBand(handle.index, wheel.angleDelta.y / 120)
                            }
                        }
                    }
                }

                // under the graph, four columns (R19.2): the handle and its delete button; its type;
                // frequency and preamp; gain and Q
                Item {
                    id: bandRow
                    objectName: "bandRow"
                    x: graph.x
                    y: graph.y + graph.height + 34
                    width: card.width - 28 - x
                    height: 136
                    visible: panel.eq.converting === ""
                    Rectangle {
                        objectName: "bandNumber"
                        width: 32
                        height: 32
                        radius: 16
                        color: Theme.accent
                        border.color: Theme.accentHi
                        border.width: 1.6
                        Accessible.role: Accessible.StaticText
                        Accessible.name: qsTr("Band %1").arg(panel.eq.band.number || "")
                        Text {
                            anchors.centerIn: parent
                            text: panel.eq.band.number || ""
                            color: Theme.text
                            font { family: Theme.sans; pixelSize: 13; weight: Font.Bold }
                        }
                    }
                    Rectangle {
                        objectName: "deleteBand"
                        y: bandRow.height - 32
                        width: 32
                        height: 32
                        radius: 8
                        color: deleteHover.hovered ? Theme.hover : Theme.surface
                        border.color: (Theme.keyboard && activeFocus) ? Theme.accentHi : Theme.borderStrong
                        opacity: panel.eq.canRemove ? 1 : 0.45
                        activeFocusOnTab: panel.eq.canRemove
                        Accessible.role: Accessible.Button
                        Accessible.name: qsTr("Delete band %1").arg(panel.eq.band.number || "")
                        Keys.onSpacePressed: panel.eq.removeBand(panel.eq.selected)
                        HoverHandler { id: deleteHover; cursorShape: panel.eq.canRemove ? Qt.PointingHandCursor : Qt.ArrowCursor }
                        ToolTip.visible: deleteHover.hovered
                        ToolTip.text: qsTr("Delete band %1").arg(panel.eq.band.number || "")
                        ToolTip.delay: 400
                        TapHandler { enabled: panel.eq.canRemove; onTapped: panel.eq.removeBand(panel.eq.selected) }
                        Icon { anchors.centerIn: parent; name: "trash"; size: 15; color: Theme.muted }
                    }
                    Rectangle {  // its type, a vertical segmented control
                        objectName: "bandTypes"
                        x: 48
                        width: 120
                        height: bandRow.height
                        radius: 9
                        color: Theme.input
                        border.color: Theme.border
                        Column {
                            x: 3
                            y: 3
                            Repeater {
                                model: panel.eq.types
                                Rectangle {
                                    required property var modelData
                                    objectName: "type_" + modelData.type
                                    width: 114
                                    height: 26
                                    radius: 7
                                    color: modelData.checked ? Theme.hover : "transparent"
                                    border.color: (Theme.keyboard && activeFocus) ? Theme.accentHi : "transparent"
                                    activeFocusOnTab: true
                                    Accessible.role: Accessible.RadioButton
                                    Accessible.name: modelData.name
                                    Accessible.checkable: true
                                    Accessible.checked: modelData.checked
                                    Keys.onSpacePressed: panel.eq.setType(modelData.type)
                                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                                    TapHandler { onTapped: panel.eq.setType(modelData.type) }
                                    Text {
                                        x: 11
                                        width: parent.width - 16
                                        height: parent.height
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                        text: modelData.name
                                        color: modelData.checked ? Theme.text : Theme.muted
                                        font { family: Theme.sans; pixelSize: 12; weight: Font.DemiBold }
                                    }
                                }
                            }
                        }
                    }
                    Slider {
                        x: 196
                        width: (bandRow.width - 196 - 28) / 2
                        label: qsTr("Frequency")
                        field: "freq"
                        value: panel.eq.band.freq || ({})
                    }
                    Slider {
                        x: 196
                        y: 74
                        width: (bandRow.width - 196 - 28) / 2
                        label: qsTr("Preamp")
                        field: "preamp"
                        value: panel.eq.preamp
                        zero: 0.5
                    }
                    Slider {
                        x: 196 + width + 28
                        width: (bandRow.width - 196 - 28) / 2
                        label: qsTr("Gain")
                        field: "gain"
                        value: panel.eq.band.gain || ({})
                        zero: 0.5
                        usable: panel.eq.band.hasGain === true
                    }
                    Slider {
                        x: 196 + width + 28
                        y: 74
                        width: (bandRow.width - 196 - 28) / 2
                        label: qsTr("Q")
                        field: "q"
                        value: panel.eq.band.q || ({})
                    }
                    Text {  // the level held down (R19.1), under the preamp
                        objectName: "clippingLine"
                        x: 196
                        y: 132
                        width: bandRow.width - 196
                        elide: Text.ElideRight
                        visible: text !== ""
                        text: panel.eq.clipping
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 12 }
                    }
                }
                Item {  // parametric to graphic, asked first (R19.6): both curves on the graph
                    objectName: "kindQuestion"
                    x: graph.x
                    y: graph.y + graph.height + 34
                    width: graph.width
                    height: 136
                    visible: panel.eq.converting !== ""
                    Text {
                        objectName: "closeness"
                        width: parent.width
                        wrapMode: Text.WordWrap
                        text: panel.eq.converting
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
                    }
                    Text {
                        y: 26
                        width: parent.width
                        wrapMode: Text.WordWrap
                        text: qsTr("The dashed line is what the ten sliders would play.")
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 12 }
                    }
                    Row {
                        y: 62
                        spacing: 8
                        Button { objectName: "cancelKind"; label: qsTr("Cancel"); onClicked: panel.eq.confirmKind(false) }
                        Button { objectName: "confirmKind"; label: qsTr("Make graphic"); primary: true; onClicked: panel.eq.confirmKind(true) }
                    }
                }
            }

            // ---------- Graphic (N06) ----------

            Item {
                id: sliders
                objectName: "graphicView"
                anchors.fill: parent
                visible: !panel.parametric
                readonly property real trackTop: 146
                readonly property real trackBottom: 338
                function yOf(db) { return (sliders.trackTop + sliders.trackBottom) / 2 - db / 12 * (sliders.trackBottom - sliders.trackTop) / 2 }
                function xOf(i) { return 160 + i * ((card.width - 56 - 150) / 9) }

                Repeater {
                    model: [{"db": 12, "text": "+12"}, {"db": 0, "text": qsTr("0 dB")}, {"db": -12, "text": "−12"}]
                    Text {
                        required property var modelData
                        x: 24
                        y: sliders.yOf(modelData.db) - 9
                        width: 40
                        height: 18
                        verticalAlignment: Text.AlignVCenter
                        text: modelData.text
                        color: Theme.faint
                        font { family: Theme.mono; pixelSize: 11 }
                    }
                }
                Rectangle { x: 120; y: sliders.trackTop - 10; width: 1; height: sliders.trackBottom - sliders.trackTop + 44; color: Theme.border }

                component VSlider: Item {  // a slider up and down, its value above it and its name under
                    id: vs
                    property real at: 0.5
                    property string label
                    property string value
                    property string name
                    signal moved(real at)
                    signal stepped(int direction)
                    signal reset()
                    signal typed(string text)
                    x: -30
                    y: sliders.trackTop - 32
                    width: 60
                    height: sliders.trackBottom - sliders.trackTop + 66
                    Accessible.ignored: false
                    TextInput {  // its value, typed into
                        id: vsValue
                        width: 60
                        height: 18
                        horizontalAlignment: TextInput.AlignHCenter
                        text: vs.value
                        color: vsKnob.activeFocus || activeFocus ? Theme.accentHi : Theme.faint
                        selectByMouse: true
                        selectionColor: Theme.sel
                        font { family: Theme.mono; pixelSize: 11; weight: Font.DemiBold }
                        activeFocusOnTab: true
                        Accessible.role: Accessible.EditableText
                        Accessible.name: qsTr("%1 gain").arg(vs.name)
                        onActiveFocusChanged: if (activeFocus) selectAll()
                        onEditingFinished: { vs.typed(text); text = Qt.binding(() => vs.value) }
                        Keys.onEscapePressed: { text = Qt.binding(() => vs.value); card.forceActiveFocus() }
                    }
                    Item {
                        id: vsKnob
                        y: 32
                        width: 60
                        height: sliders.trackBottom - sliders.trackTop
                        activeFocusOnTab: true
                        Accessible.role: Accessible.Slider
                        Accessible.name: vs.name
                        Accessible.description: vs.value
                        Keys.onShortcutOverride: (event) => event.accepted = [Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right, Qt.Key_Home].indexOf(event.key) >= 0
                        Keys.onUpPressed: vs.stepped(1)
                        Keys.onRightPressed: vs.stepped(1)
                        Keys.onDownPressed: vs.stepped(-1)
                        Keys.onLeftPressed: vs.stepped(-1)
                        Keys.onPressed: (event) => { if (event.key === Qt.Key_Home) { vs.reset(); event.accepted = true } }
                        Rectangle { x: 28; width: 4; height: parent.height; radius: 2; color: Theme.borderStrong }
                        Rectangle {
                            x: 28
                            y: Math.min(0.5, 1 - vs.at) * parent.height
                            width: 4
                            height: Math.max(2, Math.abs(vs.at - 0.5) * parent.height)
                            radius: 2
                            color: Theme.accent
                        }
                        Rectangle {
                            x: 21
                            y: (1 - vs.at) * parent.height - 9
                            width: 18
                            height: 18
                            radius: 9
                            color: Theme.text
                            border.color: (Theme.keyboard && vsKnob.activeFocus) ? Theme.accentHi : "transparent"
                            border.width: 2
                        }
                        MouseArea {
                            anchors.fill: parent
                            anchors.topMargin: -9
                            anchors.bottomMargin: -9
                            preventStealing: true
                            onPressed: (mouse) => { vsKnob.forceActiveFocus(); vs.moved(1 - (mouse.y - 9) / vsKnob.height) }
                            onPositionChanged: (mouse) => { if (pressed) vs.moved(1 - (mouse.y - 9) / vsKnob.height) }
                            onDoubleClicked: vs.reset()
                        }
                    }
                    Text {
                        y: 32 + sliders.trackBottom - sliders.trackTop + 12
                        width: 60
                        horizontalAlignment: Text.AlignHCenter
                        text: vs.label
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 12; weight: Font.DemiBold }
                    }
                }

                Item {  // the preamp
                    x: 88
                    VSlider {
                        objectName: "preampSlider"
                        label: qsTr("Preamp")
                        name: qsTr("Preamp")
                        at: panel.eq.preamp.at || 0.5
                        value: (panel.eq.preamp.text || "").replace(" dB", "")
                        onMoved: (at) => panel.eq.setFraction("preamp", at)
                        onStepped: (direction) => panel.eq.step("preamp", direction)
                        onReset: panel.eq.setField("preamp", "0")
                        onTyped: (text) => panel.eq.setField("preamp", text)
                    }
                }
                EqCurve {  // the curve the ten make, across them
                    objectName: "graphicCurve"
                    x: sliders.xOf(0)
                    y: sliders.trackTop
                    width: sliders.xOf(9) - sliders.xOf(0)
                    height: sliders.trackBottom - sliders.trackTop
                    values: panel.parametric ? [] : panel.eq.curve
                    span: 12
                    lineFrom: Theme.cyan
                    lineMid: Theme.accent
                    lineTo: Theme.pink
                    accent: Theme.accent
                }
                Repeater {
                    model: 10
                    Item {
                        required property int index
                        readonly property var slider: panel.eq.sliders[index] || ({})
                        x: sliders.xOf(index)
                        z: 1
                        VSlider {
                            objectName: "slider" + (parent.index + 1)
                            label: parent.slider.label || ""
                            name: parent.slider.name || ""
                            at: parent.slider.at === undefined ? 0.5 : parent.slider.at
                            value: parent.slider.text || ""
                            onMoved: (at) => panel.eq.setSlider(parent.index, at)
                            onStepped: (direction) => panel.eq.stepSlider(parent.index, direction)
                            onReset: panel.eq.resetSlider(parent.index)
                            onTyped: (text) => panel.eq.setSliderText(parent.index, text)
                        }
                    }
                }
                Text {
                    x: sliders.xOf(0) - 30
                    y: sliders.trackBottom + 28
                    width: 60
                    horizontalAlignment: Text.AlignHCenter
                    text: qsTr("Hz")
                    color: Theme.faint
                    font { family: Theme.sans; pixelSize: 11 }
                }
                Text {  // the level held down (R19.1), under the preamp
                    objectName: "graphicClippingLine"
                    x: 28
                    y: sliders.trackBottom + 52
                    width: card.width - 56
                    elide: Text.ElideRight
                    visible: text !== ""
                    text: panel.eq.clipping
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12 }
                }
            }

            // ---------- Choose by genre (R19.4) ----------

            Rectangle { y: card.height - 66; width: card.width; height: 1; color: Theme.border }
            Switch {
                objectName: "byGenre"
                x: 28
                y: card.height - 48
                on: panel.eq.byGenre
                name: qsTr("Choose by genre")
                onToggled: (on) => panel.eq.setByGenre(on)
            }
            Text {
                id: byGenreLabel
                x: 74
                y: card.height - 56
                height: 36
                verticalAlignment: Text.AlignVCenter
                text: qsTr("Choose by genre")
                color: Theme.text
                font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
            }
            Text {
                objectName: "whyLine"
                x: byGenreLabel.x + byGenreLabel.width + 12
                y: card.height - 56
                width: genresButton.x - x - 16
                height: 36
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight
                text: panel.eq.why
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 12 }
            }
            Button {
                id: genresButton
                objectName: "genresButton"
                x: card.width - 28 - 120
                y: card.height - 56
                width: 120
                icon: "genre"
                label: qsTr("Genres…")
                onClicked: panel.eq.openGenres()
            }

            // ---------- after an import or an export (R19.7) ----------

            Rectangle {
                objectName: "equalizerMessage"
                x: 28
                y: 108
                z: 5
                width: card.width - 56
                height: messageColumn.height + 20
                radius: 10
                visible: panel.eq.message !== ""
                color: Theme.raised
                border.color: Theme.borderStrong
                Accessible.role: Accessible.AlertMessage
                Accessible.name: panel.eq.message
                Column {
                    id: messageColumn
                    x: 14
                    y: 10
                    width: parent.width - 60
                    spacing: 4
                    Text {
                        width: parent.width
                        wrapMode: Text.WordWrap
                        text: panel.eq.message
                        color: Theme.text
                        font { family: Theme.sans; pixelSize: 13; weight: Font.DemiBold }
                    }
                    Repeater {
                        model: panel.eq.details.slice(0, 6)
                        Text {
                            required property var modelData
                            width: parent.width
                            elide: Text.ElideRight
                            text: modelData
                            color: Theme.muted
                            font { family: Theme.mono; pixelSize: 11 }
                        }
                    }
                    Text {
                        visible: panel.eq.details.length > 6
                        text: qsTr("and %1 more").arg(panel.eq.details.length - 6)
                        color: Theme.muted
                        font { family: Theme.sans; pixelSize: 11 }
                    }
                }
                Rectangle {
                    objectName: "dismissMessage"
                    x: parent.width - 36
                    y: 8
                    width: 28
                    height: 28
                    radius: 8
                    color: dismissHover.hovered ? Theme.hover : "transparent"
                    border.color: (Theme.keyboard && activeFocus) ? Theme.accentHi : "transparent"
                    activeFocusOnTab: true
                    Accessible.role: Accessible.Button
                    Accessible.name: qsTr("Dismiss")
                    Keys.onSpacePressed: panel.eq.dismiss()
                    HoverHandler { id: dismissHover; cursorShape: Qt.PointingHandCursor }
                    ToolTip.visible: dismissHover.hovered
                    ToolTip.text: qsTr("Dismiss")
                    ToolTip.delay: 400
                    TapHandler { onTapped: panel.eq.dismiss() }
                    Icon { anchors.centerIn: parent; name: "close"; size: 12; color: Theme.muted }
                }
            }

            // ---------- Genres… (R19.4) ----------

            FocusScope {
                id: genreSheet
                objectName: "genreSheet"
                x: 0
                y: 104
                z: 6
                width: card.width
                height: card.height - 104 - 70
                visible: panel.eq.genresOpen
                onVisibleChanged: if (visible) doneGenres.forceActiveFocus()
                Keys.onEscapePressed: panel.eq.closeGenres()
                Rectangle { anchors.fill: parent; color: Theme.surface; TapHandler { } }
                Text {
                    x: 28
                    y: 8
                    width: parent.width - 56
                    text: qsTr("Songs of these genres play with their preset while Choose by genre is on")
                    elide: Text.ElideRight
                    color: Theme.muted
                    font { family: Theme.sans; pixelSize: 12 }
                }
                ListView {
                    id: genreList
                    objectName: "genreTable"
                    SmoothWheel { }  // R6.13
                    x: 28
                    y: 34
                    width: parent.width - 56
                    height: parent.height - y - 50
                    clip: true
                    model: panel.eq.genres.length
                    boundsBehavior: Flickable.StopAtBounds
                    delegate: Item {
                        id: genreRow
                        required property int index
                        readonly property var row: panel.eq.genres[index] || ({})
                        width: genreList.width
                        height: 40
                        Text {
                            width: 220
                            height: parent.height
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                            text: genreRow.row.genre || ""
                            color: Theme.text
                            font { family: Theme.sans; pixelSize: 13 }
                        }
                        Button {
                            id: rowPreset
                            objectName: "genrePreset"
                            x: 236
                            y: 3
                            width: 240
                            icon: "eq"
                            label: genreRow.row.preset || ""
                            onClicked: rowMenu.popup(rowPreset, 0, rowPreset.height + 4)
                        }
                        Button {
                            objectName: "removeGenre"
                            x: 488
                            y: 3
                            width: 34
                            icon: "close"
                            label: ""
                            Accessible.name: qsTr("Take %1 off the table").arg(genreRow.row.genre || "")
                            onClicked: panel.eq.removeGenre(genreRow.row.genre)
                        }
                        RaisedMenu {
                            id: rowMenu
                            Repeater {
                                model: panel.eq.presets
                                RaisedItem {
                                    required property var modelData
                                    text: modelData.name
                                    onTriggered: panel.eq.setGenrePreset(genreRow.row.genre, modelData.name)
                                }
                            }
                        }
                    }
                }
                Row {
                    x: 28
                    y: parent.height - 42
                    spacing: 8
                    Button {
                        id: addGenre
                        objectName: "addGenre"
                        icon: "plus"
                        label: qsTr("Add genre…")
                        onClicked: addMenu.popup(addGenre, 0, -addMenu.height - 4)
                    }
                }
                Button {
                    id: doneGenres
                    objectName: "doneGenres"
                    x: parent.width - 28 - width
                    y: parent.height - 42
                    label: qsTr("Done")
                    onClicked: panel.eq.closeGenres()
                }
                RaisedMenu {
                    id: addMenu
                    height: Math.min(implicitHeight, 300)
                    Repeater {
                        model: panel.eq.genreChoices
                        RaisedItem {
                            required property var modelData
                            text: modelData
                            onTriggered: panel.eq.addGenre(modelData)
                        }
                    }
                }
            }

            // ---------- Save as new… and Rename… (R19.3) ----------

            Rectangle {
                objectName: "nameSheetScrim"
                anchors.fill: parent
                z: 7
                radius: 16
                visible: panel.eq.sheet.what !== undefined
                color: Qt.rgba(Theme.bg.r, Theme.bg.g, Theme.bg.b, 0.6)
                TapHandler { }
            }
            FocusScope {
                id: nameSheet
                objectName: "nameSheet"
                z: 8
                width: 400
                height: 176
                anchors.centerIn: parent
                visible: panel.eq.sheet.what !== undefined
                onVisibleChanged: if (visible) nameInput.forceActiveFocus()
                Keys.onEscapePressed: panel.eq.cancelName()
                Accessible.role: Accessible.Dialog
                Accessible.name: panel.eq.sheet.title || ""
                Rectangle { anchors.fill: parent; radius: 14; color: Theme.side; border.color: Theme.borderStrong }
                Text {
                    x: 24
                    y: 20
                    width: parent.width - 48
                    elide: Text.ElideRight
                    text: panel.eq.sheet.title || ""
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 16; weight: Font.Bold }
                }
                Rectangle {
                    x: 24
                    y: 54
                    width: parent.width - 48
                    height: 34
                    radius: 8
                    color: Theme.input
                    border.color: nameInput.activeFocus ? Theme.accent : Theme.border
                    TextInput {
                        id: nameInput
                        objectName: "nameInput"
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        verticalAlignment: TextInput.AlignVCenter
                        clip: true
                        text: panel.eq.sheet.name || ""
                        color: Theme.text
                        selectByMouse: true
                        selectionColor: Theme.sel
                        font { family: Theme.sans; pixelSize: 13 }
                        Accessible.role: Accessible.EditableText
                        Accessible.name: qsTr("Name")
                        onActiveFocusChanged: if (activeFocus) selectAll()
                        onTextEdited: panel.eq.setName(text)
                        Keys.onReturnPressed: panel.eq.submitName()
                        Keys.onEnterPressed: panel.eq.submitName()
                    }
                }
                Text {
                    objectName: "nameProblem"
                    x: 24
                    y: 94
                    width: parent.width - 48
                    elide: Text.ElideRight
                    text: panel.eq.sheet.problem || ""
                    color: Theme.err
                    font { family: Theme.sans; pixelSize: 12 }
                }
                Row {
                    anchors.right: parent.right
                    anchors.rightMargin: 24
                    y: parent.height - 52
                    spacing: 8
                    Button { objectName: "cancelName"; label: qsTr("Cancel"); onClicked: panel.eq.cancelName() }
                    Button { objectName: "submitName"; label: panel.eq.sheet.label || ""; primary: true; onClicked: panel.eq.submitName() }
                }
            }
        }
    }

    // ---------- Import… and Export… (R19.7) ----------

    function act(id) {
        if (id === "import")
            importDialog.open()
        else if (id === "export") {
            exportDialog.selectedFile = panel.eq.exportName
            exportDialog.open()
        } else
            panel.eq.act(id)
    }
    FileDialog {
        id: importDialog
        title: qsTr("Import a preset from Equalizer APO")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Equalizer APO presets (*.txt)"), qsTr("All files (*)")]
        onAccepted: panel.eq.importFile(selectedFile)
    }
    FileDialog {
        id: exportDialog
        title: qsTr("Export the preset for Equalizer APO")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "txt"
        nameFilters: [qsTr("Equalizer APO presets (*.txt)")]
        onAccepted: panel.eq.exportFile(selectedFile)
    }
}
