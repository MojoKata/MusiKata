# Sourced: tier1_setup HERE -- the container tier 1 runs in (an Ubuntu 24.04 image, musikata-tier1),
# and the release's Python, PySide6 and the packages MusiKata carries, for it
# (packaging/versions.env), made once. Sets IMG, SITE (PySide6 and the rest, for PYTHONPATH) and PYT (the Python, a path under
# HERE).
#
# tier1_git HERE -- sets GITDIR: the folder a container mounts at its own path, read-only, for git
# to answer in the checkout it reads at /src, a clone or a worktree.
#
# MUSIKATA_IMAGE_CACHE=DIR (unset by default) keeps the image as DIR/<tag>.tar: loaded from there
# when the image isn't here, saved there when it was built (tier1_image). CI caches DIR for the
# tier1 and tour jobs (docs/process/ci.md, "Time budget"): a runner loads the image in a few
# seconds instead of building it with apt-get.

# tier1_image IMG RECIPE: the image IMG here, from MUSIKATA_IMAGE_CACHE's <tag>.tar if it is there
# and loads, else built from RECIPE (a Dockerfile's text) and saved there. A file that doesn't load
# is built over; a save that fails is said and the run goes on. The build is quiet but bounded: a
# build takes a minute at most, so ten fail it (apt-get can stall on a runner and leave a job
# silent until its own limit), and a failure shows the build's own output (which mirror, which
# package).
tier1_image() {
    docker image inspect "$1" >/dev/null 2>&1 && return 0
    _tar=
    [ -z "${MUSIKATA_IMAGE_CACHE:-}" ] || _tar="$MUSIKATA_IMAGE_CACHE/${1#*:}.tar"
    if [ -n "$_tar" ] && [ -f "$_tar" ]; then
        if timeout 600 docker load -q -i "$_tar" >/dev/null 2>&1 && docker image inspect "$1" >/dev/null 2>&1; then
            return 0
        fi
        echo "tier1: $_tar didn't load $1: building it" >&2
    fi
    _log=$(mktemp)
    if ! printf '%s\n' "$2" | timeout 600 docker build --progress=plain -t "$1" - >"$_log" 2>&1; then
        echo "tier1: building $1 failed or took over 10 minutes; docker build said:" >&2
        cat "$_log" >&2
        rm -f "$_log"
        return 1
    fi
    rm -f "$_log"
    if [ -n "$_tar" ]; then
        if mkdir -p "$MUSIKATA_IMAGE_CACHE" && timeout 600 docker save -o "$_tar.part" "$1" && mv "$_tar.part" "$_tar"; then
            :
        else
            echo "tier1: couldn't save $1 to $_tar: the next run builds it again" >&2
            rm -f "$_tar.part"
        fi
    fi
    return 0
}

# A worktree's .git is a file naming a folder of the repository's own .git, by its path on this
# machine: the container reads that repository's at the same path, so the tests that ask git (which
# files it tracks) find it as in a clone. A clone's own .git is in the checkout: mounted again, it
# changes nothing. A checkout with no .git (a source archive) gives the checkout itself.
tier1_git() {
    GITDIR="$1/.git"
    if [ -f "$GITDIR" ]; then
        GITDIR=$(cd "$1" && cd "$(git rev-parse --git-common-dir)" && pwd)
    elif [ ! -e "$GITDIR" ]; then
        GITDIR=$1
    fi
}

tier1_setup() {
    . "$1/packaging/versions.env"
    PYT=$(sh "$1/scripts/python-standalone.sh")
    # What Qt's offscreen platform, Qt Multimedia and the tests need from a desktop system (Ubuntu
    # 24.04's glibc 2.39); Noto Sans as the sans-serif font, the mockups' (R6.2); PulseAudio, whose
    # null sink is the sound device the playback tests play into, as there is no sound card and Qt
    # has no null output of its own (scripts/test-tier1.sh starts it); D-Bus's daemon and its
    # clients, for the MPRIS tests' own session bus (tests/test_app_mpris.py, A4.5); libfaketime,
    # for the suite run at a set time (MUSIKATA_CLOCK, scripts/test-clock.sh). /etc/passwd is left
    # writable so a run adds its own user (scripts/test-tier1.sh): the container runs as the
    # caller's uid, which the image may not name (CI's runner is 1001), and dbus-daemon won't start
    # for a uid it can't look up. The image's tag follows this recipe, so a change makes a new
    # image.
    _df="FROM $NOBLE_IMAGE"'
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git libgl1 libegl1 libxkbcommon0 libfontconfig1 libdbus-1-3 dbus libglib2.0-0t64 libpulse0 libasound2t64 pulseaudio fonts-noto-core fontconfig python3 ca-certificates gnupg libfaketime >/dev/null
RUN printf "<?xml version=\"1.0\"?><!DOCTYPE fontconfig SYSTEM \"fonts.dtd\"><fontconfig><alias><family>sans-serif</family><prefer><family>Noto Sans</family></prefer></alias></fontconfig>\n" > /etc/fonts/local.conf && fc-match sans-serif | grep -q "Noto Sans"
RUN chmod 666 /etc/passwd'
    IMG=musikata-tier1:$(printf '%s' "$_df" | sha256sum | cut -c1-12)
    tier1_image "$IMG" "$_df" || return 1
    # PySide6 (Essentials and Addons: Qt Multimedia is in Addons, A6.2) and what MusiKata carries
    # (RUNTIME: Mutagen, NumPy, PyAV, truststore, PyNaCl; and python-zeroconf built as pure Python,
    # ZEROCONF), for the release's Python; the folder's name follows the pins, so a pin moved makes a
    # new one.
    SITE="$1/build/site-packages-$(printf '%s %s %s %s %s' "$PY_SERIES" "$PYSIDE" "$RUNTIME" "$ZEROCONF" "$ZEROCONF_BUILD" | sha256sum | cut -c1-12)"
    if [ ! -d "$SITE/PySide6" ]; then
        echo "== PySide6 $PYSIDE, $RUNTIME and $ZEROCONF for Python $PY_SERIES" >&2
        rm -rf "$SITE.part" && mkdir -p "$SITE.part"
        # shellcheck disable=SC2016 # expanded by the container's shell
        docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$1:$1:ro" -v "$SITE.part:/site" \
            -e PYT="$PYT" -e PYSIDE="$PYSIDE" -e RUNTIME="$RUNTIME" -e ZEROCONF="$ZEROCONF" \
            -e ZEROCONF_BUILD="$ZEROCONF_BUILD" "$IMG" sh -c '
            set -e
            "$PYT" -m pip install -q --no-deps --disable-pip-version-check --target /site \
                "PySide6-Essentials==$PYSIDE" "PySide6-Addons==$PYSIDE" "shiboken6==$PYSIDE" $RUNTIME
            "$PYT" -m pip install -q --no-deps --disable-pip-version-check --target /tmp/zeroconf-build $ZEROCONF_BUILD
            SKIP_CYTHON=1 PYTHONPATH=/tmp/zeroconf-build "$PYT" -m pip install -q --no-deps --disable-pip-version-check \
                --no-cache-dir --target /site --no-binary zeroconf --no-build-isolation $ZEROCONF'
        rm -rf "$SITE" && mv "$SITE.part" "$SITE"
    fi
}
