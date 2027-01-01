"""The workout clock: the time ridden, with or without a workout. Cadence and time in; no Bluetooth or screen here."""

PEDALLING_RPM = 20
STOP_AFTER_S = 3.0  # without pedalling, the clock stops this long after the last pedal stroke


class RideClock:
    """Starts on the first pedal stroke, stops when the rider stops pedalling, and is paused and resumed with space."""

    def __init__(self) -> None:
        self._elapsed_s = 0.0
        self._since: float | None = None  # when the clock last started running; None while it is stopped
        self._pedalled_at = 0.0  # the clock runs until STOP_AFTER_S after this
        self._held = False  # paused with space, and the rider has not stopped pedalling since: only space resumes it

    def record(self, at: float, cadence_rpm: float | None, cadence_age_s: float = 0.0) -> None:
        """The cadence on screen, and how long ago the crank last turned."""
        if self._since is not None and self.stopped(at):
            self._stop(at)
        if cadence_rpm is not None and cadence_rpm >= PEDALLING_RPM and cadence_age_s < STOP_AFTER_S:
            self._pedalled_at = max(self._pedalled_at, at - cadence_age_s)
            if self._since is None and not self._held:
                self._since = at
        elif at >= self._pedalled_at + STOP_AFTER_S:
            self._held = False

    def toggle(self, at: float) -> None:
        """Space: pauses the clock, or resumes it, even without pedalling (until it stops by itself again)."""
        resume = self.stopped(at)
        self._stop(at)
        self._held = not resume
        if resume:
            self._since = self._pedalled_at = at

    def elapsed_s(self, at: float) -> float:
        """The time ridden."""
        if self._since is None:
            return self._elapsed_s
        return self._elapsed_s + max(0.0, min(at, self._pedalled_at + STOP_AFTER_S) - self._since)

    def stopped(self, at: float) -> bool:
        """Which it also is before the first pedal stroke."""
        return self._since is None or at >= self._pedalled_at + STOP_AFTER_S

    def pedalling_starts_it(self, at: float) -> bool:
        """Whether a stopped clock goes on by pedalling, rather than only with space.

        After a pause, the rider has to stop first: or going on pedalling would undo it at once."""
        return self.stopped(at) and not self._held

    def _stop(self, at: float) -> None:
        self._elapsed_s = self.elapsed_s(at)
        self._since = None
