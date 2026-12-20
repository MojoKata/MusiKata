pragma Singleton
import QtQuick

// The design tokens of R6.2, dark (the design target and the default) and light, with the
// in-between shades the mockups draw with (docs/mockups/src/render.py, C). `dark` is the theme
// shown: Main.qml binds it to Settings' (R13.8; Match system, Dark or Light, also ⋮ › Theme, R6.6),
// which Python works out (musikata.preferences.dark_of).
QtObject {
    property bool dark: true
    // the color palette chosen (R6.2.3, musikata.palettes.of), bound as `dark` is: the colors that
    // are MusiKata's own, in each theme, and its icon's three; the default's, Ember's, until then
    property var palette: ({
        dark: {
            cyan: "#ffd84d", accent: "#fb8a45", pink: "#e23d4f",
            progress: "#ffc53d", accentHi: "#ffb38a", accentSoft: "#4b2003",
            sel: "#4b2003", primaryA: "#904101", primaryB: "#a54c04", primaryInk: "#ffffff",
            tiles: ["#ffd84d", "#fb8a45", "#e23d4f", "#d63aa6", "#8f4fd0", "#9ea32e", "#f6e0bd", "#5f86c9"]
        },
        light: {
            cyan: "#c27b00", accent: "#ae5007", pink: "#e23d4f",
            progress: "#ae6f07", accentHi: "#8b3e00", accentSoft: "#fee1d2",
            sel: "#ffdac7", primaryA: "#904101", primaryB: "#a54c04", primaryInk: "#ffffff",
            tiles: ["#c8a409", "#cd6007", "#bb0030", "#ae0783", "#7423b6", "#797c03", "#d3a658", "#3b64ab"]
        },
        icon: ["#e3bc26", "#fb8a45", "#e23d4f"]
    })
    readonly property var look: dark ? palette.dark : palette.light
    readonly property var tiles: look.tiles  // the Genres tiles' eight (R9.1)
    readonly property var icon: palette.icon  // MusiKata's icon in the window, the same in both themes
    readonly property color bg: dark ? "#0e1014" : "#f7f8fa"
    readonly property color side: dark ? "#12151b" : "#eef0f4"
    readonly property color surface: dark ? "#171a21" : "#ffffff"
    readonly property color raised: dark ? "#1e222b" : "#ffffff"
    readonly property color hover: dark ? "#252a35" : "#e3e6ee"
    readonly property color sel: look.sel
    readonly property color border: dark ? "#232731" : "#dde1e8"
    readonly property color borderStrong: dark ? "#323744" : "#c3c8d3"
    readonly property color text: dark ? "#eceef4" : "#14161c"
    readonly property color cell: dark ? "#c9cdd8" : "#2b2f3a"         // a list's cells, a shade under text
    readonly property color muted: dark ? "#99a0b2" : "#545b6b"
    readonly property color faint: dark ? "#838a9d" : "#5c6373"
    readonly property color accent: look.accent
    readonly property color accentHi: look.accentHi
    readonly property color accentSoft: look.accentSoft
    readonly property color primaryA: look.primaryA
    readonly property color primaryB: look.primaryB
    readonly property color primaryInk: look.primaryInk
    readonly property color cyan: look.cyan
    readonly property color pink: look.pink
    readonly property color ok: dark ? "#34d399" : "#047857"
    readonly property color warn: dark ? "#fbbf24" : "#b45309"
    readonly property color err: dark ? "#fb7185" : "#be123c"
    readonly property color errSoft: dark ? "#3d1a22" : "#fde8ec"     // behind what is red: the banner and card of R2.10
    // a solid red button with white text, for what can't be undone (R2.12's Clean up and Delete):
    // the mockups' alarm red, a shade darker so white on it reads at 4.8:1 (R18.4)
    readonly property color alarm: "#d92d2f"
    readonly property color warnSoft: dark ? "#3a2e12" : "#fdf3dc"    // behind what is amber: R2.10.1's question
    readonly property color star: dark ? "#fbbf24" : "#d97706"
    readonly property color progress: look.progress
    // each computer's color in Sync's listings (R20.12, A8.19), kept apart from each other and from
    // both themes' surfaces, in musikata.sync.COLORS' order: the first six the members' defaults in
    // turn, the last two the picker's more (S06); and the same as words, darker in the light theme
    readonly property var computers: ["#2dd4bf", "#60a5fa", "#f59e0b", "#c084fc", "#f472b6", "#a3e635", "#e5e7eb", "#d4a373"]
    readonly property var computerInks: dark ? computers : ["#0f766e", "#1d4ed8", "#92400e", "#7e22ce", "#be185d", "#3f6212", "#4b5563", "#7c4a1e"]
    readonly property color knob: dark ? "#eceef4" : "#ffffff"   // a switch's knob (S01)
    // near white on the accent (R18.4's exception: the knob of a switch that is on, the number of the
    // equalizer's chosen band), but the buttons' dark words' color where the palette has them, as its
    // accent is then too bright for white in the dark theme
    readonly property bool bright: dark && look.primaryInk !== "#ffffff"
    readonly property color knobOn: bright ? primaryInk : knob
    readonly property color textOn: bright ? primaryInk : text
    readonly property color input: dark ? "#0f1217" : "#ffffff"
    readonly property color bar: dark ? "#0b0d11" : "#e9ebf0"         // the now-playing bar (R6.5), under the window
    readonly property color scrim: dark ? "#8c000000" : "#59000000"     // over the window, behind a dialog (T01)
    // what is drawn over a picture, on its dark pill or gradient (the mini player's Cover and Card,
    // M01, M04): white in either theme, its dimmer marks at 72 %, play/pause's on its white disc,
    // and what is on (shuffle, repeat) in the dark theme's accentHi, which reads on the dark
    readonly property color picture: "#ffffff"
    readonly property color pictureDim: "#b8ffffff"
    readonly property color pictureInk: "#111111"
    readonly property color pictureAccent: palette.dark.accentHi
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
