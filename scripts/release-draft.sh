#!/bin/sh
# The draft release of a v* tag (docs/process/release.md, 3): CI's `release` job runs it once the
# `sign` job has signed the AppImage, with DIR holding the four builds, a .sha256 beside each and the
# AppImage's .asc: the nine files publish.sh verify checks, no more and no fewer. The draft's text is
# the Notes section of the release's record, docs/releases/<version>.md (release-agent.md, 1).
#
#   scripts/release-draft.sh [--record FILE] VERSION DIR
#
# --record FILE: the record its notes are read from (docs/releases/<version>.md by default).
# Needs gh, with GH_TOKEN allowed to write the repository's contents, and GITHUB_REPOSITORY (CI's);
# MUSIKATA_REPO names another. It refuses when the tag has a release already: a draft a failed run
# left is deleted by hand first (release.md, 8).
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
RECORD=
if [ "${1-}" = --record ]; then RECORD=$2; shift 2; fi
[ $# = 2 ] || { sed -n '2,/^set -eu/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 2; }
V=$1 DIR=$2 TAG=v$1
REPO=${MUSIKATA_REPO:-${GITHUB_REPOSITORY:-}}

say() { printf '%s\n' "$*" >&2; }
die() { say "release-draft.sh: $*"; exit 1; }

[ -n "$REPO" ] || die "no repository: GITHUB_REPOSITORY (or MUSIKATA_REPO) names it"
# the release's files, as publish.sh's release_files lists them
files() {
    for f in "MusiKata-$V-x86_64.AppImage" "MusiKata-$V-setup.exe" "MusiKata-$V-arm64.dmg" "MusiKata-$V-x86_64.dmg"; do
        echo "$f"; echo "$f.sha256"
    done
    echo "MusiKata-$V-x86_64.AppImage.asc"
}
have=$(cd "$DIR" && ls | sort | tr '\n' ' ')
want=$(files | sort | tr '\n' ' ')
[ "$have" = "$want" ] || die "$DIR holds: $have; a release holds: $want"
(cd "$DIR" && sha256sum -c --quiet ./*.sha256) >&2 || die "a build doesn't match its .sha256"

record=${RECORD:-$HERE/docs/releases/$V.md}
[ -f "$record" ] || die "no ${record#"$HERE"/}: the release pull request isn't in this tag (release-agent.md, 1)"
NOTES=$(mktemp "${TMPDIR:-/tmp}/notes.XXXXXX")
trap 'rm -f "$NOTES"' EXIT INT TERM
awk '/^## / { on = ($0 == "## Notes"); next } on' "$record" | sed -e '/./,$!d' > "$NOTES"
[ -s "$NOTES" ] || die "${record#"$HERE"/} has no Notes, or they are empty"

! gh release view "$TAG" --repo "$REPO" >/dev/null 2>&1 ||
    die "$REPO has a release $TAG already: delete a draft a failed run left (release.md, 8), then run this job again"
# shellcheck disable=SC2046 # the nine names, none with a space
gh release create "$TAG" --repo "$REPO" --draft --verify-tag --title "MusiKata $V" --notes-file "$NOTES" \
    $(files | sed "s#^#$DIR/#")
say "the draft of $TAG on $REPO holds the nine files: publish.sh release goes on to verify it"
