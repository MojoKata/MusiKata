"""Walking a window's Qt Quick items from a test, never into a popup's (docs/process/testing.md,
"What tier 1 covers").

A QtQuick.Controls popup (a `Menu`, `ToolTip` or `Dialog`) is drawn in the window's
`QQuickOverlay`, a child of its content item. A test that reads a popup's items from Python makes
a later test crash about half the time (slice 8.5), and a helper that walks the whole tree reaches
them without meaning to (slice 9.5's `find()`). So every walk passes by the overlay and all under
it; a test checks what a popup shows through the bridge or model that fills it.

`popups=True` walks into the overlay too: the hazard, kept only for the tests that still click a
menu's or a dialog's items as a user would (each file's `find_in_popups`, and test_app_views's
`menu_item`), until they check through their bridges instead.
"""


def walk(item, popups=False):
    """`item` and every item under it, depth first in their order, never a `QQuickOverlay` or
    anything under one unless `popups`."""
    if not popups and item.inherits("QQuickOverlay"):
        return
    yield item
    for child in item.childItems():
        yield from walk(child, popups)


def named(item, name, visible=False, popups=False):
    """The items named `name` at or under `item`, in walk order; only those shown when
    `visible`."""
    return [
        i for i in walk(item, popups) if i.objectName() == name and (not visible or i.isVisible())
    ]


def one(item, name, popups=False):
    """The one item named `name` at or under `item`: the one shown, when several are (a view's
    parts kept while hidden)."""
    found = named(item, name, popups=popups)
    picked = [i for i in found if i.isVisible()] or found
    assert len(picked) == 1, (name, found)
    return picked[0]
