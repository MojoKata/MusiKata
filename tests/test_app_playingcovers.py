"""The cover of what's playing in the library's lists (src/musikata/playingcovers.py,
PlayingCover.qml, CoverBars.qml; R2.6.1, L20-playing-covers): the mini player's Cover look on it,
the spectrum's bars along its foot and the green progress line on its bottom edge, sized to the
cover; bars from 56 pixels up, only the line under that or with Reduce motion on; paused, the bars
stubs; one spectrum item for the window, lent to the playing cover shown.

The shape is a plain function, tested on numbers; the covers are tested in the app, playing the
fake engine's songs (fakes.FakeEngine), as the views show them offscreen.

Why: a cover that shows the spectrum of what isn't playing, a spectrum drawn behind Now Playing or
in a row a list keeps out of sight, or one item a playing row left for every row a list made,
costs the battery and the memory for nothing (A5.5); bars on a cover too small for them only
blur."""

from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock, FakeEngine
from PySide6.QtCore import QBuffer
from PySide6.QtGui import QColor, QImage
from waits import WAIT

from musikata import app, playingcovers, spectrumitem, tour
from musikata_core import art, scanner
from musikata_core.tags import AudioInfo, Tags

# ---------- the shape (L20) ----------


@pytest.mark.parametrize(
    "side, bars",
    [(300, 28), (220, 28), (152, 28), (72, 16), (56, 12), (55.9, 0), (36, 0), (32, 0), (0, 0)],
)
def test_bars_are_as_many_as_the_cover_has_room_for_up_to_28_and_none_under_56(side, bars):
    assert playingcovers.shape(side).bars == bars


def test_the_mini_players_cover_is_the_shape_every_other_is_scaled_from():
    big = playingcovers.shape(300)
    assert (big.pad, big.gap, big.foot, big.thick) == (14, 3, 8, 3)
    assert big.height == pytest.approx(90)  # the lower 30 %, as the mini player's Cover
    half = playingcovers.shape(150)
    assert (half.pad, half.gap, half.foot) == (7, 1.5, 4) and half.thick == 2  # 2 at least


def test_a_small_covers_inset_gap_foot_and_line_never_go_under_a_pixel_or_two():
    small = playingcovers.shape(36)
    assert (small.pad, small.gap, small.foot, small.thick) == (3, 1, 2, 2)
    assert all(playingcovers.shape(s).least == 2 for s in (36, 56, 300))  # paused: a stub


def test_every_bar_is_at_least_three_pixels_wide_where_it_has_bars():
    for side in range(56, 400):
        s = playingcovers.shape(side)
        bar = (side - 2 * s.pad - (s.bars - 1) * s.gap) / s.bars
        assert bar >= playingcovers.NARROWEST, side


def test_reduce_motion_on_leaves_only_the_line():
    assert playingcovers.only_line("on")
    assert not playingcovers.only_line("off") and not playingcovers.only_line("system")
    covers = playingcovers.PlayingCovers("system")
    said = []
    covers.stillChanged.connect(lambda: said.append(covers.property("still")))
    assert covers.property("still") is False
    covers.set_motion("off")  # still shown: nothing said
    covers.set_motion("on")
    assert covers.property("still") is True and said == [True]
    assert covers.shape(56.0)["bars"] == 12


# ---------- in the app ----------


def png(colour):
    image = QImage(300, 300, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


ALBUMS = [("Glass Harbor", "#2255cc"), ("Tide Tables", "#e8e4d0")]  # a dark cover, a light one


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    rows, images = [], {}
    for album, colour in ALBUMS:
        folder = root / "Lumen Drift" / album
        folder.mkdir(parents=True)
        (folder / "cover.png").write_bytes(png(colour))
        images[f"Lumen Drift/{album}"] = [art.Image("cover.png", 1, 1)]
        for t in range(1, 4):
            tags = Tags(title=f"{album} {t}", artist="Lumen Drift", album=album, track=t,
                        tracktotal=3, year=2019, genres=("Electronic",))  # fmt: skip
            info = AudioInfo("flac", 200.0 + t, 912_000, 44_100, 2, 16)
            path = f"Lumen Drift/{album}/{t:02d}.flac"
            rows.append(scanner.Read(scanner.Seen(path, 10, 1), tags, info, path))
    s.index.write(lambda c: scanner.write_batch(c, rows, {}, images)).result()
    s.library.reload()
    s.window.show()
    yield s
    s.close()


def settle(shell, qtbot):
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(shell.window.contentItem()), timeout=WAIT)
    shell.tints.wait()
    shell.window.grabWindow()


def shown(shell, name):
    return tree.named(shell.window.contentItem(), name, visible=True)


def spectrum(shell):
    """The window's one spectrum for the playing covers (CoverBars.qml)."""
    return tree.one(shell.window.contentItem(), "playingCoverSpectrum")


def lent_to(shell):
    """The cover's place the spectrum is lent to, or None (resting in its lender)."""
    host = spectrum(shell).parentItem()
    return host if host.objectName() == "playingCoverBars" else None


def playing(shell, qtbot, album="Glass Harbor"):
    p = shell.player
    p.go({"queue": album})
    p.toggle()
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)


@pytest.mark.slow
def test_the_playing_albums_tile_has_the_bars_and_line_and_no_other_cover_has(shell, qtbot):
    shell.library.go({"view": "albums"})
    settle(shell, qtbot)
    assert not shown(shell, "playingCover")  # nothing playing: no cover marked
    assert lent_to(shell) is None and not spectrum(shell).isVisible()
    playing(shell, qtbot)
    settle(shell, qtbot)
    covers = shown(shell, "playingCover")
    assert len(covers) == 1  # Glass Harbor's tile, not Tide Tables'
    tile = covers[0]
    host = lent_to(shell)
    assert host is not None and host.parentItem() is tile
    bars = spectrum(shell)
    side = tile.width()
    shape = playingcovers.shape(side)
    assert bars.isVisible() and bars.property("running") and shape.bars == 28
    assert bars.property("bars") == shape.bars and bars.property("pad") == shape.pad
    assert bars.width() == side and bars.height() == pytest.approx(shape.height)
    assert host.y() + host.height() == pytest.approx(side - shape.foot)  # standing on its foot
    assert bars.property("shade") == "white"  # over a dark blue cover
    assert shell.player.analyzer.on  # the spectrum asks for the samples heard (A5.5)
    done = tree.one(tile, "playingCoverDone")
    shell.player.seekTo(0.5)
    qtbot.waitUntil(lambda: done.width() == pytest.approx(side / 2, abs=1), timeout=WAIT)


@pytest.mark.slow
def test_paused_the_bars_drop_to_stubs_and_stay_and_the_line_stays(shell, qtbot):
    shell.library.go({"view": "albums"})
    playing(shell, qtbot)
    shell.player.seekTo(0.4)
    settle(shell, qtbot)
    bars = spectrum(shell)
    shell.player.toggle()
    qtbot.waitUntil(lambda: not shell.player.property("playing"), timeout=WAIT)
    qtbot.waitUntil(lambda: not bars.property("running"), timeout=WAIT)  # settled: still
    assert not shell.player.analyzer.on
    shell.window.grabWindow()
    standing = [r.height() for r in bars._rects[1::2]]  # each a halo, then its bar
    assert standing == [2.0] * 28  # a stub each
    assert lent_to(shell) is not None  # still on the cover
    done = tree.one(shown(shell, "playingCover")[0], "playingCoverDone")
    assert done.width() > 0  # where it stopped


@pytest.mark.slow
def test_with_reduce_motion_on_a_playing_cover_has_only_its_line(shell, qtbot):
    shell.library.go({"view": "albums"})
    playing(shell, qtbot)
    settle(shell, qtbot)
    assert lent_to(shell) is not None
    shell.window.property("playingCovers").set_motion("on")
    qtbot.waitUntil(lambda: lent_to(shell) is None, timeout=WAIT)
    assert not spectrum(shell).isVisible() and not shell.player.analyzer.on
    tile = shown(shell, "playingCover")[0]
    assert tree.one(tile, "playingCoverLine").isVisible()
    shell.window.property("playingCovers").set_motion("system")
    qtbot.waitUntil(lambda: lent_to(shell) is not None, timeout=WAIT)


@pytest.mark.slow
def test_a_cover_under_56_pixels_has_only_the_line(shell, qtbot):
    shell.library.go({"view": "albums"})
    shell.library.setAlbumsMode("list")  # its rows' covers are 36 pixels
    playing(shell, qtbot)
    settle(shell, qtbot)
    covers = shown(shell, "playingCover")
    assert len(covers) == 1 and covers[0].width() == 36
    assert tree.one(covers[0], "playingCoverLine").isVisible()
    assert lent_to(shell) is None and not spectrum(shell).isVisible()


@pytest.mark.slow
def test_the_album_page_and_folders_cover_take_the_one_spectrum_and_the_wave_mark_is_gone(
    shell, qtbot
):
    playing(shell, qtbot)
    made = tour.spectrums(shell.window.contentItem())
    for step in (
        {"view": "album", "album": "Glass Harbor"},
        {"view": "folders", "folder": "Lumen Drift", "mode": "small"},
        {"view": "folders", "folder": "Lumen Drift", "mode": "large"},
        {"view": "folders", "folder": "Lumen Drift", "mode": "cards"},
        {"view": "folders", "folder": "Lumen Drift", "mode": "list"},
        {"view": "albums"},
    ):
        shell.library.go(step)
        settle(shell, qtbot)
        covers = shown(shell, "playingCover")
        assert len(covers) == 1, step
        host = lent_to(shell)
        assert host is not None and host.parentItem() is covers[0], step
        assert spectrum(shell).property("bars") == playingcovers.shape(covers[0].width()).bars
        # no spectrum item made for any of them: the window's one is lent (CoverBars.qml)
        assert tour.spectrums(shell.window.contentItem()) == made, step


@pytest.mark.slow
def test_a_light_covers_bars_are_black(shell, qtbot):
    shell.library.go({"view": "albums"})
    playing(shell, qtbot, "Tide Tables")
    settle(shell, qtbot)
    qtbot.waitUntil(lambda: spectrum(shell).property("shade") == "black", timeout=WAIT)


@pytest.mark.slow
def test_now_playing_over_the_lists_stops_the_bars_under_it(shell, qtbot):
    shell.library.go({"view": "albums"})
    playing(shell, qtbot)
    settle(shell, qtbot)
    bars = spectrum(shell)
    assert bars.property("running")
    shell.now.open()
    qtbot.waitUntil(lambda: not bars.isVisible(), timeout=WAIT)
    assert not bars.property("running")
    shell.now.close()
    qtbot.waitUntil(lambda: bars.property("running"), timeout=WAIT)


@pytest.mark.slow
def test_the_mini_players_cover_takes_the_same_shade_and_stubs(shell, qtbot):
    playing(shell, qtbot, "Tide Tables")
    shell.mini.go({"mini": "cover"})
    shell.mini.open()
    shell.window.grabWindow()
    bars = tree.one(shell.window.contentItem(), "miniCoverSpectrum")
    qtbot.waitUntil(lambda: bars.property("shade") == "black", timeout=WAIT)
    assert bars.property("least") == 2
    shell.player.toggle()
    qtbot.waitUntil(lambda: not bars.property("running"), timeout=WAIT)
    shell.window.grabWindow()
    assert [r.height() for r in bars._rects[1::2]] == [2.0] * spectrumitem.CoverSpectrum.BARS


@pytest.mark.slow
def test_a_playlists_playing_song_row_has_the_line_along_its_covers_foot(shell, qtbot):
    songs = shell.library.property("songs")
    songs.selectAll()
    shell.playlists.createFrom(songs, -1)  # a song menu's New playlist (R8.3)
    made = shell.library.property("playlists")
    qtbot.waitUntil(lambda: len(made.items()) == 1, timeout=WAIT)
    shell.library.go({"view": "playlist", "playlist": "New playlist"})
    playing(shell, qtbot)
    settle(shell, qtbot)
    page = tree.one(shell.window.contentItem(), "playlistPage")
    qtbot.waitUntil(lambda: len(tree.named(page, "playingCover", visible=True)) == 1, timeout=WAIT)
    cover = tree.named(page, "playingCover", visible=True)[0]
    assert cover.width() == 32 and tree.one(cover, "playingCoverLine").isVisible()
    assert lent_to(shell) is None  # too small for the bars
