#!/bin/sh
# The AppImage's OpenPGP signature (docs/process/build-and-release.md, "Signing"): CI's `sign` job
# runs it for a v* tag, in the release environment, once the owner approves (ci.yml). DIR holds the
# AppImage and its .sha256, as the appimage job left them; this writes the AppImage's .asc beside
# them, the name publish.sh's release and verify expect (MusiKata-<version>-x86_64.AppImage.asc).
#
#   scripts/sign-appimage.sh [--key FILE] DIR
#
# The signing subkey and its passphrase come from the environment, the release environment's two
# secrets that publish.sh key-github sets: MUSIKATA_SIGNING_KEY (the subkey alone, armored) and
# MUSIKATA_SIGNING_PASSPHRASE. --key FILE is the public release key the signature is checked
# against (packaging/musikata-release-key.asc by default), with gpgv, as Update checks it (R1.9).
#
# It signs only the file the appimage job built (it must match its .sha256), in a throwaway
# GNUPGHOME removed when it ends, and leaves no .asc unless gpgv takes it. Neither secret is ever
# printed or put on a command line; what it prints is the subkey's and the release key's
# fingerprints, which are public. Needs gpg 2.2+ and gpgv.
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
KEY="$HERE/packaging/musikata-release-key.asc"
if [ "${1-}" = --key ]; then KEY=$2; shift 2; fi
[ $# = 1 ] || { sed -n '2,/^set -eu/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 2; }
DIR=$1

say() { printf '%s\n' "$*" >&2; }
die() { say "sign-appimage.sh: $*"; exit 1; }

[ -f "$KEY" ] || die "no public release key at ${KEY#"$HERE"/}: the release key isn't made yet (docs/process/genesis.md, 7: publish.sh key-new, then key-export's pull request)"
[ -n "${MUSIKATA_SIGNING_KEY:-}" ] || die "MUSIKATA_SIGNING_KEY is empty: the release environment holds no signing subkey (genesis.md, 7.4: publish.sh key-github)"
[ -n "${MUSIKATA_SIGNING_PASSPHRASE:-}" ] || die "MUSIKATA_SIGNING_PASSPHRASE is empty (genesis.md, 7.4: publish.sh key-github)"
found=$(find "$DIR" -maxdepth 1 -name 'MusiKata-*-x86_64.AppImage' 2>/dev/null | sort)
[ -n "$found" ] || die "no MusiKata-<version>-x86_64.AppImage in $DIR"
[ "$(printf '%s\n' "$found" | wc -l)" = 1 ] || die "more than one AppImage in $DIR: $(printf '%s ' "$found")"
APPIMAGE=$found
NAME=$(basename "$APPIMAGE")
[ -f "$APPIMAGE.sha256" ] || die "no $NAME.sha256 beside it"
want=$(awk '{ print $1; exit }' "$APPIMAGE.sha256")
got=$(sha256sum "$APPIMAGE" | awk '{ print $1 }')
[ "$got" = "$want" ] || die "$NAME doesn't match its .sha256 ($got, not $want): it isn't the file the appimage job built"

G=$(mktemp -d "${TMPDIR:-/tmp}/sign.XXXXXX")   # short: gpg-agent's socket is made in it
cleanup() {
    GNUPGHOME=$G/home gpgconf --kill all 2>/dev/null || true
    rm -rf "$G"
}
trap cleanup EXIT INT TERM
mkdir -m 700 "$G/home" "$G/check"
( umask 077 && printf '%s' "$MUSIKATA_SIGNING_PASSPHRASE" > "$G/passphrase" )
GNUPGHOME=$G/home
export GNUPGHOME
gpg_() { gpg --batch --quiet --no-tty --pinentry-mode loopback --passphrase-file "$G/passphrase" "$@"; }

printf '%s\n' "$MUSIKATA_SIGNING_KEY" | gpg_ --import 2>"$G/import.log" ||
    die "MUSIKATA_SIGNING_KEY isn't a key gpg can import (gpg said: $(grep -v -i 'secret key' "$G/import.log" | head -3 | tr '\n' ' '))"
sub=$(gpg --batch --with-colons --list-secret-keys 2>/dev/null | awk -F: '$1 == "ssb" && $12 ~ /s/ { s = 1; next } s && $1 == "fpr" { print $10; exit } { s = 0 }')
[ -n "$sub" ] || die "MUSIKATA_SIGNING_KEY holds no signing subkey"
say "signing $NAME with the subkey $sub"
gpg_ --local-user "$sub!" --armor --detach-sign -o "$G/$NAME.asc" "$APPIMAGE" 2>"$G/sign.log" ||
    die "gpg didn't sign: $(head -3 "$G/sign.log" | tr '\n' ' ') (a wrong MUSIKATA_SIGNING_PASSPHRASE, or the subkey expired: release.md, 10)"

# the check Update makes (musikata_core.update.signature_problem): gpgv, with the public release key
# alone in its keyring
GNUPGHOME=$G/check gpg --batch --quiet --dearmor -o "$G/check/release-key.gpg" "$KEY" 2>/dev/null ||
    die "${KEY#"$HERE"/} isn't an armored public key"
status=$(gpgv --homedir "$G/check" --status-fd 1 --keyring "$G/check/release-key.gpg" "$G/$NAME.asc" "$APPIMAGE" 2>/dev/null) ||
    die "gpgv doesn't take the signature against ${KEY#"$HERE"/}: MUSIKATA_SIGNING_KEY isn't the release key's signing subkey (publish.sh key-github sets it from the key that file is)"
main=$(printf '%s\n' "$status" | awk '$2 == "VALIDSIG" { print $NF; exit }')
mv "$G/$NAME.asc" "$APPIMAGE.asc"
say "wrote $NAME.asc: gpgv takes it, by the release key $main"
