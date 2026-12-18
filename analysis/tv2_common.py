"""Shared workload and canonical comparison for all three engines."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
AUTH_SQL = (HERE / "sql/hourly_auth.sql").read_text()
FLOW_SQL = (HERE / "sql/hourly_flows.sql").read_text()


def input_files(root, days):
    root = Path(root).resolve()
    manifest = json.loads((root / "inputs.json").read_text())
    selected = [r for r in manifest["files"] if r["day"] <= days]
    auth = [(root / r["layer"] / r["path"]).as_posix() for r in selected if r["layer"] == "clean"]
    flows = [(root / r["layer"] / r["path"]).as_posix() for r in selected if r["layer"] == "raw"]
    if not auth or not flows:
        raise ValueError("Both clean auth and raw flows inputs are required")
    for path in auth + flows:
        if root not in Path(path).parents or not Path(path).is_file():
            raise ValueError("Missing or escaping input path")
    return auth, flows, selected


def canonical(auth_rows, flow_rows):
    values = {}
    for hour, count in auth_rows:
        values.setdefault(int(hour), [0, 0, 0])[0] = int(count)
    for hour, count, size in flow_rows:
        values.setdefault(int(hour), [0, 0, 0])[1:] = [int(count), int(size)]
    return [[hour, *values[hour]] for hour in sorted(values)]


def result_hash(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def duckdb_workload(auth, flows, memory="1GB"):
    import duckdb
    with duckdb.connect() as con:
        con.execute("SET threads=2")
        con.execute("SET memory_limit=?", [memory])
        con.execute("SET preserve_insertion_order=false")
        con.execute("SET max_temp_directory_size='1GB'")
        con.read_parquet(auth, hive_partitioning=False).create_view("auth")
        con.read_parquet(flows, hive_partitioning=False).create_view("flows")
        a = con.execute(AUTH_SQL).fetchall()
        f = con.execute(FLOW_SQL).fetchall()
    return canonical(a, f)
