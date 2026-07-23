# Copyright (C) 2023 The Qt Company Ltd.
# SPDX-License-Identifier: LicenseRef-Qt-Commercial OR GPL-3.0-only WITH Qt-GPL-exception-1.0
from __future__ import annotations

import gc
import os
import sys
import unittest

from functools import partial
from pathlib import Path
sys.path.append(os.fspath(Path(__file__).resolve().parents[1]))
from init_paths import init_test_paths
init_test_paths(False)

from PySide6.QtWidgets import QWidget
from helper.usesqapplication import UsesQApplication


have_debug = hasattr(sys, "gettotalrefcount")


class LeakerLambda():
    def __init__(self, widget):
        widget.windowIconChanged.connect(lambda *args: None)


class LeakerFunctoolsPartial():
    def __init__(self, widget):
        widget.windowIconChanged.connect(partial(int, 0))


class TestBugPYSIDE2299(UsesQApplication):
    def leak(self, leaker):
        widget = QWidget()

        # Warm up to steady state before measuring. The first bulk of connects
        # triggers one-time process initialization (metaobject registration,
        # string interning, the sender-deletion tracker) that would otherwise
        # leak into the measurement window -- notably on the limited-API build,
        # where a single warm-up connect leaves ~300 refs on the first pass but
        # zero on every subsequent one.
        for _ in range(1000):
            leaker(widget)
        gc.collect()

        refs_before = sys.gettotalrefcount()
        for _ in range(1000):
            leaker(widget)
        gc.collect()
        refs_after = sys.gettotalrefcount()

        self.assertAlmostEqual(refs_after - refs_before, 0, delta=10)

    @unittest.skipUnless(have_debug, "You need a debug build")
    def test_lambda(self):
        self.leak(LeakerLambda)

    # A functools.partial carries no code object, so two of them built from the
    # same arguments cannot be recognized as interchangeable and every connect
    # adds another connection. Deduplicating them needs the connection key to
    # cover the partial's function and arguments, which an earlier attempt got
    # wrong (PYSIDE-2346). Kept as an expected failure so that a future fix
    # reports an unexpected success instead of going unnoticed.
    @unittest.expectedFailure
    @unittest.skipUnless(have_debug, "You need a debug build")
    def test_functools_partial(self):
        self.leak(LeakerFunctoolsPartial)


if __name__ == '__main__':
    unittest.main()
