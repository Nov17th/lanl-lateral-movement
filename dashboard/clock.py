"""The dashboard's simulated clock. The LANL data is history, so time is simulated: the clock runs on its own at a
chosen speed (Play), can be paused, set to a day and hour, or stepped by an hour or a day. Every view shows only what
was known at the clock's time, as an analyst on shift would see it. Pausing is a feature of the simulation only; the
views offer what real tools offer instead (a live view that follows the clock, or a fixed moment). The shell draws the
clock once in the header with header(); views read it with ensure(), which draws it if the shell has not.

The clock reads "day N hh:00": every logon up to that moment is known, nothing after it. Hour 24 is the end of the
day, so the last hour of the data can be reached too.
"""
import time

import streamlit as st

DAY, HOUR, LAST_DAY = 86400, 3600, 58
VALUE_KEY, DAY_KEY, HOUR_KEY, SHELL_KEY = "clock_value", "clock_day", "clock_hour", "clock_in_shell"
PLAY_KEY, SPEED_KEY, TICKED_KEY = "clock_playing", "clock_speed", "clock_ticked"
MOVES_KEY = "clock_moves"  # how many times the clock was moved by code; part of the inputs' keys
TICK_S = 2  # seconds of real time between two steps while playing
SPEEDS = {"1 h": HOUR, "3 h": 3 * HOUR, "6 h": 6 * HOUR, "1 day": DAY}  # simulated time per step


def moment(t):
    """A clock value (every logon up to second t) in words: 'end of day 2' at a day's end, else 'day 3 06:00'."""
    t = int(t)
    if t % DAY == 0 and t > 0:
        return f"end of day {t // DAY}"
    return f"day {t // DAY + 1} {t % DAY // HOUR:02d}:{t % HOUR // 60:02d}"


def value(day, hour):
    """The clock value for 'day N hh:00': the last second known."""
    return (int(day) - 1) * DAY + int(hour) * HOUR


def day_hour(t):
    """(day, hour) for the first whole hour at or after t; the end of a day is hour 24 of that day."""
    t = -(-min(max(int(t), 0), LAST_DAY * DAY) // HOUR) * HOUR
    if t == 0:
        return 1, 0
    day = (t - 1) // DAY + 1
    return day, (t - (day - 1) * DAY) // HOUR


def wall(t):
    """(day, hour) as a wall clock reads the clock: the end of day N shows as day N+1 00:00 (the same moment), except
    the end of the data, which stays day 58 24:00."""
    day, hour = day_hour(t)
    return (day + 1, 0) if hour == 24 and day < LAST_DAY else (day, hour)


def set_to(t):
    """Move the clock to the first whole hour at or after t. The clock's value is kept apart from its widgets, so it
    can change while they are on the page (the running clock moves it between two runs of the page)."""
    st.session_state[VALUE_KEY] = value(*day_hour(t))
    st.session_state[MOVES_KEY] = st.session_state.get(MOVES_KEY, 0) + 1


def input_keys():
    """Keys of the day and hour inputs. They change each time code moves the clock (Play, a step, a view's button).
    The inputs sit in a popover, and a closed popover keeps in the browser the values it last showed; with fixed
    keys the browser would send those old values back with the next click anywhere on the page, Streamlit would take
    them for an edit, and the clock would jump back. New keys make the old values belong to inputs that are gone."""
    moves = st.session_state.get(MOVES_KEY, 0)
    return f"{DAY_KEY}_{moves}", f"{HOUR_KEY}_{moves}"


def _from_inputs():
    """Set the clock to the day and hour typed. Streamlit can call this when the inputs have no state: Clear caches
    in the app's menu clears session state too, and on the next run the inputs' values from the browser count as
    changes before the inputs exist again. Then there is nothing to read, and header() starts the clock afresh."""
    day_key, hour_key = input_keys()
    day, hour = st.session_state.get(day_key), st.session_state.get(hour_key)
    if day is None or hour is None:
        return
    st.session_state[VALUE_KEY] = value(*day_hour(value(day, hour)))


def _step(seconds):
    set_to(now() + seconds)


def _toggle():
    st.session_state[PLAY_KEY] = not st.session_state.get(PLAY_KEY, False)
    st.session_state[TICKED_KEY] = time.monotonic()  # the first step comes one tick after Play


def _tick():
    """While playing, move the clock one step every TICK_S seconds and rerun the whole page, so every view follows.
    Stops at the end of the data."""
    if not st.session_state.get(PLAY_KEY):
        return
    # The fragment also runs within every full run of the page; step only when a tick has really passed, or each
    # rerun would step again at once and the clock would race.
    if time.monotonic() - st.session_state.get(TICKED_KEY, 0) < TICK_S * 0.9:
        return
    st.session_state[TICKED_KEY] = time.monotonic()
    if now() >= LAST_DAY * DAY:
        st.session_state[PLAY_KEY] = False
        return
    _step(SPEEDS[st.session_state.get(SPEED_KEY, "1 h")])
    st.rerun()


def now():
    """The clock value, or None if no clock has been drawn yet."""
    return st.session_state.get(VALUE_KEY)


def header(owner="shell", compact=False, note="", extra=None):
    """Draw the clock and controls in the current container, starting at day 1 00:00. compact: for the dashboard's
    top bar, the moment (with a short note after it), Play and an icon that opens the settings, on one line; extra,
    if given, draws more settings at the end of the popover."""
    if owner == "shell":
        st.session_state[SHELL_KEY] = True
    st.session_state.setdefault(VALUE_KEY, value(1, 0))
    # The inputs start at the clock, given as their defaults rather than through session state: a popover that is
    # closed when the inputs are made shows their default once opened, and anything else would count as an edit.
    # Day N hour 0 and day N-1 hour 24 are the same moment: keep the one typed, so the inputs do not jump.
    day_key, hour_key = input_keys()
    shown = (st.session_state.get(day_key), st.session_state.get(hour_key))
    start = shown if None not in shown and value(*shown) == now() else wall(now())
    st.session_state.setdefault(PLAY_KEY, False)
    st.session_state.setdefault(SPEED_KEY, "1 h")
    playing = st.session_state[PLAY_KEY]
    day, hour = wall(now())
    if compact:
        with st.container(horizontal=True, vertical_alignment="center", gap="small", width="content"):
            st.container(key="bar_time", width="content").markdown(
                f"Day {day} {hour:02d}:00" + (f" <span class='bar-note'>{note}</span>" if note else ""),
                unsafe_allow_html=True)
            st.container(key="bar_play", width="content").button(
                "Pause" if playing else "Play", icon=":material/pause:" if playing else ":material/play_arrow:",
                on_click=_toggle, key="clock_toggle")
            settings = st.container(key="bar_clock", width="content").popover(
                "", icon=":material/schedule:", help="Set the day, hour and step")
    else:
        time_col, play_col, settings_col = st.columns([3.2, 1.1, 1.3], vertical_alignment="center")
        time_col.markdown(f"**Day {day} · {hour:02d}:00**  \nSimulated time · {'running' if playing else 'paused'}")
        play_col.button("⏸ Pause" if playing else "▶ Play", on_click=_toggle, key="clock_toggle")
        settings = settings_col.popover("⚙ Time settings")
    with settings:
        st.caption("LANL uses relative days; there is no calendar date.")
        st.selectbox("Day", range(1, LAST_DAY + 1), index=start[0] - 1, key=day_key, disabled=playing,
                     format_func=lambda d: f"Day {d}", on_change=_from_inputs)
        st.number_input("Hour", 0, 24, value=start[1], key=hour_key, disabled=playing, on_change=_from_inputs,
                        help="24 is the end of the day.")
        st.selectbox("Step", list(SPEEDS), key=SPEED_KEY,
                     help=f"Simulated time per step; one step every {TICK_S} s while playing.")
        st.button("+1 day", on_click=_step, args=(DAY,), disabled=playing)   # the Hour box steps by one hour
        st.caption(f"Known: every logon up to {moment(now())}.")
        if extra is not None:
            st.divider()
            extra()
    st.fragment(run_every=TICK_S if playing else None)(_tick)()
    return now()


def in_shell():
    """True inside the dashboard, where the bar's tab names the open view: a view then draws no title of its own."""
    return bool(st.session_state.get(SHELL_KEY))


def ensure():
    """The clock value; draws the controls in the current container if the shell does not."""
    if not st.session_state.get(SHELL_KEY):
        return header(owner="view")
    return now()


def sidebar(owner="shell"):
    """Compatibility entry point for existing standalone views."""
    with st.sidebar:
        return header(owner=owner)
