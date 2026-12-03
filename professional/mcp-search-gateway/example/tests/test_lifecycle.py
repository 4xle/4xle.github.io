import threading

import pytest
from toolgate.lifecycle import CONFIRMATION_PHRASE, GatewayClosing, Lifecycle, Phase


@pytest.fixture
def stops() -> list[int]:
    return []


@pytest.fixture
def life(stops) -> Lifecycle:
    return Lifecycle(on_stopped=lambda: stops.append(1))


def test_wrong_phrase_is_refused(life, stops):
    with life.call():
        reply = life.request_shutdown("please stop")
    assert reply.accepted is False
    assert CONFIRMATION_PHRASE in reply.message
    assert life.phase is Phase.SERVING
    assert stops == []


def test_shutdown_inside_a_call_stops_after_the_call_returns(life, stops):
    with life.call():
        reply = life.request_shutdown(CONFIRMATION_PHRASE)
        assert reply.accepted
        assert life.phase is Phase.DRAINING  # the reply is still on its way out
        assert stops == []
    assert life.phase is Phase.STOPPED
    assert stops == [1]


def test_draining_refuses_new_calls(life):
    with life.call():
        life.request_shutdown(CONFIRMATION_PHRASE)
        with pytest.raises(GatewayClosing, match="draining"):
            with life.call():
                pass


def test_waits_for_other_in_flight_calls(life, stops):
    release = threading.Event()
    started = threading.Event()

    def slow_call() -> None:
        with life.call():
            started.set()
            release.wait(5)

    worker = threading.Thread(target=slow_call)
    worker.start()
    started.wait(5)
    with life.call():
        reply = life.request_shutdown(CONFIRMATION_PHRASE)
    assert "draining 1 other" in reply.message
    assert life.phase is Phase.DRAINING
    assert life.wait_stopped(0.05) is False
    release.set()
    worker.join()
    assert life.wait_stopped(1.0) is True
    assert stops == [1]


def test_on_stopped_runs_once_even_if_asked_twice(life, stops):
    with life.call():
        life.request_shutdown(CONFIRMATION_PHRASE)
        life.request_shutdown(CONFIRMATION_PHRASE)
    life.request_shutdown(CONFIRMATION_PHRASE)
    assert stops == [1]


def test_shutdown_outside_any_call_stops_immediately(life, stops):
    reply = life.request_shutdown(CONFIRMATION_PHRASE)
    assert reply.accepted
    assert life.phase is Phase.STOPPED
    assert stops == [1]


def test_in_flight_counter_survives_exceptions(life):
    with pytest.raises(RuntimeError):
        with life.call():
            raise RuntimeError("backend blew up")
    assert life.in_flight == 0
    assert life.phase is Phase.SERVING
