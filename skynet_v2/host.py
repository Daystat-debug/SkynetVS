"""Exclusive composition for one isolated profile. No dispatch chain or fallback."""
from dataclasses import dataclass

from typing import Callable

from .coordinator import Coordinator, Turn
from .journal import Journal


@dataclass(frozen=True, slots=True)
class Input:
    epoch: Callable[[], int]
    operation_key: Callable[[str], str]
    submit: Callable[[Turn], dict]


@dataclass(frozen=True, slots=True)
class Control:
    set_enabled: Callable[[bool], None]
    reconcile: Callable[[], dict | None]
    close: Callable[[], None]


class RetiredTimer:
    """For a v1 graph kept for diagnostics. Never bind its service to a v2 writer."""
    __slots__ = ()

    @staticmethod
    def _refuse(*args, **kwargs):
        raise PermissionError("timer_route_retired")

    start = cancel = prepare = execute = status = _refuse


def compose(journal: Journal, session, writer, witness, clock, speak, *, step=lambda name: None):
    coordinator = Coordinator(journal, session, writer, witness, clock, speak, step=step)
    lock = coordinator.gate

    def serial(call):
        def invoke(*args):
            with lock:
                return call(*args)
        return invoke

    return (Input(serial(lambda: coordinator.epoch), coordinator.key, coordinator.handle),
            Control(serial(coordinator.set_enabled), serial(coordinator.reconcile), serial(journal.close)))
