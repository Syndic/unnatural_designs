"""Tests for polling.py, against a clock that moves only when something waits."""

import unittest

from meta.scripts.common.polling import Met, NeverMet, NeverRead, poll


class _Down(Exception):
    pass


class _Refused(Exception):
    pass


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float, /) -> None:
        self.now += seconds


class PollTest(unittest.TestCase):
    def _poll(self, *outcomes, interval=20, budget=60, wait_first=False, read_takes=0):
        """Poll for "done". The last outcome repeats, and `self.reads` is when each read began."""
        clock = _Clock()
        start = clock.now
        script = list(outcomes)
        self.reads = []

        def read():
            self.reads.append(clock.now - start)
            clock.now += read_takes
            outcome = script.pop(0) if len(script) > 1 else script[0]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        return poll(
            read,
            lambda value: value == "done",
            unavailable=_Down,
            interval=interval,
            budget=budget,
            wait_first=wait_first,
            clock=clock,
        )

    def test_met_on_the_first_read(self):
        self.assertEqual(self._poll("done"), Met("done"))
        self.assertEqual(self.reads, [0])

    def test_met_later(self):
        self.assertEqual(self._poll("busy", "busy", "done"), Met("done"))
        self.assertEqual(self.reads, [0, 20, 40])

    def test_met_on_the_last_read(self):
        self.assertEqual(self._poll("a", "b", "c", "done"), Met("done"))

    def test_never_met_gives_the_last_value(self):
        result = self._poll("a", "b", "c", "d", "e")
        self.assertIsInstance(result, NeverMet)
        self.assertEqual(result, NeverMet("d"))
        self.assertEqual(self.reads, [0, 20, 40, 60])

    def test_never_readable_gives_the_last_error(self):
        last = _Down("last")
        result = self._poll(_Down("first"), last)
        self.assertIsInstance(result, NeverRead)
        self.assertEqual(result, NeverRead(last))
        self.assertEqual(self.reads, [0, 20, 40, 60])

    def test_one_unavailable_read_is_skipped_over(self):
        self.assertEqual(self._poll("busy", _Down(), "done"), Met("done"))

    def test_an_unavailable_read_does_not_hide_an_earlier_value(self):
        result = self._poll("busy", _Down())
        self.assertIsInstance(result, NeverMet)
        self.assertEqual(result, NeverMet("busy"))

    def test_a_refusal_ends_it_at_once(self):
        with self.assertRaises(_Refused):
            self._poll("busy", _Refused(), "done")
        self.assertEqual(self.reads, [0, 20])

    def test_waiting_first_moves_only_the_first_read(self):
        self._poll("busy", wait_first=True)
        self.assertEqual(self.reads, [20, 40, 60])

    def test_the_last_wait_ends_with_the_budget(self):
        self._poll("busy", budget=50)
        self.assertEqual(self.reads, [0, 20, 40, 50])
        self._poll("busy", budget=10, wait_first=True)
        self.assertEqual(self.reads, [10])

    def test_the_budget_includes_the_reads(self):
        self._poll("busy", read_takes=25)
        self.assertEqual(self.reads, [0, 45])

    def test_a_poll_that_could_not_wait_is_refused(self):
        for bad in ({"interval": 0}, {"budget": 0}, {"budget": -1}):
            with self.subTest(bad), self.assertRaises(ValueError):
                self._poll("busy", **bad)


if __name__ == "__main__":
    unittest.main()
