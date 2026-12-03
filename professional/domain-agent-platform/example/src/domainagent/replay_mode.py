"""REPLAY_MODE: suppress side effects while a conversation is replayed.

The switch is read at call time, never at import time. Only the exact string
"1" enables it, so "true", "yes" and "0" do not.
"""

from __future__ import annotations

import functools
import inspect
import logging
import os
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Mapping

ENV_VAR = "REPLAY_MODE"
logger = logging.getLogger(__name__)


def is_replay_mode(env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    return source.get(ENV_VAR) == "1"


@contextmanager
def replay_mode_on() -> Iterator[None]:
    """Turn the switch on for a block and restore the previous value afterwards."""
    previous = os.environ.get(ENV_VAR)
    os.environ[ENV_VAR] = "1"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(ENV_VAR, None)
        else:
            os.environ[ENV_VAR] = previous


def skip_if_replay_mode(func: Callable[..., Any]) -> Callable[..., Any]:
    """Make a side-effecting function a no-op that returns None during replay.

    Works for plain and async functions and logs at debug level when it skips.
    """
    if inspect.iscoroutinefunction(func):

        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            if is_replay_mode():
                logger.debug("replay mode: skipped %s", func.__name__)
                return None
            return await func(*args, **kwargs)

        return async_wrapper

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if is_replay_mode():
            logger.debug("replay mode: skipped %s", func.__name__)
            return None
        return func(*args, **kwargs)

    return wrapper
