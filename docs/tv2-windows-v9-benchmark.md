# TV2 V9: Windows single-host benchmark handoff

This run measures DuckDB on the separate Windows 16 GB / Ryzen 7800X3D host.
It does not set up Spark, Docker, WSL2, SSH or a multi-host cluster. Keep all
generated data and results on drive D; do not edit the original source files.
The 60-second full-refresh target is proposed for comparison, not yet an
agreed operational requirement.

## Inputs

The [group Drive folder](https://drive.google.com/drive/folders/1gABleeMqshVsCyWX6HdyugsPwcM6rDuk)
contains eight archives named `TV2_V9_BASE_1X_P01_OF_08_2026-12-17.zip` through
`TV2_V9_BASE_1X_P08_OF_08_2026-12-17.zip`. They hold the projected query columns
from the same real 58-day snapshot used on the Mac. Part 1 also holds
`inputs.json` and `network_hourly.parquet`. Extract **all eight** to the same
`D:\lanl-v9\base1` directory. Check each archive SHA-256 before extraction:

| Part | SHA-256 |
| ---: | --- |
| [01](https://drive.google.com/file/d/1pCmQ6zxTZtjFPABsiwCguJYrNr5y0APj/view) | `90a6473ed4e4fd8669c0e761a5a3b5637a3eb962842a9fe82302aaf8294aaf12` |
| [02](https://drive.google.com/file/d/1ymqoHt7QtOuk7jVULMEXY-gjm78UsSKt/view) | `8453475543d648581c3ac73d94888419f88c2d0a1390453e8fd244bab2f4314a` |
| [03](https://drive.google.com/file/d/1mhYhuaVGf6-KNfxPVZudxSWY7H7nGj8Y/view) | `527e92e7c95cb54dec1ca47fee8e233997c28daf53e899b445baaad4d1f22883` |
| [04](https://drive.google.com/file/d/1-a8cMcUT-i_HA0RqAZV5O-jEHz7rBDQj/view) | `6a828aebd6fcc2850efcd5db9d6b69dc8226da1c04722a0540e2a647e9d6dac6` |
| [05](https://drive.google.com/file/d/1BjFKL_LNI-Fx_1sWr0_t4TSwByepvoTW/view) | `25ae9712cd3b8faba852875bb5a08696a380d0a4e80d91b1803ebb93a11a000a` |
| [06](https://drive.google.com/file/d/12VS64Faszjz9vQauWrTBY4JrOnf1IBaF/view) | `867ff7bac1a329e4fcea72c7ad4ee1e662c6473b62a64661924055b048860855` |
| [07](https://drive.google.com/file/d/14zQS24gz_mfcYKikSoH4A0zHO0_XP4BI/view) | `5b1d70db97d37f34599e833cc9acdb2c630074dc5ef37e726f66de73f4683c6b` |
| [08](https://drive.google.com/file/d/1v_qx9yxrY293zeglVJcg26pL62IW8tfq/view) | `54eebf67afc14c3511ab91e8ca2102e06a781aa70815c7ec4aced51dc7bfc46b` |

Before running, confirm that the extracted `inputs.json` lists 58 clean-auth
days and all 87 Parquet files exist. The eight archives total about 615 MB.
The generated 32× projected inputs need about 20 GB more on drive D.

## Code and environment

Use the group's `manh-dev` branch of
[`Nov17th/lanl-lateral-movement`](https://github.com/Nov17th/lanl-lateral-movement).
Use Python 3.12 if available and an isolated environment. The DuckDB-only
scripts need `duckdb==2.0.0`, `pandas==3.1.1`, `pyarrow==26.0.1` and
`psutil==7.2.2`; PySpark and Java are not needed for this phase. If Python or
the repo is absent, report the missing prerequisite before installing a new
system-level tool.

From the repository directory, after creating and activating the environment:

```powershell
python analysis/make_v9_scale_inputs.py --source D:\lanl-v9\base1 --out D:\lanl-v9\scale32 --copies 32 --min-free-gib 30
python analysis/run_v9_scale.py --inputs D:\lanl-v9\scale32 --hourly D:\lanl-v9\base1\network_hourly.parquet --out D:\lanl-v9\results --copies 1 8 16 32 --engines duckdb --repeats 3 --rss-limit-gib 4 --timeout 300
```

Every successful run must have `status=ok`, which includes a complete output
hash check against the V1 hourly aggregate. Retain `scale_results.csv`,
`scale_results.parquet`, `scale_metadata.json` and worker logs. Report the
median and min–max total time, maximum sampled RSS, input rows and compressed
input bytes at each copy count. Compare these with the Mac measurements in
[`reports/tv2/v9-capacity-recheck.md`](../reports/tv2/v9-capacity-recheck.md).
Do not translate copy count into real LANL days: copies repeat and time-shift
the same observations. The Windows-generated Parquet files may not be
byte-identical to the Mac files; record actual input bytes and software
versions before comparing hosts.
