"""Check the dashboard clock's arithmetic. Run from the repo root: python -m unittest tests.test_clock"""
import unittest
from unittest import mock

from dashboard import clock

H, DAY = 3600, 86400


class ClockTests(unittest.TestCase):
    def test_value_and_words(self):
        self.assertEqual(clock.value(2, 18), DAY + 18 * H)
        self.assertEqual(clock.moment(clock.value(2, 18)), "day 2 18:00")
        self.assertEqual(clock.moment(clock.value(2, 24)), "end of day 2")  # hour 24 is the end of the day
        self.assertEqual(clock.moment(clock.value(1, 0)), "day 1 00:00")

    def test_day_hour_rounds_up_to_a_whole_hour(self):
        self.assertEqual(clock.day_hour(DAY + 17 * H + 54 * 60), (2, 18))
        self.assertEqual(clock.day_hour(2 * DAY), (2, 24))  # the end of day 2 stays on day 2
        self.assertEqual(clock.day_hour(2 * DAY + 1), (3, 1))
        self.assertEqual(clock.day_hour(0), (1, 0))
        self.assertEqual(clock.day_hour(99 * DAY), (clock.LAST_DAY, 24))  # never past the data
        for t in range(0, 4 * DAY, 997):  # round trip: the value of (day, hour) is t rounded up to the hour
            self.assertEqual(clock.value(*clock.day_hour(t)), -(-t // H) * H)

    def test_wall_shows_the_end_of_a_day_as_the_next_midnight(self):
        self.assertEqual(clock.wall(2 * DAY), (3, 0))
        self.assertEqual(clock.wall(DAY + 5 * H), (2, 5))
        self.assertEqual(clock.wall(clock.LAST_DAY * DAY), (clock.LAST_DAY, 24))  # no day after the data
        for t in (0, DAY, 3 * DAY + 9 * H, clock.LAST_DAY * DAY):
            self.assertEqual(clock.value(*clock.wall(t)), clock.value(*clock.day_hour(t)))

    def test_inputs_without_state_leave_the_clock_alone(self):
        """After Clear caches (which clears session state) the inputs' callback runs before they exist again."""
        with mock.patch.object(clock.st, "session_state", {}):
            clock._from_inputs()  # nothing to read: no error, nothing set
            self.assertEqual(clock.st.session_state, {})
        state = {}
        with mock.patch.object(clock.st, "session_state", state):
            state.update(zip(clock.input_keys(), (3, 6)))
            clock._from_inputs()
            self.assertEqual(clock.moment(state[clock.VALUE_KEY]), "day 3 06:00")

    def test_old_input_values_do_not_move_the_clock_back(self):
        """A closed popover sends back the values it last showed; after a move by code they belong to old keys."""
        state = {}
        with mock.patch.object(clock.st, "session_state", state):
            shown = clock.input_keys()
            state.update(zip(shown, (1, 0)))
            clock.set_to(3 * H)  # Play, a step or a view's button
            self.assertNotEqual(clock.input_keys(), shown)
            clock._from_inputs()  # the inputs under the new keys have no value yet: nothing to read
            self.assertEqual(clock.moment(clock.now()), "day 1 03:00")


if __name__ == "__main__":
    unittest.main()
