#!/bin/sh
# The owner's steps for MusiKata's release key and releases, as commands (docs/process/genesis.md
# says when each is run; docs/process/release.md walks a release through). Needs git, gpg 2.2+ and
# gh, logged in as an admin of the repository for setup, check, release, publish and field-test,
# and python3 for field-test.
#
#   The release key, on your own machine. DIR is the key's home: keep it offline (a USB stick)
#   and plug it in for key-github and key-extend.
#     key-new DIR 'NAME <EMAIL>'  make it: an ed25519 main key that only certifies (5 years) and an
#                                 ed25519 signing subkey (2 years); writes DIR/gnupg, the public key,
#                                 the fingerprint and a revocation certificate
#     key-github DIR              give CI the signing subkey: the release environment's two secrets,
#                                 the subkey alone under a random passphrase of its own
#     key-export DIR              write packaging/musikata-release-key.asc (commit it) and send the
#                                 key to keys.openpgp.org
#     key-extend DIR              move both expiry dates on (5 and 2 years from today) and export
#                                 the key again; then key-github
#   The repository's settings:
#     setup                       the release environment, the tag ruleset, immutable releases,
#                                 actions pinned by SHA, the field-test label and, once CI has
#                                 passed, the required ci check: each only if missing
#     check                       read back every setting docs/process/genesis.md lists
#   A release, from a clone of the repository on master (docs/process/release.md walks through it):
#     release                     once the release pull request is merged and CI passed on it (it
#                                 refuses before): tag v<version>, push it, wait for CI, show the
#                                 four builds' SHA-256s, approve the signing, check the draft
#                                 (verify), then open the field-test issues
#     resume [VERSION]            the same from "wait for CI", for a tag already pushed (after an
#                                 interruption)
#     verify [VERSION]            download a release or its draft and check it: the files, their
#                                 .sha256s, the AppImage's signature and its key's fingerprint
#     publish [VERSION]           once every field-test issue is closed (it refuses before): verify
#                                 the draft again and publish it
#     field-test [VERSION]        open the release's field-test issue and, under it, one for each
#                                 environment with its checklist (scripts/field_test.py); release
#                                 does this itself
#     cask TAP [VERSION]          in TAP, a clone of the Homebrew tap (MojoKata/homebrew-musikata),
#                                 write Casks/musikata.rb from packaging/homebrew/musikata.rb at
#                                 the published release's two .dmgs, and commit it, for you to push
#
# Options: --repo OWNER/NAME (the default is MUSIKATA_REPO's in src/musikata_core/__init__.py, else
# MojoKata/MusiKata: another repository, a fork, to try these); --key FILE (the public key verify
# trusts; the default is packaging/musikata-release-key.asc); --reviewer LOGIN (who approves a
# release's signing: the release environment's required reviewer, which setup makes and check reads
# back; the default is whoever runs it, which is wrong when an admin for a time runs setup for the
# owner); --yes (no questions: for trying it out).
#
# How often release and resume ask GitHub, in seconds: MUSIKATA_RUN_POLL (for the tag's CI run,
# until it shows; 10 by default) and MUSIKATA_APPROVAL_POLL (for the run, until it waits for the
# approval or ends; 20 by default). The tests set them short.
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
INIT="$HERE/src/musikata_core/__init__.py"
REPO=$(sed -n 's#^MUSIKATA_REPO = "https://github.com/\(.*\)"#\1#p' "$INIT" 2>/dev/null || true)
REPO=${REPO:-MojoKata/MusiKata}
KEY="$HERE/packaging/musikata-release-key.asc"
REVIEWER=
YES=
RUN_POLL=${MUSIKATA_RUN_POLL:-10} APPROVAL_POLL=${MUSIKATA_APPROVAL_POLL:-20}
while [ $# -gt 0 ]; do
    case $1 in
        --repo) REPO=$2; shift 2 ;;
        --key) KEY=$2; shift 2 ;;
        --reviewer) REVIEWER=$2; shift 2 ;;
        --yes) YES=1; shift ;;
        *) break ;;
    esac
done
[ $# -gt 0 ] || { sed -n '2,/^set -eu/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 2; }
CMD=$1; shift
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$INIT" 2>/dev/null || true)

# CI's build jobs, each of which posts a "sha256" notice of what it built, and the release's files:
# the four builds (docs/process/build-and-release.md, "The builds"), a .sha256 beside each, and the
# AppImage's OpenPGP signature
BUILD_JOBS="appimage windows macos-arm64 macos-x86_64"
builds() {      # VERSION: the four builds' file names, one a line
    printf '%s\n' "MusiKata-$1-x86_64.AppImage" "MusiKata-$1-setup.exe" "MusiKata-$1-arm64.dmg" "MusiKata-$1-x86_64.dmg"
}
release_files() {   # VERSION: every file a release holds, sorted
    builds "$1" | while IFS= read -r f; do echo "$f"; echo "$f.sha256"; done
    echo "MusiKata-$1-x86_64.AppImage.asc"
}

say() { printf '%s\n' "$*" >&2; }
die() { say "publish.sh: $*"; exit 1; }
ask() {      # QUESTION: go on only on y
    [ -z "$YES" ] || return 0
    printf '%s [y/N] ' "$1" >&2
    read -r a </dev/tty
    case $a in y|Y|yes) ;; *) die "stopped" ;; esac
}
need_version() { [ -n "$VERSION" ] || die "no __version__ in src/musikata_core/__init__.py: name the version"; }
sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
tmpdir() { mktemp -d "${XDG_RUNTIME_DIR:-${TMPDIR:-/tmp}}/musikata-publish.XXXXXX"; }
CLEAN=
cleanup() {
    for d in $CLEAN; do
        [ -d "$d" ] || continue
        GNUPGHOME=$d gpgconf --kill all 2>/dev/null || true
        rm -rf "$d"
    done
}
trap cleanup EXIT INT TERM

# --- the release key -----------------------------------------------------------------------------

keyhome() {      # DIR: GNUPGHOME and FPR, the main key's fingerprint
    [ -f "$1/fingerprint" ] && [ -d "$1/gnupg" ] || die "$1 holds no release key (key-new makes one)"
    GNUPGHOME=$1/gnupg FPR=$(cat "$1/fingerprint")
    export GNUPGHOME
}
signing_subkey() {     # [any]: the newest signing subkey's fingerprint, valid only unless "any"
    gpg --batch --list-keys --with-colons "$FPR" | awk -F: -v any="${1:-}" '
        $1 == "sub" { s = ($12 ~ /s/ && $2 != "r" && (any != "" || $2 !~ /[eni]/)) ? $6 : "" }
        $1 == "fpr" && s != "" { if (s + 0 > best + 0) { best = s; fpr = $10 }; s = "" }
        END { print fpr }'
}
loopback() {     # gpg's options to take the passphrase from MUSIKATA_KEY_PASSPHRASE_FILE (for trying it)
    [ -z "${MUSIKATA_KEY_PASSPHRASE_FILE:-}" ] || echo "--pinentry-mode loopback --passphrase-file $MUSIKATA_KEY_PASSPHRASE_FILE"
}
export_public() {
    gpg --batch --armor --export "$FPR" > "$DIR/musikata-release-key.asc"
    mkdir -p "$HERE/packaging"
    cp "$DIR/musikata-release-key.asc" "$HERE/packaging/musikata-release-key.asc"
}

key_new() {
    DIR=$1 UID_=$2
    [ ! -e "$DIR/gnupg" ] || die "$DIR/gnupg exists: a key is there already"
    mkdir -p "$DIR/gnupg" && chmod 700 "$DIR" "$DIR/gnupg"
    GNUPGHOME=$DIR/gnupg
    export GNUPGHOME
    say "== the main key (gpg asks for its passphrase: keep it with the key, never in GitHub)"
    # shellcheck disable=SC2046
    gpg --batch $(loopback) --quick-gen-key "$UID_" ed25519 cert 5y
    FPR=$(gpg --batch --list-keys --with-colons "$UID_" | awk -F: '$1 == "fpr" { print $10; exit }')
    [ -n "$FPR" ] || die "gpg made no key"
    echo "$FPR" > "$DIR/fingerprint"
    say "== the signing subkey"
    # shellcheck disable=SC2046
    gpg --batch $(loopback) --quick-add-key "$FPR" ed25519 sign 2y
    cp "$DIR/gnupg/openpgp-revocs.d/$FPR.rev" "$DIR/revocation.asc"
    gpg --batch --armor --export "$FPR" > "$DIR/musikata-release-key.asc"
    gpg --batch --list-keys "$FPR" >&2
    say "Made the release key $FPR in $DIR."
    say "Next: copy $DIR to the offline place you keep it, then key-github $DIR and key-export $DIR."
}

key_github() {
    DIR=$1
    keyhome "$DIR"
    SUB=$(signing_subkey)
    [ -n "$SUB" ] || die "the key has no valid signing subkey (key-extend moves its expiry on)"
    gh api "repos/$REPO/environments/release" >/dev/null 2>&1 || die "$REPO has no release environment: run setup first"
    T=$(tmpdir); CLEAN="$CLEAN $T"
    (cd "$DIR/gnupg" && tar cf - --exclude 'S.*' --exclude gpg-agent.conf .) | (cd "$T" && tar xf -)
    # A throwaway copy of the keyring, whose agent asks this pinentry: the main key's passphrase to
    # unlock it, and the new one, made here, for the copy CI gets. Both are files in a 0700 folder,
    # removed when this ends; DIR keeps the passphrase it had.
    cat > "$T/pinentry" <<'EOF'
#!/bin/sh
d=${0%/*}
echo OK
while IFS= read -r line; do
    case $line in
        SETDESC*) desc=$line; echo OK ;;
        SETREPEAT*) repeat=1; echo OK ;;
        GETPIN*) case $desc in *unlock*) f=old ;; *) f=new ;; esac
                 [ -z "$repeat" ] || echo "S PIN_REPEATED"
                 printf 'D %s\nOK\n' "$(sed -e 's/%/%25/g' "$d/.$f")" ;;
        BYE*) echo OK; exit 0 ;;
        *) echo OK ;;
    esac
done
EOF
    chmod 700 "$T/pinentry" && echo "pinentry-program $T/pinentry" > "$T/gpg-agent.conf"
    ( umask 077
      if [ -n "${MUSIKATA_KEY_PASSPHRASE_FILE:-}" ]; then tr -d '\n' < "$MUSIKATA_KEY_PASSPHRASE_FILE" > "$T/.old"
      else
          printf 'The main key'"'"'s passphrase: ' >&2
          stty -echo </dev/tty; IFS= read -r p </dev/tty; stty echo </dev/tty; echo >&2
          printf '%s' "$p" > "$T/.old"
      fi
      head -c 48 /dev/urandom | base64 | tr -d '/+=\n' | cut -c1-40 > "$T/.new" )
    GNUPGHOME=$T gpg --batch --passwd "$FPR" </dev/null || die "gpg didn't take the passphrase"
    GNUPGHOME=$T gpg --batch --pinentry-mode loopback --passphrase-file "$T/.new" --armor \
        --export-secret-subkeys "$SUB!" > "$T/ci.asc"
    # the copy holds the subkey alone, and signs with the new passphrase
    U=$(tmpdir); CLEAN="$CLEAN $U"
    GNUPGHOME=$U gpg --batch --quiet --import "$T/ci.asc" 2>/dev/null
    GNUPGHOME=$U gpg --batch --list-secret-keys | grep -q '^sec#' || die "the copy for CI holds the main key"
    echo check > "$U/f"
    GNUPGHOME=$U gpg --batch --pinentry-mode loopback --passphrase-file "$T/.new" --detach-sign -o "$U/f.sig" "$U/f" ||
        die "the copy for CI doesn't sign"
    gh secret set MUSIKATA_SIGNING_KEY --env release --repo "$REPO" < "$T/ci.asc"
    tr -d '\n' < "$T/.new" | gh secret set MUSIKATA_SIGNING_PASSPHRASE --env release --repo "$REPO"
    say "$REPO's release environment now holds the signing subkey $SUB."
}

key_export() {
    DIR=$1
    keyhome "$DIR"
    export_public
    say "Wrote packaging/musikata-release-key.asc: commit it (with the fingerprint in README.md)."
    ask "Send the key to keys.openpgp.org?"
    gpg --batch --keyserver hkps://keys.openpgp.org --send-keys "$FPR"
    say "keys.openpgp.org publishes the key's name only once its address is verified: run"
    say "  curl -sS --data-urlencode keytext@packaging/musikata-release-key.asc https://keys.openpgp.org/vks/v1/upload"
    say "and follow the link in its answer, or use https://keys.openpgp.org/upload."
    say "Fingerprint: $FPR"
}

key_extend() {
    DIR=$1
    keyhome "$DIR"
    # shellcheck disable=SC2046
    gpg --batch $(loopback) --quick-set-expire "$FPR" 5y
    SUB=$(signing_subkey any)
    [ -n "$SUB" ] || die "the key has no signing subkey"
    # shellcheck disable=SC2046
    gpg --batch $(loopback) --quick-set-expire "$FPR" 2y "$SUB"
    gpg --batch --list-keys "$FPR" >&2
    key_export "$DIR"
    say "Now key-github $DIR: the copy in GitHub carries the old date, and stops signing when it passes."
}

# --- the repository's settings -------------------------------------------------------------------

ruleset_id() {      # NAME: its id, nothing when there's none; fails when the rulesets can't be read
    _rs=$(gh api "repos/$REPO/rulesets" --jq ".[] | select(.name == \"$1\") | .id" 2>/dev/null) || return 1
    printf '%s\n' "$_rs"
}

setup() {
    say "== $REPO"
    if [ -n "$REVIEWER" ]; then
        who=$REVIEWER me=$(gh api "users/$REVIEWER" --jq .id) || die "no GitHub user $REVIEWER"
    else
        who=you me=$(gh api user --jq .id)
    fi
    if gh api "repos/$REPO/environments/release" >/dev/null 2>&1; then say "release environment: there"
    else
        ask "Make the release environment ($who approves, v* tags only)?"
        printf '{"reviewers":[{"type":"User","id":%s}],"prevent_self_review":false,"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' "$me" |
            gh api -X PUT "repos/$REPO/environments/release" --input - >/dev/null
        gh api -X POST "repos/$REPO/environments/release/deployment-branch-policies" -f name='v*' -f type=tag >/dev/null
        say "release environment: made"
    fi
    id=$(ruleset_id tags) || die "can't read $REPO's rulesets"
    if [ -n "$id" ]; then say "tags ruleset: there"
    else
        ask "Make the tags ruleset (only admins create, move or delete any tag)?"
        gh api -X POST "repos/$REPO/rulesets" --input - >/dev/null <<'EOF'
{"name": "tags", "target": "tag", "enforcement": "active",
 "conditions": {"ref_name": {"include": ["~ALL"], "exclude": []}},
 "rules": [{"type": "creation"}, {"type": "update"}, {"type": "deletion"}],
 "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]}
EOF
        say "tags ruleset: made"
    fi
    if [ "$(gh api "repos/$REPO/immutable-releases" --jq .enabled 2>/dev/null)" = true ]; then say "immutable releases: on"
    else
        ask "Turn on immutable releases?"
        gh api -X PUT "repos/$REPO/immutable-releases" >/dev/null
        say "immutable releases: turned on"
    fi
    if [ "$(gh api "repos/$REPO/actions/permissions" --jq .sha_pinning_required)" = true ]; then say "actions pinned by SHA: required"
    else
        ask "Require every action to be pinned to a full-length commit SHA?"
        gh api "repos/$REPO/actions/permissions" --jq '{enabled, allowed_actions, sha_pinning_required: true}' |
            gh api -X PUT "repos/$REPO/actions/permissions" --input - >/dev/null
        say "actions pinned by SHA: required"
    fi
    id=$(ruleset_id master) || die "can't read $REPO's rulesets"
    if [ -z "$id" ]; then say "master ruleset: missing (scripts/repo-admin.sh apply makes it): the ci check not added"
    elif gh api "repos/$REPO/rulesets/$id" --jq '.rules[] | select(.type == "required_status_checks") | .parameters.required_status_checks[].context' | grep -qx ci; then
        say "the ci check: required"
    elif [ -z "$(gh run list --repo "$REPO" --workflow ci.yml --status success --limit 1 --json databaseId --jq '.[].databaseId' 2>/dev/null)" ]; then
        say "the ci check: not required yet (GitHub offers it once it has passed: run setup again then)"
    else
        ask "Require the ci check in the master ruleset?"
        gh api "repos/$REPO/rulesets/$id" --jq '{name, target, enforcement, conditions, bypass_actors,
            rules: (.rules + [{type: "required_status_checks", parameters: {strict_required_status_checks_policy: false,
              required_status_checks: [{context: "ci", integration_id: 15368}]}}])}' |
            gh api -X PUT "repos/$REPO/rulesets/$id" --input - >/dev/null
        say "the ci check: required"
    fi
    if gh label list --repo "$REPO" --limit 500 --json name --jq '.[].name' | grep -qx field-test; then say "the field-test label: there"
    else
        ask "Make the field-test label, for a release's field-test issues (docs/process/release.md)?"
        gh label create field-test --repo "$REPO" --color 5319E7 --description "A release's field test: docs/process/release.md" >/dev/null
        say "the field-test label: made"
    fi
}

check() {
    FAIL=0
    is() {     # WHAT GOT WANT
        if [ "$2" = "$3" ]; then say "ok    $1: $2"; else say "FAIL  $1: $2 (want $3)"; FAIL=1; fi
    }
    # GitHub's answer, or "(can't read)": gh prints a refused read's error JSON on stdout, which
    # isn't the answer, and a read that fails mustn't end the check (set -e) before its other lines
    api() { _a=$(gh api "repos/$REPO$1" --jq "$2" 2>/dev/null) && printf '%s\n' "$_a" || echo "(can't read)"; }
    BYPASS='if has("bypass_actors") then [.bypass_actors[] | select(.actor_type == "RepositoryRole" and .actor_id == 5)] | length else "(can'"'"'t read)" end'
    is "visibility" "$(api "" .visibility)" public
    is "default branch" "$(api "" .default_branch)" master
    # GitHub leaves out what only an admin may read (the merge methods, a ruleset's bypass list): that
    # is "(can't read)" too, not a wrong value
    is "merge methods (squash merge rebase)" "$(api "" 'if .allow_squash_merge == null then "(can'"'"'t read)" else "\(.allow_squash_merge) \(.allow_merge_commit) \(.allow_rebase_merge)" end')" "true false false"
    if ! id=$(ruleset_id master); then is "master ruleset" "(can't read)" there
    elif [ -z "$id" ]; then is "master ruleset" missing there
    else
        m=/rulesets/$id
        is "master ruleset" "$(api "$m" '"\(.enforcement) \(.target) \(.conditions.ref_name.include | join(","))"')" "active branch ~DEFAULT_BRANCH"
        is "master ruleset: rules" "$(api "$m" '[.rules[].type] | sort | join(" ")')" "deletion non_fast_forward pull_request required_status_checks"
        is "master ruleset: pull requests" "$(api "$m" '.rules[] | select(.type == "pull_request") | .parameters | "\(.required_approving_review_count) approvals, \(.allowed_merge_methods | join(","))"')" "0 approvals, squash"
        is "master ruleset: required checks" "$(api "$m" '[.rules[] | select(.type == "required_status_checks") | .parameters.required_status_checks[].context] | join(",")')" ci
        is "master ruleset: admins bypass" "$(api "$m" "$BYPASS")" 1
    fi
    if ! id=$(ruleset_id tags); then is "tags ruleset" "(can't read)" there
    elif [ -z "$id" ]; then is "tags ruleset" missing there
    else
        t=/rulesets/$id
        is "tags ruleset" "$(api "$t" '"\(.enforcement) \(.target) \(.conditions.ref_name.include | join(",")) \([.rules[].type] | sort | join(","))"')" "active tag ~ALL creation,deletion,update"
        is "tags ruleset: admins bypass" "$(api "$t" "$BYPASS")" 1
    fi
    is "workflow token" "$(api /actions/permissions/workflow '"\(.default_workflow_permissions), approves PRs: \(.can_approve_pull_request_reviews)"')" "read, approves PRs: false"
    is "fork PR runs wait for approval" "$(api /actions/permissions/fork-pr-contributor-approval .approval_policy)" all_external_contributors
    is "actions pinned by SHA" "$(api /actions/permissions .sha_pinning_required)" true
    envs=$(api /environments '[.environments[].name] | index("release") != null')
    if [ "$envs" = true ]; then
        is "release environment" "$(api /environments/release '"\([.protection_rules[].type] | sort | join(",")), custom: \(.deployment_branch_policy.custom_branch_policies)"')" "branch_policy,required_reviewers, custom: true"
        want=${REVIEWER:-$(gh api user --jq .login 2>/dev/null || echo "(can't read)")}
        is "release environment: reviewer" "$(api /environments/release '[.protection_rules[] | select(.type == "required_reviewers") | .reviewers[].reviewer.login] | join(",")')" "$want"
        is "release environment: deploys" "$(api /environments/release/deployment-branch-policies '[.branch_policies[] | "\(.type) \(.name)"] | join(",")')" "tag v*"
        secrets=$(gh secret list --env release --repo "$REPO" --json name --jq '[.[].name] | sort | join(",")' 2>/dev/null) ||
            secrets="(can't read)"
        is "release environment: secrets" "$secrets" "MUSIKATA_SIGNING_KEY,MUSIKATA_SIGNING_PASSPHRASE"
    elif [ "$envs" = false ]; then is "release environment" missing there
    else is "release environment" "(can't read)" there
    fi
    is "immutable releases" "$(api /immutable-releases .enabled)" true
    is "private vulnerability reporting" "$(api /private-vulnerability-reporting .enabled)" true
    is "field-test label" "$(api "/labels?per_page=100" 'if [.[].name] | index("field-test") then "there" else "missing" end')" there
    if [ -f "$KEY" ]; then is "release key" "${KEY#"$HERE"/} $(keyfpr "$KEY" | cut -c1-8)..." "${KEY#"$HERE"/} $(keyfpr "$KEY" | cut -c1-8)..."
    else is "release key" "no ${KEY#"$HERE"/}" "${KEY#"$HERE"/}"
    fi
    [ "$FAIL" = 0 ] || exit 1
}

# --- a release -----------------------------------------------------------------------------------

keyfpr() {      # FILE: the main key's fingerprint in a public key file
    gpg --batch --with-colons --import-options show-only --import "$1" 2>/dev/null | awk -F: '$1 == "fpr" { print $10; exit }'
}

verify() {
    V=${1:-$VERSION} TAG=v${1:-$VERSION}
    [ -n "$V" ] || need_version
    [ -f "$KEY" ] || die "no public key to check the signature with: ${KEY#"$HERE"/}"
    want=$(keyfpr "$KEY")
    [ -n "$want" ] || die "${KEY#"$HERE"/} holds no key"
    draft=$(gh release view "$TAG" --repo "$REPO" --json isDraft --jq .isDraft) || die "$REPO has no release $TAG"
    D="$HERE/build/publish/$TAG"
    rm -rf "$D" && mkdir -p "$D"
    gh release download "$TAG" --repo "$REPO" -D "$D"
    names=$(cd "$D" && ls | sort | tr '\n' ' ')
    expect=$(release_files "$V" | sort | tr '\n' ' ')
    [ "$names" = "$expect" ] || die "the release's files are: $names; want: $expect"
    (cd "$D" && sha256 -c ./*.sha256) >&2 || die "a file doesn't match its .sha256"
    G=$(tmpdir); CLEAN="$CLEAN $G"
    GNUPGHOME=$G gpg --batch --quiet --import "$KEY" 2>/dev/null
    status=$(GNUPGHOME=$G gpg --batch --status-fd 1 --verify "$D/MusiKata-$V-x86_64.AppImage.asc" "$D/MusiKata-$V-x86_64.AppImage" 2>/dev/null) ||
        die "the AppImage's signature doesn't verify"
    got=$(echo "$status" | awk '$2 == "VALIDSIG" { print $NF }')
    [ "$got" = "$want" ] || die "the AppImage is signed by $got, not the release key $want"
    say "$TAG ($([ "$draft" = true ] && echo draft || echo published)): every file matches its .sha256, and the AppImage's signature is the release key's ($want)"
    if [ "$draft" = false ] && [ "$(gh api "repos/$REPO/immutable-releases" --jq .enabled 2>/dev/null)" = true ]; then
        gh release verify "$TAG" --repo "$REPO" >&2
    fi
    # shellcheck disable=SC2046
    (cd "$D" && sha256 $(builds "$V")) >&2
}

# what the release pull request leaves (docs/process/release-agent.md, "Prepare a release"): each a
# ticked line "- [x] **ID** ..." in docs/releases/<version>.md
PREPARED="tier1 tier2 pins version state notes"

prepared() {        # the release pull request is merged, with every step done, and CI passed on it
    rec=docs/releases/$VERSION.md
    short=$(git rev-parse --short HEAD)
    [ -f "$rec" ] || die "no $rec at $short: the release pull request isn't merged. docs/process/release.md, 1: ask the agent to prepare release $VERSION"
    for step in $PREPARED; do
        grep -q "^- \[x\] \*\*$step\*\*" "$rec" || die "$rec: the step $step isn't ticked (docs/process/release-agent.md, \"Prepare a release\")"
    done
    ! grep -q '^- \[ \]' "$rec" || die "$rec has steps not done: $(grep '^- \[ \]' "$rec" | cut -c1-60 | paste -sd'|' -)"
    grep -q '^## Notes' "$rec" || die "$rec has no Notes section: the release's notes, what a user sees"
    [ -d "tests/data/state/$VERSION" ] || die "tests/data/state/$VERSION/ is missing: the release pull request freezes it"
    grep -Eq "^## Status \($(echo "$VERSION" | sed 's/\./\\./g')[:)]" DEVELOP.md || die "DEVELOP.md's Status heading doesn't name $VERSION"
    ci=$(gh run list --repo "$REPO" --workflow ci.yml --branch master --event push --commit "$(git rev-parse HEAD)" --limit 1 \
        --json status,conclusion --jq '.[] | "\(.status) \(.conclusion)"') || die "can't read CI's runs on $REPO"
    case $ci in
        "completed success") say "CI passed on master at $short, and $rec has every step done." ;;
        "") die "CI hasn't run on master at $short: run release again once it has passed" ;;
        completed*) die "CI failed on master at $short ($ci): gh run list --repo $REPO --branch master. Ask the agent to look into it" ;;
        *) die "CI is still running on master at $short: run release again once it has passed" ;;
    esac
}

release() {
    need_version
    TAG=v$VERSION
    cd "$HERE"
    remote=$(git remote -v | awk -v r="$REPO" '$2 ~ "github.com[:/]" r "(\\.git)?$" && $3 == "(push)" { print $1; exit }')
    [ -n "$remote" ] || die "no git remote points at $REPO"
    [ -z "$(git status --porcelain)" ] || die "the work tree has changes: git status"
    [ "$(git rev-parse --abbrev-ref HEAD)" = master ] || die "not on master: git checkout master && git pull"
    git fetch -q "$remote" master
    [ "$(git rev-parse HEAD)" = "$(git rev-parse "$remote/master")" ] || die "master isn't $remote/master: git pull"
    ! git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || die "$TAG exists here"
    [ -z "$(git ls-remote --tags "$remote" "$TAG")" ] || die "$TAG exists on $remote: publish.sh resume, if its run didn't finish"
    prepared
    ask "Tag $(git rev-parse --short HEAD) as $TAG and push it to $REPO?"
    git tag -a "$TAG" -m "MusiKata $VERSION"
    git push -q "$remote" "$TAG"
    resume "$VERSION"
}

resume() {
    VERSION=${1:-$VERSION} TAG=v${1:-$VERSION}
    need_version
    say "== waiting for CI's run of $TAG"
    id=
    while [ -z "$id" ]; do
        sleep "$RUN_POLL"
        id=$(gh run list --repo "$REPO" --workflow ci.yml --branch "$TAG" --event push --limit 1 --json databaseId --jq '.[].databaseId')
    done
    say "run $id: https://github.com/$REPO/actions/runs/$id"
    waiting=
    while :; do
        [ "$(gh api "repos/$REPO/actions/runs/$id/pending_deployments" --jq length)" = 0 ] || { waiting=1; break; }
        case $(gh run view "$id" --repo "$REPO" --json status,conclusion --jq '"\(.status) \(.conclusion)"') in
            "completed success") break ;;                 # signed already: resumed after the approval
            completed*) die "the run ended without signing: gh run view $id --repo $REPO" ;;
        esac
        sleep "$APPROVAL_POLL"
    done
    say "== what CI built (its jobs' sha256 notices)"
    # each from the attempt that built it: "gh run rerun --failed" carries a build job that passed
    # into the new attempt without its annotations
    attempt=$(gh run view "$id" --repo "$REPO" --json attempt --jq .attempt)
    built=$(for job in $BUILD_JOBS; do
        a=$attempt
        while [ "$a" -ge 1 ]; do
            j=$(gh api "repos/$REPO/actions/runs/$id/attempts/$a/jobs" --jq ".jobs[] | select(.name == \"$job\") | .id")
            n=$(gh api "repos/$REPO/check-runs/$j/annotations" --jq '.[] | select(.title == "sha256") | .message')
            [ -z "$n" ] || { echo "$n"; break; }
            a=$((a - 1))
        done
    done)
    [ "$(echo "$built" | grep -c .)" = "$(echo "$BUILD_JOBS" | wc -w | tr -d ' ')" ] ||
        die "the run's build jobs didn't all post their sha256 notices: $built"
    say "$built"
    if [ -n "$waiting" ]; then
        ask "Sign the builds and make the draft release?"
        env=$(gh api "repos/$REPO/actions/runs/$id/pending_deployments" --jq '.[] | select(.environment.name == "release") | .environment.id')
        gh api -X POST "repos/$REPO/actions/runs/$id/pending_deployments" -F "environment_ids[]=$env" -f state=approved -f comment="publish.sh release" >/dev/null
        gh run watch "$id" --repo "$REPO" --exit-status >/dev/null || die "the run failed: gh run view $id --repo $REPO"
    fi
    verify "$VERSION"
    # shellcheck disable=SC2046
    drafted=$(cd "$HERE/build/publish/$TAG" && sha256 $(builds "$VERSION"))
    [ "$(echo "$drafted" | sort)" = "$(echo "$built" | sort)" ] || die "the draft's files aren't the ones approved: $drafted"
    say "The draft's four builds are the ones whose SHA-256s you approved."
    say "The draft: https://github.com/$REPO/releases (only you see it)."
    if [ -z "$(field_test_issues "$VERSION" all)" ]; then field_test "$VERSION"
    else say "Its field-test issues:"; field_test_issues "$VERSION" all | sed 's/^/  /' >&2
    fi
    say "Next: docs/process/release.md, 4: the field test in each environment, with the draft's builds; then publish.sh publish."
}

field_test_issues() {   # VERSION open|all: the release's field-test issues, "#N STATE TITLE" a line
    gh issue list --repo "$REPO" --label field-test --state "$2" --limit 100 --search "\"Field test: $1\" in:title" \
        --json number,state,title --jq ".[] | select(.title == \"Field test: $1\" or (.title | startswith(\"Field test: $1 on \"))) | \"#\\(.number) \\(.state) \\(.title)\"" ||
        die "can't read $REPO's issues"
}

publish() {
    V=${1:-$VERSION} TAG=v${1:-$VERSION}
    [ -n "$V" ] || need_version
    [ "$(gh release view "$TAG" --repo "$REPO" --json isDraft --jq .isDraft)" = true ] || die "$TAG isn't a draft"
    [ -n "$(field_test_issues "$V" all)" ] || die "$V has no field-test issues: publish.sh field-test opens them (docs/process/release.md, 4)"
    left=$(field_test_issues "$V" open)
    [ -z "$left" ] || die "the field test of $V isn't done: these are open (docs/process/release.md, 4):
$left"
    say "Every field-test issue of $V is closed."
    verify "$V"
    ask "Publish $TAG? From then on every MusiKata that checks for updates is offered it (R1.9)."
    gh release edit "$TAG" --repo "$REPO" --draft=false --latest >/dev/null
    verify "$V"
    say "Next: docs/process/release.md, 6: ask the agent to wrap up release $V (the cask and the record)."
}

field_test() {      # [VERSION]: the release's field-test issue, and a sub-issue for each environment
    V=${1:-$VERSION}
    [ -n "$V" ] || need_version
    gh label list --repo "$REPO" --limit 500 --json name --jq '.[].name' | grep -qx field-test ||
        die "$REPO has no field-test label: publish.sh setup makes it"
    have=$(field_test_issues "$V" all)
    [ -z "$have" ] || die "$REPO has field-test issues for $V already: $(echo "$have" | cut -d' ' -f1 | paste -sd' ' -)"
    envs=$(python3 "$HERE/scripts/field_test.py" --environments) || die "can't read the field test's environments"
    ask "Open $REPO's field-test issues for $V: one for the release, one under it for each of $(echo "$envs" | paste -sd, - | sed 's/,/, /g')?"
    parent=$(printf '%s\n\n%s\n' \
        "The field test of MusiKata $V, before it is published: one sub-issue for each environment of docs/process/release.md, 4, with its checklist (scripts/field_test.py). This issue closes when every sub-issue has closed, or when the owner defers one and says why there." \
        "$(echo "$envs" | sed 's/^/- /')" | gh issue create --repo "$REPO" --title "Field test: $V" --label field-test --body-file -)
    say "the release's: $parent"
    echo "$envs" | while IFS= read -r env; do
        child=$(python3 "$HERE/scripts/field_test.py" "$env" |
            gh issue create --repo "$REPO" --title "Field test: $V on $env" --label field-test --body-file -)
        id=$(gh api "repos/$REPO/issues/${child##*/}" --jq .id)
        gh api -X POST "repos/$REPO/issues/${parent##*/}/sub_issues" -F sub_issue_id="$id" >/dev/null
        say "  $env: $child"
    done
}

cask() {            # TAP [VERSION]: Casks/musikata.rb in a clone of the tap, at the published release
    TAP=$1 V=${2:-$VERSION}
    [ -n "$V" ] || need_version
    top=$(git -C "$TAP" rev-parse --show-toplevel 2>/dev/null) &&
        [ "$top" = "$(cd "$TAP" && pwd -P)" ] ||
        die "$TAP isn't a clone of MojoKata/homebrew-musikata"
    [ -z "$(git -C "$TAP" status --porcelain)" ] || die "$TAP has changes: git -C $TAP status"
    [ "$(gh release view "v$V" --repo "$REPO" --json isDraft --jq .isDraft)" = false ] ||
        die "v$V isn't published: the cask points at a published release's files"
    D=$(tmpdir); CLEAN="$CLEAN $D"
    gh release download "v$V" --repo "$REPO" -D "$D" --pattern '*.dmg.sha256'
    arm=$(awk '{ print $1 }' "$D/MusiKata-$V-arm64.dmg.sha256")
    intel=$(awk '{ print $1 }' "$D/MusiKata-$V-x86_64.dmg.sha256")
    [ "${#arm}" = 64 ] && [ "${#intel}" = 64 ] || die "v$V's .dmg.sha256 files hold no SHA-256"
    # the repository's cask with its own lines set: version "…", and sha256 arm: "…", intel: "…"
    # (one line each, or split after the comma); nothing else in it changes, so the tap's is always
    # the repository's
    src=$HERE/packaging/homebrew/musikata.rb rb=$TAP/Casks/musikata.rb
    sed -e "s/^\( *version \)\"[^\"]*\"/\1\"$V\"/" \
        -e "s/\(arm: *\)\"[0-9a-f]\{64\}\"/\1\"$arm\"/" \
        -e "s/\(intel: *\)\"[0-9a-f]\{64\}\"/\1\"$intel\"/" "$src" > "$D/musikata.rb"
    grep -q "^ *version \"$V\"" "$D/musikata.rb" && grep -q "arm: *\"$arm\"" "$D/musikata.rb" &&
        grep -q "intel: *\"$intel\"" "$D/musikata.rb" ||
        die "$src has no version line or no arm:/intel: sha256 to set"
    old=$rb; [ -f "$rb" ] || old=/dev/null     # the first release's makes Casks/
    ! cmp -s "$old" "$D/musikata.rb" || die "$rb is at $V already, as the repository has it"
    diff -u "$old" "$D/musikata.rb" >&2 || true
    ask "Write this cask at $V in $TAP and commit it, on the branch musikata-$V?"
    mkdir -p "$TAP/Casks"
    cp "$D/musikata.rb" "$rb"
    git -C "$TAP" switch -q -c "musikata-$V"
    git -C "$TAP" add Casks/musikata.rb
    git -C "$TAP" commit -q -m "musikata $V"
    say "Committed in $TAP on musikata-$V: push it and open its pull request (docs/process/release-agent.md, 3)."
}

case $CMD in
    key-new) [ $# = 2 ] || die "key-new DIR 'NAME <EMAIL>'"; key_new "$@" ;;
    key-github|key-export|key-extend) [ $# = 1 ] || die "$CMD DIR"; "key_${CMD#key-}" "$1" ;;
    setup|check|release) "$CMD" ;;
    resume|verify|publish) "$CMD" "$@" ;;
    field-test) field_test "$@" ;;
    cask) [ $# -ge 1 ] || die "cask TAP [VERSION]"; cask "$@" ;;
    *) die "no command $CMD (publish.sh with none says what there is)" ;;
esac
