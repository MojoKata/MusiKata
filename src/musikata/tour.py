"""The tour (A1.6): `--tour DIR` drives the real app through each screen of the mockups on the
demo library and saves DIR/<screen>.png, offscreen; every screen's visible text is checked against
the box it is drawn in (layout.py), at the mockups' size and at the design point (R6.2.1), and what
runs past its box is written to DIR/layout.txt and fails the tour.

A screen shows one of three states the app starts in, and a run takes the screens of the state it
started in: the library ("library"), the first start (R2.1, "first-run": nothing configured and no
root given), or the library of a root that isn't there (R2.10, "unavailable": a root given that
isn't there, whose index an earlier run made). scripts/test-tour.sh starts it in each; nothing is
faked to show them.

Each step waits for what it needs (the scan to end, the window to take its size, the covers to
load, a search's rows to come), never a fixed time (docs/process/testing.md, "Principles"): what
loads off the GUI thread is polled for until nothing on the screen says it is `loading`.

The tour never touches the network: the online services are played back (`Services`, A7.8), the
client's transport over the demo library's own albums and songs, and lookups are allowed for its
run. Identify by sound's fingerprints are played back too (`fingerprints`: never fpcalc), and
looked up with MusiKata's own AcoustID key, as the app looks them up."""

from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.parse
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QWindow
from PySide6.QtQml import qmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow

from musikata_core import __version__, settings, update
from musikata_core.online import fingerprint, http
from musikata_core.sync import (
    apply,
    aside,
    firewall,
    listings,
    pairing,
    peers,
    replica,
    room,
    session,
)
from musikata_core.sync import cluster as clusters
from musikata_core.sync import engine as sync_engine

from . import layout
from .about import About
from .albumart import AlbumArt, encoded
from .analyzeritem import Analyzer
from .attention import Attention
from .bridges import Library, Player
from .coversonline import FindCovers
from .cymaticitem import Cymatic
from .dragging import Dragging
from .duplicates import Duplicates
from .edittags import EditTags
from .encodings import FixEncoding
from .equalizer import EqualizerPanel
from .firstrun import FirstRun
from .genres import Genres
from .history import ChangeHistory
from .identify import IdentifyBySound
from .infer import InferFromPath
from .lyrics import Lyrics
from .lyricsonline import AlbumLyrics, FindLyrics
from .miniplayer import MiniPlayer
from .nowplayingview import NowPlayingView
from .organize import OrganizeFiles
from .preferences import Preferences
from .problems import ProblemsPanel
from .radialitem import Radial
from .removing import Removing
from .scaling import Zoom, least_size
from .shortcuts import Sheet
from .smart import SmartPlaylists
from .spectrumitem import CoverSpectrum
from .sync import Peak, Sync
from .tagsonline import LookUpTags
from .tints import Tints
from .updates import Updates

# the mockups' size, the smallest the layout is checked at, and the screenshots'; the design point,
# MusiKata maximized on a 1920 x 1080 screen (R6.2.1), less what a panel or taskbar takes
SHOT = (1280, 800)
DESIGN = (1920, 1040)
SIZES = (SHOT, DESIGN)
# the large Text sizes (R13.8), at which every view stays usable in the mockups' size (R18.3):
# 150 %, and the largest, 200 %, in the mockups' size grown as the window's smallest grows above
# 150 % (`shot_at`, scaling.least_size: 1280 x 800 is 1707 x 1067 at 200 %), so its views have the
# room they have at 150 %. Each screen is checked at the two sizes at 100 %, then at the mockups'
# at each, and saved at each text (DIR/<screen>.png, DIR/150/<screen>.png, DIR/200/<screen>.png);
# the mini player's at its layout's size at each
LARGE = 150
LARGEST_TEXT = settings.TEXT_SIZES[1]


def shot_at(text: int) -> tuple[int, int]:
    """The mockups' size at Text size `text`: grown above 150 % as the full-size window's
    smallest is (scaling.least_size)."""
    return least_size(SHOT, text / 100)


PASSES: tuple[tuple[tuple[int, int], int], ...] = (
    (SHOT, 100), (DESIGN, 100), (shot_at(LARGE), LARGE), (shot_at(LARGEST_TEXT), LARGEST_TEXT)
)  # fmt: skip
MINI_PASSES: tuple[tuple[None, int], ...] = ((None, 100), (None, LARGE), (None, LARGEST_TEXT))

# (screen, what the window shows, as Library.go takes it): a screen is named for its mockup
# (docs/mockups/README.md), L03 by its first word only (L03-songs, the name the README's screenshot
# first had); one with no mockup takes the next number of its area (Artists, R2.6,
# is L10; a search being typed, R2.7, is L12). L03 and L07 show the Edit tags
# panel (R4.2) as their mockups do, open on the songs selected with fields typed into it ("edit");
# an album's page and an artist's show a search typed into the header over them, as their mockups do
# (L02, L11, R2.7); L02's album, Hymns for Machines, is on two discs, its songs under a heading for
# each (R2.6.3), as L38 lists its folder's in Folders' List (R2.9.4); an album's page and Folders'
# Cards are tinted by their covers' colors (R6.2.2),
# which are waited for as the covers are. N01, N02 and N03 are Now Playing (R11.4) over Glass
# Harbor's page, cued at Signal Fires with two songs added, with Waveform (R11.4.1), 3D analyzer
# (R11.4.2) and the picker cleared (R11.4.3): paused, as every screen is, so the cover's spectrum
# has settled to nothing, and the analyzer shows a still landscape of generated spectra, as the
# mockup draws one (analyzeritem.generated: with nothing heard it would be flat), its controls
# shown, and the picker's menu open on its seven choices in alphabetical order, as N02's mockup
# draws it (NowPlayingView.go's "nowPicker"); N11 is N02 at rest (R11.4.2): only the analyzer,
# grown into the room of the bar slid away, and the progress line along the window's foot, still,
# as every screen is. N13 to N16
# are the radial analyzers (R11.5) the same way: Radial wave with the picker open on it, then
# Radial breath, scope and ripple, each a still moment of its ring round generated levels, as the
# sketch of #170 draws them (Radial.go: "radial"); N17 is N13 at rest, the ring its size and its
# center lower with the view's middle (R11.5.1). N18 is Cymatic (R11.6) with the picker open on
# it, the sand settled on A's figure as the mockup draws it (Cymatic.go: "cymatic", a figure),
# taken after N02 (a screen at rest after one with the menu open would find it held by the menu),
# and N19, after N17, is it at rest, the sand on G's filling the window; N20, with no mockup, is
# N18 with the menu closed and its controls showing, playing 1:38 into 4:18, the sand shaken as by
# music heard: the root README's picture. N04 is N03 with the
# Lyrics switch on (R17.3): Signal Fires' timed lyrics from the demo library's .lrc, followed as at
# 1:38 into the song, the place N04 draws (Lyrics.go: the demo library's songs last a second). N05
# and N06 are the Equalizer panel (R19.2) over N01, as their mockups draw it: N05 on, with Choose by
# genre on, so Signal Fires plays Electronic, its fourth band selected; N06 a custom graphic preset,
# Car, chosen for this song (EqualizerPanel.go: nothing is kept, and what was there before is put
# back at the next screen). N10 has no mockup: Find online… (R17.4) over N04's view on Undertow,
# a song with no lyrics, the services played back (`Services`): `get` has nothing, so `search`
# lists three versions, timed first. N03 shows a sleep timer running (R7.10), its moon and 23:40
# left in the bar, as its mockup draws it; N09 has no mockup: N03 with the moon's menu of choices
# open, 30 minutes checked (Player.go: the timer is held at its time, never counting down, and none
# runs on a screen that doesn't name one).
# L19 is L08 with three of its songs selected and the strip's ⋮ menu open, each entry saying
# "(3 selected)", as the mockup's third part draws it (#143). T01 is Infer tags from path (R3) over
# L08's folder of songs, as its mockup draws it; T03 is
# Organize files (R12) over Your music folders, on the whole library, as its mockup draws it. The
# first queues Glass Harbor, paused at its first song, so every screen after it shows the
# now-playing bar (R6.5) and the playing album and song marked, with no sound to wait on
# (Player.go). X03 has no mockup: the Change history panel (R4.9) over Songs, listing the demo
# library's saves (demo_library.HISTORY). T07 has no mockup either: a bulk tool's preview (R4.5,
# R3.7), Number tracks over L03's four songs. T02 is the Album art dialog (R5.2) over Glass Harbor's
# page, as its mockup draws it. T04 is Find online… (R16.4) in the Album art dialog of Kindling, an
# album with no cover, opened over L07's Edit tags panel as its mockup draws it, the services played
# back (`Services`): four releases found, best first, the best chosen and fetched at full size, the
# footer saying what was sent. T05 is Look up tags (R16.5) over L08's folder of Tide Tables, the
# same services played back: the four editions with their pills, three shown, the best chosen, the
# preview of what it changes (the year one song lacks, an artist in lower case, and the MusicBrainz
# ids no demo song holds yet) with the songs' lengths beside the release's (a second each, as the
# demo library's are), the footer saying what was sent. T08 has no mockup: Identify by sound (R16.6)
# over Needs attention's Unnamed, on the demo library's files whose tags and path say nothing, their
# fingerprints and AcoustID's answers played back (`fingerprints`, `Services`): two recognized, Sure
# and Likely, one Doubtful and unchecked, one Not recognized, the footer saying what was sent. L15
# has no mockup: Needs attention's Find covers… (R16.4.1) over its Suggestions, on the first
# three of its albums, a doubtful one unchecked. L16 has no mockup: Glass Harbor's Find lyrics
# (R17.4) over its page, its songs but Signal Fires (which has its .lrc) looked up from the
# played-back services: timed, plain, an instrumental and one not found. G01 is Genres (R9.1) with
# the banner of the demo library's near duplicates (R9.5) and Electronic's ⋯ menu open, as its
# mockup draws it. L09 is Needs attention (R2.8) under All, each problem a heading with its songs,
# Signal Fires' exact copy selected under both of its problems, the selection bar over it and the
# Problems panel on it, as its mockup draws it. L40 is its Sync
# group on Laptop (R20.23), eight problems under the Sync chip, and its section under All.
# L41 is two libraries made one (R20.22): what differs, and the row over it all. L36 is
# Needs attention under Albums (#155 item 8):
# under each album whose songs differ, each song's own values for the fields it differs in, those
# most of the album doesn't share in amber, the heading's album a link, Spring Tide selected, its
# ▶ at its row's end. L14 has no mockup: Move to trash's question (R2.11)
# over Folders, about Mara Okafor's Kindling, drawn as L32's question is. L30 is the Review… dialog
# of Signal Fires' copies (R2.12) over it, as its mockup draws it, and L32 Clean up's question over
# L30, its worst copy set to Delete. T06 is Fix encoding… (R4.10) over it, on the demo
# library's Маяк, saved as Windows-1251 in a Latin-1 frame, as its mockup draws it. P01 is Road
# Trip's page (R8.2) with the sidebar's playlists (R6.3) and a drag held still (R8.5, R6.10), as
# its mockup draws it: three of its songs selected and carried onto Evening Focus, highlighted and
# named, the drag's card under it, and the insertion line a reorder would land on (Dragging.go:
# offscreen, no platform drag can be held, so the targets' state is set directly). P02 has no
# mockup: Four stars and up's page, a smart playlist (R8.9) drawn after P01, its kicker saying so,
# its rule in words under its line, Edit rule beside Export… and its rows without drag handles; P03
# is its Edit rule dialog over it, drawn after Export…'s. M01 is seven of the mini player's layouts
# (R15.3), a screen each (M01-mini-analyzer …), over Glass Harbor cued at Signal Fires as N01 is:
# Cover's and Analyzer's song and controls shown, as the mockup draws them, and Analyzer's
# landscape the generated one N02's is; M02 is the Remote with its right-click menu open (R15.4)
# and a sleep timer running, 23:40 left beside its item, as the mockup draws it; M03 is Cover and
# Analyzer at rest, only the art and its spectrum or the analyzer, and the progress; M05 is the
# four radial layouts, in M05's order, each round the still moment N13 to N16's are (Radial.go),
# and M06 Radial cymatic, its rays round the sand settled on D♯'s figure (Cymatic.go), taken before
# M02 opens its menu.
# Each is the window as the mini player (and its menu's own window) on a plain desktop, at its
# layout's default size, its pin and menu drawn as on a Mac (MiniPlayer.go's "spaces": offscreen,
# Qt has no all spaces), so the pin is on top and on all spaces and the menu has All spaces, as
# M01 and M02 draw them; X07 draws Linux's under X11, its ⋮ with All desktops.
# S06 is Settings › Sync (R13.12, R20.6) on Studio-PC, paired, as its mockup draws it: Find
# computers' rows with their pills, the copies with their colors and Unpair (Attic-PC too far
# behind, Garage-PC a newer version, Desktop's color set), Refused's lines, Sending and receiving
# paused with Resume and the speed limit at 5 MB/s (Sync.go: the tour's States, `sync_shown` and
# `sync_going`, stand in for the engine's; nothing runs). S06-settings-sync-shared is its inset:
# the same page on Den-PC, which shares the music folder with Studio-PC, Studio-PC holding its
# claim, "Synced by Studio-PC." and Sync here (R20.20). L39 is Albums with the card
# filling from Desktop (R20.18), its green line as far as the fill has got and its tooltip,
# "Receiving from Desktop: 1,204 of 8,310 songs" and the bytes to go, shown as the pointer on the
# icon shows it. X11 is ⋮ › Change history over Albums on Desktop, its sync entries (a batch
# received from Laptop, a scan's finds, a choice made in Sync's listings, this computer's save,
# yesterday's batch from Media-PC undone), and X12 the same with R20.16's question over them
# (ChangeHistory.go: the rows `history_shown` makes stand in for the index's). S09 is the
# pairing panel over it on Laptop, not yet paired, the three words shown; S10 the panel's first
# ending, the words that didn't match; S11 Laptop's page once Desktop unpaired it, the notice in
# the list's place; S12 Unpair this computer's question over Laptop's page, paired with three
# others; X09 the request from Desktop over Albums, the library paired, its card's sync icon shown.
# S01 is Settings (R13.1) at Tags over Albums, as its mockup draws it; S02 has no mockup: its Path
# patterns, with the demo library's song as the layout's example. S05 is its Appearance, the
# palettes' cards under Theme (R6.2.3). S07 is its General, whose rows
# are in both settings files and say which (R13.9), the folder's then the two switches of R20.8
# (Preferences.go: nothing is kept, and the rows are shown as a root that can be written shows
# them, the demo library being mounted read-only). S04 is Settings on the first start's window
# (R13.1), as its mockup draws it: over X01, General chosen, its folder's rows waiting for a music
# folder and its two switches working, while the shared groups have their rows. X10 is the first
# start's last step (R20.10), the folder chosen, as its mockup draws it: Find computers' list with
# Desktop and Laptop, Laptop picked; then the panel over the step on its words, as the pick opens
# it; Pair pressed, waiting for Laptop; and paired, the room line and Done (FirstRun.go, over a
# bridge of its own the tour drives as Sync.go: nothing runs, no folder is opened).
# X04 has no mockup: ⋮ › Check for updates… (R1.9) over Albums, GitHub played back
# (`Services`, `release_of`): the next minor version after this one is out, its notes shown with
# Release page, Later and Update. X05 is ⋮ › About MusiKata (R6.6) over Albums, as its mockup draws
# it, with what this run carries (about.facts_of): no release key's fingerprint while there is no
# key, and the notices' button faded, run from source. L17 is Albums with the sidebar narrowed to
# its icons (R6.3), as its (<) narrows it. L18 is a first scan under way (R2.3), as its mockup draws
# it: the root's card held at 4,800 of 12,000 files read at 120 a second, its bar under its line,
# the sidebar open at 100 % and narrowed to its icons at 150 %, the bar then under the card's folder
# (Library.go: the card is held, no scan runs, and the views show the demo library whole). L20 is
# the first of its mockup's three states, Playing, on Albums: Glass Harbor cued with 38 % of its
# first song played (Player.go) and its tile's spectrum standing still at generated levels, as the
# mockup draws them (CoverSpectrum.go: nothing is heard); every other screen is paused, so a
# playing cover there shows its bars as stubs (R2.6.1).
HYMNS = "Ironwood Choir/Hymns for Machines"  # the demo library's album on two discs (R2.6.3)
MINI = {"view": "album", "album": "Glass Harbor", "queue": "Glass Harbor", "at": 3,
        "added": ["Neap Tide", "Moonpull"], "spaces": "cocoa"}  # fmt: skip
STEPS: list[tuple[str, dict[str, Any]]] = [
    ("L01-albums", {"view": "albums", "queue": "Glass Harbor"}),
    ("L02-album", {"view": "album", "album": "Hymns for Machines", "search": "rating:>=4"}),
    ("L10-artists", {"view": "artists"}),
    ("L17-sidebar-icons", {"view": "albums", "queue": "Glass Harbor", "sidebar": "icons"}),
    ("L18-first-scan", {"view": "albums", "scan": {"done": 4_800, "of": 12_000, "rate": 120.0}}),
    ("L11-artist", {"view": "artist", "artist": "Lumen Drift", "search": "ebb"}),
    (
        "L03-songs",
        {
            "view": "songs",
            "search": "electronic",
            "select": ["Neap Tide", "Spring Tide", "Slack Water", "Moonpull"],
            "edit": {"artist": "Lumen Drift", "genres": "Electronic", "year": "2022"},
        },
    ),
    (
        "T07-number-tracks",
        {
            "view": "songs",
            "search": "electronic",
            "select": ["Neap Tide", "Spring Tide", "Slack Water", "Moonpull"],
            "edit": {},
            "tool": {"name": "number"},
        },
    ),
    ("L04-folders", {"view": "folders", "folder": "", "mode": "small"}),
    ("L05-folders-large", {"view": "folders", "folder": "Lumen Drift", "mode": "large"}),
    (
        "L06-folders-cards",
        {
            "view": "folders",
            "folder": "",
            "mode": "cards",
            "select": ["Lumen Drift", "Mara Okafor"],
        },
    ),
    (
        "L07-folders-list",
        {
            "view": "folders",
            "folder": "Mara Okafor",
            "mode": "list",
            "select": ["Mara Okafor/Kindling", "Mara Okafor/Kindling (acoustic).m4a"],
            "edit": {"album": "Kindling", "genres": "Soul"},
        },
    ),
    ("L08-folder-songs", {"view": "folders", "folder": "Lumen Drift/Tide Tables", "mode": "small"}),
    # L26's and L27's other modes (#148): a folder of songs' songs as Large tiles, as cards and as
    # List's rows; a folder of folders and songs in Small images
    ("L26-songs-large", {"view": "folders", "folder": "Lumen Drift/Tide Tables", "mode": "large"}),
    ("L26-songs-cards", {"view": "folders", "folder": "Lumen Drift/Tide Tables", "mode": "cards"}),
    ("L26-songs-list", {"view": "folders", "folder": "Lumen Drift/Tide Tables", "mode": "list"}),
    ("L27-songs-mixed", {"view": "folders", "folder": "Mara Okafor", "mode": "small"}),
    ("L38-folder-discs", {"view": "folders", "folder": HYMNS, "mode": "list"}),
    (
        "L19-folder-menus",
        {
            "view": "folders",
            "folder": "Lumen Drift/Tide Tables",
            "mode": "small",
            "select": [
                f"Lumen Drift/Tide Tables/{n}.flac"
                for n in ("02 - Spring Tide", "03 - Slack Water", "04 - Moonpull")
            ],
            "stripMenu": "more",
        },
    ),
    (
        "T01-infer-from-path",
        {"view": "folders", "folder": "Lumen Drift/Tide Tables", "mode": "small", "infer": True},
    ),
    (
        "T05-look-up-tags",
        {
            "view": "folders",
            "folder": "Lumen Drift/Tide Tables",
            "mode": "small",
            "lookUp": "Tide Tables",
        },
    ),
    ("T03-organize-files", {"view": "folders", "folder": "", "mode": "small", "organize": ""}),
    (
        "L14-move-to-trash",
        {
            "view": "folders",
            "folder": "Mara Okafor",
            "mode": "small",
            "trash": "Mara Okafor/Kindling",
        },
    ),
    ("L12-search", {"view": "albums", "search": "lumen dri"}),
    (
        "N08-up-next",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "upNext": True,
        },
    ),
    (
        "N01-now-playing-waveform",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "waveform",
        },
    ),
    (
        "N02-now-playing-3d-analyzer",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "analyzer",
            "landscape": True,
            "nowPicker": True,
        },
    ),
    (
        "N18-now-playing-cymatic",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "cymatic",
            "cymatic": 9,
            "nowPicker": True,
        },
    ),
    (
        "N13-now-playing-radial-wave",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "radial_wave",
            "radial": True,
            "nowPicker": True,
        },
    ),
    (
        "N14-now-playing-radial-breath",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "radial_breath",
            "radial": True,
        },
    ),
    (
        "N15-now-playing-radial-scope",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "radial_scope",
            "radial": True,
        },
    ),
    (
        "N16-now-playing-radial-ripple",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "radial_ripple",
            "radial": True,
        },
    ),
    (
        "N17-now-playing-radial-at-rest",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "radial_wave",
            "radial": True,
            "nowRest": True,
        },
    ),
    (
        "N19-now-playing-cymatic-at-rest",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "cymatic",
            "cymatic": 7,
            "nowRest": True,
        },
    ),
    (
        "N20-now-playing-cymatic-controls",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "length": 258.0,
            "played": 0.38,
            "playing": True,
            "nowPlaying": "cymatic",
            "cymatic": 9,
            "cymaticHeard": True,
        },
    ),
    (
        "N11-now-playing-3d-analyzer-at-rest",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "analyzer",
            "nowRest": True,
            "landscape": True,
        },
    ),
    (
        "N03-now-playing-queue",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "none",
            "sleep": 1420,
        },
    ),
    (
        "N09-sleep-timer",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "none",
            "sleep": 1420,
            "sleepMenu": True,
        },
    ),
    (
        "N04-now-playing-lyrics",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 3,
            "added": ["Neap Tide", "Moonpull"],
            "nowPlaying": "none",
            "lyrics": {"at": 98},
        },
    ),
    (
        "N10-find-lyrics-online",
        {
            "view": "album",
            "album": "Glass Harbor",
            "queue": "Glass Harbor",
            "at": 4,
            "nowPlaying": "none",
            "lyrics": {"at": 0},
            "findLyrics": True,
        },
    ),
    (
        "N05-equalizer",
        {**MINI, "nowPlaying": "waveform", "equalizer": "parametric"},
    ),
    (
        "N06-equalizer-graphic",
        {**MINI, "nowPlaying": "waveform", "equalizer": "graphic"},
    ),
    ("M01-mini-analyzer", {**MINI, "mini": "analyzer", "miniHover": True, "landscape": True}),
    ("M01-mini-card", {**MINI, "mini": "card"}),
    ("M01-mini-cover", {**MINI, "mini": "cover", "miniHover": True}),
    ("M01-mini-details", {**MINI, "mini": "details"}),
    ("M01-mini-disc", {**MINI, "mini": "disc"}),
    ("M01-mini-remote", {**MINI, "mini": "remote"}),
    ("M01-mini-strip", {**MINI, "mini": "strip"}),
    ("M05-mini-radial-breath", {**MINI, "mini": "radial_breath", "radial": True}),
    ("M05-mini-radial-wave", {**MINI, "mini": "radial_wave", "radial": True}),
    ("M05-mini-radial-scope", {**MINI, "mini": "radial_scope", "radial": True}),
    ("M05-mini-radial-ripple", {**MINI, "mini": "radial_ripple", "radial": True}),
    ("M06-mini-radial-cymatic", {**MINI, "mini": "radial_cymatic", "radial": True, "cymatic": 3}),
    ("M02-mini-player-menu", {**MINI, "mini": "remote", "miniMenu": True, "sleep": 1420}),
    ("M03-mini-analyzer-at-rest", {**MINI, "mini": "analyzer", "landscape": True}),
    ("M03-mini-cover-at-rest", {**MINI, "mini": "cover"}),
    ("T02-album-art", {"view": "album", "album": "Glass Harbor", "art": True}),
    (
        "T04-find-cover-online",
        {
            "view": "folders",
            "folder": "Mara Okafor",
            "mode": "list",
            "select": ["Mara Okafor/Kindling", "Mara Okafor/Kindling (acoustic).m4a"],
            "edit": {"album": "Kindling", "genres": "Soul"},
            "art": "Kindling",
            "online": True,
        },
    ),
    ("G01-genres", {"view": "genres", "genreMenu": "Electronic"}),
    (
        "L09-needs-attention",
        {
            "view": "attention",
            "attention": "all",
            "pick": ["_Incoming/new rips/Signal Fires.flac"],
            "problems": True,
        },
    ),
    (
        "L40-attention-sync",
        {
            "view": "attention",
            "attention": "sync",
            "sync": "L40",
            "syncRow": "Neap Tide",
            "syncPanel": True,
        },
    ),
    # L42's panels, each on its own row of the same grid
    *(
        (
            f"L42-sync-panels-{name}",
            {
                "view": "attention",
                "attention": "sync",
                "sync": "L42",
                "syncRow": row,
                "syncPanel": True,
            },
        )
        for name, row in (
            ("rating", "Rating"),
            ("files", "Two files"),
            ("place", "Moved on"),
            ("trashed", "Moved to trash"),
            ("playlist", "Playlist"),
            ("missing", "Missing"),
            ("removed", "removed"),
            ("named", "named"),
            ("alone", "Only on"),
            ("apply", "applied"),
        )
    ),  # fmt: skip
    (
        "L41-attention-differs",
        {
            "view": "attention",
            "attention": "sync",
            "sync": "L41",
            "syncRow": "Laptop differ",
            "syncPanel": True,
        },
    ),
    (
        "L41-attention-differs-title",
        {
            "view": "attention",
            "attention": "sync",
            "sync": "L41",
            "syncRow": "Title differs",
            "syncPanel": True,
        },
    ),
    (
        "L40-attention-sync-all",
        {"view": "attention", "attention": "all", "sync": "L40"},
    ),  # its section
    (
        "L36-attention-values",
        {
            "view": "attention",
            "attention": "albums",
            "pick": ["Lumen Drift/Tide Tables/02 - Spring Tide.flac"],
        },
    ),
    # the marks and the Problems panel (R2.8.1, R2.8.2): Folders at the root, its dots; Signal
    # Fires' exact copy selected, the panel on its copies; a song spelling its artist in lower case
    ("L33-problem-marks", {"view": "folders", "mode": "small"}),
    (
        "L29-problems-copies-b",
        {
            "view": "folders",
            "folder": "_Incoming/new rips",
            "mode": "small",
            "select": ["_Incoming/new rips/Signal Fires.flac"],
            "problems": True,
        },
    ),  # fmt: skip
    (
        "L31-problems-group",
        {
            "view": "folders",
            "folder": "Lumen Drift",
            "mode": "small",
            "select": ["Lumen Drift/lumen drift - ebb & flow.mp3"],
            "problems": True,
        },
    ),  # fmt: skip
    (  # L35's Settle… card: a song a computer disagrees on, marked, in Folders (R20.23)
        "L35-problems-cards-sync",
        {
            "view": "folders",
            "folder": "Lumen Drift/2019 - Glass Harbor",
            "mode": "small",
            "select": ["Lumen Drift/2019 - Glass Harbor/05 - Undertow.flac"],
            "problems": True,
            "sync": "L40",
        },
    ),
    ("L15-find-covers-online", {"view": "attention", "attention": "suggestions", "findCovers": 3}),
    ("T08-identify-by-sound", {"view": "attention", "attention": "unnamed", "identify": True}),
    ("L16-find-lyrics", {"view": "album", "album": "Glass Harbor", "albumLyrics": "Glass Harbor"}),
    ("L30-review-copies", {"view": "attention", "attention": "copies", "review": "Signal Fires"}),
    (
        "L32-review-confirm",
        {"view": "attention", "attention": "copies", "review": "Signal Fires", "confirm": True},
    ),
    ("T06-fix-encoding", {"view": "attention", "attention": "copies", "fix": "Маяк"}),
    (
        "P01-playlist-drag",
        {
            "view": "playlist",
            "playlist": "Road Trip",
            "drag": {"rows": [1, 2, 3], "onto": "Evening Focus", "line": 5},
        },
    ),
    ("P02-smart-playlist", {"view": "playlist", "playlist": "Four stars and up"}),
    ("P03-smart-rule", {"view": "playlist", "playlist": "Four stars and up", "rule": True}),
    ("X03-change-history", {"view": "songs", "select": [], "history": True}),
    ("S01-settings-tags", {"view": "albums", "settings": "tags"}),
    ("S02-settings-patterns", {"view": "albums", "settings": "patterns"}),
    ("S05-settings-appearance", {"view": "albums", "settings": "appearance"}),
    ("S07-settings-general", {"view": "albums", "settings": "general"}),
    (
        "S06-settings-sync",
        {"view": "albums", "settings": "sync", "sync": "S06", "scroll": "copies"},
    ),
    (
        "S06-settings-sync-shared",
        {"view": "albums", "settings": "sync", "sync": "S06-shared", "scroll": "shared"},
    ),
    ("L39-sync-card", {"view": "albums", "sync": "L39"}),
    ("X11-change-history", {"view": "albums", "history": "X11"}),
    ("X12-undo-received-add", {"view": "albums", "history": "X12"}),
    ("S09-sync-pairing", {"view": "albums", "settings": "sync", "sync": "S09"}),
    ("S13-sync-combine", {"view": "albums", "settings": "sync", "sync": "S13"}),
    ("S13-sync-combine-paired", {"view": "albums", "settings": "sync", "sync": "S13-paired"}),
    ("S10-sync-pairing-ended", {"view": "albums", "settings": "sync", "sync": "S10"}),
    ("S11-sync-unpaired", {"view": "albums", "settings": "sync", "sync": "S11"}),
    ("S12-sync-unpair", {"view": "albums", "settings": "sync", "sync": "S12"}),
    ("X09-pair-request", {"view": "albums", "queue": "Glass Harbor", "sync": "X09"}),
    ("X04-check-for-updates", {"view": "albums", "updates": True}),
    ("X05-about", {"view": "albums", "about": True}),
    (
        "L20-playing-covers",
        {"view": "albums", "queue": "Glass Harbor", "played": 0.38, "spectrum": True},
    ),
    (
        "X07-more-menu",
        {"view": "albums", "queue": "Glass Harbor", "moreMenu": True, "spaces": "xcb"},
    ),
    ("X08-keyboard-shortcuts", {"view": "albums", "shortcuts": True}),
    ("X01-first-run", {"state": "first-run"}),
    ("S04-settings-first-start", {"state": "first-run", "settings": "general"}),
    ("X10-first-run-pair", {"state": "first-run", "settings": None, "first": "X10"}),
    ("X10-first-run-pair-words", {"state": "first-run", "settings": None, "first": "X10-words"}),
    (
        "X10-first-run-pair-waiting",
        {"state": "first-run", "settings": None, "first": "X10-waiting"},
    ),
    ("X10-first-run-pair-paired", {"state": "first-run", "settings": None, "first": "X10-paired"}),
    ("X02-root-unavailable", {"state": "unavailable", "view": "albums"}),
]
POLL = 20  # ms between looks at whether the covers have loaded
DESKTOP = QColor("#12151f")  # what the mini player's screens show behind its window
ROOM = 40  # their room around it
PATIENCE = 30_000  # ms the covers may take before the shot is taken anyway, and the tour fails


def state_of(library: Library | None) -> str:
    """The state a run started in: "first-run" (no library yet), "unavailable" (its root isn't
    there) or "library"."""
    if library is None:
        return "first-run"
    return "library" if library.available else "unavailable"


def screens(state: str) -> list[str]:
    """The screens a run started in `state` takes."""
    return [name for name, step in STEPS if step.get("state", "library") == state]


def loading(item: QQuickItem) -> bool:
    """Whether a visible item under `item` says it is still `loading` (a cover, Cover.qml)."""
    if not item.isVisible():
        return False
    if item.property("loading") is True:
        return True
    return any(loading(child) for child in item.childItems())


def making(window: QQuickWindow) -> bool:
    """Whether QML is still making items for `window` in the background (its engine's incubating
    objects): a list's rows past its edge, made a few each frame. The screen isn't settled until
    they are made and laid out (`Tour._settle`)."""
    engine = qmlEngine(window)
    controller = engine.incubationController() if engine is not None else None
    return controller is not None and controller.incubatingObjectCount() > 0


def analyzers(item: QQuickItem) -> list[Analyzer]:
    """The 3D analyzers under `item`, shown or not."""
    found = [item] if isinstance(item, Analyzer) else []
    for child in item.childItems():
        found.extend(analyzers(child))
    return found


def radials(item: QQuickItem) -> list[Radial]:
    """The radial analyzers under `item`, shown or not."""
    found = [item] if isinstance(item, Radial) else []
    for child in item.childItems():
        found.extend(radials(child))
    return found


def cymatics(item: QQuickItem) -> list[Cymatic]:
    """The Cymatic items under `item`, shown or not."""
    found = [item] if isinstance(item, Cymatic) else []
    for child in item.childItems():
        found.extend(cymatics(child))
    return found


def spectrums(item: QQuickItem) -> list[CoverSpectrum]:
    """The covers' spectrums under `item`, shown or not."""
    found = [item] if isinstance(item, CoverSpectrum) else []
    for child in item.childItems():
        found.extend(spectrums(child))
    return found


def desktop(shots: list[tuple[QRect, QImage]]) -> QImage:
    """Windows' pictures, each at its place on the screen, on a plain desktop ROOM wider than
    them all (the mini player and its menu, M01, M02)."""
    if not shots:
        return QImage()
    whole = QRect(shots[0][0])
    for place, _ in shots[1:]:
        whole = whole.united(place)
    whole.adjust(-ROOM, -ROOM, ROOM, ROOM)
    image = QImage(whole.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(DESKTOP)
    painter = QPainter(image)
    for place, shot in shots:
        painter.drawImage(place.topLeft() - whole.topLeft(), shot)
    painter.end()
    return image


def popups(skip: list[QWindow]) -> list[QQuickWindow]:
    """The windows shown but those of `skip`: a menu's or a tooltip's of its own (Popup.Window)."""
    return [
        w
        for w in QGuiApplication.topLevelWindows()
        if isinstance(w, QQuickWindow) and w.isVisible() and all(w is not s for s in skip)
    ]


def _waiting_on(item: QQuickItem, tints: bool) -> None:
    """Says on stderr what a step waits on: whether the cover colors are busy, and which items
    are loading, so a screen that runs out of patience says why."""
    found = []

    def walk(at: QQuickItem) -> None:
        if not at.isVisible():
            return
        if at.property("loading") is True:
            found.append(f"{type(at).__name__} {at.objectName()!r} {at.property('source')!s:.80}")
        for child in at.childItems():
            walk(child)

    walk(item)
    print(f"the tour waits: tints {tints}, loading {found}", file=sys.stderr, flush=True)


def _quit(code: int) -> None:
    QGuiApplication.exit(code)


class Tour(QObject):
    def __init__(
        self,
        window: QQuickWindow,
        library: Library | None,
        out: str,
        only: str = "",
        done: Callable[[int], None] = _quit,
        player: Player | None = None,
        history: ChangeHistory | None = None,
        edit: EditTags | None = None,
        art: AlbumArt | None = None,
        genres: Genres | None = None,
        attention: Attention | None = None,
        copies: Duplicates | None = None,
        encodings: FixEncoding | None = None,
        infer: InferFromPath | None = None,
        dragging: Dragging | None = None,
        smart: SmartPlaylists | None = None,
        organize: OrganizeFiles | None = None,
        removing: Removing | None = None,
        now: NowPlayingView | None = None,
        tints: Tints | None = None,
        lyrics: Lyrics | None = None,
        mini: MiniPlayer | None = None,
        equalizer: EqualizerPanel | None = None,
        prefs: Preferences | None = None,
        covers: FindCovers | None = None,
        lookup: LookUpTags | None = None,
        identify: IdentifyBySound | None = None,
        find_lyrics: FindLyrics | None = None,
        album_lyrics: AlbumLyrics | None = None,
        updates: Updates | None = None,
        zoom: Zoom | None = None,
        about: About | None = None,
        shortcuts: Sheet | None = None,
        problems: ProblemsPanel | None = None,
        sync: Sync | None = None,
        first: FirstRun | None = None,
    ) -> None:
        super().__init__(window)
        names = [n for n in only.split(",") if n]
        unknown = set(names) - {n for n, _ in STEPS}
        if unknown:
            raise ValueError(f"no such screen: {', '.join(sorted(unknown))}")
        mine = screens(state_of(library))
        self.steps = [(n, s) for n, s in STEPS if n in mine and (not names or n in names)]
        self.win, self.library, self.out, self.done = window, library, out, done
        self.player, self.history, self.edit, self.art = player, history, edit, art
        self.genres, self.attention, self.copies = genres, attention, copies
        self.encodings, self.infer, self.dragging = encodings, infer, dragging
        self.smart, self.organize, self.removing = smart, organize, removing
        self.now, self.tints, self.lyrics, self.mini = now, tints, lyrics, mini
        self.equalizer, self.prefs, self.covers = equalizer, prefs, covers
        self.lookup, self.identify = lookup, identify
        self.find_lyrics, self.album_lyrics = find_lyrics, album_lyrics
        self.updates, self.zoom, self.about = updates, zoom, about
        self.shortcuts, self.problems, self.sync = shortcuts, problems, sync
        # the first start's last step (X10), over a Sync bridge that never makes an engine
        self.first = first
        self._first_sync = (
            Sync(settings.Sync(), "Studio-PC", _no_engine, parent=self)
            if first is not None
            else None
        )
        self._text_size = zoom.text_size if zoom is not None else 100  # put back at the end
        self.faults: list[str] = []
        self.saved: list[str] = []
        self._i = 0
        self._size = 0
        self._waiting: Callable[[], None] | None = None
        self._waited = 0
        self._texts: list[list[tuple[str, int, int, int, int]]] | None = None

    def start(self) -> None:
        """Shows the window at the mockups' size, then steps through once no scan runs."""
        self.win.setWidth(SHOT[0])
        self.win.setHeight(SHOT[1])
        self.win.show()
        if self.library is not None and self.library.scanning:
            self.library.scanningChanged.connect(self._scanned)
        else:
            QTimer.singleShot(0, self._step)

    def _scanned(self) -> None:
        if self.library is not None and not self.library.scanning:
            self.library.scanningChanged.disconnect(self._scanned)
            self._step()

    def _step(self) -> None:
        if self._i >= len(self.steps):
            self._finish()
            return
        name, step = self.steps[self._i]
        if self.library is not None and "view" in step:
            self.library.go(step)
        if self.player is not None and "view" in step:
            self.player.go(step)
        if self.history is not None and "view" in step:
            self.history.go(step, history_shown(step.get("history"), self.history.now()))
        if self.edit is not None and self.library is not None and "view" in step:
            self.edit.go(step, self.library)
        if self.problems is not None and "view" in step:
            self.problems.go(step)
        if self.art is not None and self.library is not None and "view" in step:
            self.art.go(step, self.library)
        if self.genres is not None and "view" in step:
            self.genres.go(step)
        if self.attention is not None and "view" in step:
            self.attention.go(step)
        if self.covers is not None and self.library is not None and "view" in step:
            self.covers.go(step, self.library.property("attention"))
        if self.lookup is not None and "view" in step:
            self.lookup.go(step)
        if self.identify is not None and "view" in step:
            self.identify.go(step, fingerprints)
        if self.copies is not None and "view" in step:
            self.copies.go(step)
        if self.encodings is not None and "view" in step:
            self.encodings.go(step)
        if self.infer is not None and "view" in step:
            self.infer.go(step)
        if self.dragging is not None and "view" in step:
            self.dragging.go(step)
        if self.smart is not None and "view" in step:
            self.smart.go(step)
        if self.organize is not None and "view" in step:
            self.organize.go(step)
        if self.removing is not None and "view" in step:
            self.removing.go(step)
        if self.lyrics is not None and "view" in step:
            self.lyrics.go(step)
        if self.find_lyrics is not None and "view" in step:
            shown = self.lyrics.shown_path() if self.lyrics is not None else ""
            self.find_lyrics.go(step, shown)
        if self.album_lyrics is not None and "view" in step:
            self.album_lyrics.go(step)
        if self.now is not None and "view" in step:
            self.now.go(step)
        if self.equalizer is not None and "view" in step:
            self.equalizer.go(step)
        if self.mini is not None and "view" in step:
            self.mini.go(step)
        if self.sync is not None and "view" in step:  # before Settings opens on its page
            toured, name, question = sync_shown(step.get("sync"), self.sync.now())
            self.sync.go(toured, name, question, **sync_going(step.get("sync")))
            if self.library is not None and step.get("sync") in ("L40", "L41", "L42"):
                self.library.property("attention").show_sync(
                    str(step.get("syncRow", "")), bool(step.get("syncPanel"))
                )
        if (
            self.first is not None
            and self._first_sync is not None
            and step.get("state") == "first-run"
        ):
            toured, name, _ = sync_shown(step.get("first"), self._first_sync.now())
            self._first_sync.go(toured, name)
            on = "first" in step
            self.first.go(
                self._first_sync if on else None, picked=_SYNC_KEYS["Laptop"] if on else ""
            )
        if self.prefs is not None and ("view" in step or "settings" in step):
            self.prefs.go(step)  # S04's on the first start's window, which has no view
        if self.updates is not None and "view" in step:
            self.updates.go(step)
        if self.about is not None and "view" in step:
            self.about.go(step)
        if self.shortcuts is not None and "view" in step:
            self.shortcuts.go(step)
        if self.library is not None and "view" in step:
            self.library.narrowing.go(step)  # the sidebar narrowed to its icons, or not (L17)
        if "view" in step:
            for window in self._windows():
                for analyzer in analyzers(window.contentItem()):
                    analyzer.go(step)
                for ring in radials(window.contentItem()):
                    ring.go(step)
                for plate in cymatics(window.contentItem()):
                    plate.go(step)
                for spectrum in spectrums(window.contentItem()):
                    spectrum.go(step)
        self._size = 0
        self._at_size()

    def _windows(self) -> list[QQuickWindow]:
        """The windows the step shows: MusiKata's one, the mini player in M01 and M02 (R15)."""
        return [self.win]

    def _target(self) -> QQuickWindow:
        """The window the current step's screen is of."""
        return self.win

    def _mini(self) -> bool:
        """Whether the current step's screen is of the window as the mini player (M01, M02)."""
        return "mini" in self.steps[self._i][1]

    def _passes(self) -> tuple[tuple[tuple[int, int] | None, int], ...]:
        """The sizes and text sizes the current step is checked at: the mini player's at its
        layout's own size."""
        return MINI_PASSES if self._mini() else PASSES

    def _at_size(self) -> None:
        """The current step at its next size and text size, once the window has taken it; the
        mini player at its layout's own."""
        size, text = self._passes()[self._size]
        if self.zoom is not None:
            self.zoom.set_text_size(text)
        if size is None:
            QTimer.singleShot(0, self._shot)
            return
        w, h = size
        if self.win.width() == w and self.win.height() == h:
            QTimer.singleShot(0, self._shot)
            return
        self._waiting = self._resized
        self.win.widthChanged.connect(self._resized)
        self.win.heightChanged.connect(self._resized)
        self.win.setWidth(w)
        self.win.setHeight(h)

    def _resized(self) -> None:
        w, h = self._passes()[self._size][0] or SHOT
        if self.win.width() == w and self.win.height() == h and self._waiting:
            self._waiting = None
            self.win.widthChanged.disconnect(self._resized)
            self.win.heightChanged.disconnect(self._resized)
            QTimer.singleShot(0, self._shot)

    def _shot(self) -> None:
        """Renders the step once, so its views make their rows and ask for their covers, then
        waits for the covers, for the rows QML makes in the background (`making`), and for the
        texts to hold still from one look to the next (`_still`)."""
        self._target().grabWindow()
        self._waited = 0
        self._texts = None
        self._settle()

    def _still(self) -> bool:
        """Whether every text of the screen is where it was at the last look, frames drawn
        between them. A row caught while it is laid out anew can have its texts over each other
        for a frame: L09's check once found a row's values so, in rows its shot, taken at the same
        moment, didn't show. A screen two looks agree on is past that."""
        now = [layout.where_texts_are(w) for w in self._shown()]
        still, self._texts = now == self._texts, now
        return still

    def _settle(self) -> None:
        name = self.steps[self._i][0]
        covers = loading(self._target().contentItem()) or (
            self.tints is not None and self.tints.busy
        )
        rows = making(self._target())
        moving = not covers and not rows and not self._still()
        if covers or rows or moving:
            if self._waited < PATIENCE:
                if self._waited % 2000 == 0 and covers:
                    _waiting_on(
                        self._target().contentItem(), self.tints is not None and self.tints.busy
                    )
                self._waited += POLL
                QTimer.singleShot(POLL, self._settle)
                return
            what = (
                "covers still loading"
                if covers
                else "QML still making items"
                if rows
                else "texts still moving"
            )
            self.faults.append(f"{name}: {what} after {PATIENCE // 1000} s")
        QTimer.singleShot(0, self._take)

    def _shown(self) -> list[QQuickWindow]:
        """The windows the screen is: the main window, or the mini player and its popups."""
        target = self._target()
        return [target, *popups([target])] if self._mini() else [target]

    def _take(self) -> None:
        name = self.steps[self._i][0]
        target = self._target()
        passes = self._passes()
        size, text = passes[self._size]
        w, h = size or (target.width(), target.height())
        shown = self._shown()
        if not self._mini():
            image = target.grabWindow()
        else:
            image = desktop(
                [(QRect(QPoint(s.x(), s.y()), s.size()), s.grabWindow()) for s in shown]
            )
        at = f"{w} x {h}" + (f" at {text} %" if text != 100 else "")
        if size is None or size == shot_at(text):
            folder = self.out if text == 100 else os.path.join(self.out, str(text))
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"{name}.png")
            image.save(path)
            self.saved.append(path)
        for window in shown:
            for fault in layout.faults(window):
                self.faults.append(f"{name} at {at}: {fault['line']}")
        # each screen and size taken, and when, so a tour that stops says where
        print(f"the tour: {name} at {at}, {time.monotonic():.1f}", file=sys.stderr, flush=True)
        self._size += 1
        if self._size < len(passes):
            self._at_size()
        else:
            self._i += 1
            QTimer.singleShot(0, self._step)

    def _finish(self) -> None:
        if self.zoom is not None:
            self.zoom.set_text_size(self._text_size)
        if self.library is not None and isinstance(self.library.last, BaseException):
            self.faults.append(f"the scan failed: {self.library.last!r}")
        os.makedirs(self.out, exist_ok=True)
        with open(os.path.join(self.out, "layout.txt"), "w", encoding="utf-8") as f:
            f.writelines(line + "\n" for line in self.faults)
        for line in self.faults:
            print("layout:", line, flush=True)
        # its screens, each saved at 100 %, 150 % and 200 % text (R18.3), and what was found wrong
        print(f"the tour: {len(self.steps)} screens, {len(self.faults)} texts past their boxes")
        self.done(1 if self.faults else 0)


# ---------- the online services, played back (T04, L15, N10, L16) ----------

# the editions each album's search finds (T04's four): a title after the album's, years after its
# own, a country, a format, its cover's full size and motif, and the bonus tracks it adds
EDITIONS = (
    ("", 0, "GB", "CD", 1200, "sun", 0),
    ("", 0, "US", "Digital Media", 1600, "rings", 0),
    (" (Deluxe)", 1, "GB", "CD", 1500, "target", 2),
    ("", 0, "DE", "Vinyl", 1000, "moon", 0),
)
# an album whose releases all name three of its songs otherwise: a doubtful match (L15)
DOUBTFUL = frozenset({"Salt & Ember"})
UNDATED = 2015  # the year of an album the library has none for (Kindling's, as T04 draws it)
LABEL = "Glasswork Records"  # every edition's label, as T05 draws Tide Tables' (R16.5)
# what LRCLIB has of the demo library's songs (N10, L16): by title, nothing; plain lyrics only; an
# instrumental; nothing for `get`, three versions for `search` (N10's); every other song, timed
LYRICS_NONE = frozenset({"Parallax"})
LYRICS_PLAIN = frozenset({"Small Hours", "Breakers"})
LYRICS_INSTRUMENTAL = frozenset({"Harbor Lights (Reprise)"})
LYRICS_SEARCHED = frozenset({"Undertow"})
# their words, made up as the demo library's own are (demo_library.SIGNAL_LYRICS)
VERSES = ("Morning on the quay again", "nets hung out to dry", "every boat a little louder",
          "every gull a little shy", "Lanterns in the rigging", "salt upon the stair",
          "I keep the window open", "for the weather and the air")  # fmt: skip
PALETTES = (("#3b2a8a", "#6a5ae0", "#f6c445"), ("#5b2a86", "#b36ae2", "#e9d5ff"),
            ("#8a2a12", "#e2702a", "#f9b233"), ("#0f4c3a", "#2f8f6b", "#e8f5e9"))  # fmt: skip


def _quoted(query: str, field: str) -> str:
    found = re.search(field + r':"((?:[^"\\]|\\.)*)"', query)
    return re.sub(r"\\(.)", r"\1", found.group(1)) if found else ""


def cover_art(motif: str, seed: int, side: int) -> bytes:
    """A made-up cover as T04 draws them, a JPEG `side` pixels square: a sun over a sea's
    stripes, rings, a target or a moon, in the colors of `seed`."""
    deep, mid, light = (QColor(c) for c in PALETTES[seed % len(PALETTES)])
    image = QImage(side, side, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    ramp = QLinearGradient(0, 0, side, side)
    ramp.setColorAt(0, deep)
    ramp.setColorAt(1, mid)
    painter.fillRect(0, 0, side, side, ramp)
    painter.setPen(Qt.PenStyle.NoPen)
    if motif in ("sun", "moon"):
        painter.setBrush(light)
        r = side * 0.2
        painter.drawEllipse(QPointF(side / 2, side * 0.45), r, r)
        painter.setBrush(deep)
        for i in range(6):
            y = side * (0.62 + i * 0.06)
            painter.drawRect(QRectF(0, y, side, side * 0.025))
    else:
        for i in range(8, 0, -1):
            painter.setBrush(light if i % 2 else (deep if motif == "rings" else mid))
            r = side * 0.06 * i
            painter.drawEllipse(QPointF(side / 2, side / 2), r, r)
    painter.end()
    return encoded(image, "JPEG", 85)


# what the tour's AcoustID hears in the demo library's files whose tags say nothing (T08): the album
# and the place of the song each is, and how sure it is; the rest it doesn't recognize
HEARD = {
    "track01.mp3": ("Tide Tables", 0, 0.97),
    "track02.mp3": ("Glass Harbor", 1, 0.78),
    "untitled 03.mp3": ("Kindling", 2, 0.56),
}


def fingerprints(args: Sequence[str], timeout: float, cancel: http.Cancel) -> fingerprint.Ran:
    """fpcalc played back (T08): a made-up fingerprint naming the file, as fpcalc's JSON."""
    name = os.path.basename(args[-1]).encode()
    made = {"duration": 200.0, "fingerprint": "TOUR" + base64.urlsafe_b64encode(name).decode()}
    return fingerprint.Ran(0, json.dumps(made).encode())


def heard_of(fingerprint_: str) -> str:
    """The file's name a fingerprint of `fingerprints` names ("" for another)."""
    if not fingerprint_.startswith("TOUR"):
        return ""
    try:
        return base64.urlsafe_b64decode(fingerprint_[4:]).decode()
    except ValueError:
        return ""


class Services:
    """The online services played back for the tour (A1.6, A7.8): the client's transport, so the
    tour never touches the network. MusicBrainz's search finds four editions of the album it is
    asked for (EDITIONS: T04's), their tracks the album's own songs in the index, read by `read`
    (a deluxe edition with two more; DOUBTFUL's albums with three named otherwise); the Cover Art
    Archive lists a front cover for each, painted as asked for (`cover_art`); AcoustID recognizes
    the files HEARD names, each as its album's song on its first edition (T08), and nothing
    else; GitHub's latest release of MusiKata is the next minor version (`release_of`, X04)."""

    def __init__(self, read: Callable[[], sqlite3.Connection]) -> None:
        self._read = read
        self._lock = threading.Lock()
        self._releases: dict[str, dict[str, Any]] = {}  # each release found, by id
        self._covers: dict[str, tuple[str, int, int]] = {}  # each one's motif, seed and side

    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> http.Answer:
        parts = urllib.parse.urlsplit(url)
        path = parts.path
        if parts.hostname == update.HOST and path == update.latest_request().path:
            return _json(release_of(__version__))
        if parts.hostname == "api.acoustid.org" and path == "/v2/lookup":
            asked = dict(urllib.parse.parse_qsl(parts.query)).get("fingerprint", "")
            return self._acoustid(heard_of(asked))
        if parts.hostname == "musicbrainz.org" and path == "/ws/2/release/":
            query = dict(urllib.parse.parse_qsl(parts.query)).get("query", "")
            return self._search(_quoted(query, "release"), _quoted(query, "artist"))
        if parts.hostname == "musicbrainz.org" and path.startswith("/ws/2/release/"):
            with self._lock:
                found = self._releases.get(path.rpartition("/")[2])
            return _json(found) if found is not None else http.Answer(404, b"{}")
        if parts.hostname == "lrclib.net" and path in ("/api/get", "/api/search"):
            return self._lyrics(path == "/api/get", dict(urllib.parse.parse_qsl(parts.query)))
        image = re.fullmatch(r"/release/([0-9a-f-]{36})(?:/(\d+)(?:-(\d+))?\.jpg)?", path)
        if parts.hostname == "coverartarchive.org" and image is not None:
            with self._lock:
                cover = self._covers.get(image.group(1))
            if cover is None:
                return http.Answer(404, b"Not Found")
            if image.group(2) is None:
                return _json(_images(image.group(1)))
            motif, seed, side = cover
            return http.Answer(200, cover_art(motif, seed, int(image.group(3) or side)))
        return http.Answer(404, b"Not Found")

    def _acoustid(self, name: str) -> http.Answer:
        """AcoustID's answer for the file `name` (HEARD), in the shape its lookup gives."""
        if name not in HEARD:
            return _json({"status": "ok", "results": []})
        title, n, score = HEARD[name]
        row = self._read().execute("SELECT artist FROM album WHERE title = ? ORDER BY id LIMIT 1",
                                   (title,)).fetchone()  # fmt: skip
        artist = str(row[0] or "") if row is not None else ""
        self._search(title, artist)  # its editions, the first of which it is on
        rid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"musikata-tour/{artist}/{title}/0"))
        with self._lock:
            release = self._releases.get(rid)
        tracks = release["media"][0]["tracks"] if release is not None else []
        if release is None or n >= len(tracks):
            return _json({"status": "ok", "results": []})
        track = tracks[n]
        group = str(uuid.uuid5(uuid.NAMESPACE_URL, f"musikata-tour/{artist}/{title}"))
        return _json({"status": "ok", "results": [{
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"musikata-tour/heard/{name}")),
            "score": score, "recordings": [{
                "id": track["recording"]["id"], "title": track["title"],
                "duration": (track["length"] or 0) / 1000, "artists": [{"name": artist}],
                "releasegroups": [{"id": group, "title": title, "type": "Album", "releases": [
                    {"id": rid, "title": title, "country": release["country"],
                     "date": {"year": int(release["date"])}}]}],
            }],
        }]})  # fmt: skip

    def _search(self, title: str, artist: str) -> http.Answer:
        c = self._read()
        row = c.execute(
            "SELECT id, artist, title, year FROM album WHERE title = ? AND (artist = ? OR ? = '')"
            " ORDER BY id LIMIT 1", (title, artist, artist),
        ).fetchone()  # fmt: skip
        if row is None:
            return _json({"count": 0, "offset": 0, "releases": []})
        album_id, artist, title, year = row
        songs = c.execute("SELECT title, length FROM song WHERE album_id = ? ORDER BY disc, track,"
                          " path", (album_id,)).fetchall()  # fmt: skip
        found = []
        for n, (suffix, later, country, kind, side, motif, bonus) in enumerate(EDITIONS):
            rid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"musikata-tour/{artist}/{title}/{n}"))
            tracks = [(t or "", length) for t, length in songs]
            if title in DOUBTFUL:
                tracks = [(f"{t} (Live)" if i >= len(tracks) - 3 else t, length)
                          for i, (t, length) in enumerate(tracks)]  # fmt: skip
            tracks += [(f"Bonus {i + 1}", 200.0) for i in range(bonus)]
            date = str((year or UNDATED) + later)
            release = _release(rid, f"{title}{suffix}", str(artist), date, country, kind, tracks)
            with self._lock:
                self._releases[rid] = release
                self._covers[rid] = (motif, album_id + n, side)
            found.append({k: v for k, v in release.items() if k != "media"}
                         | {"score": 100, "track-count": len(tracks),
                            "media": [{"format": kind, "track-count": len(tracks)}]})  # fmt: skip
        return _json({"count": len(found), "offset": 0, "releases": found})

    def _lyrics(self, get: bool, query: Mapping[str, str]) -> http.Answer:
        """LRCLIB's `get` or `search` for a song of the library by its title (LYRICS_*)."""
        title = query.get("track_name", "")
        artist, album = query.get("artist_name", ""), query.get("album_name", "")
        row = (
            self._read()
            .execute("SELECT track FROM song WHERE title = ? ORDER BY path LIMIT 1", (title,))
            .fetchone()
        )
        missing = http.Answer(404, b'{"name":"TrackNotFound","statusCode":404}')
        if row is None or title in LYRICS_NONE:
            return missing if get else _json([])
        if get and title in LYRICS_SEARCHED:
            return missing
        seed = sum(map(ord, title))
        if title in LYRICS_SEARCHED:  # N10's: two editions' timed lyrics and a plain copy
            return _json(
                [
                    _lyric(seed, title, artist, album, "timed"),
                    _lyric(seed + 1, title, artist, album, "plain"),
                    _lyric(seed + 2, title, artist, "Harbor Lights - Live", "timed"),
                ]
            )
        kind = ("plain" if title in LYRICS_PLAIN else
                "instrumental" if title in LYRICS_INSTRUMENTAL else "timed")  # fmt: skip
        found = _lyric(seed, title, artist, album, kind)
        return _json(found if get else [found])


def _lyric(seed: int, title: str, artist: str, album: str, kind: str) -> dict[str, Any]:
    """A record as LRCLIB gives one: made-up words (VERSES, begun at `seed`), timed, plain only,
    or none for an instrumental; a length made up from the seed, as the demo's songs last a
    second."""
    lines = [VERSES[(seed + i) % len(VERSES)] for i in range(6)]
    plain = "\n".join(lines[:4] + [""] + lines[4:])
    timed = "\n".join(f"[00:{18 + i * 4:02d}.{(seed * 7 + i) % 100:02d}] {line}"
                      for i, line in enumerate(lines))  # fmt: skip
    return {"id": 100_000 + seed, "trackName": title, "artistName": artist, "albumName": album,
            "duration": float(150 + seed % 120), "instrumental": kind == "instrumental",
            "plainLyrics": None if kind == "instrumental" else plain,
            "syncedLyrics": timed if kind == "timed" else None}  # fmt: skip


def _release(
    rid: str, title: str, artist: str, date: str, country: str, kind: str,
    tracks: Sequence[tuple[str, float | None]],
) -> dict[str, Any]:  # fmt: skip
    credit = [{"name": artist, "artist": {"name": artist, "sort-name": artist}}]
    return {
        "id": rid, "title": title, "date": date, "country": country, "artist-credit": credit,
        "label-info": [{"label": {"name": LABEL}}],
        "media": [{"position": 1, "format": kind, "tracks": [
            {"position": i, "title": t, "length": round(length * 1000) if length else None,
             "recording": {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{rid}/{i}")), "title": t}}
            for i, (t, length) in enumerate(tracks, 1)]}],
    }  # fmt: skip


def _images(rid: str) -> dict[str, Any]:
    at = f"https://coverartarchive.org/release/{rid}/1"
    return {"release": f"https://musicbrainz.org/release/{rid}", "images": [
        {"id": 1, "front": True, "types": ["Front"], "image": f"{at}.jpg",
         "thumbnails": {str(s): f"{at}-{s}.jpg" for s in (250, 500, 1200)}}]}  # fmt: skip


# X04's release notes, as scripts/publish.sh takes them from a release's record (its Notes)
NOTES = """### New

* **Check for updates…** in the ⋮ menu, and **Check for updates weekly** in Settings › Online.
* The AppImage updates itself; the Windows installer and the Mac's `.dmg` open.

### Fixes

* A release dated by its year alone sorts after the fuller dates of that year.

**Full Changelog**: https://github.com/MojoKata/MusiKata/compare/v0.1.0...v0.2.0
"""


def release_of(running: str) -> dict[str, Any]:
    """GitHub's latest release of MusiKata for the tour (X04), in the shape its API gives
    (tests/data/online/github/): the minor version after `running`, its four builds and their
    .sha256 files and the AppImage's signature, as scripts/publish.sh names them."""
    key = update.version_key(running)
    numbers = list(key[0]) if key is not None else [0]
    major, minor = (numbers + [0, 0])[:2]
    version = f"{major}.{minor + 1}.0"
    names = [f"MusiKata-{version}-x86_64.AppImage", f"MusiKata-{version}-setup.exe",
             f"MusiKata-{version}-arm64.dmg", f"MusiKata-{version}-x86_64.dmg"]  # fmt: skip
    files = [*names, *(f"{n}.sha256" for n in names), f"{names[0]}.asc"]
    return {
        "tag_name": f"v{version}", "name": f"MusiKata {version}", "draft": False,
        "prerelease": False, "published_at": "2026-12-01T17:00:00Z",
        "html_url": f"{update.RELEASES}/tag/v{version}",
        "body": NOTES.replace("v0.1.0...v0.2.0", f"v{running}...v{version}"),
        "assets": [{"id": 1000 + i, "name": n, "size": 180_000_000 if i < 4 else 120,
                    "content_type": "application/octet-stream"} for i, n in enumerate(files)],
    }  # fmt: skip


def _json(value: object) -> http.Answer:
    return http.Answer(200, json.dumps(value).encode())


# ---------- Sync's screens (S06, S09 to S12, X09): the States the engine would hand the app

_SYNC_IDS = {
    name: f"{i:08x}-0000-4000-8000-{i:012x}"
    for i, name in enumerate(
        ("Studio-PC", "Desktop", "Laptop", "Media-PC", "Attic-PC", "Garage-PC", "Den-PC"), 1
    )
}
_SYNC_KEYS = {name: f"{i:02x}" * 32 for i, name in enumerate(_SYNC_IDS, 1)}


def _member(name: str, order: int, me: str) -> sync_engine.Member:
    return sync_engine.Member(_SYNC_IDS[name], name, order, name == me, _SYNC_KEYS[name])


def _copy(name: str, now: Any, **fields: Any) -> peers.Copy:
    values: dict[str, Any] = {
        "computer": _SYNC_IDS[name], "name": name, "presence": peers.Presence.AWAY,
        "last_seen": now, "retry_in": None, "offset_ms": None, "clock_off": False,
        "clock_ok": False, "newer_format": False, "new_key": False, "blocked": False,
        "refused": None,
    }  # fmt: skip
    values.update(fields)
    return peers.Copy(**values)


def sync_shown(screen: object, now: Any) -> tuple[sync_engine.State | None, str, str]:
    """The State a Sync screen of the tour draws, this computer's name, and the copy Unpair's
    question is open on ("this": Unpair this computer's); (None, "", "") for any other screen,
    as before sync ran."""
    from datetime import timedelta

    if isinstance(screen, str) and screen.startswith("X10"):
        return _first_pair(screen), "Studio-PC", ""
    if screen in ("L40", "L41", "L42"):
        return _listing(now, str(screen)), "Laptop", ""
    if screen in ("S06-shared", "L39"):
        return _syncing(screen, now), "Den-PC" if screen == "S06-shared" else "Studio-PC", ""
    if screen in ("S13", "S13-paired"):  # S09's, both having pressed Pair (R20.22)
        state, me, asked = sync_shown("S09", now)
        assert state is not None and state.pairing is not None
        over, (line, more) = screen == "S13-paired", pairing.combine_text("Desktop", 1020, 1412)
        if over:
            line, more = "Paired with Desktop", pairing.comparing_text(1020, 1412)
        stage = pairing.Stage.PAIRED if over else pairing.Stage.ASKING
        shown = replace(state.pairing, stage=stage.value, words=(), lines=(line, more), over=over)
        return replace(state, pairing=shown), me, asked
    if screen not in ("S06", "S09", "S10", "S11", "S12", "X09"):
        return None, "", ""
    me = "Studio-PC" if screen == "S06" else "Laptop"
    here = "192.168.1.20" if me == "Studio-PC" else "192.168.1.41"
    order: tuple[str, ...] = ("Studio-PC", "Desktop", "Laptop", "Media-PC")
    if screen == "S06":  # S06's five copies (R20.12): too far behind and a newer version too
        order = (*order, "Attic-PC", "Garage-PC")
    members = tuple(_member(n, i, me) for i, n in enumerate(order))
    port = peers.Port(peers.PortState.LISTENING, peers.PORT)
    copies: tuple[peers.Copy, ...] = ()
    refusals: tuple[peers.Refusal, ...] = ()
    found: tuple[sync_engine.Found, ...] = ()
    panel = request = None
    notice = None
    paired = screen in ("S06", "S12", "X09")
    if screen == "S06":
        copies = (
            _copy("Desktop", now - timedelta(days=2)),
            _copy("Laptop", now - timedelta(days=1), new_key=True),
            _copy("Media-PC", now, presence=peers.Presence.ONLINE, clock_off=True,
                  offset_ms=3 * 3_600_000),
            _copy("Attic-PC", now, presence=peers.Presence.ONLINE),
            _copy("Garage-PC", now, presence=peers.Presence.ONLINE, newer_format=True),
        )  # fmt: skip
        refusals = (
            peers.Refusal(
                "ef" * 32, session.REMOVED, "192.168.1.52:51234", "kitchen0", "ef" * 32,
                now - timedelta(minutes=6), 1, 480.0,
            ),
            peers.Refusal(
                "cd" * 32, session.NEW_KEY, "192.168.1.41:51240", _SYNC_IDS["Laptop"], "cd" * 32,
                now - timedelta(minutes=8), 3, None,
            ),
        )  # fmt: skip
        found = (
            sync_engine.Found("Media-PC", "192.168.1.45", True, _SYNC_KEYS["Media-PC"], "Paired"),
            sync_engine.Found("Den-PC", "192.168.1.60", False, "ab" * 32, ""),
            sync_engine.Found("Office-PC", "10.8.0.6:22718", False, "ba" * 32, "Added"),
        )
    elif screen in ("S12", "X09"):
        copies = tuple(_copy(n, now, presence=peers.Presence.ONLINE) for n in order if n != me)
    if screen in ("S09", "S10"):
        found = (
            sync_engine.Found("Desktop", "192.168.1.37", False, _SYNC_KEYS["Desktop"], ""),
            sync_engine.Found("Studio-PC", "192.168.1.20", False, _SYNC_KEYS["Studio-PC"], ""),
            sync_engine.Found("Media-PC", "10.8.0.6:22718", False, _SYNC_KEYS["Media-PC"],
                              "Added"),
        )  # fmt: skip
        words = ("maple", "drift", "onion")
        if screen == "S09":
            panel = sync_engine.Shown(
                True, "Desktop", "192.168.1.37", pairing.Stage.WORDS.value, words,
                title=pairing.panel_title("Desktop"), lines=(pairing.check_text("Desktop"),),
            )  # fmt: skip
        else:
            ending = pairing.ended_text(pairing.Ending(pairing.WORDS), "Desktop") or ("", "")
            panel = sync_engine.Shown(
                True, "Desktop", "192.168.1.37", pairing.Stage.ENDED.value,
                title=pairing.panel_title("Desktop"), lines=ending, over=True,
            )  # fmt: skip
    if screen == "X09":
        request = sync_engine.Shown(
            False, "Desktop", "192.168.1.37", pairing.Stage.WORDS.value,
            ("otter", "plank", "zesty"), title=pairing.request_title("Desktop"),
            lines=(pairing.request_text(), pairing.shows_text("Desktop")),
        )  # fmt: skip
    if screen == "S11":
        removal = clusters.Notice(
            clusters.REMOVED, "Desktop", round(now.timestamp() * 1000), "aa" * 32
        )
        line, detail = sync_engine.notice_texts(removal)
        notice = sync_engine.Notice(clusters.REMOVED, line, detail)
    standing = sync_engine.Standing(
        paired, members if screen != "S09" and screen != "S10" else (), 0, ""
    )
    snapshot = peers.Snapshot(
        True, port, f"This computer: {here}:{peers.PORT}", False, copies, (), refusals, None, True
    )
    folder = None
    if screen == "S06":  # paused (S06), Attic-PC compared back in, Desktop's color set to blue
        ids = {n: _SYNC_IDS[n] for n in order}
        folder = replica.Shown(
            (replica.Line(ids["Attic-PC"], True, True, far=True),
             replica.Line(ids["Media-PC"], True), replica.Line(ids["Garage-PC"], True, newer=True)),
            paused=True,
        )  # fmt: skip
    state = sync_engine.State(
        snapshot, peers.PORT, firewall=firewall.help_for("linux", {"ufw"}, peers.PORT),
        finding=bool(found), found=found, pairing=panel, request=request, cluster=standing,
        notice=notice, folder=folder, doing=replica.PAUSED if folder is not None else "",
        colors=((_SYNC_IDS["Desktop"], "blue"),) if folder is not None else (),
    )  # fmt: skip
    return state, me, "this" if screen == "S12" else ""


# ---------- Change history's sync entries (X11, X12): the rows the index would list


def history_shown(screen: object, now: Any) -> dict[str, Any] | None:
    """X11's rows, on Desktop (A8.19): a batch received from Laptop, a scan's finds, a choice made
    in Sync's listings that wrote no file, this computer's own save, and yesterday a batch from
    Media-PC undone; X12 the same with R20.16's question over them, the three songs Laptop added.
    None for any other screen: the index's own rows."""
    if screen not in ("X11", "X12"):
        return None
    from datetime import timedelta

    from musikata_core import history as change_history

    from .history import added_question

    me, laptop, media = _SYNC_IDS["Desktop"], _SYNC_IDS["Laptop"], _SYNC_IDS["Media-PC"]
    local = now.astimezone()

    def at(hour: int, minute: int, days: int = 0) -> Any:
        return local.replace(hour=hour, minute=minute, second=0, microsecond=0) - timedelta(days)

    added = ("Orbital Fern/Spore Theory/07 Lanternlight.flac",
             "Orbital Fern/Spore Theory/08 Undertow.flac",
             "Orbital Fern/Spore Theory/09 Low Tide Lights.flac")  # fmt: skip
    received = change_history.Row(
        "x11-5", at(10, 42), me, change_history.RECEIVED,
        "From Laptop: tags of 12 songs, 3 songs added", None,
        (("Lumen Drift/Glass Harbor/01 Glass Harbor.flac", ("year", "genres")),
         (added[0], ("added",))), 15, (laptop,),
    )  # fmt: skip
    rows = [
        received,
        change_history.Row(
            "x11-4", at(10, 5), me, change_history.FOUND, "Found on Desktop: 3 songs added", None,
            (("Saffron Avenue/Paper Moons/01 Kindling.flac", ("added",)),), 3,
        ),  # fmt: skip
        change_history.Row("x11-3", at(9, 58), me, "settle", "Kept 2018 for Year of Small Hours",
                           None, (), 0),  # fmt: skip
        change_history.Row("x11-2", at(9, 30), me, change_history.ACTION, "", None,
                           (("Lumen Drift/Tide Tables/03 Low Water.flac", ("title",)),), 2),
        change_history.Row("x11-1", at(18, 12, 1), me, change_history.RECEIVED,
                           "From Media-PC: ratings of 4 songs", None, (), 4, (media,)),
    ]  # fmt: skip
    names = {laptop: "Laptop", media: "Media-PC", me: "Desktop"}
    question: dict[str, Any] = {}
    if screen == "X12":
        entry = change_history.Entry("x11-5", received.time, me, change_history.RECEIVED, "",
                                     (), from_=(laptop,))  # fmt: skip
        files = tuple(
            change_history.FileUndo(change_history.FileChange(p, None, {}, added=True), p)
            for p in added
        )
        question = added_question(change_history.Plan(entry, files), names)
    return {"rows": rows, "undone": {"x11-1"}, "names": names, "question": question}


# the songs a fill brings (L39, R20.18): 8,310 of them, 7,106 still to come, 41 GB
L39_SONGS, L39_LEFT, L39_BYTES = 8310, 7106, 41_000_000_000


def sync_going(screen: object) -> dict[str, Any]:
    """What a Sync screen of the tour shows beside its State (`Sync.go`'s keywords): S06 paused,
    its speed limit at 5 MB/s; L39 the card's tooltip shown, the fill's songs counted from its
    start."""
    if screen == "S06":
        return {"paused": True, "limit": 5.0}
    if screen == "L39":
        return {"tip": True, "peak": Peak(files=L39_SONGS)}
    return {}


def _syncing(screen: str, now: Any) -> sync_engine.State:
    """L39's Studio-PC, filling from Desktop (R20.18), and S06's inset: Den-PC, which shares the
    music folder with Studio-PC, Studio-PC holding its claim (R20.20)."""
    order = ("Studio-PC", "Desktop", "Laptop", "Den-PC")
    me = "Den-PC" if screen == "S06-shared" else "Studio-PC"
    members = tuple(_member(n, i, me) for i, n in enumerate(order))
    copies = tuple(_copy(n, now, presence=peers.Presence.ONLINE) for n in order if n != me)
    port = peers.Port(peers.PortState.LISTENING, peers.PORT)
    snapshot = peers.Snapshot(True, port, f"This computer: 192.168.1.20:{peers.PORT}", False,
                              copies, (), (), None, True)  # fmt: skip
    if screen == "L39":
        folder = replica.Shown(
            (replica.Line(_SYNC_IDS["Desktop"], True, True, sending=True),), L39_LEFT, L39_BYTES,
            (_SYNC_IDS["Desktop"],), snapshot=replica.FILL,
        )  # fmt: skip
        doing, claimed = replica.FILLING, ""
    else:
        folder, doing, claimed = replica.Shown(), replica.CLAIMED, _SYNC_IDS["Studio-PC"]
    return sync_engine.State(
        snapshot, peers.PORT, firewall=firewall.help_for("linux", {"ufw"}, peers.PORT),
        cluster=sync_engine.Standing(True, members), folder=folder, doing=doing,
        claimed_by=claimed,
    )  # fmt: skip


def _listing(now: Any, screen: str = "L40") -> sync_engine.State:
    """L40's Laptop: synced with Desktop and Media-PC, eight problems listed (R20.23); L42's the
    same with a row more of each other kind."""
    ms = round(now.timestamp() * 1000)
    desktop, laptop, media = (_SYNC_IDS[n] for n in ("Desktop", "Laptop", "Media-PC"))

    def made(i: int, name: str, where: str, *rows: tuple[Any, str]) -> listings.Listing:
        songs = ((f"Lumen Drift/{where}.flac", f"{i:064x}"),)
        at = ms - i * 60_000
        return listings.Listing(f"{i:064x}", name, tuple(
            listings.Row(value, (computer,), ((computer, i),), at - n, songs, n == 0)
            for n, (value, computer) in enumerate(rows)
        ), songs)  # fmt: skip

    neap, glass = "Tide Tables/01 - Neap Tide", "2019 - Glass Harbor/"
    removed = tuple((f"Removed/{i:04}.flac", f"{i:064x}") for i in range(1204))
    folder = replica.Shown(
        tuple(replica.Line(c, True) for c in (desktop, media)),
        kept=(
            made(1, "year", glass + "03 - Small Hours", (2019, desktop), (2018, laptop)),
            made(
                2,
                "files",
                glass + "02 - Glass Harbor",
                (
                    {
                        "path": f"Lumen Drift/{glass}02 - Glass Harbor (Laptop).flac",
                        "size": 31_600_000,
                    },
                    laptop,
                ),
                ({"path": f"Lumen Drift/{glass}02 - Glass Harbor.flac"}, desktop),
            ),
            made(
                3,
                "place",
                glass + "01 - Tidewater",
                (f"Lumen Drift/{glass}01 - Tidewater.flac", desktop),
                ("Lumen Drift/Glass Harbor/03 Tidewater.flac", laptop),
            ),
            made(4, "trash", glass + "05 - Undertow", ("tags", laptop), ("trash", desktop)),
            made(5, "missing", glass + "04 - Signal Fires", ("missing", desktop)),
            made(7, "genres", neap, (["Ambient"], desktop), (["Drone"], laptop)),
            made(8, "year", neap, (2021, desktop), (2022, laptop), (2020, media)),
        ),
        holds=(apply.Hold(laptop, removed, (), ((laptop, 6),), ms - 6 * 60_000).listing,),
    )
    if screen == "L41":  # two libraries made one (R20.22): what differs, and the row over it
        where = ("03 - Small Hours", "05 - Undertow", "06 - Parallax", "07 - Lowlight")

        def apart(i: int, name: str, path: str, theirs: Any, mine: Any) -> listings.Listing:
            x = made(i, name, path, (theirs, desktop), (mine, laptop))
            song = ((x.songs[0][0], "0" * 64),)  # one song, whichever field of it
            rows = tuple(replace(row, landed=False, songs=song) for row in x.rows)
            return replace(x, rows=rows, songs=song)

        here = f"Lumen Drift/{neap}.flac"
        folder = replace(folder, holds=(), kept=(
            apart(1, "title", neap, "Neap Tide", "Neap tide"),
            apart(2, "albumartist", neap, "Lumen Drift", "lumen drift"),
            apart(3, "place", neap, here, "Lumen Drift/Neap tide.flac"),
            apart(4, "rating", glass + where[0], 4, 5),
            apart(5, "year", glass + where[1], 2019, 2018),
            apart(6, "genres", glass + where[2], ["Electronic"], ["Ambient"]),
            apart(7, "cover", glass + where[3], "a" * 64, None),
        ))  # fmt: skip
    if screen == "L42":  # its other panels' rows
        places = (glass + "07 - Lowlight", glass + "06 - Parallax", glass + "09 - Breakers")
        rating = made(9, "rating", places[0], (3, desktop), (5, laptop))
        road = [[f"Lumen Drift/{p}.flac", "h"] for p in (*places, neap)]
        playlist = listings.Listing(f"{10:064x}", "list", tuple(
            listings.Row(lines, (c,), ((c, 10),), ms - 600_000 - n, (), n == 0)
            for n, (lines, c) in enumerate(((road, desktop), (road[:2], laptop)))
        ), (), "Playlists/Road Trip.m3u8")  # fmt: skip
        named = made(11, "name", places[1], ("character", media))
        folder = replace(
            folder, kept=(*folder.kept, rating, playlist), unnamed=(replace(named, key=media),),
            alone=("Saffron Avenue/Paper Moons/01 - Kindling.flac",),
            listed=(aside.Change(f"Lumen Drift/{places[2]}.flac", "h", aside.READ_ONLY),),
        )  # fmt: skip
    members = tuple(_member(n, i, "Laptop")
                    for i, n in enumerate(("Desktop", "Laptop", "Media-PC"), 1))  # fmt: skip
    copies = tuple(_copy(n, now, presence=peers.Presence.ONLINE) for n in ("Desktop", "Media-PC"))
    port = peers.Port(peers.PortState.LISTENING, peers.PORT)
    snapshot = peers.Snapshot(True, port, f"This computer: 192.168.1.41:{peers.PORT}", False,
                              copies, (), (), None, True)  # fmt: skip
    return sync_engine.State(
        snapshot, peers.PORT, firewall=firewall.help_for("linux", {"ufw"}, peers.PORT),
        cluster=sync_engine.Standing(True, members), folder=folder, doing=replica.SYNCED,
    )  # fmt: skip


def _no_engine(*_: Any) -> Any:
    raise AssertionError("a tour's Sync bridge makes no engine")


def _first_pair(screen: str) -> sync_engine.State:
    """The first start's last step (X10) on a new computer: Find computers' list, Laptop picked
    ("X10"), its panel on the words ("X10-words"), Pair pressed ("X10-waiting"), or paired
    ("X10-paired")."""
    found = (
        sync_engine.Found("Desktop", "192.168.1.37", False, _SYNC_KEYS["Desktop"], ""),
        sync_engine.Found("Laptop", "192.168.1.41", False, _SYNC_KEYS["Laptop"], ""),
    )
    title, words = pairing.panel_title("Laptop"), ("cedar", "quilt", "lunar")
    panel: sync_engine.Shown | None = None
    if screen == "X10-paired":
        line = f"Paired with Laptop: {room.needed_text(212 * 10**9, 640 * 10**9)}"
        panel = sync_engine.Shown(
            True, "Laptop", "192.168.1.41", pairing.Stage.PAIRED.value, title=title,
            lines=(line, pairing.ARRIVES), over=True,
        )  # fmt: skip
    elif screen != "X10":
        stage = pairing.Stage.WAITING if screen == "X10-waiting" else pairing.Stage.WORDS
        panel = sync_engine.Shown(
            True, "Laptop", "192.168.1.41", stage.value, words, title=title,
            lines=(pairing.check_text("Laptop"),),
        )  # fmt: skip
    snapshot = peers.Snapshot(
        True, peers.Port(peers.PortState.LISTENING, peers.PORT),
        f"This computer: 192.168.1.20:{peers.PORT}", False, (), (), (), None, True,
    )  # fmt: skip
    return sync_engine.State(
        snapshot, peers.PORT, firewall=firewall.help_for("linux", {"ufw"}, peers.PORT),
        finding=True, found=found, pairing=panel, cluster=sync_engine.Standing(False, (), 0, ""),
    )  # fmt: skip
