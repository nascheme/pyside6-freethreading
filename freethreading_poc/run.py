#!/usr/bin/env python
# Copyright (C) 2026 The Qt Company Ltd.
# SPDX-License-Identifier: LicenseRef-Qt-Commercial OR GPL-3.0-only WITH Qt-GPL-exception-1.0
"""
Free-threading A/B proof harness (PoC).

Runs every stress scenario twice against the SAME free-threaded binary:
  * mode "no-lock"  (PYSIDE_OWN_GIL=0) -> the ObjectGraphGuard is disabled
  * mode "own-gil"  (PYSIDE_OWN_GIL=1) -> the guard is active

Each scenario is launched as a fresh subprocess REPEATS times. A subprocess
that dies from a signal (SIGSEGV/SIGABRT -> negative return code) is a real
C++ data race. The proof we want:

    no-lock  -> crashes    AND    own-gil -> clean

Point PY / QT_DIR / BUILD_DIR below at the build you want to test, or override
via env. Must be run from the pyside-setup checkout root.
"""

from __future__ import annotations
from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

PY = os.environ.get(
    "STRESS_PYTHON",
    "/Users/tismer/.pyenv/versions/3.15.0b3t-debug/bin/python3")
QT_DIR = os.environ.get("QT_DIR", "/Users/tismer/Qt/6.12.0/macos")
BUILD = REPO / "build" / "qfpdp-py3.15-qt6.12.0-64bit-debug" / "build"
PKG = REPO / "build" / "qfpdp-py3.15-qt6.12.0-64bit-debug" / "package_for_wheels"

REPEATS = int(os.environ.get("REPEATS", "10"))
TIMEOUT = int(os.environ.get("STRESS_TIMEOUT", "120"))
SCENARIOS = ["shared_parent", "destroy_race", "reparent", "shared_delete"]
MODES = [("no-lock", "0"), ("own-gil", "1")]


def base_env(own_gil: str) -> dict:
    env = dict(os.environ)
    env.update(
        BUILD_DIR=os.fspath(BUILD),
        QT_DIR=QT_DIR,
        PYSIDE_DISABLE_INTERNAL_QT_CONF="1",
        QT_NO_GLIB="1",
        PYTHONPATH=os.fspath(PKG),
        PYSIDE_OWN_GIL=own_gil,
    )
    return env


def classify(rc: int) -> str:
    if rc == 0:
        return "ok"
    if rc < 0:
        return f"CRASH({signal.Signals(-rc).name})"
    if rc == 3:
        return "pyerr"
    if rc == 124:
        return "HANG"
    return f"exit{rc}"


def run_one(scenario: str, own_gil: str) -> str:
    try:
        p = subprocess.run(
            [PY, os.fspath(REPO / "freethreading_poc" / "stress.py"), scenario],
            env=base_env(own_gil), cwd=os.fspath(REPO),
            capture_output=True, timeout=TIMEOUT)
        return classify(p.returncode)
    except subprocess.TimeoutExpired:
        return "HANG"


def main() -> int:
    print(f"python : {PY}")
    print(f"build  : {BUILD}")
    print(f"repeats: {REPEATS}  timeout: {TIMEOUT}s  "
          f"threads: {os.environ.get('STRESS_THREADS', '8')}  "
          f"iters: {os.environ.get('STRESS_ITERS', '6000')}")
    print()
    header = f"{'scenario':<16}" + "".join(f"{m:<12}" for m, _ in MODES)
    print(header)
    print("-" * len(header))

    verdicts = {}
    for scenario in SCENARIOS:
        cells = []
        for mode, own in MODES:
            results = [run_one(scenario, own) for _ in range(REPEATS)]
            crashes = sum(1 for r in results if r.startswith("CRASH")
                          or r == "HANG")
            others = sum(1 for r in results if r not in ("ok",)
                         and not (r.startswith("CRASH") or r == "HANG"))
            verdicts[(scenario, mode)] = (crashes, others, results)
            tag = "ok" if crashes == 0 and others == 0 else \
                  f"{crashes}CRASH" if crashes else f"{others}err"
            cells.append(f"{tag}/{REPEATS}")
        print(f"{scenario:<16}" + "".join(f"{c:<12}" for c in cells))

    # verdict
    print()
    nolock_crashes = sum(verdicts[(s, "no-lock")][0] for s in SCENARIOS)
    owngil_crashes = sum(verdicts[(s, "own-gil")][0] for s in SCENARIOS)
    print(f"no-lock crashes+hangs: {nolock_crashes}")
    print(f"own-gil crashes+hangs: {owngil_crashes}")
    if nolock_crashes > 0 and owngil_crashes == 0:
        print("\nPROVEN: the object-graph races without the lock and is stable "
              "with it.")
        return 0
    if nolock_crashes == 0:
        print("\nINCONCLUSIVE: no-lock did not crash -> stress not aggressive "
              "enough, or the interpreter already covers this. Raise "
              "STRESS_ITERS/STRESS_THREADS/REPEATS.")
        return 1
    print("\nFAILED: own-gil still crashes -> guard coverage incomplete.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
