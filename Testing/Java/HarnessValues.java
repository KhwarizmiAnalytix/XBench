// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.locks.LockSupport;
import xbench.Runner;

/** The same cases as HarnessValues.cpp, HarnessValues.cs and test_harness.py. */
public class HarnessValues {
    public static void main(String[] args) {
        var bench = new Runner("harness");
        var gpuTimeNs = new double[1];
        bench.context("threads", 4);
        bench.context("blas", "none");
        bench.counter("gpu_time_ns", () -> gpuTimeNs[0]);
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
        bench.run("matrix", () -> new double[][] {{1.0, 2.5}, {3.0, 4.0}}, 4);
        bench.run("named", () -> new TreeMap<>(Map.of("df", 0.5, "rate", 2.0)));
        bench.run("wait", () -> {
            LockSupport.parkNanos(2_000_000);
            gpuTimeNs[0] += 1e6;
            return true;
        });
        try {
            bench.run("real", () -> 0.1);
        } catch (IllegalArgumentException e) {
            bench.write();
            return;
        }
        throw new AssertionError("a case defined twice was accepted");
    }
}
