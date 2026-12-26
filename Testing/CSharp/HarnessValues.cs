// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
using System;
using System.Collections.Generic;
using System.Threading;
using XBench;

/// <summary>The same cases as HarnessValues.cpp, HarnessValues.java and test_harness.py.</summary>
public static class HarnessValues
{
    public static void Main()
    {
        var bench = new Runner("harness");
        double gpuTimeNs = 0;
        bench.Context("threads", 4);
        bench.Context("blas", "none");
        bench.Counter("gpu_time_ns", () => gpuTimeNs);
        bench.Run("real", () => 0.1);
        bench.Run("whole", () => 9.0);
        bench.Run("tiny", () => 1e-300);
        bench.Run("nan", () => double.NaN);
        bench.Run("infinities", () => new[] { double.PositiveInfinity, double.NegativeInfinity });
        bench.Run("integer", () => 9007199254740993L);
        bench.Run("flags", () => new[] { true, false });
        bench.Run("text", () => "a\"b\\c\n\u00e9");
        bench.Run("empty", () => new double[0]);
        bench.Run("matrix", () => new[] { new[] { 1.0, 2.5 }, new[] { 3.0, 4.0 } }, 4);
        bench.Run("named", () => new SortedDictionary<string, double> { ["df"] = 0.5, ["rate"] = 2.0 });
        bench.Run("wait", () =>
        {
            Thread.Sleep(2);
            gpuTimeNs += 1e6;
            return true;
        });
        try
        {
            bench.Run("real", () => 0.1);
        }
        catch (ArgumentException)
        {
            bench.Write();
            return;
        }
        throw new Exception("a case defined twice was accepted");
    }
}
