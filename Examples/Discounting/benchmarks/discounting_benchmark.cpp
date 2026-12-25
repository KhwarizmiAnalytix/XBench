// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

#include "discounting.h"

#include <vector>
#include <xbench/xbench.h>

// An exception ends the program with an error, which `xbench run` reports.
// NOLINTNEXTLINE(bugprone-exception-escape)
int main()
{
    using xbench::opaque;
    const std::vector<double> times{0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0};

    xbench::runner bench("discounting", "cpp");
    bench.run(
        "discount_factor", [&] { return discounting::discount_factor(opaque(0.03), opaque(5.0)); });
    bench.run(
        "discount_factors", [&] { return discounting::discount_factors(opaque(0.03), times); });
    bench.run("annuity_30y", [&] { return discounting::annuity(opaque(0.03), opaque(30)); });
    bench.write();
}
