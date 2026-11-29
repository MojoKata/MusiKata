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
