#!/usr/bin/env python3
"""Check the local TV2 environment without downloading data or starting HDFS."""
import importlib.metadata
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def main():
    failures = []

    def check(name, ok, detail):
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        if not ok:
            failures.append(name)

    check("Python", sys.version_info >= (3, 11),
          f"{platform.python_version()} ({platform.machine()}); requires 3.11+")

    for line in (ROOT / "requirements.txt").read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        package, expected = line.strip().split("==", 1)
        try:
            installed = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            installed = "not installed"
        check(package, installed == expected, f"{installed}; expected {expected}")

    for name in ("LANL_OUT", "LANL_CLEAN", "LANL_CURATED"):
        value = os.environ.get(name)
        if not value:
            check(name, False, "not set; export variables from .env first")
            continue
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = ROOT / path
        path = path.resolve()
        outside = not (path == ROOT or ROOT in path.parents)
        check(name, path.is_dir() and outside,
              f"{path}; must be an existing directory outside the repository")

    free = shutil.disk_usage(ROOT).free
    check("Free disk on repository volume", free >= 50 * 1024**3,
          f"{free / 1024**3:.1f} GiB; reserve at least 50 GiB for local HDFS work")

    docker = shutil.which("docker")
    if not docker:
        for app in (Path("/Applications/Docker.app"),
                    Path.home() / "Applications/Docker.app"):
            candidate = app / "Contents/Resources/bin/docker"
            if candidate.is_file():
                docker = str(candidate)
                break
    check("Docker CLI", bool(docker), docker or "not installed / not on PATH")

    if docker:
        commands = (
            ("Docker client", [docker, "--version"]),
            ("Docker Compose", [docker, "compose", "version"]),
            ("Docker engine", [docker, "info", "--format",
                               "{{.ServerVersion}} / {{.OSType}} / {{.Architecture}} / RAM={{.MemTotal}}"]),
        )
        for name, command in commands:
            try:
                result = subprocess.run(command, capture_output=True, text=True, timeout=20)
                detail = (result.stdout + result.stderr).strip()
                check(name, result.returncode == 0, detail)
            except (OSError, subprocess.TimeoutExpired) as error:
                check(name, False, str(error))

    print("\nThis check does not start containers or validate LANL data.")
    if failures:
        print("Environment needs attention: " + ", ".join(failures))
        return 1
    print("Environment is ready for phase 2.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
