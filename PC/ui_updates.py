"""Display-only updates. No transport, timeouts, leases or model changes."""


def set_state(widget, state):
    # Read the widget rather than a shadow cache: external changes stay visible.
    if str(widget.cget('state')) != state:
        widget.configure(state=state)


def update_text_lines(widget, text):
    """Replace changed lines only, preserving the viewer's scroll position."""
    previous = widget.get('1.0', 'end-1c')
    if previous == text:
        set_state(widget, 'disabled')
        return
    before, after = previous.splitlines(keepends=True), text.splitlines(keepends=True)
    first = 0
    while first < min(len(before), len(after)) and before[first] == after[first]:
        first += 1
    tail = 0
    while (tail < min(len(before), len(after)) - first and
           before[len(before)-1-tail] == after[len(after)-1-tail]):
        tail += 1
    old_end, new_end = len(before)-tail, len(after)-tail
    scroll = widget.yview()
    widget.configure(state='normal')
    try:
        # Keep common prefix/suffix. One contiguous edit avoids Tk's sentinel-newline
        # interactions between multiple reverse edits, including an unterminated last line.
        start = f'{first+1}.0'
        end = f'{old_end+1}.0' if tail else 'end-1c'
        if old_end > first:
            widget.delete(start, end)
        if new_end > first:
            widget.insert(start, ''.join(after[first:new_end]))
    finally:
        widget.configure(state='disabled')
        if scroll:
            widget.yview_moveto(scroll[0])
