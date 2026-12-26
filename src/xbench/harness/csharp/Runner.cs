// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;

namespace XBench
{
    /// <summary>The C# harness of xbench. It writes the same JSON as the C++, Python and Java ones.</summary>
    public sealed class Runner
    {
        /// <summary>Every result goes here, so that the JIT compiler cannot drop the call.</summary>
        static object? sink;

        readonly string suite;
        readonly string language;
        readonly StringBuilder cases = new StringBuilder();
        readonly HashSet<string> names = new HashSet<string>();
        readonly Dictionary<string, object?> context = new Dictionary<string, object?>();
        readonly Dictionary<string, Func<double>> counters = new Dictionary<string, Func<double>>();
        readonly string filter = Setting("XBENCH_FILTER", "");
        readonly bool valuesOnly = Setting("XBENCH_VALUES_ONLY", "0") == "1";
        readonly int repetitions = int.Parse(Setting("XBENCH_REPETITIONS", "5"), CultureInfo.InvariantCulture);
        readonly double minTimeNs = 1e6 * double.Parse(Setting("XBENCH_MIN_TIME_MS", "100"), CultureInfo.InvariantCulture);

        public Runner(string suite, string language = "csharp")
        {
            this.suite = suite;
            this.language = language;
            Counter("allocated_bytes", () => GC.GetAllocatedBytesForCurrentThread());
        }

        /// <summary>Records what else the speeds depend on, such as the number of threads.</summary>
        public void Context(string name, object? value) => context[name] = value;

        /// <summary>
        /// Adds a measure that the harness cannot take itself, "gpu_time_ns" or "allocations", or
        /// replaces "allocated_bytes", which it takes for the calling thread. <paramref name="total"/>
        /// returns the total so far, once the work it counts is done.
        /// </summary>
        public void Counter(string measure, Func<double> total) => counters[measure] = total;

        /// <summary>
        /// Records what <paramref name="function"/> returns, then times it. Do the set-up outside it.
        /// With <paramref name="items"/>, the number of things that one call handles, the report shows
        /// how many it handles a second. A case whose name does not contain XBENCH_FILTER is left out.
        /// </summary>
        public void Run<T>(string name, Func<T> function, long items = 0)
        {
            if (!names.Add(name)) throw new ArgumentException("xbench: case defined twice: " + name);
            if (!name.Contains(filter, StringComparison.Ordinal)) return;
            if (cases.Length > 0) cases.Append(',');
            AppendText(cases, name);
            cases.Append(":{\"value\":");
            Append(cases, function());
            if (valuesOnly) cases.Append(",\"samples_ns\":[]");
            else Time(function);
            if (items != 0) cases.Append(",\"items\":").Append(items.ToString(CultureInfo.InvariantCulture));
            cases.Append('}');
        }

        /// <summary>Writes the results to the file XBENCH_OUTPUT names, or to standard output without it.</summary>
        public void Write()
        {
            var result = new StringBuilder("{\"schema\":1,\"suite\":");
            AppendText(result, suite);
            result.Append(",\"language\":");
            AppendText(result, language);
            result.Append(",\"environment\":");
            AppendText(result, ".NET " + Environment.Version);
            result.Append(",\"context\":");
            Append(result, context);
#if DEBUG
            result.Append(",\"optimized\":false");
#else
            result.Append(",\"optimized\":true");
#endif
            result.Append(",\"cases\":{").Append(cases).Append("}}\n");
            string path = Setting("XBENCH_OUTPUT", "");
            if (path.Length == 0) Console.Out.Write(result);
            else File.WriteAllText(path, result.ToString());
        }

        void Time<T>(Func<T> function)
        {
            var totals = new List<Func<double>>(counters.Values).ToArray();
            // Grow the loop until it lasts the minimum time: this is the warm-up too.
            long count = 1;
            double ns = Progress(Measure(function, count, totals));
            while (ns < minTimeNs)
            {
                double growth = 1.2 * minTimeNs / Math.Max(ns, 1.0);
                count *= (long)Math.Ceiling(Math.Min(Math.Max(growth, 2.0), 10.0));
                ns = Progress(Measure(function, count, totals));
            }
            var samples = new double[totals.Length + 2][];
            for (int j = 0; j < samples.Length; j++) samples[j] = new double[repetitions];
            for (int i = 0; i < repetitions; i++)
            {
                double[] loop = Measure(function, count, totals);
                for (int j = 0; j < loop.Length; j++) samples[j][i] = loop[j] / count;
            }
            var measures = new Dictionary<string, object?> { ["real_time_ns"] = samples[1] };
            int next = 2;
            foreach (string name in counters.Keys) measures[name] = samples[next++];
            cases.Append(",\"samples_ns\":");
            Append(cases, samples[0]);
            cases.Append(",\"measures\":");
            Append(cases, measures);
            cases.Append(",\"iterations\":").Append(count.ToString(CultureInfo.InvariantCulture));
        }

        /// <summary>
        /// What <paramref name="count"/> calls take in total: the CPU time, the elapsed time, then what
        /// each counter adds. Nothing is allocated between the two readings of the counters.
        /// </summary>
        static double[] Measure<T>(Func<T> function, long count, Func<double>[] totals)
        {
            T last = default!;
            var before = new double[totals.Length];
            var loop = new double[totals.Length + 2];
            using var process = Process.GetCurrentProcess();
            long real = Stopwatch.GetTimestamp();
            TimeSpan cpu = process.TotalProcessorTime;
            for (int i = 0; i < totals.Length; i++) before[i] = totals[i]();
            for (long i = 0; i < count; i++) last = function();
            for (int i = 0; i < totals.Length; i++) loop[i + 2] = totals[i]() - before[i];
            process.Refresh();
            loop[0] = 100.0 * (process.TotalProcessorTime - cpu).Ticks;
            loop[1] = 1e9 * (Stopwatch.GetTimestamp() - real) / Stopwatch.Frequency;
            sink = last;
            return loop;
        }

        /// <summary>
        /// How much of the minimum time a loop has lasted: its elapsed time, but only the CPU time when
        /// the thread did not run all along. A fifth of the elapsed time is enough when it waits.
        /// </summary>
        static double Progress(double[] loop) => Math.Min(loop[1], Math.Max(loop[0], loop[1] / 5));

        static string Setting(string name, string fallback) =>
            Environment.GetEnvironmentVariable(name) ?? fallback;

        static void Append(StringBuilder text, object? value)
        {
            switch (value)
            {
                case null:
                    text.Append("null");
                    break;
                case bool flag:
                    text.Append(flag ? "true" : "false");
                    break;
                case string s:
                    AppendText(text, s);
                    break;
                case double or float:
                    AppendReal(text, (IFormattable)value, Convert.ToDouble(value, CultureInfo.InvariantCulture));
                    break;
                case sbyte or byte or short or ushort or int or uint or long or ulong:
                    text.Append(((IFormattable)value).ToString(null, CultureInfo.InvariantCulture));
                    break;
                case IDictionary map:
                {
                    text.Append('{');
                    string separator = "";
                    foreach (DictionaryEntry entry in map)
                    {
                        text.Append(separator);
                        AppendText(text, entry.Key.ToString()!);
                        text.Append(':');
                        Append(text, entry.Value);
                        separator = ",";
                    }
                    text.Append('}');
                    break;
                }
                case IEnumerable items:
                {
                    text.Append('[');
                    string separator = "";
                    foreach (object? item in items)
                    {
                        text.Append(separator);
                        Append(text, item);
                        separator = ",";
                    }
                    text.Append(']');
                    break;
                }
                default:
                    throw new ArgumentException("xbench cannot record a " + value.GetType());
            }
        }

        static void AppendReal(StringBuilder text, IFormattable value, double number)
        {
            // JSON has no such numbers; the other harnesses write the same text.
            if (double.IsNaN(number)) text.Append("\"NaN\"");
            else if (double.IsInfinity(number)) text.Append(number > 0 ? "\"Infinity\"" : "\"-Infinity\"");
            else
            {
                string digits = value.ToString("R", CultureInfo.InvariantCulture);
                text.Append(digits);
                // Keep a whole number a real one: integers are compared exactly.
                if (digits.IndexOfAny(new[] { '.', 'E' }) < 0) text.Append(".0");
            }
        }

        static void AppendText(StringBuilder text, string value)
        {
            text.Append('"');
            foreach (char c in value)
            {
                if (c == '"' || c == '\\') text.Append('\\').Append(c);
                else if (c < 0x20) text.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                else text.Append(c);
            }
            text.Append('"');
        }
    }
}
