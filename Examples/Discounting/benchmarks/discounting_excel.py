# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Calls the Excel add-in through XBind's mock Excel host, without Excel.

    python discounting_excel.py <add-in> <folder with the DLLs it loads>

The speed includes the mock host, which is Python: compare it only with itself.
"""

import importlib
import os
import sys
from typing import Any

import xbench

sys.path.insert(0, os.environ["XBIND_MOCK_EXCEL_DIR"])
if sys.platform == "win32":
    dll_directory = os.add_dll_directory(sys.argv[2])
call = importlib.import_module("mock_excel").Excel(sys.argv[1]).call

times = [[0.25], [0.5], [1.0], [2.0], [5.0], [10.0], [30.0]]


def column(cells: Any) -> list[float]:
    return [row[0] for row in cells]


bench = xbench.Runner("discounting", "excel")
bench.run("discount_factor", lambda: call("DISCOUNTING.DISCOUNT_FACTOR", 0.03, 5.0))
bench.run(
    "discount_factors",
    lambda: column(call("DISCOUNTING.DISCOUNT_FACTORS", 0.03, times)),
)
bench.run("annuity_30y", lambda: call("DISCOUNTING.ANNUITY", 0.03, 30))
bench.write()
