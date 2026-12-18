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

    def test_inputs_without_state_leave_the_clock_alone(self):
        """After Clear caches (which clears session state) the inputs' callback runs before they exist again."""
        with mock.patch.object(clock.st, "session_state", {}):
            clock._from_inputs()  # nothing to read: no error, nothing set
            self.assertEqual(clock.st.session_state, {})
        state = {clock.DAY_KEY: 3, clock.HOUR_KEY: 6}
        with mock.patch.object(clock.st, "session_state", state):
            clock._from_inputs()
            self.assertEqual(clock.moment(state[clock.VALUE_KEY]), "day 3 06:00")

    def test_play_advances_immediately_then_timer_advances_again(self):
        state = {clock.VALUE_KEY: 0, clock.SPEED_KEY: "3 h"}
        with mock.patch.object(clock.st, "session_state", state), mock.patch.object(clock.st, "rerun") as rerun:
            with mock.patch.object(clock.time, "monotonic", return_value=100):
                clock._toggle()
            self.assertEqual(state[clock.VALUE_KEY], 3 * H)
            self.assertTrue(state[clock.PLAY_KEY])
            with mock.patch.object(clock.time, "monotonic", return_value=102):
                clock._tick()
            self.assertEqual(state[clock.VALUE_KEY], 6 * H)
            rerun.assert_called_once()
            with mock.patch.object(clock.time, "monotonic", return_value=102):
                clock._toggle()
            self.assertFalse(state[clock.PLAY_KEY])
            self.assertEqual(state[clock.VALUE_KEY], 6 * H)


if __name__ == "__main__":
    unittest.main()
