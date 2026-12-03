"""The mechanical checks of the requirements and the architecture (docs/process/README.md, "The
documents' rules").

    python3 scripts/doccheck.py [--quiet]

Reads docs/requirements/ and docs/architecture/, the other documents and the code's comments, and
reports:

1. ids cited that name nothing: a requirement item (R17.4) or an architecture item (A3.4) that no
   file numbers;
2. a question, gap or other issue (`[Q#n]`, `[G#n]`, `[#n]`) whose link isn't that issue, and a
   placeholder for an issue not made yet (`[G#?name]`);
3. each index's sections against the files: the requirements' table of sections, the architecture's
   `# N. Title` headings; and names that sort by id, zero-padded among their siblings (R01 to R19);
4. a section file past 500 lines, or an id numbered twice;
5. a key written as one of Apple's symbols (⌘ ⌥ ⇧ ⌃ ⌫ ⌦ ⏎ ↩ ⎋ ⇥) in any Markdown file, the records
   included: keys are written in words (Cmd+Q, not ⌘Q);
6. words and dates a statement doesn't carry, for a reader to judge: some are fine in context
   ("now" in "now playing" isn't one).

Exits 1 if any of 1 to 5 found something; 6 never fails. tests/test_doccheck.py runs it in tier 1.
--quiet prints only the problems. docs/reviews/ and docs/releases/ are records of their day, so
what they cite isn't checked.
"""

import os
import re
import subprocess
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
MAX_LINES = 500
ISSUES = "https://github.com/MojoKata/MusiKata/issues/"
KINDS = ("", "G", "Q")
BOOKS = {"R": "docs/requirements", "A": "docs/architecture"}
# what cites ids: the documents (but the records), and the code's comments and strings
DOC_SKIP = ("docs/reviews/", "docs/releases/")
CODE_DIRS = ("src", "scripts", "tests", "packaging", "docs/mockups/src", ".github")
CODE_SKIP = ("tests/data/", "packaging/licenses/")

# An item's own number starts its line or its heading: "R17.4. **Online lyrics.**",
# "# R17.4. Online lyrics".
DEFINED = re.compile(r"^(?:#+ )?([RA]\d+(?:\.\d+)*)\. ", re.M)
# A citation. R3-21 (a review finding) is not an item, nor are the mockups' screen names (A01 has no
# dot): an A id is checked once it is dotted. An id is never zero-padded, so R01 is a file's name,
# not a citation (rule 6).
CITED = re.compile(r"(?<![\w.\-/#$])(R[1-9]\d*(?:\.\d+)*|A[1-9]\d*(?:\.\d+)+)(?![\w\-]|\.\d)")
ISSUE = re.compile(r"\[([A-Z]*)#(\d+)\](\(([^)\s]*)\))?")
PLACEHOLDER = re.compile(r"\[([A-Z]*)#\?([\w-]+)\]")
SECTION_HEAD = re.compile(r"^# (\d+)\. (.+?)\s*$", re.M)
# The requirements' index is a table: "| **R3** | [Tags from paths](R03-tags-from-paths.md) | … |".
TABLE_ROW = re.compile(r"^\| \*\*([RA])(\d+)\*\* \| \[([^\]]+)\]\(([^)\s]+)\)", re.M)
LINK = re.compile(r"\]\(([^)\s]+)\)")
# Apple's key symbols, which a document writes in words; the arrows are the keys' own names.
GLYPH = re.compile("[⌘⌥⇧⌃⌫⌦⏎↩⎋⇥]")
CHANGELOG = re.compile(
    r"\b(now(?![- ]playing)|no longer|revised|proposed|approved|previously|formerly|used to|"
    r"not yet|for now|"
    r"(?:19|20)\d\d-\d\d-\d\d|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* "
    r"(?:\d{1,2}, )?(?:19|20)\d\d)\b",
    re.IGNORECASE,
)


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _prose(text):
    """The text outside code fences, line numbers kept."""
    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            out.append("")
        else:
            out.append("" if fenced else line)
    return "\n".join(out)


def book_files(prefix):
    """{relative path} of a book's section and item files: RN-name.md, RN-name/README.md,
    RN-name/RN.K-name.md."""
    top = BOOKS[prefix]
    out = []
    if not os.path.isdir(os.path.join(ROOT, top)):
        return out
    for name in sorted(os.listdir(os.path.join(ROOT, top))):
        path = f"{top}/{name}"
        if not name.startswith(prefix) or not re.match(rf"{prefix}\d+-", name):
            continue
        if os.path.isdir(os.path.join(ROOT, path)):
            out += [
                f"{path}/{n}"
                for n in sorted(os.listdir(os.path.join(ROOT, path)))
                if n.endswith(".md")
            ]
        elif name.endswith(".md"):
            out.append(path)
    return out


def defined_ids():
    """{id: [(file, "heading" or "item")]} over both books: where each id is numbered."""
    ids = {}
    for prefix in BOOKS:
        for rel in book_files(prefix):
            for m in DEFINED.finditer(_prose(_read(rel))):
                ids.setdefault(m.group(1), []).append(
                    (rel, "heading" if m.group(0).startswith("#") else "item")
                )
    return ids


def issue_link_problems(line):
    """An issue cited as `[Q#n]`, `[G#n]` or `[#n]` links to that same issue."""
    found = []
    for m in ISSUE.finditer(line):
        cited, target = f"[{m.group(1)}#{m.group(2)}]", m.group(4)
        if m.group(1) not in KINDS:
            found.append(f"{cited}: the prefix is Q, G or none")
        if target is None:
            found.append(f"{cited} links to no issue")
        elif target != f"{ISSUES}{m.group(2)}":
            found.append(f"{cited} links to {target}, not issue {m.group(2)}")
    for m in PLACEHOLDER.finditer(line):
        found.append(f"{m.group(0)} waits for its issue to be made")
    return found


def _git_files():
    try:
        out = subprocess.run(
            ["git", "-C", ROOT, "ls-files", "-co", "--exclude-standard"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        out = []
        for top, dirs, files in os.walk(ROOT):
            dirs[:] = [
                d for d in dirs if not d.startswith(".") and d not in ("build", "node_modules")
            ]
            out += [os.path.relpath(os.path.join(top, f), ROOT).replace(os.sep, "/") for f in files]
    return [f for f in out if os.path.isfile(os.path.join(ROOT, f))]


def documents():
    return [
        f
        for f in _git_files()
        if f.endswith(".md")
        and not f.startswith(DOC_SKIP)
        and not f.startswith(("agents/", "coworker/"))
    ]


def markdown_files():
    """Every Markdown file of the repository's own, the records included."""
    return [f for f in _git_files() if f.endswith(".md")]


def code_files():
    return [
        f
        for f in _git_files()
        if f.startswith(CODE_DIRS)
        and not f.startswith(CODE_SKIP)
        and not f.endswith((".png", ".svg", ".ico", ".ttf", ".woff2", ".gz", ".zip"))
    ]


def citation_problems(rel, text, ids):
    found = []
    md = rel.endswith(".md")
    for n, line in enumerate((_prose(text) if md else text).split("\n"), 1):
        for m in CITED.finditer(line):
            if m.group(1) not in ids:
                found.append(f"{rel}:{n}: {m.group(1)} is numbered by no section")
        if md:
            found += [f"{rel}:{n}: {p}" for p in issue_link_problems(re.sub(r"`[^`]*`", "", line))]
    return found


def index_problems(prefix):
    """The book's README: a row of its table (`| **R3** | [Title](file) |`) or a `# N. Title`
    heading per section, linking its file, under the file's own title."""
    top = BOOKS[prefix]
    readme = f"{top}/README.md"
    if not os.path.exists(os.path.join(ROOT, readme)):
        return [f"{readme} is missing"] if book_files(prefix) else []
    text = _prose(_read(readme))
    found, listed = [], {}
    for row in TABLE_ROW.finditer(text):
        if row.group(1) == prefix:
            listed[str(int(row.group(2)))] = (row.group(3), row.group(4))
    heads = list(SECTION_HEAD.finditer(text))
    for i, h in enumerate(heads):
        body = text[h.end() : heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        links = [link for link in LINK.findall(body) if re.match(rf"{prefix}0*{h.group(1)}-", link)]
        if not links:
            found.append(
                f"{readme}: # {h.group(1)}. {h.group(2)} links no {prefix}{h.group(1)} file"
            )
            continue
        listed[h.group(1)] = (h.group(2), links[0])
    sections = {}
    for rel in book_files(prefix):
        part = rel[len(top) + 1 :]
        if "/" in part and not part.endswith("/README.md"):
            continue
        m = re.match(rf"{prefix}(\d+)-", part)
        sections[str(int(m.group(1)))] = part
    for num, part in sorted(sections.items(), key=lambda kv: int(kv[0])):
        if num not in listed:
            found.append(f"{readme}: section {prefix}{num} ({part}) has no heading")
            continue
        title, link = listed[num]
        if link != part:
            found.append(f"{readme}: # {num}. links {link}, not {part}")
        own = re.match(rf"# {prefix}{num}\. (.+)", _read(f"{top}/{part}"))
        if not own or own.group(1).strip() != title:
            found.append(f"{readme}: # {num}. {title} isn't {part}'s own title")
    for num in sorted(set(listed) - set(sections), key=int):
        found.append(f"{readme}: # {num}. links {listed[num][1]}, which is not there")
    return found


def glyph_problems(rel, text):
    """Each line of `text` that writes a key as one of Apple's symbols, by file and line."""
    return [
        f"{rel}:{n}: {''.join(dict.fromkeys(GLYPH.findall(line)))}: write the key in words "
        "(Cmd, Alt, Shift, Ctrl, Delete)"
        for n, line in enumerate(text.splitlines(), 1)
        if GLYPH.search(line)
    ]


def split_problems(prefix):
    """A split section's items: each in RN.K-name.md, holding item RN.K; the README's table lists
    each."""
    found = []
    top = BOOKS[prefix]
    for rel in book_files(prefix):
        parts = rel[len(top) + 1 :].split("/")
        if len(parts) != 2 or parts[1] == "README.md":
            continue
        m = re.match(rf"{prefix}(\d+)\.(\d+)-[\w-]+\.md$", parts[1])
        if not m:
            found.append(f"{rel}: an item file is named by its id ({prefix}N.K-name.md)")
            continue
        ident = f"{prefix}{int(m.group(1))}.{int(m.group(2))}"
        if not re.search(rf"^(?:# )?{re.escape(ident)}\. ", _read(rel), re.M):
            found.append(f"{rel}: doesn't number {ident}")
        if f"]({parts[1]})" not in _read(f"{top}/{parts[0]}/README.md"):
            found.append(f"{top}/{parts[0]}/README.md: its table doesn't list {parts[1]}")
    return found


# a name's numbers: "R03-tags.md" (3,), "R03.04-name.md" (3, 4)
NAME_NUMBERS = re.compile(r"^[RA](\d+)(?:\.(\d+))?-")


def padding_problems(prefix):
    """Names that sort by id (docs/requirements/README.md, rule 6): among siblings, each number in a
    name is zero-padded to the width of the largest, so R01 to R19, and never R1 beside R19."""
    found = []
    top = BOOKS[prefix]
    folders = {}
    for rel in book_files(prefix):
        part = rel[len(top) + 1 :]
        head, _, tail = part.partition("/")
        folders.setdefault(top, set()).add(head)
        if tail and tail != "README.md":
            folders.setdefault(f"{top}/{head}", set()).add(tail)
    for folder, names in sorted(folders.items()):
        level = 0 if folder == top else 1
        numbered = []
        for name in sorted(names):
            m = NAME_NUMBERS.match(name)
            if m and m.group(level + 1):
                numbered.append((name, m.group(level + 1)))
        if not numbered:
            continue
        width = max(len(str(int(n))) for _, n in numbered)
        for name, n in numbered:
            if len(n) != width:
                padded = str(int(n)).zfill(width)
                found.append(
                    f"{folder}/{name}: its number is padded to {width} digits ({padded}), as its "
                    "siblings' widest is (docs/requirements/README.md, rule 6)"
                )
    return found


def problems():
    found = []
    ids = defined_ids()
    for ident, where in sorted(ids.items()):
        for kind in ("heading", "item"):
            places = [rel for rel, k in where if k == kind]
            if len(places) > 1:
                found.append(f"{ident} is numbered more than once ({kind}): {', '.join(places)}")
    for rel in documents():
        found += citation_problems(rel, _read(rel), ids)
    for rel in markdown_files():
        found += glyph_problems(rel, _read(rel))
    for rel in code_files():
        try:
            text = _read(rel)
        except UnicodeDecodeError:
            continue
        found += citation_problems(rel, text, ids)
    for prefix in BOOKS:
        found += index_problems(prefix) + split_problems(prefix) + padding_problems(prefix)
        for rel in book_files(prefix):
            n = len(_read(rel).splitlines())
            if n > MAX_LINES:
                found.append(
                    f"{rel}: {n} lines, past {MAX_LINES}: split it "
                    "(docs/requirements/README.md, rule 2)"
                )
    return found


def warnings():
    out = []
    for prefix in BOOKS:
        for rel in book_files(prefix):
            for n, line in enumerate(_prose(_read(rel)).split("\n"), 1):
                prose = re.sub(r"`[^`]*`|\*\*[^*]*\*\*|\*[^*]*\*", " ", line)
                for m in CHANGELOG.finditer(prose):
                    out.append(f'{rel}:{n}: "{m.group(0)}": {line.strip()[:90]}')
    return out


def main(argv):
    found = problems()
    if "--quiet" in argv:
        print("\n".join(f"   {p}" for p in found))
        return 1 if found else 0
    for title, rows in (("Problems", found), ("To read (words and dates)", warnings())):
        print(f"## {title}: {len(rows)}\n")
        print("\n".join(f"- {r}" for r in rows) or "- none")
        print()
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
