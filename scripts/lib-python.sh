# Sourced: fetch_python SERIES CACHE -- python-build-standalone's CPython of SERIES for x86_64 Linux
# (glibc 2.17+), from the release PYTHON_BUILD names (packaging/versions.env), downloaded once to
# CACHE, and sets PYTHON_TARBALL to it. PYTHON_BUILD itself is checked against PYTHON_LINUX_SHA256
# each time; another series, to try one, against that release's SHA256SUMS.
fetch_python() {
    _series=$1 _cache=$2 _release=${PYTHON_BUILD#*+} _v=${PYTHON_BUILD%%+*} _pin=
    _url=https://github.com/astral-sh/python-build-standalone/releases/download/$_release
    if [ "${_v%.*}" = "$_series" ]; then
        _name=cpython-$PYTHON_BUILD-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz _pin=$PYTHON_LINUX_SHA256
        PYTHON_TARBALL=$_cache/$_name
        [ -f "$PYTHON_TARBALL" ] && echo "$_pin  $PYTHON_TARBALL" | sha256sum -c --quiet >/dev/null 2>&1 && return 0
    else
        for PYTHON_TARBALL in "$_cache"/cpython-"$_series".*+"$_release"-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz; do
            [ -f "$PYTHON_TARBALL" ] && return 0
        done
        _name=$(curl -fsSL "https://github.com/astral-sh/python-build-standalone/releases/expanded_assets/$_release" |
                grep -o "cpython-$_series\.[0-9]*+$_release-x86_64-unknown-linux-gnu-install_only_stripped\.tar\.gz" | head -1)
        [ -n "$_name" ] || { echo "release $_release has no CPython $_series build" >&2; return 1; }
        PYTHON_TARBALL=$_cache/$_name
        _pin=$(curl -fsSL "$_url/SHA256SUMS" | grep " $_name\$" | cut -d' ' -f1 || true)
        [ -n "$_pin" ] || { echo "release $_release's SHA256SUMS doesn't list $_name" >&2; return 1; }
    fi
    mkdir -p "$_cache"
    echo "== python-build-standalone $_name"
    curl -fsSL -o "$PYTHON_TARBALL.part" "$_url/$_name"
    echo "$_pin  $PYTHON_TARBALL.part" | sha256sum -c --quiet ||
        { echo "$_name doesn't match its SHA-256" >&2; return 1; }
    mv "$PYTHON_TARBALL.part" "$PYTHON_TARBALL"
}

# Sourced: sha256_ok PIN FILE -- whether FILE is there and its SHA-256 is PIN: by GNU's sha256sum,
# else by shasum. macOS has a sha256sum of its own that fails GNU's check form ("PIN  FILE" on
# stdin, --quiet) whatever the file, so a sha256sum that says no is asked again of shasum, which
# build-macos.sh checks Python with there; a file that isn't PIN fails both.
sha256_ok() {
    [ -f "$2" ] || return 1
    { command -v sha256sum >/dev/null 2>&1 && echo "$1  $2" | sha256sum -c --quiet >/dev/null 2>&1; } ||
        { command -v shasum >/dev/null 2>&1 && echo "$1  $2" | shasum -a 256 -c -s >/dev/null 2>&1; }
}

# Sourced: fetch_fpcalc PLATFORM CACHE -- Chromaprint's fpcalc for PLATFORM (LINUX, WINDOWS,
# MACOS_ARM64 or MACOS_X86_64; A7.3), from the release packaging/versions.env pins
# (FPCALC_<PLATFORM>_URL), downloaded once to CACHE and checked against FPCALC_<PLATFORM>_SHA256
# each time, then unpacked beside it; sets FPCALC to the program (fpcalc, or fpcalc.exe).
fetch_fpcalc() {
    eval "_url=\$FPCALC_$1_URL _pin=\$FPCALC_$1_SHA256"
    _archive=$2/$(printf %s "$_pin" | cut -c1-12)-${_url##*/}
    _sum() { sha256_ok "$_pin" "$1"; }
    mkdir -p "$2"
    if ! _sum "$_archive"; then
        echo "== Chromaprint's ${_url##*/}" >&2
        curl -fsSL -o "$_archive.part" "$_url"
        _sum "$_archive.part" || { echo "${_url##*/} isn't the file packaging/versions.env pins" >&2; return 1; }
        mv "$_archive.part" "$_archive"
    fi
    _dir=${_archive%.tar.gz}
    _dir=${_dir%.zip}
    rm -rf "$_dir" && mkdir -p "$_dir"
    case $_archive in
        *.zip) python3 -m zipfile -e "$_archive" "$_dir" ;;
        *) tar -xzf "$_archive" -C "$_dir" ;;
    esac
    FPCALC=$(find "$_dir" -type f \( -name fpcalc -o -name fpcalc.exe \) | head -1)
    [ -n "$FPCALC" ] || { echo "${_url##*/} holds no fpcalc" >&2; return 1; }
    chmod +x "$FPCALC"
}
