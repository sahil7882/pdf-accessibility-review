"""Load Hugging Face models from the local cache first; go online only to download a missing one.

Docling and transformers ask the Hugging Face Hub about a model every time they load it, even
when it is cached and pinned to a revision. That reveals when the tool is used, slows every start
(Docling's layout models load about 8 s faster offline), and without a network TexTeller retries
for half a minute before falling back to its cache. Models change only when we pin a new revision
or upgrade Docling, which downloads the new files once.

`HF_HUB_OFFLINE=1` still means never go online: a missing model then fails with the library's
own message.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable, Iterator

log = logging.getLogger(__name__)


def forced_offline() -> bool:
    """The user set HF_HUB_OFFLINE (or TRANSFORMERS_OFFLINE)."""
    from huggingface_hub import constants

    return constants.is_offline_mode()


@contextlib.contextmanager
def offline() -> Iterator[None]:
    """Hub calls in this block use the cache only.

    It switches the process-wide flag the Hub library reads at each call, so use it only where
    nothing else in the process loads models at the same time (the model worker's start-up).
    """
    from huggingface_hub import constants

    before = constants.HF_HUB_OFFLINE
    constants.HF_HUB_OFFLINE = True
    try:
        yield
    finally:
        constants.HF_HUB_OFFLINE = before


def cache_first[T](load: Callable[[bool], T], what: str) -> T:
    """`load(local_only)`: try with `local_only=True`; if that fails, download with `False`."""
    if forced_offline():
        return load(True)
    try:
        return load(True)
    except (OSError, ValueError) as exc:  # not cached: Hub and transformers raise these
        log.info(
            "%s: not fully downloaded yet (%s), downloading it once",
            what,
            type(exc).__name__,
        )
    return load(False)
