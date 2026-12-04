import QtQuick
import QtQuick.Controls.Basic
import "."

// The header of a library view (R6.4, L01-albums, L03-songs-bulk-edit): the view's title and count,
// the search box (R2.7; `/` focuses it, Esc clears it), the view-mode switch where the view has more
// than one mode, the sort, and the ⋮ menu. When the header is too narrow for everything, the search
// box becomes its icon, which opens it over the title. In Folders the title is the open folder's
// path, a crumb per folder after the root's /, each opening its folder (the / the root); when they
// don't fit, the middle ones become …, a menu of them (R2.9.1, L05, L08). Over a page (an album's, an artist's: L02-album, L11-artist)
// the way back stands in the title's place, the count says what a search leaves of the page, and
// the search filters the page (R2.7). The ⋮ menu holds R6.6's items built so far, in its order:
// On top and All spaces (All desktops on Linux), after Mini-player mode and between lines, are
// full size's own pin, each checked while on, All spaces only where the platform can (R15.2);
// Sleep timer is a submenu of its choices (R7.10); then Settings… (R13.1) and Theme, a submenu of
// Match system, Dark and Light, the one chosen checked (R6.2, R13.8); then Show app log (R14.4),
// Keyboard shortcuts (R6.9), About MusiKata, Check for updates… (R1.9) and Quit MusiKata
// (musikata.about); the entries with a key show it at their right end (X07, `keyOf`). Its menus,
// as every menu, are RaisedMenus, the mini player's look (M02).
// Its items that would change the music root's files wait while it is read-only, saying why
// (Library.writeNote, R1.5.2).
// What each says is the library's. When the title and the count don't both fit, the count goes
// first, into the title's tooltip, and only then is the title elided (musikata.narrow.header).
// It is the window's title bar (R6.4): its empty space moves the window and a double click there
// maximizes or restores it (WindowDrag); where the window draws its own buttons at its right end,
// its tools leave them their corner (`endRoom`).
Item {
    id: header
    required property var library
    property var history: null
    property var organize: null        // Organize files (R12.2), in Folders and on an album's page
    property var removing: null        // in Folders: Ignore this folder and Move to trash (R2.11)
    property var mini: null            // ⋮ › Mini-player mode (R15.1) and Stay on top (R15.2)
    property var equalizer: null       // ⋮ › Equalizer… (R19.2)
    property var sleep: null           // ⋮ › Sleep timer (R7.10)
    property var appLog: null          // ⋮ › Show app log (R14.4)
    property var settings: null        // ⋮ › Settings… and Theme (R6.6, R13)
    property var updates: null         // ⋮ › Check for updates… (R1.9)
    property var about: null           // ⋮ › About MusiKata and Quit MusiKata (R6.6)
    property var shortcuts: null       // ⋮ › Keyboard shortcuts (R6.6, R6.9)
    property var bar: null             // the window's title bar (musikata.titlebar, R6.4)
    property real endRoom: 0           // the room the window's own buttons take at its right end
    property bool open: false           // the search box opened from its icon on a narrow header
    readonly property real fieldMax: 250
    readonly property real fieldMin: 180
    // what stands first: a view's title, a page's way back, or Folders' crumbs; where it starts and
    // its whole width
    readonly property bool crumbed: header.crumbList.length > 0
    readonly property real leadX: header.library.onPage ? 24 : 28
    readonly property real crumbsWhole: header.rootWidth + crumbWidths.reduce((a, w) => a + w, 0) + crumbGap * Math.max(0, crumbWidths.length - 1)
    readonly property real leadWhole: header.crumbed ? crumbsWhole
                                      : header.library.onPage ? backLabel.x + backLabel.implicitWidth + 4 - 24 : title.implicitWidth
    readonly property string leadText: header.crumbed ? "/ " + header.crumbList.map((c) => c.name).join(" › ")
                                       : header.library.onPage ? header.library.backText : header.library.title
    // the room left for the search box between the title and count, whole (the crumbs as they
    // fold), and the tools
    readonly property real room: tools.x - 8 - 24 - (header.leadX + (header.crumbed ? crumbs.width : header.leadWhole) + 14 + count.implicitWidth)
    readonly property bool narrow: room < fieldMin
    readonly property bool overTitle: narrow && (open || field.activeFocus || header.library.search !== "")
    // the room the title and the count share before the search's icon and the tools: on a narrow
    // view (a large text size, R18.3, or a panel open) the count goes, then the title is elided
    readonly property real titleRoom: tools.x - 8 - 34 - 8 - header.leadX
    readonly property var fit: header.library.narrow.header(header.leadWhole, count.implicitWidth, header.titleRoom)
    // the tour waits on what is `loading`: here, the rows of a search or a long list still to come
    readonly property bool loading: header.library.searching
    height: 64

    WindowDrag {  // its empty space: under everything else in it
        objectName: "headerDrag"
        anchors.fill: parent
        bar: header.bar
    }

    // a ⋮ entry's keys, at its right end (R6.6, X07): the sheet's own, the platform's (musikata.shortcuts)
    function keyOf(name) { return header.shortcuts !== null ? header.shortcuts.menuKeys[name] || "" : "" }

    function openSearch() {
        header.open = true
        field.forceActiveFocus()
        field.selectAll()
    }

    Item {  // over the title, the way back or the crumbs: the tooltip of what they don't show
        objectName: "titleTip"
        x: header.leadX
        y: 14
        width: Math.max(0, Math.min(header.leadWhole, header.titleRoom))
        height: 36
        visible: !header.overTitle
        HoverHandler { id: titleHover }
        ToolTip.visible: titleHover.hovered && header.fit.tip
        ToolTip.text: header.fit.count ? header.leadText : header.leadText + " · " + header.library.viewCount
        ToolTip.delay: 400
    }
    Text {
        id: title
        objectName: "viewTitle"
        x: 28
        y: 14
        width: header.fit.title
        height: 36
        visible: !header.overTitle && !header.crumbed && !header.library.onPage && header.fit.shown
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        text: header.library.title
        color: Theme.text
        font { family: Theme.sans; pixelSize: 22; weight: Font.Bold }
    }
    // the crumbs (R2.9.1): the first, then … for those folded, then the rest; the last in the
    // title's weight
    readonly property var crumbList: header.library.crumbs
    readonly property real crumbGap: 26     // a separator and the space around it
    readonly property var crumbWidths: {
        const out = []
        for (let i = 0; i < measure.count; i++)
            out.push(measure.itemAt(i) ? measure.itemAt(i).implicitWidth : 0)
        return out
    }
    // the room the crumbs may take: what is left with the search as its icon, beside the count
    // while it shows
    readonly property real crumbRoom: header.titleRoom - (header.fit.count ? count.implicitWidth + 14 : 0)
    readonly property int folded: crumbList.length && measure.count === crumbList.length
        ? header.library.folders.foldCrumbs(crumbWidths, crumbRoom - rootWidth, ellipsisMeasure.implicitWidth, crumbGap) : 0
    readonly property var shownCrumbs: {
        if (!folded)
            return crumbList.map((c, i) => ({ name: c.name, path: c.path, index: i }))
        return [{ name: crumbList[0].name, path: crumbList[0].path, index: 0 },
                { name: "…", path: "", index: -1 }]
            .concat(crumbList.slice(1 + folded).map((c, i) => ({ name: c.name, path: c.path, index: 1 + folded + i })))
    }
    Repeater {
        id: measure
        model: header.crumbList
        Text {
            required property int index
            required property var modelData
            visible: false
            text: modelData.name
            font { family: Theme.sans; pixelSize: 22; weight: index === header.crumbList.length - 1 ? Font.Bold : Font.Normal }
        }
    }
    Text { id: ellipsisMeasure; visible: false; text: "…"; font { family: Theme.sans; pixelSize: 22 } }
    // the root's / before the first crumb (#143), and the room it and its gap take
    readonly property real rootWidth: header.crumbed ? rootCrumb.implicitWidth + crumbs.spacing : 0

    Row {
        id: crumbs
        objectName: "crumbs"
        x: 28
        y: 14
        height: 36
        spacing: 8
        visible: header.crumbList.length > 0 && !header.overTitle && header.crumbRoom >= 40
        Text {  // the root (R2.9.1): its own name is never shown, so a / stands for it
            id: rootCrumb
            objectName: "rootCrumb"
            anchors.verticalCenter: parent.verticalCenter
            rightPadding: 4
            text: "/"
            color: rootHover.hovered ? Theme.cell : Theme.muted
            font { family: Theme.sans; pixelSize: 22 }
            Accessible.role: Accessible.Link
            Accessible.name: header.library.folders.rootTitle
            HoverHandler { id: rootHover; cursorShape: Qt.PointingHandCursor }
            TapHandler { onTapped: header.library.folders.open("") }
            ToolTip.visible: rootHover.hovered
            ToolTip.text: qsTr("Open %1").arg(header.library.folders.rootTitle)
            ToolTip.delay: 400
        }
        Repeater {
            model: header.shownCrumbs
            Row {
                id: crumb
                required property int index
                required property var modelData
                readonly property bool last: modelData.index === header.crumbList.length - 1
                height: 36
                spacing: 8
                Text {
                    objectName: "crumb"
                    anchors.verticalCenter: parent.verticalCenter
                    width: crumb.last ? Math.min(implicitWidth, Math.max(40, header.crumbRoom - crumb.x)) : implicitWidth
                    elide: Text.ElideRight
                    text: crumb.modelData.name
                    color: crumb.last ? Theme.text : (crumbHover.hovered ? Theme.cell : Theme.muted)
                    font { family: Theme.sans; pixelSize: 22; weight: crumb.last ? Font.Bold : Font.Normal }
                    Accessible.role: crumb.last ? Accessible.StaticText : Accessible.Link
                    Accessible.name: crumb.modelData.index < 0 ? qsTr("More folders") : text
                    HoverHandler { id: crumbHover; enabled: !crumb.last; cursorShape: Qt.PointingHandCursor }
                    ToolTip.visible: crumbHover.hovered
                    ToolTip.text: crumb.modelData.index < 0 ? qsTr("More folders") : qsTr("Open %1").arg(crumb.modelData.name)
                    ToolTip.delay: 400
                    TapHandler {
                        enabled: !crumb.last
                        onTapped: crumb.modelData.index < 0
                            ? foldedMenu.popup(parent, 0, parent.height + 4)
                            : header.library.folders.open(crumb.modelData.path)
                    }
                }
                Icon {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: !crumb.last
                    name: "chevLeft"
                    rotation: 180
                    size: 16
                    color: Theme.faint
                }
            }
        }
    }
    RaisedMenu {
        id: foldedMenu
        Repeater {
            model: header.crumbList.slice(1, 1 + header.folded)
            RaisedItem {
                required property var modelData
                text: modelData.name
                onTriggered: header.library.folders.open(modelData.path)
            }
        }
    }

    Item {  // a page's way back, where a view's title is: its chevron and the view or page it goes to
        id: back
        objectName: "back"
        visible: header.library.onPage && !header.overTitle
        x: 24
        anchors.verticalCenter: title.verticalCenter
        width: backLabel.x + backLabel.width + 4 - x
        height: 28
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Back to %1").arg(header.library.backText)
        HoverHandler { id: backHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: backHover.hovered
        ToolTip.text: qsTr("Back to %1").arg(header.library.backText)
        ToolTip.delay: 400
        TapHandler { onTapped: header.library.back() }
        Ring { onActivated: header.library.back() }
    }
    Icon {
        id: backIcon
        visible: back.visible
        x: back.x + 4
        anchors.verticalCenter: back.verticalCenter
        name: "chevLeft"
        size: 14
        color: Theme.muted
    }
    Text {  // the count's sibling, so the count sits on its line
        id: backLabel
        visible: back.visible
        x: backIcon.x + backIcon.width + 4
        anchors.verticalCenter: back.verticalCenter
        text: header.library.backText
        color: backHover.hovered ? Theme.text : Theme.muted
        font { family: Theme.sans; pixelSize: 13 }
    }

    Text {
        id: count
        objectName: "viewCount"
        anchors.left: crumbs.visible ? crumbs.right : back.visible ? backLabel.right : title.right
        anchors.leftMargin: 14
        anchors.baseline: back.visible ? backLabel.baseline : title.baseline
        // whole, or gone into the title's tooltip when the title and it don't both fit
        visible: !header.overTitle && header.fit.count
        elide: Text.ElideRight
        text: header.library.viewCount
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13 }
        // Needs attention's problems split by kind (R2.8); "" elsewhere
        HoverHandler { id: countHover; enabled: header.library.viewCountTip !== "" }
        ToolTip.visible: countHover.hovered
        ToolTip.text: header.library.viewCountTip
        ToolTip.delay: 400
    }

    TextField {
        id: field
        objectName: "search"
        visible: !header.narrow || header.overTitle
        x: header.overTitle ? 20 : tools.x - 8 - width
        width: header.overTitle ? tools.x - 8 - 20 : Math.min(header.fieldMax, header.room)
        height: 34
        anchors.verticalCenter: title.verticalCenter
        leftPadding: 36
        rightPadding: hint.visible ? 36 : 12
        text: header.library.search
        placeholderText: header.library.searchHint
        placeholderTextColor: Theme.faint
        color: Theme.text
        selectionColor: Theme.accentSoft
        selectedTextColor: Theme.text
        font { family: Theme.sans; pixelSize: 13 }
        Accessible.name: qsTr("Search")
        background: Rectangle {
            radius: 10
            color: Theme.input
            border.color: field.activeFocus ? Theme.accent : Theme.border
        }
        onTextEdited: header.library.setSearch(text)
        Keys.onEscapePressed: {
            if (text !== "") {
                header.library.setSearch("")
            } else {
                header.open = false
                field.focus = false
            }
        }
        onActiveFocusChanged: if (!activeFocus && text === "") header.open = false

        Icon {
            x: 12
            anchors.verticalCenter: parent.verticalCenter
            name: "search"
            size: 16
            color: Theme.muted
        }
        Rectangle {  // the key that focuses it
            id: hint
            visible: field.text === "" && !field.activeFocus
            anchors.right: parent.right
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            width: 20
            height: 20
            radius: 5
            color: Theme.raised
            border.color: Theme.borderStrong
            Text {
                anchors.centerIn: parent
                text: "/"
                color: Theme.muted
                font { family: Theme.sans; pixelSize: 11 }
            }
        }
    }
    Connections {  // the search set from Python (a view opened, a page left): the box follows
        target: header.library
        function onSearchChanged() {
            if (field.text !== header.library.search)
                field.text = header.library.search
        }
    }

    Rectangle {  // the search box's icon, on a narrow header
        objectName: "searchIcon"
        visible: header.narrow && !header.overTitle
        x: tools.x - 8 - width
        anchors.verticalCenter: title.verticalCenter
        width: 34
        height: 34
        radius: 8
        color: searchHover.hovered ? Theme.hover : "transparent"
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Search")
        HoverHandler { id: searchHover; cursorShape: Qt.PointingHandCursor }
        ToolTip.visible: searchHover.hovered
        ToolTip.text: Theme.keyed(qsTr("Search"), "search")
        ToolTip.delay: 400
        TapHandler { onTapped: header.openSearch() }
        Ring { onActivated: header.openSearch() }
        Icon { anchors.centerIn: parent; name: "search"; size: 18; color: Theme.muted }
    }

    Row {
        id: tools
        anchors.right: parent.right
        anchors.rightMargin: 24 + header.endRoom
        anchors.verticalCenter: title.verticalCenter
        spacing: 8

        Rectangle {  // the view-mode switch (R6.4)
            objectName: "modes"
            visible: header.library.modes.length > 1
            width: 6 + 35 * header.library.modes.length
            height: 34
            radius: 8
            color: Theme.surface
            border.color: Theme.border
            Repeater {
                model: header.library.modes
                Rectangle {
                    required property int index
                    required property var modelData
                    x: 3 + index * 35
                    y: 3
                    width: 35
                    height: 28
                    radius: 6
                    color: header.library.mode === modelData.mode ? Theme.raised : "transparent"
                    Accessible.role: Accessible.RadioButton
                    Accessible.name: modelData.label
                    Accessible.checked: header.library.mode === modelData.mode
                    HoverHandler { id: modeHover; cursorShape: Qt.PointingHandCursor }
                    ToolTip.visible: modeHover.hovered
                    ToolTip.text: modelData.label
                    ToolTip.delay: 400
                    Icon {
                        anchors.centerIn: parent
                        name: modelData.icon
                        size: 16
                        color: header.library.mode === modelData.mode ? Theme.text : Theme.muted
                    }
                    TapHandler { onTapped: header.library.setMode(modelData.mode) }
                    Ring { onActivated: header.library.setMode(modelData.mode) }
                }
            }
        }

        Rectangle {  // the sort (R6.4)
            id: sortButton
            objectName: "sort"
            visible: header.library.sorts.length > 0
            // its label's and chevron's width, worked out: a Row doesn't grow back when its label shows again
            width: (sortLabel.visible ? sortLabel.implicitWidth + sortRow.spacing : 0) + 14 + 28
            height: 34
            radius: 8
            color: sortHover.hovered ? Theme.hover : Theme.surface
            border.color: Theme.border
            Accessible.role: Accessible.ButtonMenu
            Accessible.name: header.library.sortText
            HoverHandler { id: sortHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: sortHover.hovered
            ToolTip.text: header.library.sortText
            ToolTip.delay: 400
            TapHandler { onTapped: sortMenu.popup(sortButton, 0, sortButton.height + 4) }
            Ring { onActivated: sortMenu.popup(sortButton, 0, sortButton.height + 4) }
            Row {
                id: sortRow
                anchors.centerIn: parent
                spacing: 6
                Text {  // the chevron alone on a header too narrow for it (R18.3); its name says it
                    id: sortLabel
                    anchors.verticalCenter: parent.verticalCenter
                    visible: header.width >= 560
                    text: header.library.sortText
                    color: Theme.text
                    font { family: Theme.sans; pixelSize: 13 }
                }
                Icon { anchors.verticalCenter: parent.verticalCenter; name: "chevDown"; size: 14; color: Theme.muted }
            }
        }

        Rectangle {  // ⋮ (R6.6; Rescan library, R2.3, Change history, R4.9, Mini-player mode, R15.1,
            // On top and All spaces, R15.2, Equalizer…, R19.2, and Sleep timer, R7.10, so far; Organize files…, R12.2, first in
            // Folders and on an album's page; in a folder of Folders, Ignore this folder and Move
            // to trash, R2.11.1, R2.11)
            id: moreButton
            objectName: "more"
            width: 34
            height: 34
            radius: 8
            color: moreHover.hovered ? Theme.hover : "transparent"
            Accessible.role: Accessible.ButtonMenu
            Accessible.name: qsTr("More")
            HoverHandler { id: moreHover; cursorShape: Qt.PointingHandCursor }
            ToolTip.visible: moreHover.hovered
            ToolTip.text: qsTr("More")
            ToolTip.delay: 400
            TapHandler { onTapped: moreMenu.popup(moreButton, moreButton.width - moreMenu.width, moreButton.height + 4) }
            Ring { onActivated: moreMenu.popup(moreButton, moreButton.width - moreMenu.width, moreButton.height + 4) }
            Icon { anchors.centerIn: parent; name: "more"; size: 18; color: Theme.muted }
        }
    }

    RaisedMenu {
        id: sortMenu
        Repeater {
            model: header.library.sorts
            RaisedItem {
                required property var modelData
                text: modelData.label
                checkable: true
                checked: header.library.sort === modelData.sort
                onTriggered: header.library.setSort(modelData.sort)
            }
        }
    }
    // the tour's X07: the ⋮ menu drawn open, once the header is laid out
    readonly property bool askedMore: header.library.moreShown
    onAskedMoreChanged: Qt.callLater(header.showAsked)
    Component.onCompleted: if (header.askedMore) Qt.callLater(header.showAsked)
    function showAsked() {
        if (header.askedMore)
            moreMenu.popup(moreButton, moreButton.width - moreMenu.width, moreButton.height + 4)
        else
            moreMenu.close()
    }
    RaisedMenu {
        id: moreMenu
        objectName: "moreMenu"
        onClosed: if (header.askedMore) header.library.showMore(false)
        RaisedItem {
            objectName: "organizeView"
            text: qsTr("Organize…")
            tip: qsTr("Move and rename the files to match their tags")
            visible: header.organize !== null && header.library.canOrganize
            height: visible ? implicitHeight : 0
            later: header.library.writeNote
            onChosen: header.organize.openView(header.library)
        }
        RaisedItem {
            objectName: "ignoreFolder"
            text: qsTr("Exclude this folder")
            tip: qsTr("Leave this folder out of the library; Settings lists what's excluded")
            visible: header.removing !== null && header.library.view === "folders"
                     && header.library.folders.path !== ""
            height: visible ? implicitHeight : 0
            later: header.library.writeNote
            onChosen: header.removing.ignoreFolder(header.library.folders.path)
        }
        RaisedItem {
            objectName: "trashFolder"
            text: qsTr("Move to trash")
            visible: header.removing !== null && header.library.view === "folders"
                     && header.library.folders.path !== ""
            height: visible ? implicitHeight : 0
            later: header.library.writeNote
            onChosen: header.removing.askFolder(header.library.folders.path)
        }
        RaisedItem {
            objectName: "rescan"
            text: qsTr("Rescan library")
            note: header.keyOf("rescan")
            enabled: !header.library.scanning
            onTriggered: header.library.rescan()
        }
        RaisedItem {
            objectName: "changeHistory"
            text: qsTr("Change history")
            enabled: header.history !== null
            onTriggered: header.history.show()
        }
        RaisedItem {
            objectName: "miniPlayerItem"
            text: qsTr("Mini-player mode")
            note: header.keyOf("mini")
            visible: header.mini !== null
            height: visible ? implicitHeight : 0
            onTriggered: header.mini.open()
        }
        RaisedSeparator {
            visible: header.mini !== null
            height: visible ? implicitHeight : 0
        }
        RaisedItem {  // R15.2: full size's own pin, apart from the mini player's (X07)
            objectName: "fullStayOnTop"
            text: qsTr("On top")
            mark: header.mini !== null && header.mini.fullStayOnTop ? "check" : ""
            visible: header.mini !== null
            height: visible ? implicitHeight : 0
            Accessible.checkable: true
            Accessible.checked: header.mini !== null && header.mini.fullStayOnTop
            onTriggered: header.mini.toggleFullStayOnTop()
        }
        RaisedItem {
            objectName: "fullAllSpaces"
            text: header.mini !== null ? header.mini.allSpacesText : ""
            mark: header.mini !== null && header.mini.fullAllSpaces ? "check" : ""
            visible: header.mini !== null && header.mini.canAllSpaces
            height: visible ? implicitHeight : 0
            Accessible.checkable: true
            Accessible.checked: header.mini !== null && header.mini.fullAllSpaces
            onTriggered: header.mini.toggleFullAllSpaces()
        }
        RaisedSeparator {
            visible: header.mini !== null
            height: visible ? implicitHeight : 0
        }
        RaisedItem {
            objectName: "equalizerItem"
            text: qsTr("Equalizer…")
            visible: header.equalizer !== null
            height: visible ? implicitHeight : 0
            onTriggered: header.equalizer.open()
        }
        RaisedMenu {  // R7.10: its choices, the one running checked, as the moon's (SleepMenu.qml)
            id: sleepMenu
            objectName: "sleepItem"
            title: qsTr("Sleep timer")
            Repeater {
                model: header.sleep !== null ? header.sleep.choices : []
                RaisedItem {
                    required property var modelData
                    objectName: "headerSleep_" + modelData.key
                    text: modelData.text
                    checkable: true
                    checked: modelData.checked
                    onTriggered: header.sleep.choose(modelData.key)
                }
            }
        }
        RaisedItem {
            objectName: "settingsItem"
            text: qsTr("Settings…")
            note: header.keyOf("settings")
            visible: header.settings !== null
            height: visible ? implicitHeight : 0
            onTriggered: header.settings.open()
        }
        RaisedMenu {  // R6.2, R6.6: the theme, the one chosen checked, as Settings' Appearance has it
            id: themeMenu
            objectName: "themeItem"
            title: qsTr("Theme")
            Repeater {
                model: header.settings !== null ? header.settings.themes : []
                RaisedItem {
                    required property var modelData
                    objectName: "theme_" + modelData.key
                    text: modelData.text
                    checkable: true
                    checked: modelData.checked
                    onTriggered: header.settings.setTheme(modelData.key)
                }
            }
        }
        RaisedItem {  // F1 too: Main.qml's shortcut
            objectName: "shortcutsItem"
            text: qsTr("Keyboard shortcuts")
            note: header.keyOf("shortcuts")
            visible: header.shortcuts !== null
            height: visible ? implicitHeight : 0
            onTriggered: header.shortcuts.open()
        }
        RaisedItem {
            objectName: "showAppLog"
            text: qsTr("Show app log")
            visible: header.appLog !== null
            height: visible ? implicitHeight : 0
            onTriggered: header.appLog.show()
        }
        RaisedItem {
            objectName: "aboutItem"
            text: qsTr("About MusiKata")
            visible: header.about !== null
            height: visible ? implicitHeight : 0
            onTriggered: header.about.open()
        }
        RaisedItem {
            objectName: "checkForUpdates"
            text: qsTr("Check for updates…")
            visible: header.updates !== null
            height: visible ? implicitHeight : 0
            onTriggered: header.updates.check()
        }
        RaisedItem {  // Ctrl+Q (⌘Q on macOS) too: Main.qml's and the mini player's shortcut
            objectName: "quitItem"
            text: qsTr("Quit MusiKata")
            note: header.keyOf("quit")
            visible: header.about !== null
            height: visible ? implicitHeight : 0
            onTriggered: header.about.quit()
        }
    }
}
