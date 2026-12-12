"""The stricter oracle of `merge.land` (tests/test_sync_merge.py's property): it never looks
inside the merge.

Every physical file carries a token only it holds (its `added` time: each base file, each `file`
entry and each `replace`'s new file gets its own), and every edit, rating and (optionally) outside
change sets a value no other change sets. So which change landed on which file is read from
`merge.land`'s Outcome alone (the files, the trash, the conflicts), and compared with the file the
author made the change on, as the author's own folder (its own Outcome) had it at that path.

Classes:
  LOST-FILE      a file (token) in a copy's folder before a landing, after it in neither the folder
                 nor the trash (and not one of two identical adds at one path, one file by rule)
  WRONG-SONG     a value / outside hash / listing row of a change made on one song shows on a file
                 of another song (birth)
  FIELD-RULE     the latest of a song's values made apart is on none of its live files
  NOT-LISTED     a losing value of the frontier is on no live file of the song and in no listing
  TRASH-RULE     kept though a trash came after every keeping change (no split possible), or every
                 file of the song trashed though a keeping change was made apart from each trash
  WRONG-TRASH    a file in the trash that no trash/replace/outside-loser rule sent there
  PLACE-RULE     a song with one file isn't at its latest move's place (or a rename of it)
  PASSED:<kind>  a change the merge passed by (Outcome.passed); UNLISTED when no listing names it
  IMPOSSIBLE     a whole hash on a file of another audio
  DIVERGED       the same entries, another outcome (copies, or a shuffled order)
"""

import collections
import random
import re

from syncsim import computer_id, digest, log_id

from musikata_core.sync import listings
from musikata_core.sync import log as logs
from musikata_core.sync.merge import File, Library, land, name_key

T = 1_765_465_200_000
A, B, C = log_id(1), log_id(2), log_id(3)
WHO = {
    A: (computer_id(1), "Desktop"),
    B: (computer_id(2), "Laptop"),
    C: (computer_id(3), "Studio-PC"),
}


def entry(log, n, time, kind, *changes, seen=None, name=None):
    computer, own = WHO[log]
    if name is None and kind in logs.PLACING:
        name = own
    prev = logs.NONE if n == 1 else digest(f"{log}{n - 1}")
    seen = dict(seen or {}) | ({log: n - 1} if n > 1 else {})
    return logs.make(log, n, prev, computer, T + time, seen, kind, kind, changes, name=name)


POOL = ["a/1.flac", "a/2.flac", "b/1.flac", "b/2.flac"]
LOGS = [A, B, C]
SUFFIX = re.compile(r" \((Desktop|Laptop|Studio-PC)( \d+)?\)(?=\.flac$)", re.I)
FIELDS = ("year", "genre", "rating")


def content(audio, variant, added):
    return File(
        digest(f"{audio}/{variant} whole"),
        10 + audio,
        digest(f"audio {audio}"),
        {"year": 0},
        None,
        added,
    )


def base_library(unique=False):
    if unique:
        return Library(
            {
                "a/1.flac": content(0, 0, 1),
                "a/2.flac": content(1, 0, 2),
                "b/1.flac": content(2, 0, 3),
            }
        )
    return Library(
        {"a/1.flac": content(0, 0, 1), "a/2.flac": content(0, 1, 2), "b/1.flac": content(1, 0, 3)}
    )


class Strict:
    def __init__(
        self, kinds, base=None, twins=False, unique_audio=False, unique_outside=False, land_fn=land
    ):
        self.base = base or base_library(unique_audio)
        self.kinds, self.unique_audio, self.unique_outside = kinds, unique_audio, unique_outside
        self.land = land_fn
        self.pool = POOL + (["A/1.FLAC"] if twins else [])
        self.sets = [dict() for _ in LOGS]
        self.made = {}
        self.tick = 0
        self.fresh = 100  # audio numbers no other file has (unique_audio)
        self.problems, self.trail, self.when, self.checking = [], [], [], None
        self.birth = {f.added: ("base", p) for p, f in self.base.files.items()}  # token -> birth
        self.home = {("base", p): p for p in self.base.files}  # birth -> where it began
        self.pred = {}  # a replace's new token -> the token it replaced
        self.mergedaway = set()
        self.replacer = {}  # a replace's new token -> its ref
        self.alias = {}  # births found one by the identical-add rule
        self.adds = collections.defaultdict(list)  # (name key, sha) -> births put there
        for p, f in self.base.files.items():
            self.adds[name_key(p), f.sha256].append(("base", p))
        self.owner = {}  # a unique field value -> ref
        self.outsides = collections.defaultdict(list)  # an outside's sha -> refs
        self.reg = {f.sha256: f.hash for f in self.base.files.values()}
        self.views = [self.land(self.base, []) for _ in LOGS]

    # ----- births
    def find(self, b):
        while b in self.alias:
            b = self.alias[b]
        return b

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.alias[max(a, b, key=repr)] = min(a, b, key=repr)

    def birth_of(self, token):
        return self.find(self.birth[token]) if token in self.birth else ("unknown", token)

    def say(self, cls, text):
        self.problems.append((cls, text))
        self.when.append((len(self.trail), self.checking))

    # ----- making
    def seen(self, i):
        out = collections.Counter()
        for log, n in self.sets[i]:
            out[log] = max(out[log], n)
        return dict(out)

    def _make(self, i, kind, change, skew, **info):
        self.tick += 1
        seen = self.seen(i)
        n = seen.get(LOGS[i], 0) + 1
        seen.pop(LOGS[i], None)
        e = logs.read(entry(LOGS[i], n, self.tick * 10 + skew, kind, change, seen=seen).data)
        ref = (e.log, e.n)
        self.made[ref] = dict(kind=kind, e=e, **info)
        self.sets[i][ref] = e
        self.trail.append(
            f"copy {i} {LOGS[i][:8]}/{n} t={self.tick * 10 + skew} {kind} {str(change)[:150]} (on "
            f"{info.get('birth')})"
        )
        self._view(i)
        return ref

    def _view(self, i):
        old = self.views[i]
        new = self.land(self.base, list(self.sets[i].values()))
        self.views[i] = new
        self.check_step(i, old, new)
        self.check_view(i, new)

    def op(self, i, what, a, b, c, skew):
        i %= len(LOGS)
        kind = self.kinds[what % len(self.kinds)]
        out = self.views[i]
        files = sorted(out.library.files)
        if kind == "sync":
            j = a % len(LOGS)
            if j != i and set(self.sets[j]) - set(self.sets[i]):
                self.sets[i].update(self.sets[j])
                self.trail.append(f"copy {i} takes copy {j}'s entries")
                self._view(i)
            return
        token = 10_000 + (self.tick + 1) * 1000  # this change's own, if it makes a file
        if kind == "add":
            path = self.pool[a % len(self.pool)]
            if name_key(path) in {name_key(p) for p in files}:
                return
            if self.unique_audio:
                self.fresh += 1
                f = content(self.fresh, 0, token)
            else:
                f = content(b % 3, c % 3, token)
            self.reg[f.sha256] = f.hash
            ref = (LOGS[i], self.seen(i).get(LOGS[i], 0) + 1)
            self.birth[token] = ("file", ref)
            self.home["file", ref] = path
            self.adds[name_key(path), f.sha256].append(("file", ref))
            self._make(
                i,
                "file",
                {
                    "path": path,
                    "sha256": f.sha256,
                    "size": f.size,
                    "hash": f.hash,
                    "fields": {"year": 0},
                    "added": logs.iso(token),
                },
                skew,
                birth=("file", ref),
                token=token,
            )
            return
        if not files:
            return
        path = files[a % len(files)]
        f = out.library.files[path]
        mine, birth = f.added, self.birth_of(f.added)
        song = {"path": path, "hash": f.ident}
        value = 1000 + self.tick + 1
        if kind == "edit":
            name = ("year", "genre")[b % 2]
            self.owner[value] = (LOGS[i], self.seen(i).get(LOGS[i], 0) + 1)
            self._make(
                i,
                "tags",
                song | {"fields": {name: value}},
                skew,
                birth=birth,
                token=mine,
                field=name,
                value=value,
            )
        elif kind == "rate":
            self.owner[value] = (LOGS[i], self.seen(i).get(LOGS[i], 0) + 1)
            self._make(
                i,
                "rating",
                song | {"stars": value},
                skew,
                birth=birth,
                token=mine,
                field="rating",
                value=value,
            )
        elif kind == "move":
            to = self.pool[b % len(self.pool)]
            if name_key(to) in {name_key(p) for p in files}:
                return
            self._make(
                i,
                "move",
                {"from": path, "to": to, "hash": f.ident},
                skew,
                birth=birth,
                token=mine,
                to=to,
            )
        elif kind == "trash":
            self._make(i, "trash", song, skew, birth=birth, token=mine)
        elif kind == "outside":
            sha = digest(f"{f.sha256} outside {value if self.unique_outside else c % 3}")
            self.reg[sha] = f.hash
            self.outsides[sha].append((LOGS[i], self.seen(i).get(LOGS[i], 0) + 1))
            self._make(
                i,
                "outside",
                song | {"sha256": sha, "nonsound": digest(str(c % 3))},
                skew,
                birth=birth,
                token=mine,
                sha=sha,
            )
        elif kind == "replace":
            if self.unique_audio:
                self.fresh += 1
                new = content(self.fresh, 0, token)
            else:
                new = content(3 + c % 3, b % 2, token)
            self.reg[new.sha256] = new.hash
            self.birth[token], self.pred[token] = birth, mine
            self.replacer[token] = (LOGS[i], self.seen(i).get(LOGS[i], 0) + 1)
            self._make(
                i,
                "replace",
                song
                | {
                    "new": {
                        "sha256": new.sha256,
                        "size": new.size,
                        "hash": new.hash,
                        "added": logs.iso(token),
                    }
                },
                skew,
                birth=birth,
                token=mine,
                new=token,
            )

    # ----- checks, from outcomes alone
    def observe(self, out, held):
        """Two identical adds at one name found one file (the rule): a token gone while a file of
        the same bytes put at the same name is there. Their births are one from then on."""
        there = {f.added for f in out.library.files.values()} | {
            f.added for f in out.trashed if not (f.by and f.by.kind == "file")
        }  # a merged-away file is reported in the trash by its file entry (finding 10)
        for (_key, _sha), births in self.adds.items():
            tokens = {
                t: b
                for t, b in self.birth.items()
                if b in births and t not in self.pred and (b[0] == "base" or b[1] in held)
            }
            if any(t not in there for t in tokens) and any(t in there for t in tokens):
                first = next(b for t, b in tokens.items() if t in there)
                for t, b in tokens.items():
                    if t not in there:
                        self.union(first, b)
                        self.mergedaway.add(t)

    def check_step(self, i, old, new):
        self.observe(new, self.sets[i])
        live = {f.added for f in new.library.files.values()}
        trash = {f.added for f in new.trashed}
        for p, f in old.library.files.items():
            t = f.added
            if t in live or t in trash or t in self.mergedaway:
                continue
            self.say(
                "LOST-FILE",
                f"copy {i}: the file at {p} (token {t}, sha {f.sha256[:6]}) left the folder and "
                "is not in the trash",
            )

    def check_view(self, i, out):
        self.checking = (i, out)
        held = self.sets[i]

        def before(x, y):
            return x != y and (
                (held[y].seen or {}).get(x[0], 0) >= x[1] or (x[0] == y[0] and x[1] < y[1])
            )

        def latest(r):
            return (held[r].time, r[0], r[1])

        passed = collections.defaultdict(list)
        for p in out.passed:
            passed[p.ref].append(p.why)
        listed = collections.defaultdict(set)  # field -> refs in a listing's rows
        tokens = collections.Counter(f.added for f in out.library.files.values())
        for t, k in tokens.items():
            if k > 1:
                self.say("DUP-TOKEN", f"copy {i}: token {t} on {k} files")
        at = {p: f for p, f in out.library.files.items()}
        for c in out.conflicts:
            for it in c.items:
                listed[c.field].add(it.ref)
            if c.song is None or c.field == "files" or c.trashed:
                continue
            f = at.get(c.song[0])
            if f is None:
                self.say(
                    "LISTING-NO-SONG",
                    f"copy {i}: a {c.field} listing names {c.song[0]}, where no file is",
                )
                continue
            b = self.birth_of(f.added)
            for it in c.items:
                m = self.made.get(it.ref)
                if (
                    m
                    and m.get("birth") is not None
                    and m["kind"] != "file"
                    and self.find(m["birth"]) != b
                ):
                    self.say(
                        "WRONG-SONG",
                        f"copy {i}: {c.field} listing on {c.song[0]} ({b}) holds {m['kind']} "
                        f"{it.ref[0][:8]}/{it.ref[1]} made on {m['birth']}",
                    )
        live = collections.defaultdict(list)  # birth -> [(path, file)]
        for p, f in out.library.files.items():
            b = self.birth_of(f.added)
            live[b].append((p, f))
            if self.reg.get(f.sha256, f.hash) != f.hash:
                self.say("IMPOSSIBLE", f"copy {i}: {p} whole {f.sha256[:6]} audio {f.hash[:6]}")
        gone = collections.defaultdict(list)
        for f in out.trashed:
            gone[self.birth_of(f.added)].append(f)
        for where, group in (("folder", live), ("trash", gone)):
            for b, fs in group.items():
                for x in fs:
                    f = x[1] if where == "folder" else x
                    name = x[0] if where == "folder" else f.path
                    for k in FIELDS:
                        ref = self.owner.get(f.fields.get(k))
                        if (
                            ref is not None
                            and ref in held
                            and self.find(self.made[ref]["birth"]) != b
                        ):
                            self.say(
                                "WRONG-SONG",
                                f"copy {i}: {self.made[ref]['kind']} {ref[0][:8]}/{ref[1]} ({k}) "
                                f"made on {self.made[ref]['birth']} is on {name} in the {where}, "
                                f"a file of {b}",
                            )
                    refs = [r for r in self.outsides.get(f.sha256, ()) if r in held]
                    if refs and all(self.find(self.made[r]["birth"]) != b for r in refs):
                        r = refs[0]
                        self.say(
                            "WRONG-SONG",
                            f"copy {i}: outside {r[0][:8]}/{r[1]} made on {self.made[r]['birth']} "
                            f"is the bytes of {name} in the {where}, a file of {b}",
                        )
        # identical adds at one name found one file here: the token gone stands for the one there
        there = {f.added for f in out.library.files.values()} | {
            f.added for f in out.trashed if not (f.by and f.by.kind == "file")
        }
        one = {}
        for (_key, _sha), births in self.adds.items():
            tokens = [
                t
                for t, b in self.birth.items()
                if b in births and t not in self.pred and (b[0] == "base" or b[1] in held)
            ]
            here = [t for t in tokens if t in there]
            if len(here) == 1:
                one.update({t: here[0] for t in tokens if t != here[0]})
        by = collections.defaultdict(list)  # birth -> refs
        on = collections.defaultdict(list)  # token -> refs made on that very file
        children = collections.defaultdict(list)  # token -> the tokens replacements of it made
        for ref in held:
            m = self.made[ref]
            if ref in passed:
                cls = (
                    "PASSED:"
                    + m["kind"]
                    + ("" if any(ref in v for v in listed.values()) else " UNLISTED")
                )
                self.say(
                    cls, f"copy {i}: {m['kind']} {ref[0][:8]}/{ref[1]} passed by ({passed[ref][0]})"
                )
                continue
            if m["kind"] != "file":
                by[self.find(m["birth"])].append(ref)
                on[one.get(m["token"], m["token"])].append(ref)
            if m["kind"] == "replace":
                children[m["token"]].append(m["new"])
        live_tokens = {f.added: p for p, f in out.library.files.items()}
        trash_tokens = {f.added for f in out.trashed}

        def line(t):  # the file and the files it replaced, back to the first
            out_ = [t]
            while out_[-1] in self.pred:
                out_.append(self.pred[out_[-1]])
            return out_

        def forked(t):  # a split somewhere in its line: two files of one song
            anc = line(t)
            return any(len(children[u]) > 1 for u in anc) or any(u in live_tokens for u in anc[1:])

        def clean(t):  # a song's one file now, no split in its line
            return not children[t] and not forked(t)

        def kindof(r):
            return self.made[r]["kind"]

        KEEP = ("tags", "rating", "move", "replace", "outside")
        for t in set(live_tokens) | trash_tokens:
            if t not in self.birth:
                self.say("UNKNOWN-FILE", f"copy {i}: a file with token {t} no base or entry made")
                continue
            b = self.birth_of(t)
            if not clean(t):
                continue
            anc = line(t)
            refs = list(on[t])
            for k in range(
                1, len(anc)
            ):  # a change on a file since replaced, made before seeing that
                made_child = self.replacer.get(anc[k - 1])
                refs += [
                    r
                    for r in on[anc[k]]
                    if made_child is None or r == made_child or not before(made_child, r)
                ]
            keeps = [r for r in refs if kindof(r) in KEEP]
            trashes = [r for r in refs if kindof(r) == "trash"]
            want = any(all(before(k, x) for k in keeps) for x in trashes)
            if t in live_tokens and want:
                self.say(
                    "TRASH-RULE",
                    f"copy {i}: {live_tokens[t]} ({b}) should be trashed (a trash after every "
                    "keeping change)",
                )
            if t not in live_tokens and not want and t not in self.mergedaway:
                self.say(
                    "TRASH-RULE",
                    f"copy {i}: a file of {b} (token {t}) is in the trash; no trash came after "
                    "every keeping change",
                )
            if t not in live_tokens:
                continue
            path, f = live_tokens[t], at[live_tokens[t]]
            beaten = [
                x for x in trashes if any(not before(k, x) and not before(x, k) for k in keeps)
            ]
            for x in beaten:
                if x not in listed["trash"]:
                    self.say(
                        "TRASH-UNLISTED",
                        f"copy {i}: {path} ({b}) kept over trash {x[0][:8]}/{x[1]} made apart, no "
                        "trash listing",
                    )
            for name in FIELDS:
                sets = [r for r in refs if self.made[r].get("field") == name]
                if not sets:
                    continue
                frontier = [r for r in sets if not any(before(r, r2) for r2 in sets)]
                win = max(frontier, key=latest)
                if f.fields.get(name) != self.made[win]["value"]:
                    self.say(
                        "FIELD-RULE",
                        f"copy {i}: {path} ({b}) {name} should be {self.made[win]['value']} "
                        f"({win[0][:8]}/{win[1]}), is {f.fields.get(name)}",
                    )
                for r in frontier:
                    if r != win and r not in listed[name]:
                        self.say(
                            "NOT-LISTED",
                            f"copy {i}: {path} ({b}) {name} lost {self.made[r]['value']} "
                            f"({r[0][:8]}/{r[1]}) with no listing",
                        )
            moves = [r for r in refs if kindof(r) == "move"]
            plain = SUFFIX.sub("", path)
            if moves:
                frontier = [r for r in moves if not any(before(r, r2) for r2 in moves)]
                win = max(frontier, key=latest)
                if name_key(plain) != name_key(self.made[win]["to"]):
                    self.say(
                        "PLACE-RULE",
                        f"copy {i}: {b} should be at {self.made[win]['to']} "
                        f"({win[0][:8]}/{win[1]}), is at {path}",
                    )
                for r in frontier:
                    if (
                        r != win
                        and self.made[r]["to"] != self.made[win]["to"]
                        and r not in listed["place"]
                    ):
                        self.say(
                            "NOT-LISTED",
                            f"copy {i}: {b} place lost {self.made[r]['to']} with no listing",
                        )
            elif not any(
                name_key(self.home[x]) == name_key(plain) for x in self.home if self.find(x) == b
            ):
                self.say("PLACE-RULE", f"copy {i}: {b} was never moved, is at {path}")
        # songs split in two by changes made apart: the rules a song at a time, leniently
        for b, refs in by.items():
            tokens = [
                t
                for t in set(live_tokens) | trash_tokens
                if t in self.birth and self.birth_of(t) == b
            ]
            if not any(forked(t) or (children[t] and t in live_tokens) for t in tokens):
                continue
            mine = [at[live_tokens[t]] for t in tokens if t in live_tokens]
            keeps = [r for r in refs if kindof(r) in KEEP]
            trashes = [r for r in refs if kindof(r) == "trash"]
            for t in tokens:  # each file of a split song: trashed only by a trash made on it, after
                # every keeping change made on it (or replaced, an outside change's loser)
                if t in live_tokens or children[t]:
                    continue
                own_keeps = [r for r in on[t] if kindof(r) in KEEP] + (
                    [self.replacer[t]] if t in self.replacer else []
                )
                if not any(
                    all(before(k, x) or k == x for k in own_keeps)
                    for x in on[t]
                    if kindof(x) == "trash"
                ):
                    self.say(
                        "TRASH-RULE",
                        f"copy {i}: split {b}: its file (token {t}) is in the trash; no trash "
                        "made on it came after every keeping change made on it",
                    )
            for x in trashes:
                if (
                    mine
                    and any(not before(k, x) and not before(x, k) for k in keeps)
                    and x not in listed["trash"]
                ):
                    self.say(
                        "SPLIT-TRASH-UNLISTED",
                        f"copy {i}: split {b}: kept over trash {x[0][:8]}/{x[1]} made apart from "
                        "a change, no trash listing",
                    )
            for name in FIELDS:
                sets = [r for r in refs if self.made[r].get("field") == name]
                frontier = [r for r in sets if not any(before(r, r2) for r2 in sets)]
                held_values = {f.fields.get(name) for f in mine} | {
                    f.fields.get(name) for f in out.trashed if self.birth_of(f.added) == b
                }
                for r in frontier:
                    if self.made[r]["value"] not in held_values and r not in listed[name]:
                        self.say(
                            "SPLIT-NOT-LISTED",
                            f"copy {i}: split {b} {name}: {self.made[r]['value']} "
                            f"({r[0][:8]}/{r[1]}) is on no file of it (folder or trash) and in no "
                            "listing",
                        )
        # a file in the trash that no rule sent there
        replaced = {self.made[r]["token"] for r in held if self.made[r]["kind"] == "replace"}
        for f in out.trashed:
            b = self.birth_of(f.added)
            trashes = [r for r in by.get(b, ()) if self.made[r]["kind"] == "trash"]
            if (
                not trashes
                and f.added not in replaced
                and f.added not in live_tokens
                and f.added not in self.mergedaway
            ):
                self.say(
                    "WRONG-TRASH",
                    f"copy {i}: {f.path} (token {f.added}, {b}) is in the trash; no trash or "
                    "replace was made on it",
                )

    def converge(self):
        every = {}
        for s in self.sets:
            every.update(s)
        for i in range(len(LOGS)):
            if set(every) - set(self.sets[i]):
                self.sets[i].update(every)
                self.trail.append(f"copy {i} takes every entry")
                self._view(i)
        outs = self.views
        if not all(o == outs[0] for o in outs):
            self.say("DIVERGED", "copies holding the same entries differ")
        es = list(every.values())
        random.Random(len(es)).shuffle(es)
        again = self.land(self.base, es + es[:3])
        if again != outs[0]:
            self.say("DIVERGED", "the same entries shuffled (three twice) land otherwise")
        if listings.worked_out(again.conflicts) != listings.worked_out(outs[0].conflicts):
            self.say("DIVERGED", "listings differ")
        return every


def run(seed, kinds, n=30, **kw):
    rng = random.Random(seed)
    w = Strict(kinds, **kw)
    try:
        for _ in range(n):
            w.op(
                rng.randrange(3),
                rng.randrange(100),
                rng.randrange(100),
                rng.randrange(100),
                rng.randrange(100),
                rng.choice((0, 0, -15, 15, 40)),
            )
        w.converge()
    except Exception as ex:
        import traceback

        w.problems.append(("RAISED", f"{type(ex).__name__}: {ex} {traceback.format_exc(limit=-3)}"))
    return w


KINDSETS = {
    "no replace/outside": ("edit", "rate", "move", "trash", "add", "sync", "sync", "move", "edit"),
    "all kinds": (
        "edit",
        "rate",
        "move",
        "trash",
        "add",
        "sync",
        "sync",
        "move",
        "outside",
        "replace",
    ),
    "edit outside replace sync": ("edit", "outside", "replace", "sync", "sync"),
}


def sweep(label, kinds, runs, show=2, **kw):
    count, first = collections.Counter(), {}
    for seed in range(runs):
        w = run(seed, kinds, **kw)
        for cls in {p[0] for p in w.problems}:
            count[cls] += 1
            if cls not in first or len(w.trail) < len(first[cls][1].trail):
                first[cls] = (seed, w)
    print(
        f"=== {label} {kw or ''}: {runs} runs of 30 steps; runs with each problem: "
        f"{dict(sorted(count.items()))}"
    )
    for cls, (seed, w) in sorted(first.items()):
        print(f"  -- {cls}: {count[cls]} runs; shortest at seed {seed} ({len(w.trail)} steps)")
        for p in [p for p in w.problems if p[0] == cls][:show]:
            print("      ", p[1][:400])
    return count, first
