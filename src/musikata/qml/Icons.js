.pragma library
// Icon paths on a 20-unit square, the mockups' set (docs/mockups/src/render.py, icon()): `stroke`
// is drawn as lines, `fill` filled.
function ellipse(cx, cy, rx, ry) {
    return `M${cx - rx} ${cy}a${rx} ${ry} 0 1 0 ${2 * rx} 0a${rx} ${ry} 0 1 0 ${-2 * rx} 0Z`
}
function starPoints(r) {
    let d = ""
    for (let i = 0; i < 10; i++) {
        const a = -Math.PI / 2 + i * Math.PI / 5
        const rr = i % 2 === 0 ? r : r * 0.45
        d += (i ? "L" : "M") + (10 + rr * Math.cos(a)).toFixed(2) + " " + (10 + rr * Math.sin(a)).toFixed(2)
    }
    return d + "Z"
}
function spokes(cx, cy, r0, r1, n) {
    let d = ""
    for (let i = 0; i < n; i++) {
        const a = i * 2 * Math.PI / n
        d += `M${(cx + r0 * Math.cos(a)).toFixed(2)} ${(cy + r0 * Math.sin(a)).toFixed(2)}`
            + `L${(cx + r1 * Math.cos(a)).toFixed(2)} ${(cy + r1 * Math.sin(a)).toFixed(2)}`
    }
    return d
}
function polar(radius, n) {  // a closed line round (10, 10), `radius(a)` out at each of n angles
    let d = ""
    for (let i = 0; i < n; i++) {
        const a = -Math.PI / 2 + i * 2 * Math.PI / n
        const r = radius(a)
        d += (i ? "L" : "M") + (10 + r * Math.cos(a)).toFixed(2) + " " + (10 + r * Math.sin(a)).toFixed(2)
    }
    return d + "Z"
}
function rounded(x, y, w, h, r) {
    return `M${x + r} ${y}H${x + w - r}Q${x + w} ${y} ${x + w} ${y + r}V${y + h - r}`
        + `Q${x + w} ${y + h} ${x + w - r} ${y + h}H${x + r}Q${x} ${y + h} ${x} ${y + h - r}`
        + `V${y + r}Q${x} ${y} ${x + r} ${y}Z`
}
const PIN_HEAD = "M7 2.5H13L12 8L15 11.5H5L8 8Z"
const PIN = PIN_HEAD + " M10 11.5V17.5"
const PIN_HEAD_MOVED = "M4.5 1.5H10.5L9.5 7L12.5 10.5H2.5L5.5 7Z"
const PIN_MOVED = PIN_HEAD_MOVED + " M7.5 10.5V16.5"
const SPACES = rounded(13.4, 10.6, 5.6, 3.4, 0.9) + rounded(11.4, 15.2, 5.6, 3.4, 0.9)
const STROKE = {
    song: "M8 14.5V3.5L15 2.5V12.5",
    album: ellipse(10, 10, 7, 7) + ellipse(10, 10, 2, 2),
    artist: ellipse(10, 7, 3.4, 3.4) + "M3.8 17C4.5 11.5 15.5 11.5 16.2 17",
    genre: "M3 3H10.5L17 9.5L9.5 17L3 10.5Z" + ellipse(7, 7, 1.2, 1.2),
    folder: "M2.5 6V15.5H17.5V7H9.5L8 4.5H3.5Z",
    home: "M2.5 10L10 3.5L17.5 10 M4.8 8.2V16.5H15.2V8.2 M8.4 16.5V12H11.6V16.5",  // Settings' General (R13.1)
    // the Problems panel's fixes, icons alone (R2.8.1): Edit tags' tag, Find covers' picture with a
    // magnifier, Review's wrench (its dialog for the details), Fix encoding's hammer, Identify's
    // fingerprint
    tag: "M3 3H10.5L17 9.5L9.5 17L3 10.5Z" + ellipse(7, 7, 1.2, 1.2),
    findCovers: rounded(2.5, 3.5, 11.5, 9.5, 1.5) + "M4.5 11L7.5 8L9.5 10" + ellipse(14, 14, 3, 3)
        + "M16.2 16.2L18 18",
    wrench: "M12.6 2.8A4.2 4.2 0 0 0 9.1 8.7L3.4 14.4A1.6 1.6 0 0 0 5.6 16.6L11.3 10.9"
        + "A4.2 4.2 0 0 0 17.2 7.4L14.6 10L11.9 9.4L10.6 8.1L10 5.4Z",
    hammer: "M3.5 7L8 2.5L11.5 6L7 10.5Z M9.5 8L17 15.5Q17 17 15.5 17L8 9.5",
    fingerprint: "M4 6.5A7.5 7.5 0 0 1 16 6 M5.5 16C4.8 13.5 4.8 10.5 6.3 8.6A4.6 4.6 0 0 1 14.4 9.4"
        + "C14.8 12 14.4 14.3 13.6 16.5 M8.4 16.8C8 14.5 8 11.8 9 10.6A1.6 1.6 0 0 1 11.9 11"
        + "C12.2 13 12 15 11.2 17.2 M10.3 12.5V15",
    playlist: "M3 4.5H15M3 9H15M3 13.5H9M14.5 16V10L17.5 11",
    attention: "M10 2.8L17.8 16.5H2.2Z M10 7.5V11.5 M10 14V14.01",
    plus: "M10 4V16M4 10H16",
    search: ellipse(8.8, 8.8, 5.3, 5.3) + "M12.8 12.8L16.5 16.5",
    chevDown: "M5.5 8L10 12.5L14.5 8",
    chevUp: "M5.5 12L10 7.5L14.5 12",
    chevLeft: "M12 5.5L7.5 10L12 14.5",
    shuffle: "M3 6H6C11 6 10 14 15 14H17M3 14H6C11 14 10 6 15 6H17M14.5 3.5L17 6L14.5 8.5"
        + "M14.5 11.5L17 14L14.5 16.5",
    grid: "M3.5 3.5H9V9H3.5Z M11 3.5H16.5V9H11Z M3.5 11H9V16.5H3.5Z M11 11H16.5V16.5H11Z",
    list: "M7 5H17M7 10H17M7 15H17M3.5 5V5.01M3.5 10V10.01M3.5 15V15.01",
    large: "M5.5 3.5H14.5Q16.5 3.5 16.5 5.5V14.5Q16.5 16.5 14.5 16.5H5.5Q3.5 16.5 3.5 14.5V5.5"
        + "Q3.5 3.5 5.5 3.5Z",
    small: "M3.5 3.5H6.5V6.5H3.5Z M8.5 3.5H11.5V6.5H8.5Z M13.5 3.5H16.5V6.5H13.5Z"
        + "M3.5 8.5H6.5V11.5H3.5Z M8.5 8.5H11.5V11.5H8.5Z M13.5 8.5H16.5V11.5H13.5Z"
        + "M3.5 13.5H6.5V16.5H3.5Z M8.5 13.5H11.5V16.5H8.5Z M13.5 13.5H16.5V16.5H13.5Z",
    cards: "M4.5 3.5H15.5Q16.5 3.5 16.5 4.5V8.5Q16.5 9.5 15.5 9.5H4.5Q3.5 9.5 3.5 8.5V4.5"
        + "Q3.5 3.5 4.5 3.5Z M4.5 11H15.5Q16.5 11 16.5 12V16Q16.5 17 15.5 17H4.5Q3.5 17 3.5 16V12"
        + "Q3.5 11 4.5 11Z",
    file: "M5 2.5H11.5L15.5 6.5V17.5H5Z M11.5 2.5V6.5H15.5",
    wand: "M3.5 16.5L12.5 7.5 M11 4V6 M15.5 8.5H17.5 M14.5 4.5L15.8 3.2 M14.2 11.5L15.5 12.8"
        + "M8 3.2L9.3 4.5",
    arrow: "M3.5 10H16 M11.5 5.5L16 10L11.5 14.5",
    close: "M5 5L15 15M15 5L5 15",
    minus: "M5 10H15",
    maximize: "M6.5 5H13.5Q15 5 15 6.5V13.5Q15 15 13.5 15H6.5Q5 15 5 13.5V6.5Q5 5 6.5 5Z",  // the window's (R6.4)
    restore: "M6.5 7.5H11Q12.5 7.5 12.5 9V13.5Q12.5 15 11 15H6.5Q5 15 5 13.5V9Q5 7.5 6.5 7.5Z M7.5 5H13.5Q15 5 15 6.5V12.5",
    image: "M4.5 3.5H15.5Q17.5 3.5 17.5 5.5V14.5Q17.5 16.5 15.5 16.5H4.5Q2.5 16.5 2.5 14.5V5.5"
        + "Q2.5 3.5 4.5 3.5Z M3 14.5L8 9.5L11.5 13L13.5 11L17 14.5" + ellipse(13, 7.5, 1.4, 1.4),
    check: "M4 10.5L8 14.5L16 5.5",
    // Merge: git's merge glyph, a wishbone with a hollow circle at the end of each line
    merge: "M5 5.9V7Q5 9.6 10 12Q15 9.6 15 7V5.9 M10 12V14.1" + ellipse(5, 4.1, 1.8, 1.8)
        + ellipse(15, 4.1, 1.8, 1.8) + ellipse(10, 15.9, 1.8, 1.8),
    globe: ellipse(10, 10, 7, 7) + ellipse(10, 10, 3, 7) + "M3 10H17",
    wave: "M3 8V12M5.8 5.5V14.5M8.6 3.5V16.5M11.4 6.5V13.5M14.2 4.5V15.5M17 7.5V12.5",
    starLine: starPoints(9),
    // the stacked pages of Copy, and an ear struck through: Ignore (R2.8)
    copy: rounded(7, 7, 9.5, 10.5, 1.5) + "M4 13.5V4.5Q4 3 5.5 3H13",
    earOff: "M5.5 8.5Q5.5 3.5 10 3.5Q14.5 3.5 14.5 8Q14.5 10.5 12.5 12Q11 13.2 11 15Q11 17 9 17Q7.6 17 7 16"
        + "M8 8.5Q8 6 10 6Q12 6 12 8.2Q12 9.5 10.8 10.2 M3 3L17 17",
    refresh: "M13.25 4.37A6.5 6.5 0 1 0 15.63 13.25 M13.2 2.5L13.4 5.6L16.4 5.2",
    // sync (R20.7): two arrows chasing each other round a circle, as the mockups draw it
    sync: "M15.32 6.27A6.5 6.5 0 0 0 3.89 7.78M3.89 7.78L6.75 5.94M3.89 7.78L2.88 4.53"
        + "M4.68 13.73A6.5 6.5 0 0 0 16.11 12.22M16.11 12.22L13.25 14.06M16.11 12.22L17.12 15.47",
    // a computer (R20.10): a screen on its stand, as the mockups draw Find computers' rows
    computer: rounded(2.5, 3.5, 15, 10, 1.6) + "M10 13.5V16.5M6.5 16.5H13.5",
    repeat: "M5 9V7.5Q5 5.5 7 5.5H16 M15 11V12.5Q15 14.5 13 14.5H4 M13.5 3L16 5.5L13.5 8"
        + "M6.5 12L4 14.5L6.5 17",
    queue: "M3 4.5H17M3 9H17M3 13.5H10",
    clearQueue: "M3 4.5H17M3 9H17M3 13.5H9M12.5 11.5L17 16M17 11.5L12.5 16",  // the queue's lines, an x (#161)
    volume: "M3 7.5H6.5L10.5 4V16L6.5 12.5H3Z M13.5 7Q15.5 10 13.5 13 M15.8 4.8Q19.5 10 15.8 15.2",
    popout: "M9 4H4V16H16V11 M10 10L16.5 3.5 M11.5 3.5H16.5V8.5",
    expand: "M3.5 8V3.5H8 M16.5 8V3.5H12 M3.5 12V16.5H8 M16.5 12V16.5H12",
    undo: "M5 8H12.5C17.5 8 17.5 16 12.5 16H8 M8 4.8L4.8 8L8 11.2",
    // Now Playing's (R11.4): the picker's 3D analyzer, Lyrics, Equalizer
    cube: "M10 2.5L17 6.3V13.7L10 17.5L3 13.7V6.3Z M3 6.3L10 10L17 6.3 M10 10V17.5",
    // the radial analyzers' (R11.4.5): each its ring (R11.5.2) with short rays round it: a plain
    // circle, a wavy one, a jagged one, and circles inside circles
    radialBreath: ellipse(10, 10, 4.6, 4.6) + spokes(10, 10, 7.4, 9.3, 8),
    radialWave: polar(a => 4.5 + 1.4 * Math.cos(4 * a), 64) + spokes(10, 10, 7.4, 9.3, 8),
    radialScope: polar(a => Math.round((a + Math.PI / 2) * 12 / (2 * Math.PI)) % 2 ? 3.3 : 5.9, 12)
        + spokes(10, 10, 7.4, 9.3, 8),
    radialRipple: ellipse(10, 10, 1.4, 1.4) + ellipse(10, 10, 4.8, 4.8) + spokes(10, 10, 7.4, 9.3, 8),
    // Cymatic's (R11.4.5, R11.6): a plate's rim, a four-lobed figure inside
    cymatic: ellipse(10, 10, 8.6, 8.6) + polar(a => 4.3 + 1.3 * Math.cos(4 * a), 64),
    lyrics: "M4.5 3H15.5Q17.5 3 17.5 5V11.5Q17.5 13.5 15.5 13.5H8L4.5 17V13.5Q2.5 13.5 2.5 11.5V5"
        + "Q2.5 3 4.5 3Z M6 6.8H14 M6 9.8H11.5",
    eq: "M5 3V17M10 3V17M15 3V17",
    // the Equalizer panel's delete button for a band (R19.2, N05)
    trash: "M3.5 5.5H16.5M8 5.5L8.5 3H11.5L12 5.5M5 5.5H15L14 17H6Z M8.5 8.5L8.8 14M11.5 8.5L11.2 14",
    // Review…'s Delete, deleting for good (R2.12): a flame, a smaller one inside it
    fire: "M10 17.5C5.5 17.5 4 14 4.5 11.5C5 9 7 8 7.5 5.5C9.5 7 10 8.5 10 10C11 8.5 12 6 11 2.5"
        + "C14.5 4.5 16 8.5 16 12C16 15.5 13.5 17.5 10 17.5Z M10 17.5C8.3 17.5 7.6 16 8 14.8"
        + "C8.4 13.6 9.6 13 10 11.8C11.4 13 12.2 14.3 12 15.6C11.8 16.8 11 17.5 10 17.5Z",
    // Play next in the selection bar (R7.2): a short list, a small ▶ on its top line (FILL's)
    playNext: "M10.5 6H17M3 11.5H17M3 16.5H17",
    // the 3D analyzer's gear (R11.3.1)
    gear: ellipse(10, 10, 2.6, 2.6) + ellipse(10, 10, 5.2, 5.2) + spokes(10, 10, 5, 7.2, 8),
    // Settings' groups (S01): Appearance's sun and Online's globe
    sun: ellipse(10, 10, 3.2, 3.2) + spokes(10, 10, 5, 7.5, 8),
    globe: ellipse(10, 10, 7, 7) + ellipse(10, 10, 3, 7) + "M3 10H17",
    // the mini player's Stay on top (R15.2) and the sleep timer's moon (R7.10)
    // the mini player's pin (R15.2, M04): off outlined, on top filled; all spaces moves it up and to
    // the left for a badge of two stacked spaces at its foot (FILL's)
    pin: PIN,
    pinTop: PIN,
    pinSpaces: PIN_MOVED,
    pinTopSpaces: PIN_MOVED,
    moon: "M8.52 3.16A7 7 0 1 0 16.84 11.48A6 6 0 0 1 8.52 3.16Z",
    // the mini player's Move and Size, by the keys (R15.2, R18.2)
    move: "M10 2.5V17.5M2.5 10H17.5M7.5 5L10 2.5L12.5 5M7.5 15L10 17.5L12.5 15"
        + "M5 7.5L2.5 10L5 12.5M15 7.5L17.5 10L15 12.5",
    resize: "M4.5 15.5L15.5 4.5M10 4.5H15.5V10M4.5 10V15.5H10",
}
const FILL = {
    // this computer's own choice in a sync problem's panel (R20.23, L40): a map pin, a hole in it
    here: "M10 18C7.4 14.2 4 11.6 4 7.9A6 6 0 0 1 16 7.9C16 11.6 12.6 14.2 10 18Z" + ellipse(10, 7.8, 2.1, 2.1),
    pinTop: PIN_HEAD,
    pinSpaces: SPACES,
    pinTopSpaces: PIN_HEAD_MOVED + SPACES,
    song: ellipse(5.8, 14.8, 2.4, 2) + ellipse(12.8, 12.8, 2.4, 2),
    playlist: ellipse(13, 16, 1.8, 1.5),
    more: ellipse(10, 4.5, 1.6, 1.6) + ellipse(10, 10, 1.6, 1.6) + ellipse(10, 15.5, 1.6, 1.6),
    star: starPoints(9),
    play: "M6 3.5L16.5 10L6 16.5Z",
    pause: "M5 3.5H8.6V16.5H5Z M11.4 3.5H15V16.5H11.4Z",
    next: "M4 4L13 10L4 16Z M13.5 5Q13.5 4 14.5 4H15.1Q16.1 4 16.1 5V15Q16.1 16 15.1 16H14.5"
        + "Q13.5 16 13.5 15Z",
    prev: "M16 4L7 10L16 16Z M6.5 5Q6.5 4 5.5 4H4.9Q3.9 4 3.9 5V15Q3.9 16 4.9 16H5.5Q6.5 16 6.5 15Z",
    queue: "M13 11.5L17.5 14.5L13 17.5Z",
    playNext: "M3 3L8 6L3 9Z",
    eq: ellipse(5, 7, 2, 2) + ellipse(10, 12.5, 2, 2) + ellipse(15, 5.5, 2, 2),
    drag: ellipse(7.5, 5, 1.3, 1.3) + ellipse(7.5, 10, 1.3, 1.3) + ellipse(7.5, 15, 1.3, 1.3)
        + ellipse(12.5, 5, 1.3, 1.3) + ellipse(12.5, 10, 1.3, 1.3) + ellipse(12.5, 15, 1.3, 1.3),
}
function stroke(name) { return STROKE[name] || "" }
function fill(name) { return FILL[name] || "" }
