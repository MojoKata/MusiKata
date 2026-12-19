"""The colour palettes (R6.2.3, Settings › Appearance › Colour palette, R13.8): for each, the
colours MusiKata draws with that are its own, in the dark theme and the light: the visualizations'
gradient (`cyan`, `accent`, `pink`, named for Neon's), the progress, the accent's shades (links,
what is behind a selection, the primary buttons and the words on them) and the Genres tiles' eight
(R9.1); and its icon's three, the same in both themes. The greys, the states' colours, the stars and
the covers' tints are no palette's: they stay Theme.qml's.

Plain data: `of` gives a palette as Theme.qml takes it (its `palette`), `cards` the picker's cards.
The colours were worked out from each palette's three and its progress, darker for the light theme,
so that each pair the interface draws reads as R18.4 asks (tests/test_app_palettes.py checks them):
a new palette is one more row here, its name in `musikata_core.settings.PALETTES`."""

from __future__ import annotations

from typing import Any

from musikata_core import settings

# each theme's colours, in this order (the last, the words on the primary buttons, one for both
# themes), then its Genres tiles' eight
TOKENS = (
    "cyan", "accent", "pink", "progress", "accentHi", "accentSoft", "sel", "primaryA", "primaryB",
    "primaryInk",
)  # fmt: skip


def _colours(text: str) -> list[str]:
    return [f"#{c}" for c in text.split()]


def _palette(
    icon: str, dark: str, dark_tiles: str, light: str, light_tiles: str, ink: str = "ffffff"
) -> dict[str, Any]:
    def look(colours: str, tiles: str) -> dict[str, Any]:
        own = zip(TOKENS, _colours(f"{colours} {ink}"), strict=True)
        return {**dict(own), "tiles": _colours(tiles)}

    return {
        "dark": look(dark, dark_tiles),
        "light": look(light, light_tiles),
        "icon": _colours(icon),
    }


# each: its icon's three; the dark theme's TOKENS and tiles; the light theme's; and the words on its
# primary buttons where white can't be read on them (a yellow's)
_PALETTES = {
    "ember": _palette(
        "e3bc26 fb8a45 e23d4f",
        "ffd84d fb8a45 e23d4f ffc53d ffb38a 4b2003 4b2003 904101 a54c04",
        "ffd84d fb8a45 e23d4f d63aa6 8f4fd0 9ea32e f6e0bd 5f86c9",
        "c27b00 ae5007 e23d4f ae6f07 8b3e00 fee1d2 ffdac7 904101 a54c04",
        "c8a409 cd6007 bb0030 ae0783 7423b6 797c03 d3a658 3b64ab",
    ),
    "neon": _palette(
        "22d3ee a78bfa f472b6",
        "22d3ee a78bfa f472b6 4ade80 c4b5fd 2b2450 2a2550 6d28d9 7c3aed",
        "a78bfa 22d3ee fbbf24 f472b6 34d399 ff5a4f 4f83ff b5e655",
        "0e7490 6d4fd8 be185d 15803d 5b3cc4 e9e3fd e4ddfb 6d28d9 7c3aed",
        "8260d7 0da2b7 c29210 cc3f8f 01a372 da131b 295be2 85b300",
    ),
    "ocean": _palette(
        "2ed5c6 5aa9ff 7b7cf7",
        "3fe0d0 5aa9ff 7b7cf7 5eead4 92c4fd 0b2f53 0b2f53 0059a2 0d67b7",
        "3fe0d0 5aa9ff 7b7cf7 2fae6f c9a3ff ecd9a0 ff8f78 2d62d8",
        "009a8e 176dbe 6f6ee8 0e8c7c 01569d d8eaff d0e5ff 0059a2 0d67b7",
        "10ada0 207fdb 5b53d9 008750 9f74d6 c0a54f d55f48 083fc1",
    ),
    "twilight": _palette(
        "2f8dff 7d6cff dc7bff",
        "2f8dff 7d6cff dc7bff 6ea8ff b1b1fd 2a2752 2a2752 563bcc 634cdd",
        "2f8dff 7d6cff dc7bff ff6f9f 2cc3cf 9a2ff0 ffb08c c3ceff",
        "2a89fb 6853e4 b252d3 457dd1 5539ca e4e5ff dfe0ff 563bcc 634cdd",
        "0269d1 603fe3 b547d9 d73977 0c96a0 7905c3 d17f58 8c9ae4",
    ),
    "aurora": _palette(
        "6bd493 2cc8bb a07cf5",
        "86efac 2cc8bb a07cf5 a3f0b5 54e4d6 003632 003632 00625b 06726a",
        "86efac 2cc8bb a07cf5 4fb0ff d6ee6a f58ad0 2b9a4e 4a5cf0",
        "2e9d5f 007970 8c67de 3f8b55 056059 c7f2ec baefe8 00625b 06726a",
        "43be77 0a9a8f 7e51d4 0086d7 a2b912 cb59a6 047734 3331d9",
    ),
    "forest": _palette(
        "c4c66e 55bd74 159a94",
        "e0e38a 55bd74 159a94 d3e07a 72d98e 043818 043818 00662f 057638",
        "e0e38a 55bd74 159a94 8d9a1f b9743f c94a70 93c9e0 f0a03c",
        "8d8f35 007d3a 0c8b86 798310 04632e d3f1d9 c9eed1 00662f 057638",
        "adaf4b 029648 067571 6b7507 995006 aa1851 34a0c6 bf7603",
    ),
    "volt": _palette(
        "ff2d42 4179ff 2f4dff",
        "ff2d42 4179ff 2f4dff ff2d42 99bafe 1a2c54 1a2c54 194bce 275bdf",
        "ff2d42 4179ff 9a4dff f546b4 2fd4ff ff8a2e b9c6e6 ffdb3d",
        "ff2d42 2c60e4 2f4dff f51c39 1747ca dde8ff d5e3ff 194bce 275bdf",
        "ca042a 1b50e4 7d09e0 c9018e 09a3c6 c96508 7a95dc c6a70b",
    ),
    "brass": _palette(
        "d9bf69 d6ab55 b3683c",
        "fbeec4 d6ab55 b3683c f3d58a f2c671 3d2a00 3d2a00 735300 846000",
        "fbeec4 d6ab55 b3683c 4fae98 b03a3a 8c9638 8a9fbe e88fa8",
        "b58012 8b6502 b3683c 95792d 6f5000 f7e6c7 f5e0ba 735300 846000",
        "cfb55f ad7f07 95450a 0a8973 960519 6a7303 4d78b8 bf627f",
    ),
    "sunset": _palette(
        "8b7bff f272ae fcb059",
        "8b7bff f272ae ffb35c ffb35c ff9bc7 4a1b31 4a1b31 a02467 b13675",
        "8b7bff f272ae ffb35c ff6a5a ffe694 a63fd0 5aa0ea b02c5c",
        "8877fb b83d7b b16d00 b16d00 9b1f63 ffdeea ffd6e6 a02467 b13675",
        "6a50e0 cb4087 d28200 d93329 caaf54 8707b0 2779c8 8f0443",
    ),
    "ruby": _palette(
        "ffa3ad f22c4e a80d3a",
        "ffa3ad f22c4e a80d3a ffa3ad ffabb4 4d1b1e 4d1b1e df0840 f22c4e",
        "ffa3ad f22c4e a80d3a ff8a3d d85ad0 f3dcc0 7a6ad8 5fb7a8",
        "ff7d8e f22c4e a80d3a f87788 990128 ffdfdf ffd8d8 df0840 f22c4e",
        "d2727f bf0735 81032a cc620c b421ae d6a058 5d45bc 009281",
    ),
    "tangerine": _palette(
        "f4b474 ff7a14 c44300",
        "ffc48a ff7a14 c44300 ffc48a fea97a 4b2003 4b2003 d26100 e86d09",
        "ffc48a ff7a14 c44300 ffe14d e0447a 4fb3a0 8a7fd6 93a832",
        "ee9435 db6500 c44300 e38a27 944303 fee1d2 ffdac7 d26100 e86d09",
        "cf9151 c55b04 953202 c8ac01 ba0859 0a8d7a 695ab6 6f8100",
    ),
    "citrine": _palette(
        "cfc26b debf0c dd9a00",
        "fff3a0 ffdd1f dd9a00 fff3a0 ffe96b 372d00 372d00 efc70f ffdd1f",
        "fff3a0 ffdd1f dd9a00 a8c93a f0743a 4fb7a6 d25c86 7f93dd",
        "d1a301 ad8104 b47d00 c49a0e 8b6701 f0e9c7 ede4ba efc70f ffdd1f",
        "c8bb5f c4a907 a97505 7f9b08 c34e07 0c8f7f b03064 5a6dbb",
        ink="2a2000",
    ),
    "emerald": _palette(
        "7bd29a 1fc46a 047a48",
        "9df5bb 1fc46a 047a48 9df5bb 4be084 02381a 02381a 06934d 01a556",
        "9df5bb 1fc46a 047a48 c3e04a 2bc4d4 f0dfa0 5a86e0 e08a5a",
        "05c26c 0f9c52 047a48 11b667 087e41 d2f1da c9eed2 06934d 01a556",
        "5fc285 0c964f 005c35 94ad0a 0997a4 c1aa54 3562c2 ba5f27",
    ),
    "cobalt": _palette(
        "7ac8ff 3390ff 3a48f5",
        "8fd0ff 3390ff 3a48f5 8fd0ff 8bbdfe 102e53 102e53 0157ad 0565c6",
        "8fd0ff 3390ff 3a48f5 17b3b0 9a6bff ecd8ae 6ff0b4 e07dff",
        "5191bd 006ad2 3a48f5 4483af 0153a6 d9eaff d2e5fe 0157ad 0565c6",
        "53a1d6 006bd3 2a00e1 058987 7a3ce1 c6a24f 01bf80 b849d9",
    ),
    "iris": _palette(
        "b6baff 6459ff 4a1fd0",
        "b9bdff 6459ff 4a1fd0 b9bdff 949bfd 262853 262853 5847ed 6459ff",
        "b9bdff 6459ff 4a1fd0 3f9dff c46bff 35c4c0 f07fb8 e8d4b0",
        "9198ff 6459ff 4a1fd0 8f95fc 5f52f8 e2e6ff dce1fe 5847ed 6459ff",
        "8a8dd8 4c25e7 3804a7 0376d5 a036dd 0a9794 c84f90 c69d4d",
    ),
    "amethyst": _palette(
        "dcaff8 bb66ff 6d3cf0",
        "ecd0ff bb66ff 6d3cf0 dcb0ff d3a5ff 38224b 38224b 8223bf 9137d0",
        "ecd0ff bb66ff 6d3cf0 f04fc0 ff9cb4 7f9bff b02a68 d8b48c",
        "b06ddd 963dd5 6d3cf0 ae4deb 7e1dba efe1ff ecdbff 8223bf 9137d0",
        "c095dc 9930de 5604cf c9009b d36b87 5871dc 8f004e ba823c",
    ),
    "mono": _palette(
        "bfc0c2 aab4c4 667287",
        "f8fafc aab4c4 667287 e2e8f0 c5cfe0 262e3b 262e3b 505967 5e6775",
        "f8fafc aab4c4 667287 cfa878 7fbf95 6b93d6 b787d0 cf7f7f",
        "858f9f 626c7a 2f3947 626c7a 4d5664 dee9f9 d9e4f4 505967 5e6775",
        "2f3947 798598 45536c a67739 409462 3a69ba 9156ae ad4e51",
    ),
}
# each one's colours in words, its card's tooltip
WORDS = {
    "ember": "Yellow, orange and red", "neon": "Cyan, violet and pink",
    "ocean": "Aqua, blue and indigo", "twilight": "Blue, indigo and purple",
    "aurora": "Mint, teal and violet", "forest": "Straw, green and deep teal",
    "volt": "Red, blue and deep blue", "brass": "Cream, gold and bronze",
    "sunset": "Violet, pink and apricot", "ruby": "Rose, red and deep crimson",
    "tangerine": "Peach, orange and burnt orange", "citrine": "Lemon, yellow and gold",
    "emerald": "Mint, green and deep green", "cobalt": "Sky, blue and ultramarine",
    "iris": "Periwinkle, indigo and deep indigo", "amethyst": "Lilac, purple and deep violet",
    "mono": "White, silver and slate",
}  # fmt: skip
# the icon the system shows, whichever palette is chosen (scripts/app_icon.py, the tray's): fixed
# when MusiKata is built, so the default palette's
SYSTEM_ICON: tuple[str, ...] = tuple(_PALETTES[settings.PALETTE]["icon"])


def of(name: str) -> dict[str, Any]:
    """The palette `name` as Theme.qml takes it: `dark` and `light`, each TOKENS and `tiles`, and
    `icon`; the default's for a name that is none."""
    return _PALETTES.get(name, _PALETTES[settings.PALETTE])


# the cards' small waveform: its bars' heights, 0 to 1, a song's made-up shape, the same on each;
# the first PLAYED of them in the palette's gradient. Plain bars, not the Waveform item (waveitem):
# the cards are made again at each change, and an item made in Python is never let go (A5.3)
BARS = (
    0.36, 0.52, 0.74, 0.60, 0.48, 0.56, 0.50, 0.82, 1.00, 0.92, 0.70,
    0.42, 0.30, 0.66, 0.88, 0.78, 0.58, 0.68, 0.46, 0.38, 0.30,
)  # fmt: skip
PLAYED = 16


def blend(colours: list[str], at: float) -> str:
    """The colour `at`, 0 to 1, of the visualizations' gradient through three, its middle at 0.6,
    as the waveform's is (waveitem)."""
    (a, b), share = (colours[:2], at / 0.6) if at < 0.6 else (colours[1:], (at - 0.6) / 0.4)
    pairs = ((int(a[i : i + 2], 16), int(b[i : i + 2], 16)) for i in (1, 3, 5))
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in pairs)


def cards() -> list[dict[str, Any]]:
    """The picker's cards, in its order: each palette's value, its name, its colours in words
    (the tooltip), and the colours of its small waveform's played bars in each theme."""
    return [
        {
            "value": name,
            "label": name.capitalize(),
            "tip": WORDS[name],
            **{
                theme: [
                    blend([of(name)[theme][k] for k in TOKENS[:3]], i / (PLAYED - 1))
                    for i in range(PLAYED)
                ]
                for theme in ("dark", "light")
            },
        }
        for name in settings.PALETTES
    ]
