"""One thread at a time in pdfium.

pdfium is not thread-safe: two threads in it, even with a document each, end the whole process
without an error. The server answers requests in several threads (opening a document asks for its
links and its form fields at once) and exports in another. So every function that opens a document
with pdfium is `one_at_a_time`, and closes it, or lets go of it, before it returns.
`tests/test_pdfium_guard.py` checks that none is left out.
"""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable

_lock = threading.RLock()  # such functions also call each other


def one_at_a_time[**P, T](f: Callable[P, T]) -> Callable[P, T]:
    @functools.wraps(f)
    def guarded(*args: P.args, **kwargs: P.kwargs) -> T:
        with _lock:
            return f(*args, **kwargs)

    return guarded
