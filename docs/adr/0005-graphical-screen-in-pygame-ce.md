# 5. A graphical ride screen, drawn with pygame-ce

Date: 2026-12-29

## Status

Accepted.

## Context

The app's screen was a terminal one, built with Textual. Seen from the saddle, a terminal is limited: one text size
apart from the large digits, no smooth shapes, and coarse graphs. A prototype tried three graphical layouts on the real
ride, and the one built around a single gauge won.

## Decision

- **pygame-ce, not wxPython.** wxPython shows the system's own widgets, which is the rough look to avoid. With pygame-ce
  the screen looks the same everywhere. The cost is that every control, dialogs and lists included, is ours to draw.
- **It replaces the terminal screen** rather than standing beside it: two screens would double the work of every
  change, for one rider.
- **One asyncio loop runs the ride and draws.** No threads, so no locks; but Bluetooth waits while a frame is drawn. So
  a frame may take 10 ms at 1920x1080, what is slow to draw is kept from one frame to the next, and a frame that would
  look like the last is not drawn.
- **What the screen says is a pure function of the view**, tested thoroughly without a window. Where things go is
  checked by eye: there is no screenshot comparison. A few tests send real key and mouse events to a hidden window.
- **Dark only, one layout** that scales with the window, and bundled fonts (Barlow, under the OFL).

## Consequences

- The app needs a desktop: it no longer runs over SSH or on a bare console.
- There is no support for screen readers, which the system's widgets would have given.
- Screens much larger than 1920x1080 work, but may be less smooth. The first frame, and the first after a resize, are
  slower too.
- Anything slow added to the drawing delays the trainer's targets and samples, not just the picture.
