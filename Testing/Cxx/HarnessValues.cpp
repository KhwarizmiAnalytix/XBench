// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#include <chrono>
#include <cstdint>
#include <iostream>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>
#include <xbench/allocations.h>
#include <xbench/xbench.h>

// The same cases as HarnessValues.java, HarnessValues.cs and test_harness.py.
// An exception ends the program with an error, which `xbench run` reports.
// NOLINTNEXTLINE(bugprone-exception-escape)
int main()
{
    xbench::runner bench("harness", "cpp");
    double         gpu_time_ns = 0;
    bench.context("threads", 4);
    bench.context("blas", "none");
    bench.counter("gpu_time_ns", [&] { return gpu_time_ns; });
    xbench::count_allocations(bench);
    bench.run("real", [] { return 0.1; });
    bench.run("whole", [] { return 9.0; });
    bench.run("tiny", [] { return 1e-300; });
    bench.run("nan", [] { return std::numeric_limits<double>::quiet_NaN(); });
    bench.run("infinities",
        []
        {
            const double inf = std::numeric_limits<double>::infinity();
            return std::vector<double>{inf, -inf};
        });
    bench.run("integer", [] { return std::int64_t{9007199254740993}; });
    bench.run("flags", [] { return std::vector<bool>{true, false}; });
    bench.run("text", [] { return std::string("a\"b\\c\n\u00e9"); });
    bench.run("empty", [] { return std::vector<double>{}; });
    bench.run("matrix", [] { return std::vector<std::vector<double>>{{1.0, 2.5}, {3.0, 4.0}}; }, 4);
    bench.run("named", [] { return std::map<std::string, double>{{"df", 0.5}, {"rate", 2.0}}; });
    bench.run("wait",
        [&]
        {
            std::this_thread::sleep_for(std::chrono::milliseconds(2));
            gpu_time_ns += 1e6;
            return true;
        });
    try
    {
        bench.run("real", [] { return 0.1; });
        std::cerr << "a case defined twice was accepted\n";
        return 1;
    }
    catch (const std::invalid_argument&)
    {
        bench.write();
    }
}
