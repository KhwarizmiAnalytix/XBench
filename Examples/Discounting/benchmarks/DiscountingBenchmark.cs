// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

using XBench;
using Library = Discounting.Discounting;

public static class DiscountingBenchmark
{
    public static void Main()
    {
        double[] times = { 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0 };

        var bench = new Runner("discounting");
        bench.Run("discount_factor", () => Library.DiscountFactor(0.03, 5.0));
        bench.Run("discount_factors", () => Library.DiscountFactors(0.03, times));
        bench.Run("annuity_30y", () => Library.Annuity(0.03, 30));
        bench.Write();
    }
}
