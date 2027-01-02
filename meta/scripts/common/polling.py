"""Repeats a read until a condition holds or the budget runs out."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


class Clock(Protocol):
    """The two functions of the `time` module that waiting needs."""

    def monotonic(self) -> float: ...

    def sleep(self, seconds: float, /) -> None: ...


# Dataclasses rather than NamedTuples, whose equality ignores the type: `Met(x) == NeverMet(x)`.
@dataclass(frozen=True)
class Met[T]:
    """The condition held for `value`."""

    value: T


@dataclass(frozen=True)
class NeverMet[T]:
    """Something was read, and the condition never held. `value` is the last thing read."""

    value: T


@dataclass(frozen=True)
class NeverRead:
    """Every read failed as unavailable, the last with `error`."""

    error: Exception


def poll[T](
    read: Callable[[], T],
    until: Callable[[T], bool],
    *,
    unavailable: type[Exception],
    interval: float,
    budget: float,
    wait_first: bool,
    clock: Clock = time,
) -> Met[T] | NeverMet[T] | NeverRead:
    """Call `read` until `until` holds for what it returns, waiting `interval` seconds after each.

    A read that raises `unavailable` is skipped over. Anything else it raises ends the poll and
    reaches the caller. `wait_first` puts a wait before the first read, for a change that cannot be
    visible yet.

    `budget` is in seconds and includes the time the reads take. A wait that would pass the end of
    it is cut short, for one last read. No read starts after that, but one already under way can
    finish later, so a poll can outlast its budget by the length of a read.
    """
    if interval <= 0 or budget <= 0:
        raise ValueError(f"interval and budget must be positive, not {interval} and {budget}")

    deadline = clock.monotonic() + budget
    result: NeverMet[T] | NeverRead | None = None
    if wait_first:
        clock.sleep(min(interval, budget))
    while True:
        try:
            value = read()
        except unavailable as error:
            if not isinstance(result, NeverMet):
                result = NeverRead(error)
        else:
            if until(value):
                return Met(value)
            result = NeverMet(value)
        remaining = deadline - clock.monotonic()
        if remaining <= 0:
            return result
        clock.sleep(min(interval, remaining))
