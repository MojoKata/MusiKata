#!/bin/sh
# Starts a macOS build once (build-and-release.md, "The builds"), on the Mac that built it: the
# .dmg is mounted and checked for its window (A6.5.3, scripts/dmg_window.py check: the app, the
# Applications link, the help file and the license files of A6.6, the text files' own icons, the
# disk's icon, .metadata_never_index, the background and Finder's layout in .DS_Store), MusiKata.app
# copied out of it; the .dmg mounted again where Finder sees it, its window opened and closed by
# Finder, and the disk ejected; and the app's Info.plist checked for the file kinds of R1.7 at the Alternate rank (offered in Open With,
# never the default; A6.5); then the app fingerprints a tone with the fpcalc it carries
# (--fingerprint, A7.3), makes and uses a sync key (--keys-check, A8.4), and plays a demo file to
# its end and quits, the x86_64 one under Rosetta.
# So a part of Qt trimmed by mistake (A6.2), a module PyInstaller left out, a library of the wrong
# chip or a decoder PyAV's FFmpeg lacks fails it. GitHub's macOS runners have sound devices, so the
# file is played, not only decoded: a Mac with none fails it.
#
# The demo file is made with the build's own Python and PyAV (build/macos-<arch>/python,
# scripts/demo_library.py).
#   scripts/test-macos.sh arm64|x86_64
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
"$HERE/coworker/bin/deps" register "$HERE"   # the coworker protocol (the coworker/ submodule): remembers MusiKata, mentions what the host lacks
ARCH=${1:-}
case $ARCH in arm64|x86_64) ;; *) echo "usage: scripts/test-macos.sh arm64|x86_64" >&2; exit 2 ;; esac
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$HERE/src/musikata_core/__init__.py")
DMG="$HERE/build/release/MusiKata-$VERSION-$ARCH.dmg"
PY="$HERE/build/macos-$ARCH/python/bin/python3"
[ -f "$DMG" ] && [ -x "$PY" ] || { echo "test-macos.sh: no $DMG: scripts/build-macos.sh $ARCH builds it" >&2; exit 1; }
T=$(mktemp -d)
VOL=
trap 'hdiutil detach -quiet "$T/mnt" 2>/dev/null || true; [ -z "$VOL" ] || hdiutil detach -force -quiet "$VOL" 2>/dev/null || true; rm -rf "$T"' EXIT
echo "== $(basename "$DMG") ($(du -h "$DMG" | cut -f1)), started on macOS $(sw_vers -productVersion) ($(uname -m))"
hdiutil attach -quiet -nobrowse -readonly -mountpoint "$T/mnt" "$DMG"
arch "-$ARCH" "$PY" "$HERE/scripts/dmg_window.py" check "$T/mnt" ||
    { echo "test-macos.sh: the .dmg's window isn't as A6.5.3 has it (above); it holds:" >&2; ls -la "$T/mnt" >&2; exit 1; }
grep -q "^Chromaprint fpcalc " "$T/mnt/THIRD-PARTY-NOTICES.txt"
ditto "$T/mnt/MusiKata.app" "$T/MusiKata.app"
hdiutil detach -quiet "$T/mnt"

# The disk ejects once Finder has shown its window (R1.4.1): on the owner's Mac Finder said it was
# in use after its window was closed, with only Spotlight's mds on it (.metadata_never_index now
# keeps Spotlight off it). Mounted again where Finder sees it, Finder opens the window, waits until
# it shows, lets it draw its background and icons, and closes it (osascript, under a watchdog: macOS
# has no timeout(1)); then diskutil ejects it, with three tries five seconds apart, and a refusal
# fails with diskutil's words, the dissenting process and what lsof sees open on the disk. Finder
# opens a window only with someone logged in at the Mac's screen, as on GitHub's macOS runners; when
# it can't (no GUI session, or no permission to drive Finder), this says so and checks the plain
# eject, and a real Mac is the test of the window's part (tier 3).
VOL=$(hdiutil attach -readonly -noautoopen "$DMG" | awk -F '\t' '$NF ~ /^\/Volumes\// {print $NF}')
[ -n "$VOL" ] && [ -d "$VOL" ] || { echo "test-macos.sh: the .dmg didn't mount under /Volumes, where Finder sees it" >&2; exit 1; }
NAME=$(diskutil info "$VOL" | sed -n 's/^ *Volume Name: *//p')
NAME=${NAME:-$(basename "$VOL")}
cat > "$T/window.applescript" <<'APPLESCRIPT'
on run argv
    set n to item 1 of argv
    tell application "Finder"
        open disk n
        repeat 100 times
            if (name of every Finder window) contains n then exit repeat
            delay 0.1
        end repeat
        if (name of every Finder window) does not contain n then error "Finder showed no window for " & n
        delay 3
        close Finder window n
    end tell
end run
APPLESCRIPT
shown=
osascript "$T/window.applescript" "$NAME" > "$T/finder.out" 2>&1 &
pid=$!
n=0
while kill -0 "$pid" 2>/dev/null && [ $n -lt 60 ]; do sleep 1; n=$((n + 1)); done
if kill -0 "$pid" 2>/dev/null; then
    kill "$pid"; wait "$pid" 2>/dev/null || true
    echo "test-macos.sh: Finder didn't open and close the .dmg's window in 60 s: only the plain eject is checked"
elif wait "$pid"; then
    shown=1
    echo "Finder opened the .dmg's window ($NAME) and closed it"
else
    echo "test-macos.sh: Finder couldn't open the .dmg's window ($(tr '\n' ' ' < "$T/finder.out")): only the plain eject is checked"
fi
tries=1
until diskutil eject "$VOL" > "$T/eject.out" 2>&1; do
    cat "$T/eject.out" >&2
    if [ "$tries" -ge 3 ]; then
        for held in $(grep -Eio 'dissented by PID [0-9]+' "$T/eject.out" | grep -Eo '[0-9]+$' || true); do
            echo "the dissenting process: $(ps -o pid=,command= -p "$held" || echo "$held, gone")" >&2
        done
        echo "open on the disk:" >&2
        sudo -n lsof +D "$VOL" >&2 2>/dev/null || lsof +D "$VOL" >&2 2>/dev/null || true
        echo "test-macos.sh: the disk wouldn't eject after Finder showed its window (above; R1.4.1)" >&2
        exit 1
    fi
    tries=$((tries + 1))
    sleep 5
done
VOL=
if [ -n "$shown" ]; then
    echo "the disk ejected after its window was shown and closed"
else
    echo "the disk ejected (its window wasn't shown: see above)"
fi
PLIST="$T/MusiKata.app/Contents/Info.plist"
for i in 0 1; do
    [ "$(plutil -extract "CFBundleDocumentTypes.$i.LSHandlerRank" raw "$PLIST")" = Alternate ] ||
        { echo "test-macos.sh: the bundle's document type $i isn't at the Alternate rank" >&2; exit 1; }
done
plutil -extract CFBundleDocumentTypes.0.LSItemContentTypes json -o - "$PLIST" | grep -q public.mp3
echo "the .dmg opens to its window with its files and icons, and the bundle offers the file kinds at the Alternate rank"
echo "sound devices: $(system_profiler SPAudioDataType 2>/dev/null | grep -c 'Output Channels' || true) with outputs"

mkdir -p "$T/Music" "$T/home"
arch "-$ARCH" "$PY" -c "import sys; sys.path.insert(0, '$HERE/scripts'); import demo_library as d; d.encode('$T/Music/demo.mp3', 'mp3', 3.0, 440); d.encode('$T/tone.flac', 'flac', 20.0, 440)"
# the fpcalc the bundle carries, for this chip, found and run (A7.3)
[ "$(lipo -archs "$T/MusiKata.app/Contents/Frameworks/fpcalc")" = "$ARCH" ] || { echo "test-macos.sh: the bundle's fpcalc isn't $ARCH" >&2; exit 1; }
HOME="$T/home" arch "-$ARCH" "$T/MusiKata.app/Contents/MacOS/musikata" --fingerprint "$T/tone.flac" > "$T/fp.out" 2>&1 && st=0 || st=$?
cat "$T/fp.out"
[ "$st" = 0 ] && grep -q "tone.flac: fingerprinted by .*/Contents/Frameworks/fpcalc" "$T/fp.out" ||
    { echo "test-macos.sh: the fpcalc in the bundle did not fingerprint a tone ($st)" >&2; exit 1; }
# sync's keys, with the PyNaCl, cffi and OpenSSL the bundle carries for this chip (A8.4)
HOME="$T/home" arch "-$ARCH" "$T/MusiKata.app/Contents/MacOS/musikata" --keys-check > "$T/keys.out" 2>&1 && st=0 || st=$?
cat "$T/keys.out"
[ "$st" = 0 ] && grep -q "^keys: signed and checked with PyNaCl " "$T/keys.out" ||
    { echo "test-macos.sh: the sync keys did not work with the PyNaCl and OpenSSL in the bundle ($st)" >&2; exit 1; }
# a watchdog: macOS has no timeout(1)
HOME="$T/home" MUSIKATA_DATA="$T/data" arch "-$ARCH" "$T/MusiKata.app/Contents/MacOS/musikata" \
    --root "$T/Music" --play "$T/Music/demo.mp3" > "$T/play.out" 2> "$T/play.err" &
pid=$!
n=0
while kill -0 "$pid" 2>/dev/null && [ $n -lt 300 ]; do sleep 1; n=$((n + 1)); done
if kill -0 "$pid" 2>/dev/null; then
    # Every thread's native stack first, Qt's, CoreAudio's and the render thread's among them,
    # which faulthandler can't show (it shows only the threads in Python): sample's, or lldb's
    # when sample fails or writes nothing. Then SIGABRT: faulthandler prints the Python stacks.
    sample "$pid" 3 -mayDie -file "$T/stacks.txt" >/dev/null 2>&1 || true
    if [ ! -s "$T/stacks.txt" ]; then
        lldb -p "$pid" --batch -o "thread backtrace all" -o detach > "$T/stacks.txt" 2>&1 || true
    fi
    kill -ABRT "$pid"; sleep 5; kill "$pid" 2>/dev/null || true
    echo "test-macos.sh: --play still ran after 300 s; it said:" >&2; tail -n 200 "$T/play.err" >&2
    echo "test-macos.sh: every thread's native stack, before SIGABRT:" >&2
    cat "$T/stacks.txt" >&2 2>/dev/null || echo "(neither sample nor lldb gave one)" >&2
    exit 1
fi
wait "$pid" && st=0 || st=$?
cat "$T/play.out"
if [ "$st" != 0 ] || ! grep -q "added=1" "$T/play.err"; then
    echo "test-macos.sh: --play ended $st (3: no sound device), or its scan did not run; it said:" >&2
    tail -n 30 "$T/play.err" >&2; exit 1
fi
echo "test-macos.sh: MusiKata.app ($ARCH) fingerprinted a tone with its fpcalc, made and used a sync key, played the demo file to its end, and scanned its root"
