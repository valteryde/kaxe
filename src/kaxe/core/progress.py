"""Live progress for baking, decorating, and grids.

Terminals get a transient rich display after a short delay: a spinner while
baking, a bar while decorating or walking grid cells. Notebooks keep a
deferred tqdm bar. Fast jobs finish before the delay and stay quiet.
"""

import threading
import time

import tqdm
from rich.console import Console
from rich.markup import escape
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)

# Long enough that a quick figure never flashes a bar, short enough that a
# real bake is not a silent wait.
TERMINAL_LOADING_THRESHOLD = 0.4


class _ProgressBase:
    def update(self, n=1):
        return None

    def set_description(self, desc):
        return None

    def close(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


class _NoProgress(_ProgressBase):
    pass


class _DeferredProgress(_ProgressBase):
    """Notebook progress bar that appears only after a time threshold."""

    def __init__(self, total, desc, threshold, indeterminate=False):
        self.total = total
        self.desc = desc
        self.threshold = threshold
        self.indeterminate = indeterminate
        self.start = time.time()
        self.pbar = None
        self.count = 0
        self._closed = False
        self._lock = threading.Lock()
        self._cancel = _schedule(threshold, self._open_if_due)

    def _start_bar(self):
        total = None if self.indeterminate else self.total
        self.pbar = tqdm.tqdm(total=total, desc=self.desc, initial=self.count)

    def _open_if_due(self):
        with self._lock:
            if self._closed or self.pbar is not None:
                return
            self._start_bar()

    def set_description(self, desc):
        with self._lock:
            self.desc = desc
            pbar = self.pbar
        if pbar is not None:
            pbar.set_description(desc)

    def update(self, n=1):
        with self._lock:
            self.count += n
            if self.pbar is None and time.time() - self.start >= self.threshold:
                self._start_bar()
            pbar = self.pbar
        if pbar is not None:
            pbar.update(n)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            pbar = self.pbar
            self.pbar = None
            cancel = self._cancel
            self._cancel = lambda: None
        cancel()
        if pbar is not None:
            pbar.close()


def _schedule(delay, callback):
    timer = threading.Timer(delay, callback)
    timer.daemon = True
    timer.start()
    return timer.cancel


def _stderr_console():
    return Console(stderr=True, highlight=False)


def _stderr_is_terminal():
    """True when stderr can show a live bar (a real terminal, not a pipe or dumb tty)."""
    try:
        return Console(stderr=True).is_interactive
    except Exception:
        return False


def _make_progress(indeterminate, console):
    columns = [
        TextColumn("[bold]kaxe[/bold]"),
        SpinnerColumn("dots"),
    ]
    if not indeterminate:
        columns.append(BarColumn(bar_width=20))
        columns.append(MofNCompleteColumn())
    columns.append(TextColumn("[progress.description]{task.description}"))
    columns.append(TimeElapsedColumn())
    return Progress(
        *columns,
        console=console,
        transient=True,
        expand=False,
        refresh_per_second=10,
        redirect_stdout=False,
        redirect_stderr=False,
    )


class _RichTask:
    """One live rich line. Clears itself when closed."""

    def __init__(self, total, desc, indeterminate, console=None):
        self.progress = _make_progress(indeterminate, console or _stderr_console())
        self.progress.start()
        total_value = None if indeterminate else total
        self.task = self.progress.add_task(escape(str(desc)), total=total_value)
        self._stopped = False

    def update(self, n=1):
        self.progress.update(self.task, advance=n)

    def set_description(self, desc):
        self.progress.update(self.task, description=escape(str(desc)))

    def close(self):
        if self._stopped:
            return
        self._stopped = True
        self.progress.stop()


class _DeferredRich(_ProgressBase):
    """Terminal progress that appears only after ``threshold`` seconds.

    The timer opens the line while work is still running, so one slow bake
    step is visible. Closing before the delay cancels the line entirely.
    """

    def __init__(self, total, desc, threshold, indeterminate=False, schedule=None, opener=None):
        self.total = total
        self.desc = desc
        self.indeterminate = indeterminate
        self._opener = opener or _RichTask
        self._count = 0
        self._live = None
        self._closed = False
        self._lock = threading.Lock()
        schedule = schedule or _schedule
        self._cancel = schedule(threshold, self._open)

    def _open(self):
        with self._lock:
            if self._closed or self._live is not None:
                return
            # The work already finished while we were waiting. Opening now
            # would only flash a full bar.
            if self.total is not None and self._count >= self.total:
                return
            self._live = self._opener(self.total, self.desc, self.indeterminate)
            if self._count:
                self._live.update(self._count)

    def set_description(self, desc):
        with self._lock:
            self.desc = desc
            live = self._live
        if live is not None:
            live.set_description(desc)

    def update(self, n=1):
        with self._lock:
            self._count += n
            live = self._live
        if live is not None:
            live.update(n)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            live = self._live
            self._live = None
            cancel = self._cancel
            self._cancel = lambda: None
        cancel()
        if live is not None:
            live.close()


def default_show_progress():
    """Whether a new plot or grid should draw a progress line."""
    from .window import settings, terminaltype

    if settings.get("removeInfo"):
        return False
    if terminaltype == "jupyter":
        return True
    return _stderr_is_terminal()


def make_progress_bar(show, total, desc, *, indeterminate=False):
    """Return a progress line for one bake, decorate, or grid pass.

    ``indeterminate`` is a spinner. Baking uses it because one object can
    dominate the wait, so a fraction of objects would be a fake percentage.
    Decorating and grids pass a real total.
    """
    from .window import settings, terminaltype

    if not show:
        return _NoProgress()
    if total is not None and total <= 0:
        return _NoProgress()

    if terminaltype == "jupyter":
        threshold = settings.get("jupyterLoadingThreshold", 1.0)
        return _DeferredProgress(total, desc, threshold, indeterminate=indeterminate)

    if not _stderr_is_terminal():
        return _NoProgress()

    return _DeferredRich(
        total,
        desc,
        TERMINAL_LOADING_THRESHOLD,
        indeterminate=indeterminate,
    )
