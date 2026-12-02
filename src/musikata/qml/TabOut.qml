import QtQuick

// Put inside a box of several lines (a TextArea), Tab and Shift+Tab move the focus on to the next
// or previous control, as from every other box, and never type a tab there (R6.9, R18.2): the
// keyboard leaves it as it came in.
QtObject {
    id: out
    required property Item target    // the TextArea
    function next(event) {
        event.accepted = true
        out.target.nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason)
    }
    function previous(event) {
        event.accepted = true
        out.target.nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason)
    }
    Component.onCompleted: {
        out.target.Keys.tabPressed.connect(out.next)
        out.target.Keys.backtabPressed.connect(out.previous)
    }
}
