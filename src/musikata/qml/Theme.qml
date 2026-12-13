pragma Singleton
import QtQuick

// The design tokens of R6.2, dark (the design target and the default) and light, with the
// in-between shades the mockups draw with (docs/mockups/src/render.py, C). `dark` is the theme
// shown: Main.qml binds it to Settings' (R13.8; Match system, Dark or Light, also ⋮ › Theme, R6.6),
// which Python works out (musikata.preferences.dark_of).
QtObject {
    property bool dark: true
    readonly property color bg: dark ? "#0e1014" : "#f7f8fa"
    readonly property color side: dark ? "#12151b" : "#eef0f4"
    readonly property color surface: dark ? "#171a21" : "#ffffff"
    readonly property color raised: dark ? "#1e222b" : "#ffffff"
    readonly property color hover: dark ? "#252a35" : "#e3e6ee"
    readonly property color sel: dark ? "#2a2550" : "#e4ddfb"
    readonly property color border: dark ? "#232731" : "#dde1e8"
    readonly property color borderStrong: dark ? "#323744" : "#c3c8d3"
    readonly property color text: dark ? "#eceef4" : "#14161c"
    readonly property color cell: dark ? "#c9cdd8" : "#2b2f3a"         // a list's cells, a shade under text
    readonly property color muted: dark ? "#99a0b2" : "#545b6b"
    readonly property color faint: dark ? "#838a9d" : "#5c6373"
    readonly property color accent: dark ? "#a78bfa" : "#6d4fd8"
    readonly property color accentHi: dark ? "#c4b5fd" : "#5b3cc4"
    readonly property color accentSoft: dark ? "#2b2450" : "#e9e3fd"
    readonly property color primaryA: dark ? "#6d28d9" : "#6d28d9"
    readonly property color primaryB: dark ? "#7c3aed" : "#7c3aed"
    readonly property color cyan: dark ? "#22d3ee" : "#0e7490"
    readonly property color pink: dark ? "#f472b6" : "#be185d"
    readonly property color ok: dark ? "#34d399" : "#047857"
    readonly property color warn: dark ? "#fbbf24" : "#b45309"
    readonly property color err: dark ? "#fb7185" : "#be123c"
    readonly property color errSoft: dark ? "#3d1a22" : "#fde8ec"     // behind what is red: the banner and card of R2.10
    // a solid red button with white text, for what can't be undone (R2.12's Clean up and Delete):
    // the mockups' alarm red, a shade darker so white on it reads at 4.8:1 (R18.4)
    readonly property color alarm: "#d92d2f"
    readonly property color warnSoft: dark ? "#3a2e12" : "#fdf3dc"    // behind what is amber: R2.10.1's question
    readonly property color star: dark ? "#fbbf24" : "#d97706"
    readonly property color progress: dark ? "#4ade80" : "#15803d"
    // each computer's colour in Sync's listings (R20.12, A8.19), taken in turn, kept apart from each
    // other and from both themes' surfaces
    // each computer's colour in Sync's listings (R20.12, A8.19), musikata.sync.COLOURS' order: the
    // first six the members' defaults in turn, the last two the picker's more (S06)
    readonly property var computers: ["#2dd4bf", "#60a5fa", "#f59e0b", "#c084fc", "#f472b6", "#a3e635", "#e5e7eb", "#d4a373"]
    readonly property color knob: dark ? "#eceef4" : "#ffffff"   // a switch's knob (S01)
    readonly property color input: dark ? "#0f1217" : "#ffffff"
    readonly property color bar: dark ? "#0b0d11" : "#e9ebf0"         // the now-playing bar (R6.5), under the window
    readonly property color scrim: dark ? "#8c000000" : "#59000000"     // over the window, behind a dialog (T01)
    // what is drawn over a picture, on its dark pill or gradient (the mini player's Cover and Card,
    // M01, M04): white in either theme, its dimmer marks at 72 %, play/pause's on its white disc,
    // and what is on (shuffle, repeat) in the dark theme's accentHi, which reads on the dark
    readonly property color picture: "#ffffff"
    readonly property color pictureDim: "#b8ffffff"
    readonly property color pictureInk: "#111111"
    readonly property color pictureAccent: "#c4b5fd"
    // whether the keyboard is the input in use (musikata.lastinput, bound in Main.qml and
    // FirstRun.qml): MusiKata's own focusable items ring their focus only then (R18.2, Ring.qml)
    property bool keyboard: false
    // the item the focus last reached by Tab or Shift+Tab, null once it moved another way
    // (musikata.lastinput, bound in Main.qml): the controls that rest stay up only for it (#146)
    property var tabbed: null
    property real zoom: 1  // the interface's scale (scaling.Zoom, R18.3): the window binds it
    property var menuKeys: ({})  // a menu entry's keys, in words (shortcuts.Sheet.menuKeys, R6.6)
    property var tipKeys: ({})  // the keys controls' tooltips name (shortcuts.Sheet.tipKeys, R6.12)
    // the wheel's smooth scrolling (musikata.scrolling, the Settings bridge's `scrolling`, bound in
    // Main.qml and FirstRun.qml), which every SmoothWheel asks (R6.13); none: Qt's own scrolling
    property var wheel: null
    property var wheels: new Map()  // each view's SmoothWheel, by its view, for a view inside to find
    // Open on double-click (R6.12.2, the Settings bridge's, bound in Main.qml): what a view's click
    // passes on to the model that decides whether it selects or opens
    property bool openOnDoubleClick: true
    // a control's tooltip: what a click does, then its key in words where it has one ("Next
    // (Ctrl+Right)", R6.12)
    function keyed(words, name) {
        const key = tipKeys[name] || ""
        return key !== "" ? words + " (" + key + ")" : words
    }
    property var keys: null  // that LastInput: which keys press, open a menu, set a rating
    function activates(event) { return keys !== null && keys.activates(event.key, event.modifiers) }
    function menuKey(event) { return keys !== null && keys.menuKey(event.key, event.modifiers) }
    function starFor(rating, key) { return keys !== null ? keys.starFor(rating, key) : 0 }
    readonly property string sans: "Noto Sans"
    readonly property string mono: "Noto Sans Mono"  // paths and patterns as T03 shows them
}
