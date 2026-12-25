// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import xbench.Runner;

/** The same cases as HarnessValues.cpp, HarnessValues.cs and test_harness.py. */
public class HarnessValues {
    public static void main(String[] args) {
        var bench = new Runner("harness");
        bench.run("real", () -> 0.1);
        bench.run("whole", () -> 9.0);
        bench.run("tiny", () -> 1e-300);
        bench.run("nan", () -> Double.NaN);
        bench.run("infinities",
                () -> new double[] {Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY});
        bench.run("integer", () -> 9007199254740993L);
        bench.run("flags", () -> List.of(true, false));
        bench.run("text", () -> "a\"b\\c\n\u00e9");
        bench.run("empty", () -> new double[0]);
        bench.run("matrix", () -> new double[][] {{1.0, 2.5}, {3.0, 4.0}});
        bench.run("named", () -> new TreeMap<>(Map.of("df", 0.5, "rate", 2.0)));
        try {
            bench.run("real", () -> 0.1);
        } catch (IllegalArgumentException e) {
            bench.write();
            return;
        }
        throw new AssertionError("a case defined twice was accepted");
    }
}
