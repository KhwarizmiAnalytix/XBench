// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

import discounting.Discounting;
import xbench.Runner;

public class DiscountingBenchmark {
    public static void main(String[] args) {
        double[] times = {0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0};

        var bench = new Runner("discounting");
        bench.run("discount_factor", () -> Discounting.discountFactor(0.03, 5.0));
        bench.run("discount_factors", () -> Discounting.discountFactors(0.03, times));
        bench.run("annuity_30y", () -> Discounting.annuity(0.03, 30));
        bench.write();
    }
}
