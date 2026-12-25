# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

import importlib

import xbench

# CMake builds this module, so linters cannot find it: plain `import` works too.
discounting = importlib.import_module("discounting")

times = [0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0]

bench = xbench.Runner("discounting")
bench.run("discount_factor", lambda: discounting.discount_factor(0.03, 5.0))
bench.run("discount_factors", lambda: discounting.discount_factors(0.03, times))
bench.run("annuity_30y", lambda: discounting.annuity(0.03, 30))
bench.write()
