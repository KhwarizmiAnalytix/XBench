// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

#include "discounting_capi.h"

#include <cstdint>
#include <stdexcept>
#include <xbench/xbench.h>

namespace
{
double checked(std::int32_t status, double value)
{
    if (status != XSIGMA_OK)
    {
        throw std::runtime_error("the C ABI returned an error");
    }
    return value;
}
}  // namespace

// The scalar functions only: a vector crosses the C ABI in a packed format that each
// language binding has its own code for.
// An exception ends the program with an error, which `xbench run` reports.
// NOLINTNEXTLINE(bugprone-exception-escape)
int main()
{
    using xbench::opaque;

    xbench::runner bench("discounting", "capi");
    bench.run("discount_factor",
        []
        {
            double     value = 0.0;
            const auto status =
                discounting_discount_factor__double_double(opaque(0.03), opaque(5.0), &value);
            return checked(status, value);
        });
    bench.run("annuity_30y",
        []
        {
            double     value = 0.0;
            const auto status =
                discounting_annuity__double_int(opaque(0.03), opaque(std::int64_t{30}), &value);
            return checked(status, value);
        });
    bench.write();
}
