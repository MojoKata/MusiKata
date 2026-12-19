"""The colour palettes (src/musikata/palettes.py; R6.2.3, #218): every palette whole, its colours
reading as R18.4 asks in both themes, its Genres tiles apart from each other, the theme starting in
the default, and the system's icon the default's.

Why: a palette is a row of forty colours nobody sees together, and a wrong one shows only to whoever
picks it: a link too faint to read, two genres in one colour, white bars lost on a pale icon."""

import itertools
import math
import os
import re
import sys

import pytest
import tree
from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine

from musikata import palettes, tints
from musikata_core import settings

sys.path.insert(0, os.path.join(tree.QML, "..", "..", "..", "scripts"))
import app_icon  # noqa: E402

THEMES = ("dark", "light")
HEX = re.compile(r"#[0-9a-f]{6}")
# Theme.qml's `tone: dark ? A : B`, the colours that are no palette's
PLAIN = {
    name: dict(zip(THEMES, pair, strict=True))
    for name, *pair in re.findall(
        r'color (\w+): dark \? "(#[0-9a-f]{6})" : "(#[0-9a-f]{6})"', tree.qml("Theme.qml")
    )
}
EVERY = pytest.mark.parametrize("name, theme", list(itertools.product(settings.PALETTES, THEMES)))


@pytest.fixture(scope="module")
def qml_theme(qapp):
    """Theme.qml itself, an engine's own copy."""
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(b'import QtQml; import "."; QtObject { property QtObject theme: Theme }',
                      QUrl.fromLocalFile(os.path.join(tree.QML, "ThemeTest.qml")))  # fmt: skip
    holder = component.create()
    assert holder is not None, component.errorString()
    yield holder.property("theme")
    holder.deleteLater()
    engine.deleteLater()


def rgb(colour):
    return tuple(int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))


def contrast(a, b):
    """WCAG's contrast of two colours, 1 to 21."""
    low, high = sorted(tints.luminance(rgb(c)) for c in (a, b))
    return (high + 0.05) / (low + 0.05)


def over(colour, ground, share):
    """`colour` at `share` of opacity over `ground`."""
    mixed = (c * share + g * (1 - share) for c, g in zip(rgb(colour), rgb(ground), strict=True))
    return "#" + "".join(f"{round(v * 255):02x}" for v in mixed)


def oklab(colour):
    """A colour in OKLab, where a distance is about what an eye sees."""
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb(colour))
    cone = [
        math.cbrt(x * r + y * g + z * b)
        for x, y, z in (
            (0.4122214708, 0.5363325363, 0.0514459929),
            (0.2119034982, 0.6806995451, 0.1073969566),
            (0.0883024619, 0.2817188376, 0.6299787005),
        )
    ]
    return [
        sum(k * c for k, c in zip(row, cone, strict=True))
        for row in (
            (0.2104542553, 0.7936177850, -0.0040720468),
            (1.9779984951, -2.4285922050, 0.4505937099),
            (0.0259040371, 0.7827717662, -0.8086757660),
        )
    ]


def closest(tiles, ground):
    """How far apart the two nearest of `tiles` are, each as its tile draws it on `ground`."""
    drawn = [oklab(over(c, ground, 0.30)) for c in tiles]
    return min(math.dist(a, b) for a, b in itertools.combinations(drawn, 2))


def test_each_palette_the_settings_know_is_whole_and_the_default_is_ember():
    assert settings.PALETTE == "ember" == settings.PALETTES[0] and len(settings.PALETTES) == 17
    assert tuple(palettes._PALETTES) == settings.PALETTES
    for name in settings.PALETTES:
        one = palettes.of(name)
        assert set(one) == {*THEMES, "icon"} and len(one["icon"]) == 3
        for theme in THEMES:
            assert set(one[theme]) == {*palettes.TOKENS, "tiles"}
            assert len(set(one[theme]["tiles"])) == 8, (name, theme)
        colours = [*one["icon"], *(c for t in THEMES for v in one[t].values()
                                   for c in ([v] if isinstance(v, str) else v))]  # fmt: skip
        assert all(HEX.fullmatch(c) for c in colours), name
    assert len({str(palettes.of(n)) for n in settings.PALETTES}) == 17
    assert palettes.of("dusk") is palettes.of("ember")  # a name that is none


def test_seven_palettes_are_of_one_hue_each_in_the_rainbows_order():
    """R6.2.3: red, orange, yellow, green, blue, indigo and violet, each light to deep."""
    seven = ("ruby", "tangerine", "citrine", "emerald", "cobalt", "iris", "amethyst")
    at = settings.PALETTES.index("ruby")
    assert settings.PALETTES[at : at + 7] == seven
    middles = []
    for name in seven:
        own = palettes.of(name)["dark"]
        labs = [oklab(own[k]) for k in ("cyan", "accent", "pink")]
        assert labs[0][0] > labs[1][0] > labs[2][0], name  # lighter to deeper
        hues = [math.degrees(math.atan2(b, a)) % 360 for _, a, b in labs]
        assert max(hues) - min(hues) < 35, (name, hues)
        middles.append(hues[1])
    assert middles == sorted(middles)
    assert min(b - a for a, b in itertools.pairwise(middles)) > 15, middles


@EVERY
def test_the_texts_on_a_palettes_selection_are_at_least_4_5_to_1(name, theme):
    """R18.4: a selected row's text, in the greys no palette changes."""
    own = palettes.of(name)[theme]
    for ground, words in itertools.product(("sel", "accentSoft"), ("text", "cell", "muted")):
        assert contrast(PLAIN[words][theme], own[ground]) >= 4.5, (ground, words)


@EVERY
def test_what_is_drawn_in_a_palettes_colours_is_at_least_3_to_1(name, theme):
    """R18.4: links on every surface and on a selection, the accent's text, fills and outlines on
    every surface, a tick on the accent, and the primary button's words."""
    own = palettes.of(name)[theme]
    surfaces = [PLAIN[g][theme] for g in ("bg", "side", "surface", "raised")]
    for ground in (*surfaces, own["sel"], own["accentSoft"]):
        assert contrast(own["accentHi"], ground) >= 3, ground
    for ground in surfaces:
        assert contrast(own["accent"], ground) >= 3, ground
    assert min(contrast(own["primaryInk"], own[k]) for k in ("primaryA", "primaryB")) >= 3


def test_every_button_on_the_primary_colours_has_their_words_colour():
    """R18.4: the equalizer's own had the text's near black on them in the light theme."""
    for name in ("Btn.qml", "EqualizerPanel.qml"):
        button = re.search(
            r"Row \{(?:(?!Row \{).)*?(?:btn|button)\.label.*?\n    \}", tree.qml(name), re.S
        )
        assert button is not None, name
        inks = re.findall(r"color: .*", button[0])
        assert len(inks) == 2 and all("primary ? Theme.primaryInk" in i for i in inks), name


@EVERY
def test_a_palettes_gradient_and_progress_are_at_least_2_to_1_on_the_window(name, theme):
    """R18.4: the gradient's middle is the accent, held to 3:1 above."""
    own = palettes.of(name)[theme]
    for drawn in ("cyan", "pink", "progress"):
        assert contrast(own[drawn], PLAIN["bg"][theme]) >= 2, drawn


@EVERY
def test_the_marks_on_a_palettes_accent_show(name, theme, qml_theme):
    """R18.4's exception, a switch's knob and the number on the equalizer's chosen band: near white
    on the accent by choice (#218), as clear at least as the icon's bars, and dark where the accent
    is too bright for that (Citrine's in the dark theme)."""
    qml_theme.setProperty("palette", palettes.of(name))
    qml_theme.setProperty("dark", theme == "dark")
    own = palettes.of(name)[theme]
    dark_ink = own["primaryInk"] != "#ffffff"
    assert dark_ink == (name == "citrine")
    for mark, plain in (("knobOn", "knob"), ("textOn", "text")):
        drawn = qml_theme.property(mark).name()
        assert contrast(drawn, own["accent"]) > 1.78, mark
        bright = dark_ink and theme == "dark"
        assert drawn == (own["primaryInk"] if bright else PLAIN[plain][theme]), mark


@EVERY
def test_a_palettes_genre_tiles_are_told_apart_and_their_words_read(name, theme):
    """R9.1: a tile is its colour at 30 % over the window, where the eight of the look before the
    palettes came as near each other as 0.022 (its two greens) in the dark theme and 0.017 in the
    light one; its name and its line, in `cell`, are over that (R18.4)."""
    ground, tiles = PLAIN["bg"][theme], palettes.of(name)[theme]["tiles"]
    assert closest(tiles, ground) > {"dark": 0.034, "light": 0.023}[theme]
    for words in ("text", "cell"):
        assert min(contrast(PLAIN[words][theme], over(c, ground, 0.30)) for c in tiles) >= 4.5


def test_the_icons_white_bars_show_on_every_palettes_and_the_systems_is_the_defaults():
    """The bars are as clear as on the icon's cyan before the palettes, 1.8:1; the build's icon
    (scripts/app_icon.py, which imports nothing of MusiKata's) and the tray's are Ember's."""
    for name in settings.PALETTES:
        assert min(contrast("#ffffff", c) for c in palettes.of(name)["icon"]) > 1.79, name
    assert tuple(palettes.of("ember")["icon"]) == palettes.SYSTEM_ICON
    assert tuple(zip((0.0, 0.55, 1.0), palettes.SYSTEM_ICON, strict=True)) == app_icon.STOPS


def test_the_theme_starts_in_the_default_palette_and_takes_its_own_colours_from_the_one_bound():
    """Theme.qml's own copy, shown until the window binds Settings', is Ember's to the colour, and
    none of a palette's colours is written anywhere else in it."""
    text = tree.qml("Theme.qml")
    start = text.index("property var palette: ({")
    copy = text[start : text.index("})", start)]
    ember = palettes.of("ember")
    expected = [c for t in THEMES for v in ember[t].values()
                for c in ([v] if isinstance(v, str) else v)]  # fmt: skip
    assert HEX.findall(copy) == [*expected, *ember["icon"]]
    for token in palettes.TOKENS:
        assert f"readonly property color {token}: look.{token}\n" in text, token
    for window in ("Main.qml", "FirstRun.qml"):
        assert 'property: "palette"; value: win.settings.palette' in tree.qml(window)


def test_the_pickers_cards_are_the_palettes_in_order_each_with_its_gradient():
    cards = palettes.cards()
    assert [c["value"] for c in cards] == list(settings.PALETTES)
    assert [c["label"] for c in cards[:3]] == ["Ember", "Neon", "Ocean"]
    assert all(c["light"] != c["dark"] for c in cards)
    assert cards[0]["tip"] == "Yellow, orange and red" and len({c["tip"] for c in cards}) == 17


def test_a_cards_waveform_is_bars_the_played_ones_in_the_palettes_gradient():
    """Its ends are the gradient's, its middle the accent's, as the waveform's are; and the cards
    hold no item made in Python, which a row made again would leave behind (A5.3)."""
    assert len(palettes.BARS) == 21 and max(palettes.BARS) == 1.0 and min(palettes.BARS) > 0.2
    for card, theme in itertools.product(palettes.cards(), THEMES):
        own = palettes.of(card["value"])[theme]
        drawn = card[theme]
        assert len(drawn) == palettes.PLAYED < len(palettes.BARS)
        assert (drawn[0], drawn[9], drawn[-1]) == (own["cyan"], own["accent"], own["pink"])
    assert palettes.blend(["#000000", "#ffffff", "#ff0000"], 0.3) == "#808080"
    assert "import MusiKata" not in tree.qml("SettingsDialog.qml")
