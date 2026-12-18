"""Common-root consumers and explicit storage-laptop overrides must both work."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pandas as pd
from dashboard import tv2_data
from infra.check_environment import data_path_checks


class DataPathChecks(unittest.TestCase):
    def test_lanl_out_alone_loads_curated_products(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"LANL_OUT": folder}, clear=True):
            product = Path(folder) / "curated/tv2"
            product.mkdir(parents=True)
            pd.DataFrame({"hour_bin": [0], "auth_logons": [3]}).to_parquet(product / "network_hourly.parquet")
            (product / "network_metadata.json").write_text(json.dumps({"relative_hours": 1}))
            self.assertEqual(tv2_data.load("network_hourly.parquet").auth_logons.tolist(), [3])
            self.assertEqual(tv2_data.metadata("network_metadata.json")["relative_hours"], 1)
            self.assertTrue(all(ok for _, ok, _ in data_path_checks(os.environ)))

    def test_explicit_curated_override_wins(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,
                {"LANL_OUT": str(Path(folder) / "raw"), "LANL_CURATED": str(Path(folder) / "separate")}, clear=True):
            self.assertEqual(tv2_data.directory(), Path(folder) / "separate/tv2")

    def test_empty_optional_values_use_defaults(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,
                {"LANL_OUT": folder, "LANL_CURATED": "", "LANL_CLEAN": ""}, clear=True):
            self.assertEqual(tv2_data.directory(), Path(folder) / "curated/tv2")
            self.assertTrue(all(ok for _, ok, _ in data_path_checks(os.environ)))

    def test_required_root_and_explicit_bad_paths_are_rejected(self):
        self.assertFalse(dict((name, ok) for name, ok, _ in data_path_checks({}))["LANL_OUT"])
        with tempfile.TemporaryDirectory() as folder:
            results = data_path_checks({"LANL_OUT": folder, "LANL_CLEAN": str(ROOT)})
            self.assertFalse(dict((name, ok) for name, ok, _ in results)["LANL_CLEAN"])

    @unittest.skipIf(os.name == "nt", "infra/hdfs is a bash wrapper for the Docker host and needs POSIX paths")
    def test_hdfs_wrapper_supports_default_and_explicit_clean_mounts(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            repo = base / "repo"
            (repo / "infra").mkdir(parents=True)
            (base / "out/clean").mkdir(parents=True)
            (base / "separate-clean").mkdir()
            wrapper = repo / "infra/hdfs"
            shutil.copy2(ROOT / "infra/hdfs", wrapper)
            tools = base / "bin"
            tools.mkdir()
            docker = tools / "docker"
            docker.write_text('#!/bin/sh\nprintf "%s\\n" "$LANL_OUT" "$LANL_CLEAN"\n')
            docker.chmod(0o755)
            for override in (None, "../separate-clean"):
                with self.subTest(override=override):
                    config = "LANL_OUT=../out\n"
                    if override:
                        config += "LANL_CLEAN=" + override + "\n"
                    (repo / ".env").write_text(config)
                    env = {**os.environ, "PATH": str(tools) + os.pathsep + os.environ["PATH"]}
                    env.pop("LANL_CLEAN", None)
                    result = subprocess.check_output(["bash", str(wrapper), "config"], env=env, text=True)
                    expected = base / ("separate-clean" if override else "out/clean")
                    self.assertEqual(result.splitlines(), [str(base / "out"), str(expected)])


if __name__ == "__main__":
    unittest.main()
