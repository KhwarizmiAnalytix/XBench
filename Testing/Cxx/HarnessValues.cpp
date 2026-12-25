// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#include <cstdint>
#include <iostream>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>
#include <xbench/xbench.h>

// The same cases as HarnessValues.java, HarnessValues.cs and test_harness.py.
// An exception ends the program with an error, which `xbench run` reports.
// NOLINTNEXTLINE(bugprone-exception-escape)
int main()
{
    xbench::runner bench("harness", "cpp");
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
    bench.run("matrix", [] { return std::vector<std::vector<double>>{{1.0, 2.5}, {3.0, 4.0}}; });
    bench.run("named", [] { return std::map<std::string, double>{{"df", 0.5}, {"rate", 2.0}}; });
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
