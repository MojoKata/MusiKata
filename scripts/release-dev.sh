#!/bin/sh
# Master's latest builds as the draft pre-release `dev` (docs/process/build-and-release.md, "Dev
# builds"): CI's `dev` job runs it on each push to master once `ci` has passed, with DIR holding the
# four builds and a .sha256 beside each, eight files, no more and no fewer. It deletes the `dev`
# draft an earlier push made (every one, a partial one a failed upload left included), then makes it
# again at COMMIT with the eight files and notes on starting each unsigned build. A draft makes no
# tag, only people with write access see it, and it is never a release: publish.sh and
# release-draft.sh go by v<version>, and the update check reads only the latest published release.
#
#   scripts/release-dev.sh VERSION COMMIT DIR
#
# VERSION is __version__ (the builds' names carry it), COMMIT the full SHA the builds were made from.
# Needs gh, with GH_TOKEN allowed to write the repository's contents, and GITHUB_REPOSITORY (CI's);
# MUSIKATA_REPO names another. It refuses, touching nothing, when a release named `dev` isn't a
# draft: someone published it by hand, and only a person deletes a published release.
set -eu
[ $# = 3 ] || { sed -n '2,/^set -eu/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 2; }
V=$1 COMMIT=$2 DIR=$3 TAG=dev
REPO=${MUSIKATA_REPO:-${GITHUB_REPOSITORY:-}}

say() { printf '%s\n' "$*" >&2; }
die() { say "release-dev.sh: $*"; exit 1; }

[ -n "$REPO" ] || die "no repository: GITHUB_REPOSITORY (or MUSIKATA_REPO) names it"
case $COMMIT in
    *[!0-9a-f]*) die "$COMMIT isn't a commit's full SHA" ;;
esac
[ ${#COMMIT} = 40 ] || die "$COMMIT isn't a commit's full SHA"
SHORT=$(printf '%.7s' "$COMMIT")
# the four builds and their .sha256s: a release's files without the AppImage's .asc
files() {
    for f in "MusiKata-$V-x86_64.AppImage" "MusiKata-$V-setup.exe" "MusiKata-$V-arm64.dmg" "MusiKata-$V-x86_64.dmg"; do
        echo "$f"; echo "$f.sha256"
    done
}
have=$(cd "$DIR" && ls | sort | tr '\n' ' ')
want=$(files | sort | tr '\n' ' ')
[ "$have" = "$want" ] || die "$DIR holds: $have; the dev builds are: $want"
(cd "$DIR" && sha256sum -c --quiet ./*.sha256) >&2 || die "a build doesn't match its .sha256"

NOTES=$(mktemp "${TMPDIR:-/tmp}/notes.XXXXXX")
trap 'rm -f "$NOTES"' EXIT INT TERM
cat > "$NOTES" <<EOF
Master's builds at [\`$SHORT\`](https://github.com/$REPO/commit/$COMMIT), MusiKata $V, as CI built and started them.

**Unsigned, and never published.** This draft is replaced by each merge to master. Only people with write access to the repository see it; it makes no tag, and MusiKata's update check never offers it. The builds of older merges are their CI runs' Artifacts, kept 90 days: [master's runs](https://github.com/$REPO/actions/workflows/ci.yml?query=branch%3Amaster).

| Build | File | To start it |
|---|---|---|
| Linux | \`MusiKata-$V-x86_64.AppImage\` | \`chmod +x\` it, then run it |
| Windows | \`MusiKata-$V-setup.exe\` | SmartScreen stops it: **More info** › **Run anyway** |
| macOS, Apple silicon | \`MusiKata-$V-arm64.dmg\` | on its first start, System Settings › Privacy & Security › **Open Anyway** |
| macOS, Intel | \`MusiKata-$V-x86_64.dmg\` | on its first start, System Settings › Privacy & Security › **Open Anyway** |

Each build's \`.sha256\` is beside it: \`sha256sum -c MusiKata-$V-x86_64.AppImage.sha256\`, or \`shasum -a 256 -c\` on a Mac.
EOF

# every release named dev, as "ID DRAFT"; drafts are listed only to those who can write
found=$(gh api "repos/$REPO/releases" --paginate --jq ".[] | select(.tag_name == \"$TAG\") | \"\(.id) \(.draft)\"") ||
    die "the releases of $REPO couldn't be read"
! printf '%s\n' "$found" | grep -q ' false$' ||
    die "$REPO has a published release $TAG: delete it by hand (and its tag), then run this job again; nothing was changed"
for id in $(printf '%s\n' "$found" | cut -d' ' -f1); do
    gh api -X DELETE "repos/$REPO/releases/$id" >/dev/null
    say "deleted the old $TAG draft ($id)"
done
# no --verify-tag: a draft's tag is made only on publishing, and this one is never published
# shellcheck disable=SC2046 # the eight names, none with a space
gh release create "$TAG" --repo "$REPO" --draft --prerelease --target "$COMMIT" \
    --title "Dev build $SHORT (unsigned)" --notes-file "$NOTES" $(files | sed "s#^#$DIR/#")
say "the $TAG draft on $REPO holds master's eight files at $SHORT"
