#!/usr/bin/env python3
"""Verify raw/clean reads while one replica-holding DataNode is stopped."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from load_raw import HDFS, run  # noqa: E402


def now():
    return datetime.now(timezone.utc).isoformat()


def compose(*args):
    return subprocess.check_output([str(ROOT / "infra/hdfs"), *args],
                                   text=True, stderr=subprocess.STDOUT, timeout=150)


def containers():
    return [{k: c.get(k) for k in ("Service", "State", "Health")}
            for line in compose("ps", "--all", "--format", "json").splitlines()
            if line.strip() for c in [json.loads(line)] if c["Service"] != "volume-init"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    parser.add_argument("--raw-receipts", required=True, type=Path)
    parser.add_argument("--clean-receipts", required=True, type=Path)
    parser.add_argument("--hold-offline-seconds", type=int, default=90,
                        help="Leave time for screenshots; does not wait for dead-node expiry")
    args = parser.parse_args()
    evidence = args.evidence_dir.resolve()
    if evidence == ROOT or ROOT in evidence.parents:
        parser.error("Keep generated evidence outside Git")
    if not 0 <= args.hold_offline_seconds <= 120:
        parser.error("Keep the screenshot hold between 0 and 120 seconds")
    evidence.mkdir(parents=True, exist_ok=True)
    if (evidence / "result.json").exists():
        parser.error("Choose a new evidence directory to preserve the previous result")

    def save(name, value):
        (evidence / name).write_text(value if isinstance(value, str)
                                     else json.dumps(value, indent=2) + "\n")

    def snapshot(stage, check_blocks=False):
        state = containers()
        save(stage + "-containers.json", state)
        report = run("dfsadmin", "-report")
        save(stage + "-dfsadmin.txt", report)
        if check_blocks:
            fsck = run("fsck", "/lanl", "-files", "-blocks", "-locations")
            save(stage + "-fsck.txt", fsck)
            if "is HEALTHY" not in fsck or not re.search(r"Average block replication:\s*2\.0", fsck):
                raise RuntimeError("Cluster is not healthy with two replicas")
            for label in ("Under-replicated blocks", "Over-replicated blocks", "Mis-replicated blocks",
                          "Missing blocks", "Corrupt blocks", "Missing replicas"):
                values = re.findall(re.escape(label) + r":\s*(\d+)", fsck)
                if not values or any(int(value) != 0 for value in values):
                    raise RuntimeError("Unexpected fsck result: " + label)
            count = run("dfs", "-count", "/lanl")
            save(stage + "-count.txt", count)
            if [int(x) for x in count.split()[1:3]] != [277, 15797442731]:
                raise RuntimeError("Raw/clean inventory changed")
            return state, report, fsck
        return state, report, None

    def read_sample(stage, sample):
        started = time.monotonic()
        with tempfile.TemporaryFile(dir=evidence) as output:
            process = subprocess.run(HDFS + ["dfs", "-cat", sample["path"]], stdout=output,
                                     stderr=subprocess.PIPE, timeout=90)
            layer = sample["path"].split("/")[2]
            save(f"{stage}-{layer}-read.stderr.txt", process.stderr.decode(errors="replace"))
            if process.returncode:
                raise RuntimeError(process.stderr.decode(errors="replace")[-2000:])
            output.seek(0)
            digest = hashlib.file_digest(output, "sha256").hexdigest()
            size = output.seek(0, 2)
        matches = digest == sample["sha256"] and size == sample["size"]
        result = {"phase": stage, "path": sample["path"], "sha256": digest,
                  "bytes": size, "matches_receipt": matches, "exit_code": 0,
                  "elapsed_seconds": round(time.monotonic() - started, 3), "checked_at": now()}
        with (evidence / "readbacks.jsonl").open("a") as log:
            log.write(json.dumps(result) + "\n")
        with (evidence / "read-commands.txt").open("a") as log:
            log.write(f"[{stage}] hdfs dfs -cat {sample['path']} | sha256\n"
                      f"{'PASS' if matches else 'FAIL'} {digest}; bytes={size}; "
                      f"exit=0; {result['elapsed_seconds']} seconds\n")
        if not matches:
            raise RuntimeError("Read-back size/checksum mismatch: " + sample["path"])
        print(f"PASS {stage}: {sample['path']} SHA-256 {digest}", flush=True)
        return result

    state, report, fsck = snapshot("before", check_blocks=True)
    if len(state) != 4 or any(c["State"] != "running" or c["Health"] != "healthy" for c in state):
        raise RuntimeError("Start with all four services healthy")
    addresses = {part.split()[0]: re.search(r"Hostname: (\S+)", part)[1]
                 for part in report.split("Name: ")[1:]}
    samples = []
    for layer, receipt_path in (("raw", args.raw_receipts), ("clean", args.clean_receipts)):
        relative = "auth/day=1/data_0.parquet"
        path = f"/lanl/{layer}/{relative}"
        block = fsck.split(path + " ", 1)[1].split("\n\n", 1)[0]
        nodes = [addresses[a] for a in re.findall(r"DatanodeInfoWithStorage\[([^,]+),", block)]
        if len(nodes) != 2:
            raise RuntimeError("Expected a single-block sample with two replica locations")
        receipt = json.loads(receipt_path.read_text())[relative]
        samples.append({"path": path, "sha256": receipt["sha256"], "size": receipt["size"], "replica_nodes": nodes})
    common = set(samples[0]["replica_nodes"]) & set(samples[1]["replica_nodes"])
    if not common:
        raise RuntimeError("No shared DataNode for the selected raw and clean samples")
    node = sorted(common)[0]
    if node not in {"datanode1", "datanode2", "datanode3"}:
        raise RuntimeError("Unexpected DataNode service name")
    for sample in samples:
        sample["remaining_replica"] = next(n for n in sample["replica_nodes"] if n != node)
    plan = {"started_at": now(), "stopped_service": node, "samples": samples,
            "config": {k: run("getconf", "-confKey", k).strip() for k in
                       ("dfs.replication", "dfs.heartbeat.interval", "dfs.namenode.heartbeat.recheck-interval")}}
    save("test-plan.json", plan)
    results = [read_sample("before", sample) for sample in samples]
    stopped = False
    result = {"status": "RUNNING", "plan": plan, "readbacks": results}

    def interrupted(signum, frame):
        raise KeyboardInterrupt("Interrupted; restoring the stopped DataNode")

    signal.signal(signal.SIGTERM, interrupted)
    try:
        stopped = True  # Restore even if stop itself is interrupted.
        save("stop-command.txt", compose("stop", "-t", "10", node))
        result["offline_started_at"] = now()
        state, _, _ = snapshot("offline")
        if next(c for c in state if c["Service"] == node)["State"] != "exited":
            raise RuntimeError("The selected DataNode did not stop")
        if sum(c["State"] == "running" for c in state) != 3:
            raise RuntimeError("An unexpected additional service stopped")
        for sample in samples:
            results.append(read_sample("offline", sample))
        save("phase.json", {"phase": "offline_reads_passed", "stopped_service": node, "at": now()})
        print(f"OFFLINE READS PASS: {node} stopped; holding for screenshots", flush=True)
        until = time.monotonic() + args.hold_offline_seconds
        while time.monotonic() < until:
            if shutil.disk_usage(evidence).free < 3 * 1024**3:
                raise RuntimeError("Host disk reserve reached; restoring the DataNode")
            time.sleep(1)
        snapshot("offline-end")
    except BaseException as error:
        result["status"] = "FAIL"
        result["error"] = str(error)
        raise
    finally:
        if stopped:
            save("restore-command.txt", compose("up", "-d", "--no-deps", "--wait", "--wait-timeout", "120", node))
            result["restored_at"] = now()
        save("result.json", result)
        save("phase.json", {"phase": "restored", "at": now()})

    try:
        state, report, _ = snapshot("after", check_blocks=True)
        if any(c["State"] != "running" or c["Health"] != "healthy" for c in state) \
                or "Live datanodes (3):" not in report or "Dead datanodes (" in report:
            raise RuntimeError("Cluster did not return to three healthy DataNodes")
        for sample in samples:
            results.append(read_sample("after", sample))
        result.update(status="PASS", completed_at=now(), host_free_gib=round(shutil.disk_usage(evidence).free / 1024**3, 2),
                      live_datanodes_after=3, replication_after=2, files_after=277, bytes_after=15797442731,
                      scope="Short DataNode outage and replica reads; not dead-node expiry or automatic re-replication")
    except BaseException as error:
        result.update(status="FAIL", error=str(error))
        raise
    finally:
        save("result.json", result)
    save("phase.json", {"phase": "complete", "at": now()})
    print("PASS: six read-back checks; DataNode restored; cluster HEALTHY", flush=True)


if __name__ == "__main__":
    main()
