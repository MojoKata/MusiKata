"""Walking a window's Qt Quick items from a test, never into a popup's (docs/process/testing.md,
"What tier 1 covers").

A QtQuick.Controls popup (a `Menu`, `ToolTip` or `Dialog`) is drawn in the window's
`QQuickOverlay`, a child of its content item. A test that reads a popup's items from Python makes
a later test crash about half the time (slice 8.5), and a helper that walks the whole tree reaches
them without meaning to (slice 9.5's `find()`). So every walk passes by the overlay and all under
it; a test checks what a popup shows through the bridge or model that fills it.

What a popup's items are (their order, what each shows and what it calls) is read from its QML
source instead (`qml`, `qml_item`), and the test acts through the slot the item calls.
"""

import os
import re

QML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "musikata", "qml")


def walk(item):
    """`item` and every item under it, depth first in their order, never a `QQuickOverlay` or
    anything under one."""
    if item.inherits("QQuickOverlay"):
        return
    yield item
    for child in item.childItems():
        yield from walk(child)


def named(item, name, visible=False):
    """The items named `name` at or under `item`, in walk order; only those shown when
    `visible`."""
    return [i for i in walk(item) if i.objectName() == name and (not visible or i.isVisible())]


def one(item, name):
    """The one item named `name` at or under `item`: the one shown, when several are (a view's
    parts kept while hidden)."""
    found = named(item, name)
    picked = [i for i in found if i.isVisible()] or found
    assert len(picked) == 1, (name, found)
    return picked[0]


def qml(file):
    """The text of src/musikata/qml/`file`, where a popup's items are read."""
    with open(os.path.join(QML, file), encoding="utf-8") as f:
        return f.read()


def qml_item(text, name):
    """The part of QML `text` from the item whose objectName is the string `name` (or starts
    with it: `"addTo-" + name`) to the next objectName: its bindings, as each item names itself
    first."""
    start = text.index(f'objectName: "{name}"')
    end = text.find("objectName:", start + 1)
    return text[start : end if end >= 0 else len(text)]


class Obj:
    """An object declared in a QML file: its type (`Rectangle`, `Btn`), the line it starts on,
    the component it is the root of (`component Button: Item`, ""), its parent and children, and
    its own text: its bindings, with its children's text left out."""

    def __init__(self, kind, line, component, parent):
        self.type, self.line, self.component, self.parent = kind, line, component, parent
        self.children = []
        self.own = ""

    def bound(self, name):
        """Whether it binds `name` (`label`, `ToolTip.text`), on a line of its own or after a ;."""
        return re.search(rf"(?:^|[;{{])\s*{re.escape(name)}\s*:", self.own, re.M) is not None


def _blanked(text):
    """`text` with its comments blanked and the braces in its strings too, its length and lines
    kept: what is left of a brace is the QML's own."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith("//", i) or text.startswith("/*", i):
            end = text.find("\n" if text[i + 1] == "/" else "*/", i + 2)
            end = n if end < 0 else end + (0 if text[i + 1] == "/" else 2)
            out.append(re.sub(r"[^\n]", " ", text[i:end]))
            i = end
        elif text[i] in "\"'`":
            end = i + 1
            while end < n and text[end] != text[i]:
                end += 2 if text[end] == "\\" else 1
            out.append(text[i : end + 1].replace("{", " ").replace("}", " "))
            i = end + 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


_DECLARED = re.compile(r"(?:^|[\s:;{])([A-Z]\w*(?:\.[A-Z]\w*)*)\s*$")
_COMPONENT = re.compile(r"\bcomponent\s+(\w+)\s*:\s*$")


def objects(text):
    """Every object declared in QML `text`, depth first in their order: a `{` after a type's
    name opens one, any other `{` a block of JavaScript, whose braces are skipped."""
    blank = _blanked(text)
    found, stack, starts = [], [], []
    for m in re.finditer(r"[{}]", blank):
        at = m.start()
        if blank[at] == "}":
            closed, start = stack.pop(), starts.pop()
            if isinstance(closed, Obj):
                closed.own += blank[start:at]
                if stack:  # its parent's own text goes on after it
                    starts[-1] = at + 1
            continue
        line_start = blank.rfind("\n", 0, at) + 1
        declared = _DECLARED.search(blank[line_start:at])
        parent = stack[-1] if stack else None
        if declared is None or (parent is not None and not isinstance(parent, Obj)):
            stack.append("js")
            starts.append(at + 1)
            continue
        before = blank[line_start : line_start + declared.start(1)]
        component = _COMPONENT.search(before)
        obj = Obj(declared.group(1), blank.count("\n", 0, at) + 1,
                  component.group(1) if component else "", parent)  # fmt: skip
        if parent is not None:
            parent.children.append(obj)
            parent.own += blank[starts[-1] : line_start + declared.start(1)]
        found.append(obj)
        stack.append(obj)
        starts.append(at + 1)
    return found
