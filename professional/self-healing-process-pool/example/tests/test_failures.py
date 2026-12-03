import signal

import pytest
from healing_pool.failures import FailureKind, classify_exception, classify_exit_codes


@pytest.mark.parametrize(
    ("codes", "expected"),
    [
        ([None, -signal.SIGKILL, -signal.SIGTERM], FailureKind.OUT_OF_MEMORY),
        ([0, 139], FailureKind.CRASHED),
        ([-signal.SIGSEGV], FailureKind.CRASHED),
        ([-signal.SIGABRT, -signal.SIGKILL], FailureKind.OUT_OF_MEMORY),
        ([], FailureKind.CRASHED),
        ([None, 0, -signal.SIGTERM], FailureKind.CRASHED),
    ],
)
def test_exit_codes(codes: list[int | None], expected: FailureKind) -> None:
    assert classify_exit_codes(codes) is expected


def test_memory_error_is_out_of_memory() -> None:
    assert classify_exception(MemoryError()) is FailureKind.OUT_OF_MEMORY


def test_ordinary_exception_is_the_task_s_fault() -> None:
    assert classify_exception(ValueError("bad geometry")) is FailureKind.TASK_ERROR
