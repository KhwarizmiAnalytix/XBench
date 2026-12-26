// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

#pragma once

/// The C++ harness of xbench. It writes the same JSON as the Python, Java and C# ones.
///
///     int main()
///     {
///         xbench::runner bench("curves", "cpp");
///         bench.run("df", [&] { return curve.df(xbench::opaque(date)); });
///         bench.write();
///     }

#include <algorithm>
#include <charconv>
#include <chrono>
#include <cmath>
#include <concepts>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <functional>
#include <iostream>
#include <ranges>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <time.h>
#endif
#if defined(_MSC_VER) && !defined(__clang__)
#include <intrin.h>
#endif

namespace xbench
{
/// Makes the compiler assume that `value` is read.
template <class T> inline void do_not_optimize(const T& value)
{
#if defined(_MSC_VER) && !defined(__clang__)
    static const volatile void* volatile sink = nullptr;
    sink                                      = &value;
    _ReadWriteBarrier();
#else
    // NOLINTNEXTLINE(portability-no-assembler): emits no instruction; there is no other way
    asm volatile("" : : "g"(&value) : "memory");
#endif
}

/// Returns `value` in a way that hides it from the optimizer. Pass inputs through it, or an
/// inlined function of constants is computed at compile time and times as nothing.
template <class T> [[nodiscard]] inline T opaque(T value)
{
    do_not_optimize(value);
    return value;
}

namespace detail
{
inline void append_text(std::string& out, std::string_view text)
{
    out += '"';
    for (const char c : text)
    {
        if (c == '"' || c == '\\')
        {
            out += '\\';
            out += c;
        }
        else if (static_cast<unsigned char>(c) < 0x20)
        {
            char buffer[8];
            std::snprintf(buffer, sizeof buffer, "\\u%04x", static_cast<unsigned>(c));
            out += buffer;
        }
        else
        {
            out += c;
        }
    }
    out += '"';
}

template <std::floating_point T> void append_real(std::string& out, T value)
{
    // JSON has no such numbers; the other harnesses write the same text.
    if (std::isnan(value))
    {
        out += "\"NaN\"";
        return;
    }
    if (std::isinf(value))
    {
        out += value > 0 ? "\"Infinity\"" : "\"-Infinity\"";
        return;
    }
    char             buffer[64];
    const auto       end = std::to_chars(buffer, buffer + sizeof buffer, value).ptr;
    std::string_view text(buffer, static_cast<std::size_t>(end - buffer));
    out += text;
    // Keep a whole number a real one: integers are compared exactly.
    if (text.find_first_of(".e") == std::string_view::npos)
    {
        out += ".0";
    }
}

template <class T>
concept text_like = std::convertible_to<const T&, std::string_view>;

template <class T>
concept named_values = std::ranges::input_range<const T> && requires(const T& values) {
    { std::ranges::begin(values)->first } -> text_like;
    std::ranges::begin(values)->second;
};

/// Numbers, booleans, text, ranges of them, and ranges of (name, value) pairs such as std::map.
template <class T> void append(std::string& out, const T& value)
{
    if constexpr (std::same_as<T, bool>)
    {
        out += value ? "true" : "false";
    }
    else if constexpr (std::integral<T>)
    {
        out += std::to_string(value);
    }
    else if constexpr (std::floating_point<T>)
    {
        append_real(out, value);
    }
    else if constexpr (text_like<T>)
    {
        append_text(out, value);
    }
    else if constexpr (named_values<T>)
    {
        out += '{';
        const char* separator = "";
        for (const auto& [name, item] : value)
        {
            out += separator;
            append_text(out, name);
            out += ':';
            append(out, item);
            separator = ",";
        }
        out += '}';
    }
    else
    {
        static_assert(std::ranges::input_range<const T>, "xbench cannot record this type");
        out += '[';
        const char* separator = "";
        for (const auto& item : value)
        {
            out += separator;
            append(out, static_cast<std::ranges::range_value_t<const T>>(item));
            separator = ",";
        }
        out += ']';
    }
}

/// CPU time of this process, in nanoseconds. On Windows it advances in steps of about 16 ms.
inline double cpu_time_ns()
{
#if defined(_WIN32)
    FILETIME creation;
    FILETIME exit;
    FILETIME kernel;
    FILETIME user;
    GetProcessTimes(GetCurrentProcess(), &creation, &exit, &kernel, &user);
    const auto ticks = [](const FILETIME& t)
    { return (static_cast<std::uint64_t>(t.dwHighDateTime) << 32) | t.dwLowDateTime; };
    return 100.0 * static_cast<double>(ticks(kernel) + ticks(user));
#else
    timespec now{};
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &now);
    return 1e9 * static_cast<double>(now.tv_sec) + static_cast<double>(now.tv_nsec);
#endif
}

inline std::string environment_variable(const char* name, const char* fallback)
{
#if defined(_MSC_VER)
#pragma warning(suppress : 4996)
#endif
    const char* value = std::getenv(name);
    return value != nullptr ? value : fallback;
}

inline std::string compiler()
{
#if defined(__clang__)
    return "clang " + std::to_string(__clang_major__) + '.' + std::to_string(__clang_minor__) +
           '.' + std::to_string(__clang_patchlevel__);
#elif defined(__GNUC__)
    return "gcc " + std::to_string(__GNUC__) + '.' + std::to_string(__GNUC_MINOR__) + '.' +
           std::to_string(__GNUC_PATCHLEVEL__);
#elif defined(_MSC_VER)
    return "msvc " + std::to_string(_MSC_FULL_VER);
#else
    return "unknown compiler";
#endif
}

/// The widest vector instructions that the benchmark program is compiled for.
inline const char* simd()
{
#if defined(__AVX512F__)
    return "avx512";
#elif defined(__AVX2__)
    return "avx2";
#elif defined(__AVX__)
    return "avx";
#elif defined(__SSE2__) || defined(_M_X64)
    return "sse2";
#elif defined(__ARM_FEATURE_SVE)
    return "sve";
#elif defined(__ARM_NEON) || defined(_M_ARM64)
    return "neon";
#else
    return "none";
#endif
}
}  // namespace detail

/// Runs the benchmark cases of one suite in one language: "cpp", or "capi" for a program that
/// calls the C ABI.
class runner
{
public:
    runner(std::string_view suite, std::string_view language)
        : suite_(suite), language_(language),
          filter_(detail::environment_variable("XBENCH_FILTER", "")),
          values_only_(detail::environment_variable("XBENCH_VALUES_ONLY", "0") == "1"),
          repetitions_(std::stoi(detail::environment_variable("XBENCH_REPETITIONS", "5"))),
          min_time_ns_(1e6 * std::stod(detail::environment_variable("XBENCH_MIN_TIME_MS", "100")))
    {
        context("simd", detail::simd());
    }

    /// Records what else the speeds depend on, such as the number of threads or the BLAS library.
    template <class T> void context(std::string_view name, const T& value)
    {
        context_ += context_.empty() ? "" : ",";
        detail::append_text(context_, name);
        context_ += ':';
        detail::append(context_, value);
    }

    /// Adds a measure that the harness cannot take itself: "gpu_time_ns", "allocations" or
    /// "allocated_bytes". `total` returns the total so far, once the work it counts is done.
    void counter(std::string_view measure, std::function<double()> total)
    {
        counters_.emplace_back(measure, std::move(total));
    }

    /// Records what `function` returns, then times it. Do the set-up outside it. With `items`,
    /// the number of things that one call handles, the report shows how many it handles a second.
    /// A case whose name does not contain XBENCH_FILTER is left out.
    template <std::invocable F> void run(std::string_view name, F&& function, std::size_t items = 0)
    {
        if (!names_.emplace(name).second)
        {
            throw std::invalid_argument("xbench: case defined twice: " + std::string(name));
        }
        if (name.find(filter_) == std::string_view::npos)
        {
            return;
        }
        cases_ += cases_.empty() ? "" : ",";
        detail::append_text(cases_, name);
        cases_ += ":{\"value\":";
        const auto value = function();
        detail::append(cases_, value);
        if (values_only_)
        {
            cases_ += ",\"samples_ns\":[]";
        }
        else
        {
            time(function);
        }
        if (items != 0)
        {
            cases_ += ",\"items\":" + std::to_string(items);
        }
        cases_ += '}';
    }

    /// Writes the results to the file XBENCH_OUTPUT names, or to standard output without it.
    void write() const
    {
        std::string out = "{\"schema\":1,\"suite\":";
        detail::append_text(out, suite_);
        out += ",\"language\":";
        detail::append_text(out, language_);
        out += ",\"environment\":";
        detail::append_text(out, detail::compiler());
        out += ",\"context\":{" + context_ + '}';
#if defined(NDEBUG)
        out += ",\"optimized\":true";
#else
        out += ",\"optimized\":false";
#endif
        out += ",\"cases\":{" + cases_ + "}}\n";

        const std::string path = detail::environment_variable("XBENCH_OUTPUT", "");
        if (path.empty())
        {
            std::cout << out;
            return;
        }
        std::ofstream file(path, std::ios::binary);
        file << out;
        file.close();
        if (!file)
        {
            throw std::runtime_error("xbench: cannot write " + path);
        }
    }

private:
    /// What a loop took in total: the CPU time, the elapsed time, then what each counter adds.
    using totals = std::vector<double>;

    void read_counters(totals& out) const
    {
        for (std::size_t i = 0; i < counters_.size(); ++i)
        {
            out[i + 2] = counters_[i].second();
        }
    }

    template <class F> totals measure(F& function, std::int64_t count) const
    {
        // Nothing is allocated between the two readings of the counters.
        totals       before(counters_.size() + 2);
        totals       after(counters_.size() + 2);
        const auto   start = std::chrono::steady_clock::now();
        const double cpu   = detail::cpu_time_ns();
        read_counters(before);
        for (std::int64_t i = 0; i < count; ++i)
        {
            const auto value = function();
            do_not_optimize(value);
        }
        read_counters(after);
        after[0] = detail::cpu_time_ns() - cpu;
        after[1] =
            std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - start)
                .count();
        std::ranges::transform(after, before, after.begin(), std::minus{});
        return after;
    }

    /// How much of the minimum time a loop has lasted: its elapsed time, but only the CPU time when
    /// the thread did not run all along. A fifth of the elapsed time is enough when it waits.
    static double progress(const totals& loop)
    {
        return std::min(loop[1], std::max(loop[0], loop[1] / 5));
    }

    template <class F> void time(F& function)
    {
        // Grow the loop until it lasts the minimum time: this is the warm-up too.
        std::int64_t count = 1;
        double       ns    = progress(measure(function, count));
        while (ns < min_time_ns_)
        {
            const double growth = 1.2 * min_time_ns_ / std::max(ns, 1.0);
            count *= static_cast<std::int64_t>(std::ceil(std::clamp(growth, 2.0, 10.0)));
            ns = progress(measure(function, count));
        }
        std::vector<totals> samples(counters_.size() + 2);
        for (int i = 0; i < repetitions_; ++i)
        {
            const totals loop = measure(function, count);
            for (std::size_t j = 0; j < loop.size(); ++j)
            {
                samples[j].push_back(loop[j] / static_cast<double>(count));
            }
        }
        cases_ += ",\"samples_ns\":";
        detail::append(cases_, samples[0]);
        cases_ += ",\"measures\":{\"real_time_ns\":";
        detail::append(cases_, samples[1]);
        for (std::size_t i = 0; i < counters_.size(); ++i)
        {
            cases_ += ',';
            detail::append_text(cases_, counters_[i].first);
            cases_ += ':';
            detail::append(cases_, samples[i + 2]);
        }
        cases_ += "},\"iterations\":" + std::to_string(count);
    }

    std::string           suite_;
    std::string           language_;
    std::string           filter_;
    bool                  values_only_;
    int                   repetitions_;
    double                min_time_ns_;
    std::set<std::string> names_;
    std::string           context_;
    std::string           cases_;

    std::vector<std::pair<std::string, std::function<double()>>> counters_;
};
}  // namespace xbench
