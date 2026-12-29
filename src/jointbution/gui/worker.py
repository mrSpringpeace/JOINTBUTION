"""PySide6 thread adapter for one frozen analysis job.

The worker calls the common dispatcher. It does not mutate the request and
does not implement fastener-force equations.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal, Slot

from jointbution.core.errors import DomainError
from jointbution.gui.presenter import GuiAnalysisJob, solve_gui_job


class R0SolveWorker(QObject):
    """Solves every load set on the thread this object is moved to.

    One failed set does not fail the run. The run fails when no set has a
    result, because then there is nothing to show.
    """

    finished = Signal(object, object)
    failed = Signal(object, str, str)

    def __init__(
        self,
        job: GuiAnalysisJob,
        *,
        gate: threading.Event | None = None,
    ) -> None:
        super().__init__()
        self._job = job
        self._gate = gate
        self.thread_ident: int | None = None

    @property
    def job(self) -> GuiAnalysisJob:
        return self._job

    @Slot()
    def execute(self) -> None:
        self.thread_ident = threading.get_ident()
        if self._gate is not None:
            self._gate.wait()
        try:
            run = solve_gui_job(self._job)
        except DomainError as exc:
            self.failed.emit(self._job, exc.code, str(exc))
            return
        except Exception:
            self.failed.emit(self._job, "SOLVE_FAILED", "The analysis run failed.")
            return
        first = run.entries[0]
        if all(entry.bundle is None for entry in run.entries):
            self.failed.emit(
                self._job, first.error_code or "SOLVE_FAILED", first.error_message or ""
            )
            return
        self.finished.emit(self._job, run)
