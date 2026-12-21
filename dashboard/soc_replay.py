"""The closed-loop SOC replay of docs/soc-loop.md: plays the 58 days under the response policy and a budget schedule,
and returns what the SOC did as a soc_state.SocRun. No Streamlit here.

Two modes. On duty (manual, the default): the person at the dashboard is the analyst; alerts wait for their verdict,
and only the accounts and hosts they choose are cut off. Automatic: a simulated team investigates every alert, is
always right and contains by the policy; V7's numbers and the report use it, so they do not depend on who clicked.

A replay takes a second or two, so the dashboard replays whenever the analyst changes the budget or decides an alert:
what follows that moment changes, and everything before stays as it happened. The replay has no randomness, so
replaying from day 1 gives the same past, and no state is kept between replays.

Reads   <LANL_OUT>/tv4/alerts_user_{day,hour}.parquet          V3's scores, read as V3 reads them; host alerts are
                                                                 its account alerts by source host
        <LANL_OUT>/analysis/soc/{touch,entity_hours}.parquet    built once by analysis/soc_inputs.py
        <LANL_OUT>/analysis/spread/remote_logon.parquet         on duty only: the logons of an alert hour, and those
                                                                 that cut-offs outside the red team's block

The automatic team resets only red team accounts and isolates only red team source hosts, so in that mode only logons
by such an account, or from or to such a host, can be blocked. touch.parquet holds these logons, so an automatic
replay never reads the others; analysis/soc_inputs.py checks this against a scan of every logon. The labels are read
here only to play the automatic team's verdict and the attacker's loss of a foothold. Views get the run through
soc_state, which shows nothing before the SOC knows it.
"""
import functools
import itertools
from collections import Counter, defaultdict, namedtuple
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from analysis.alerting import causal_thresholds, hour_end_second
from analysis.feature_spec import DAY_SECONDS, EVAL_DAYS, HOUR_SECONDS, QUIET_DAYS, WARMUP_DAYS
from analysis.spread import sql_path
from dashboard import soc_state as soc

SOC_DIR = Path("analysis") / "soc"
INPUT_FILES = ("touch.parquet", "entity_hours.parquet")
REMOTE_LOGON = Path("analysis") / "spread" / "remote_logon.parquet"
TV4_FILES = ("alerts_user_day", "alerts_user_hour")
SCHEDULE_KEY = "soc_schedule"  # session state: ((after_second, budget), ...), oldest first
MODE_KEY = "soc_mode"  # session state: soc.MANUAL or soc.AUTO
DECISIONS_KEY = "soc_decisions"  # session state: ((at, kind, entity, day, hour, verdict, targets), ...)
BUDGETS = (5, 10, 15, 20, 25, 50, 100)  # V3's choices
DEFAULT_SCHEDULE = ((0, 20),)
ROLES = ("src_user", "src_comp", "dst_comp")  # where an alert's entity sits in a logon
NEVER = np.iinfo(np.int64).max  # verdict_at of an alert nobody has decided; also "not cut off"
_Cand = namedtuple("_Cand", "kind role entity day hour raised_at n pos")


@dataclass(frozen=True)
class Policy:
    """The response policy of docs/soc-loop.md; other values give the sensitivity runs."""
    first_day: int = WARMUP_DAYS + 1  # no alert while the detectors' baselines warm up
    triage_s: int = HOUR_SECONDS
    recovery_account_s: int = HOUR_SECONDS
    recovery_host_s: int = DAY_SECONDS
    scope_s: int = 7 * DAY_SECONDS
    account_score: str = "score_full"  # the host queue takes it too: hosts alert through their accounts, as in V3

    def recovery(self, kind):
        return self.recovery_account_s if kind == soc.RESET_ACCOUNT else self.recovery_host_s


@dataclass(frozen=True)
class Inputs:
    queues: tuple        # (kind, role, day scores, hour scores) for V3's account and host queues
    touch: pd.DataFrame  # the logons that can be blocked: EVENT_KEY, is_rt, hour_bin
    entity_hours: pd.DataFrame  # role, entity, hour_bin, n: every logon of an entity-hour that holds one in touch
    codes: dict          # role -> touch[role] as integer codes into names, for the replay's loop
    names: np.ndarray
    code_of: dict        # name -> code
    red_team: dict       # (role, code) -> positions in touch of its red team logons, in time order
    red_team_keys: frozenset  # EVENT_KEY tuples of the red team logons


def make_inputs(queues, touch, entity_hours):
    touch = touch.reset_index(drop=True)
    touch["hour_bin"] = (touch["time"] - 1) // HOUR_SECONDS
    codes, names = pd.factorize(pd.concat([touch[r] for r in ROLES], ignore_index=True))
    n = len(touch)
    codes = {r: codes[i * n:(i + 1) * n] for i, r in enumerate(ROLES)}
    names = np.asarray(names, dtype=object)
    red_team = defaultdict(list)
    rt_pos = np.flatnonzero(touch["is_rt"].to_numpy(bool))
    for p in rt_pos:
        for r in ROLES:
            red_team[(r, int(codes[r][p]))].append(int(p))
    rt_keys = frozenset(touch.loc[rt_pos, soc.EVENT_KEY].itertuples(index=False, name=None))
    return Inputs(queues, touch, entity_hours, codes, names, {v: i for i, v in enumerate(names)}, dict(red_team),
                  rt_keys)


def missing_inputs(root):
    paths = [Path(root) / "tv4" / f"{name}.parquet" for name in TV4_FILES]
    paths += [Path(root) / SOC_DIR / name for name in INPUT_FILES]
    return [str(p) for p in paths if not p.is_file()]


def _tv4_path(root, name):
    """Account scores after review when apply_exclusions.py has run, as V3 reads them."""
    post = Path(root) / "tv4" / f"{name}_post_review.parquet"
    return post if name.startswith("alerts_user") and post.is_file() else Path(root) / "tv4" / f"{name}.parquet"


def _queues(root, score):
    """V3's two queues as (kind, role, day scores, hour scores), entity in column entity. Both come from the account
    scores, as V3 reads them: a source host alerts in an hour when an account it logged on from (primary_src_comp)
    crosses the account threshold, so the host queue keeps the account day maxima for its thresholds and takes the
    highest account score of each (host, day, hour)."""
    days = pd.read_parquet(_tv4_path(root, "alerts_user_day"), columns=["user_id", "day", score])
    hours = pd.read_parquet(_tv4_path(root, "alerts_user_hour"),
                            columns=["user_id", "primary_src_comp", "day", "hour_of_day", score])
    days = days.rename(columns={"user_id": "entity", score: "score"})
    hours = hours.rename(columns={score: "score"})
    hosts = (hours.dropna(subset=["primary_src_comp"])
             .groupby(["primary_src_comp", "day", "hour_of_day"], as_index=False)["score"].max()
             .rename(columns={"primary_src_comp": "entity"}))
    accounts = hours.drop(columns="primary_src_comp").rename(columns={"user_id": "entity"})
    return ("account", "src_user", days, accounts), ("host", "src_comp", days, hosts)


def _role(inputs, kind):
    """Where an alert of this kind has its entity in a logon."""
    return {k: role for k, role, _, _ in inputs.queues}[kind]


def load_inputs(root, policy=Policy()):
    queues = _queues(root, policy.account_score)
    folder = Path(root) / SOC_DIR
    return make_inputs(queues, pd.read_parquet(folder / "touch.parquet"),
                       pd.read_parquet(folder / "entity_hours.parquet"))


# ---- the session: budget schedule, mode and the analyst's decisions --------------------------------------------

def budget_at(schedule, t):
    """Budget of alerts raised at second(s) t: the last change made before t."""
    after = np.array([a for a, _ in schedule])
    budgets = np.array([b for _, b in schedule])
    return budgets[np.maximum(np.searchsorted(after, t, side="left") - 1, 0)]


def schedule(state):
    return tuple(tuple(p) for p in state.get(SCHEDULE_KEY, DEFAULT_SCHEDULE))


def budget_now(state, now):
    """The budget alerts raised after `now` follow: what V3's budget control shows at the clock."""
    return int(budget_at(schedule(state), now + 1))


def mode(state):
    return state.get(MODE_KEY, soc.MANUAL)


def set_mode(state, value):
    """Switch between the analyst on duty and the automatic team. Each keeps its own history."""
    if value not in (soc.MANUAL, soc.AUTO):
        raise ValueError(f"mode must be {soc.MANUAL!r} or {soc.AUTO!r}")
    state[MODE_KEY] = value


def decisions(state):
    return tuple(state.get(DECISIONS_KEY, ()))


def _rewind(state, now):
    """Acting at a clock moved back rewrites what came after it: budget changes and decisions made later go."""
    state[SCHEDULE_KEY] = tuple(p for p in schedule(state) if p[0] <= now)
    state[DECISIONS_KEY] = tuple(d for d in decisions(state) if d[0] <= now)


def set_budget(state, now, budget):
    """Alerts raised after `now` follow `budget`; those before stay."""
    _rewind(state, now)
    kept = tuple(p for p in schedule(state) if p[0] < now)
    if not kept or kept[-1][1] != budget:
        kept += ((int(now), int(budget)),)
    state[SCHEDULE_KEY] = kept


def decide(state, now, alert, verdict, targets=()):
    """The analyst's final verdict, at the clock, on an alert raised by then: a row of soc.alerts_as_of, or any
    mapping with kind, entity, day and hour. On a malicious one, targets are the accounts to reset and hosts to
    isolate, as (soc.RESET_ACCOUNT or soc.ISOLATE_HOST, name); suggested_targets() gives the policy's choice."""
    if verdict not in (soc.MALICIOUS, soc.BENIGN):
        raise ValueError(f"verdict must be {soc.MALICIOUS!r} or {soc.BENIGN!r}")
    targets = tuple(sorted({(k, str(t)) for k, t in targets}))
    if any(k not in (soc.RESET_ACCOUNT, soc.ISOLATE_HOST) for k, _ in targets):
        raise ValueError("a target is (soc.RESET_ACCOUNT or soc.ISOLATE_HOST, name)")
    if verdict == soc.BENIGN and targets:
        raise ValueError("a benign verdict takes no action")
    key = (str(alert["kind"]), str(alert["entity"]), int(alert["day"]), int(alert["hour"]))
    if hour_end_second(key[2], key[3]) > now:
        raise ValueError("the alert has not been raised yet")
    _rewind(state, now)
    if any(d[1:5] == key for d in decisions(state)):
        raise ValueError("the alert was decided already")
    state[DECISIONS_KEY] = decisions(state) + ((int(now), *key, verdict, targets),)


def label(sched):
    def moment(t):
        return f"day {t // DAY_SECONDS + 1} {t % DAY_SECONDS // HOUR_SECONDS:02d}:00"
    return ", ".join(f"{b}/day" + (f" after {moment(a)}" if a else "") for a, b in sched)


# ---- the replay -------------------------------------------------------------------------------------------------

def _candidates(inputs, sched, first_day):
    """Every hour from first_day on that crosses its day's threshold under the schedule, in time order, with the
    logon count of its entity-hour (n) and the positions in touch of those logons that can be blocked (pos); NaN
    when none can."""
    budgets = sorted({b for _, b in sched})
    parts = []
    for kind, role, days, hours in inputs.queues:
        thr = causal_thresholds(days[["day", "score"]], "score", budgets)
        x = np.full((max(thr.index.max(), hours["day"].max()) + 1, len(budgets)), np.inf)  # day x budget
        x[thr.index.to_numpy()] = thr.to_numpy()
        day = hours["day"].to_numpy(np.int64)
        raised = hour_end_second(day, hours["hour_of_day"].to_numpy(np.int64))
        hit = hours["score"].to_numpy() >= x[day, np.searchsorted(budgets, budget_at(sched, raised))]
        hit &= day >= first_day
        parts.append(pd.DataFrame({"kind": kind, "role": role, "entity": hours.loc[hit, "entity"].to_numpy(),
                                   "day": day[hit], "hour": hours["hour_of_day"].to_numpy(np.int64)[hit],
                                   "raised_at": raised[hit]}))
    c = pd.concat(parts, ignore_index=True).sort_values(["raised_at", "kind", "entity"], ignore_index=True)
    c["hour_bin"] = c["raised_at"] // HOUR_SECONDS - 1
    eh = inputs.entity_hours
    c = c.merge(eh[eh["entity"].isin(c["entity"].unique())], on=["role", "entity", "hour_bin"], how="left")
    touch = inputs.touch
    rows = []
    for role in ROLES:
        keys = c.loc[(c["role"] == role) & c["n"].notna(), ["entity", "hour_bin"]].drop_duplicates()
        pos = np.flatnonzero(touch[role].isin(keys["entity"]).to_numpy())
        m = pd.DataFrame({"entity": touch[role].to_numpy()[pos], "hour_bin": touch["hour_bin"].to_numpy()[pos],
                          "pos": pos}).merge(keys, on=["entity", "hour_bin"])
        rows.append(m.groupby(["entity", "hour_bin"])["pos"].agg(list).reset_index().assign(role=role))
    return c.merge(pd.concat(rows, ignore_index=True), on=["role", "entity", "hour_bin"], how="left")


class _World:
    """The cut-offs so far, and the logons in touch as codes. A logon is blocked by the rule of
    soc_state.drop_blocked."""

    def __init__(self, inputs):
        self.inputs, self.names = inputs, inputs.names
        self.t = inputs.touch["time"].to_numpy(np.int64)
        self.rt = inputs.touch["is_rt"].to_numpy(bool)
        self.u, self.s, self.d = (inputs.codes[r] for r in ROLES)
        self.cut = {soc.RESET_ACCOUNT: defaultdict(list), soc.ISOLATE_HOST: defaultdict(list)}  # name -> windows
        self.gone = {soc.RESET_ACCOUNT: {}, soc.ISOLATE_HOST: {}}  # name -> first cut-off: eradicated from then

    def key(self, p):
        return int(self.t[p]), self.names[self.u[p]], self.names[self.s[p]], self.names[self.d[p]]

    def cut_off(self, kind, target, start, end):
        self.cut[kind][target].append((start, end))
        self.gone[kind].setdefault(target, start)

    def blocked_key(self, t, user, src, dst, is_rt):
        if is_rt and min(self.gone[soc.RESET_ACCOUNT].get(user, NEVER),
                         self.gone[soc.ISOLATE_HOST].get(src, NEVER)) <= t:
            return True
        reset, isolated = self.cut[soc.RESET_ACCOUNT], self.cut[soc.ISOLATE_HOST]
        windows = reset.get(user, []) + isolated.get(src, []) + isolated.get(dst, [])
        return any(a <= t < b for a, b in windows)

    def blocked(self, p):
        return self.blocked_key(*self.key(p), self.rt[p])

    def all_blocked(self, c):
        """Whether every logon of a candidate's entity-hour was blocked: the entity was cut off the whole hour, or
        all its logons are in touch and blocked."""
        kind = soc.RESET_ACCOUNT if c.role == "src_user" else soc.ISOLATE_HOST
        first = c.raised_at - HOUR_SECONDS + 1
        if any(a <= first and b > c.raised_at for a, b in self.cut[kind].get(c.entity, [])):
            return True
        return isinstance(c.pos, list) and len(c.pos) == c.n and all(self.blocked(p) for p in c.pos)

    def red_team_in_scope(self, role, entity, lo, hi):
        """Red team logons of the entity in (lo, hi] that happened."""
        ps = self.inputs.red_team.get((role, self.inputs.code_of.get(entity, -1)), [])
        return [p for p in ps if lo < self.t[p] <= hi and not self.blocked(p)]


@dataclass
class _Alert:
    alert_id: str
    kind: str
    entity: str
    day: int
    hour: int
    raised_at: int
    role: str
    verdict_at: int = NEVER
    verdict: str = None

    def row(self):
        return (self.alert_id, self.kind, self.entity, self.day, self.hour, self.raised_at, self.verdict_at,
                self.verdict)


class _Shift:
    """One replay: the alerts raised, the verdicts, the cut-offs and the logons confirmed."""

    def __init__(self, inputs, policy, hour_logons):
        self.inputs, self.policy, self.hour_logons = inputs, policy, hour_logons
        self.w = _World(inputs)
        self.alerts, self.where, self.actions, self.confirmed = [], {}, [], {}
        self.per_alert = Counter()  # alert_id -> actions so far, to number them
        self.last_cut = {}  # (kind, target) -> start of its latest cut-off

    def raise_alerts(self, raised, batch):
        """The candidates of one hour that fire: the first of their entity-day whose logons were not all blocked."""
        fired = []
        for c in batch:
            key = (c.kind, c.entity, c.day)
            if key in self.where or self.w.all_blocked(c):
                continue
            self.where[key] = len(self.alerts)
            self.alerts.append(_Alert(f"A{len(self.alerts) + 1}", c.kind, c.entity, c.day, c.hour, raised, c.role))
            fired.append(self.alerts[-1])
        return fired

    def _cut_off(self, alert, kind, target):
        start, end = alert.verdict_at, alert.verdict_at + self.policy.recovery(kind)
        self.per_alert[alert.alert_id] += 1
        self.actions.append((f"{alert.alert_id}-{self.per_alert[alert.alert_id]}", alert.alert_id, kind, target,
                             start, end))
        self.w.cut_off(kind, target, start, end)
        self.last_cut[(kind, target)] = start

    def _confirm(self, keys, alert):
        """Confirm these logons at the alert's verdict; those confirmed before keep their first verdict."""
        new = []
        for k in keys:
            if k not in self.confirmed:
                self.confirmed[k] = (alert.alert_id, alert.verdict_at)
                new.append(k)
        return new

    def investigate(self, fired):
        """The automatic team: a verdict after the triage time from the red team logons in scope, then the policy's
        cut-offs. An account or host cut off after its newest logon this verdict confirms is not cut off again:
        the compromise that logon shows was dealt with then (an older foothold found late)."""
        found = []
        for a in fired:
            at = a.raised_at + self.policy.triage_s
            found.append((at, self.w.red_team_in_scope(a.role, a.entity, at - self.policy.scope_s, at)))
        for a, (at, rt) in zip(fired, found):
            a.verdict_at, a.verdict = at, soc.MALICIOUS if rt else soc.BENIGN
            newest = {}  # (kind, target) -> time of its newest logon this verdict confirms
            for t, u, s, _ in self._confirm([self.w.key(p) for p in rt], a):
                for k in ((soc.RESET_ACCOUNT, u), (soc.ISOLATE_HOST, s)):
                    newest[k] = max(newest.get(k, t), t)
            for kind, target in sorted(newest, key=lambda k: (k[0] != soc.RESET_ACCOUNT, k[1])):
                if self.last_cut.get((kind, target), -1) < newest[(kind, target)]:
                    self._cut_off(a, kind, target)

    def apply(self, decision):
        """The analyst on duty: the verdict at the clock, the logons of the alert hour that happened confirmed, and
        the cut-offs chosen. A decision on an alert that does not fire in this replay is ignored."""
        at, kind, entity, day, hour, verdict, targets = decision
        i = self.where.get((kind, entity, day))
        if i is None or self.alerts[i].hour != hour:
            return
        a = self.alerts[i]
        a.verdict_at, a.verdict = at, verdict
        if verdict != soc.MALICIOUS:
            return
        rt = self.inputs.red_team_keys
        logons = self.hour_logons(a.role, entity, (a.raised_at - 1) // HOUR_SECONDS)
        self._confirm([k for k in logons if not self.w.blocked_key(*k, k in rt)], a)
        for target_kind, target in targets:
            self._cut_off(a, target_kind, target)

    def run(self, run_id, run_mode):
        return soc.SocRun(run_id, _frame([a.row() for a in self.alerts], "alerts"), _frame(self.actions, "actions"),
                          _eradicated(self.w, self.actions),
                          _frame([(*k, a, t) for k, (a, t) in self.confirmed.items()], "confirmed"), run_mode)


def touch_hour_logons(inputs):
    """hour_logons from touch alone: exact for an entity-hour whose logons are all in touch, partial otherwise."""
    def logons(role, entity, hour_bin):
        t = inputs.touch
        rows = t[(t[role] == entity) & (t["hour_bin"] == hour_bin)]
        return list(rows[soc.EVENT_KEY].itertuples(index=False, name=None))
    return logons


def replay(inputs, sched=DEFAULT_SCHEDULE, policy=Policy(), decided=None, hour_logons=None):
    """Raise, investigate and contain in time order. decided None: the automatic team; alerts raised in the same
    second are investigated together. Otherwise the analyst's decisions, as decide() stores them; a decision applies
    after the alerts raised in its second. hour_logons(role, entity, hour_bin) lists the logons (EVENT_KEY tuples)
    of an alert hour; by default, those in touch."""
    shift = _Shift(inputs, policy, hour_logons or touch_hour_logons(inputs))
    pending = sorted(decided or (), key=lambda d: d[0])
    cand = _candidates(inputs, sched, policy.first_day)
    cand = map(_Cand._make, zip(*(cand[f].tolist() for f in _Cand._fields)))
    i = 0
    for raised, batch in itertools.groupby(cand, key=lambda c: c.raised_at):
        while i < len(pending) and pending[i][0] < raised:
            shift.apply(pending[i])
            i += 1
        fired = shift.raise_alerts(raised, batch)
        if decided is None:
            shift.investigate(fired)
    for d in pending[i:]:
        shift.apply(d)
    return shift.run(label(sched), soc.AUTO if decided is None else soc.MANUAL)


def _frame(rows, table):
    """A run table with integer times, also when empty, so DuckDB compares them with the logs' times."""
    df = pd.DataFrame(rows, columns=soc.COLUMNS[table])
    ints = [c for c in df.columns if c in ("time", "day", "hour") or c.endswith("_at")]
    return df.astype({c: "int64" for c in ints})


def _eradicated(w, actions):
    """Red team logons by a reset account or from an isolated host after its first cut-off, with that action."""
    first = {}
    for action_id, _, kind, target, start, _ in actions:
        first.setdefault((kind, target), (start, action_id))
    rows = []
    for p in np.flatnonzero(w.rt):
        key = w.key(p)
        hits = [first[k] for k in ((soc.RESET_ACCOUNT, key[1]), (soc.ISOLATE_HOST, key[2])) if k in first]
        hits = [h for h in hits if h[0] <= key[0]]
        if hits:
            rows.append((*key, min(hits)[1]))
    return _frame(rows, "eradicated")


def blocked_by_replay(run, inputs):
    """Which logons of touch the replay's own rule blocks under the run's actions; must equal soc_state's rule."""
    w = _World(inputs)
    for a in run.actions.itertuples(index=False):
        w.cut_off(a.kind, a.target, a.start_at, a.end_at)
    return np.array([w.blocked(p) for p in range(len(inputs.touch))], dtype=bool)


def metrics(run, inputs, until=None, outside=0):
    """The run's numbers of docs/soc-loop.md, counting only what happened up to `until` when given. outside: the
    blocked logons touch does not hold, which only cut-offs outside the red team's accounts and hosts block."""
    until = NEVER - 1 if until is None else until
    touch = inputs.touch[inputs.touch["time"] <= until]
    alerts = run.alerts[run.alerts["raised_at"] <= until]
    decided = alerts["verdict_at"] <= until
    blocked = ~touch.index.isin(soc.drop_blocked(touch, run).index)
    rt = touch["is_rt"].to_numpy(bool)
    malicious = alerts[decided & (alerts["verdict"] == soc.MALICIOUS)]
    per_day = {}
    for name, (lo, hi) in (("eval", EVAL_DAYS), ("quiet", QUIET_DAYS)):
        per_day[name] = round(float(alerts["day"].between(lo, hi).sum()) / (hi - lo + 1), 2)
    return {
        "alerts": len(alerts), "alerts_open": int((~decided).sum()), "alerts_malicious": len(malicious),
        "alerts_per_day_eval": per_day["eval"], "alerts_per_day_quiet": per_day["quiet"],
        "first_malicious_at": int(malicious["verdict_at"].min()) if len(malicious) else None,
        "rt_logons": int(rt.sum()), "rt_logons_blocked": int((rt & blocked).sum()),
        "rt_targets": touch.loc[rt, "dst_comp"].nunique(),
        "rt_targets_reached": touch.loc[rt & ~blocked, "dst_comp"].nunique(),
        "benign_blocked": int((~rt & blocked).sum()) + int(outside),
    }


# ---- the dashboard's entry points, cached per input files and session ------------------------------------------

def _stamp(root):
    paths = [_tv4_path(root, name) for name in TV4_FILES] + [Path(root) / SOC_DIR / n for n in INPUT_FILES]
    logons = Path(root) / REMOTE_LOGON
    return tuple(p.stat().st_mtime_ns for p in paths) + ((logons.stat().st_mtime_ns,) if logons.is_file() else ())


@functools.lru_cache(maxsize=2)
def _inputs(root, stamp, policy):
    return load_inputs(root, policy)


@functools.lru_cache(maxsize=1024)
def _remote_hour_logons(root, stamp, role, entity, hour_bin):
    """The logons of one entity-hour, read from remote_logon."""
    if role not in ROLES:
        raise ValueError(role)
    sql = (f"SELECT CAST(time AS BIGINT), src_user, src_comp, dst_comp "
           f"FROM read_parquet('{sql_path(Path(root) / REMOTE_LOGON)}') WHERE {role} = ? AND time BETWEEN ? AND ?")
    with duckdb.connect() as con:
        return tuple(con.execute(sql, [entity, hour_bin * HOUR_SECONDS + 1, (hour_bin + 1) * HOUR_SECONDS]).fetchall())


def _hour_logons(root, stamp, policy):
    if (Path(root) / REMOTE_LOGON).is_file():
        return functools.partial(_remote_hour_logons, root, stamp)
    return touch_hour_logons(_inputs(root, stamp, policy))


@functools.lru_cache(maxsize=64)
def _run(root, stamp, sched, policy, decided):
    return replay(_inputs(root, stamp, policy), sched, policy, decided, _hour_logons(root, stamp, policy))


def session_key(state):
    """What the session's run depends on, hashable for a cache: budget schedule, and the decisions on duty (None for
    the automatic team)."""
    return schedule(state), decisions(state) if mode(state) == soc.MANUAL else None


def run_for(root, key, policy=Policy()):
    """The run for a session_key(); None until the inputs exist. The run is shared between sessions: read it, never
    change it in place."""
    if root is None or missing_inputs(root):
        return None
    sched, decided = key
    return _run(str(root), _stamp(root), sched, policy, decided)


def current_run(root, state, policy=Policy()):
    """The run of the session's mode, budget schedule and decisions; None until the inputs exist."""
    return run_for(root, session_key(state), policy)


def suggested_targets(root, alert, policy=Policy()):
    """The policy's cut-offs for an alert judged malicious: every account, and every source host, in the logons of
    its alert hour."""
    root, stamp = str(root), _stamp(root)
    role = _role(_inputs(root, stamp, policy), alert["kind"])
    hour_bin = (hour_end_second(int(alert["day"]), int(alert["hour"])) - 1) // HOUR_SECONDS
    logons = _hour_logons(root, stamp, policy)(role, str(alert["entity"]), hour_bin)
    return ([(soc.RESET_ACCOUNT, u) for u in sorted({k[1] for k in logons})]
            + [(soc.ISOLATE_HOST, s) for s in sorted({k[2] for k in logons})])


@functools.lru_cache(maxsize=64)
def _outside(root, actions, rt_users, rt_hosts, until):
    """Logons outside touch that these cut-offs block, up to `until`: a scan of remote_logon."""
    cut = soc.SocRun("outside", _frame([], "alerts"), _frame(list(actions), "actions"), _frame([], "eradicated"),
                     _frame([], "confirmed"))
    with duckdb.connect() as con:
        con.execute(f"CREATE VIEW remote_logon AS SELECT * FROM read_parquet('{sql_path(Path(root) / REMOTE_LOGON)}')")
        soc.register(con, cut)
        con.register("rt_users", pd.DataFrame({"name": list(rt_users)}))
        con.register("rt_hosts", pd.DataFrame({"name": list(rt_hosts)}))
        sql = ("SELECT count(*) FROM remote_logon l WHERE l.time >= ? AND l.time <= ? "
               "AND l.src_user NOT IN (SELECT name FROM rt_users) AND l.src_comp NOT IN (SELECT name FROM rt_hosts) "
               f"AND l.dst_comp NOT IN (SELECT name FROM rt_hosts) AND ({soc.blocked_sql('l')})")
        bounds = [int(cut.actions["start_at"].min()), min(int(cut.actions["end_at"].max()) - 1, int(until))]
        return con.execute(sql, bounds).fetchall()[0][0]


def scorecard(root, state, now, policy=Policy()):
    """The analyst on duty against the automatic team, under the session's budget schedule, counting up to now: one
    row each. Cut-offs outside the red team's accounts and hosts are counted with a scan of remote_logon, a few
    seconds the first time."""
    if root is None or missing_inputs(root):
        return None
    root, stamp, sched = str(root), _stamp(root), schedule(state)
    inputs = _inputs(root, stamp, policy)
    mine = _run(root, stamp, sched, policy, decisions(state))
    team = _run(root, stamp, sched, policy, None)
    rt = inputs.touch[inputs.touch["is_rt"]]
    users, hosts = tuple(sorted(set(rt["src_user"]))), tuple(sorted(set(rt["src_comp"])))
    acts = mine.actions[mine.actions["start_at"] <= now]
    beyond = acts[~(((acts["kind"] == soc.RESET_ACCOUNT) & acts["target"].isin(users))
                    | ((acts["kind"] == soc.ISOLATE_HOST) & acts["target"].isin(hosts)))]
    outside = 0
    if len(beyond) and (Path(root) / REMOTE_LOGON).is_file():
        outside = _outside(root, tuple(beyond.itertuples(index=False, name=None)), users, hosts, int(now))
    return pd.DataFrame([{"who": "you", **metrics(mine, inputs, now, outside)},
                         {"who": "automatic team", **metrics(team, inputs, now)}])


def sweep(root, policy=Policy(), budgets=BUDGETS, until=None):
    """One row of metrics per fixed budget for the automatic team, for V7's trade-off; None until the inputs
    exist."""
    if root is None or missing_inputs(root):
        return None
    stamp = _stamp(root)
    inputs = _inputs(str(root), stamp, policy)
    rows = [{"budget": b, **metrics(_run(str(root), stamp, ((0, b),), policy, None), inputs, until)} for b in budgets]
    return pd.DataFrame(rows)
