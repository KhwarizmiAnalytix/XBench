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
        readonly string filter = Setting("XBENCH_FILTER", "");
        readonly bool valuesOnly = Setting("XBENCH_VALUES_ONLY", "0") == "1";
        readonly int repetitions = int.Parse(Setting("XBENCH_REPETITIONS", "5"), CultureInfo.InvariantCulture);
        readonly double minTimeNs = 1e6 * double.Parse(Setting("XBENCH_MIN_TIME_MS", "100"), CultureInfo.InvariantCulture);

        public Runner(string suite, string language = "csharp")
        {
            this.suite = suite;
            this.language = language;
        }

        /// <summary>
        /// Records what <paramref name="function"/> returns, then times it. Do the set-up outside it.
        /// A case whose name does not contain XBENCH_FILTER is left out.
        /// </summary>
        public void Run<T>(string name, Func<T> function)
        {
            if (!names.Add(name)) throw new ArgumentException("xbench: case defined twice: " + name);
            if (!name.Contains(filter, StringComparison.Ordinal)) return;
            if (cases.Length > 0) cases.Append(',');
            AppendText(cases, name);
            cases.Append(":{\"value\":");
            Append(cases, function());
            cases.Append(",\"samples_ns\":");
            Append(cases, valuesOnly ? Array.Empty<double>() : Time(function));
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

        double[] Time<T>(Func<T> function)
        {
            // Grow the loop until it lasts the minimum time: this is the warm-up too.
            long count = 1;
            for (double ns = Elapsed(function, count); ns < minTimeNs; ns = Elapsed(function, count))
            {
                double growth = 1.2 * minTimeNs / Math.Max(ns, 1.0);
                count *= (long)Math.Ceiling(Math.Min(Math.Max(growth, 2.0), 10.0));
            }
            var samples = new double[repetitions];
            for (int i = 0; i < repetitions; i++) samples[i] = Elapsed(function, count) / count;
            return samples;
        }

        static double Elapsed<T>(Func<T> function, long count)
        {
            T last = default!;
            using var process = Process.GetCurrentProcess();
            TimeSpan start = process.TotalProcessorTime;
            for (long i = 0; i < count; i++) last = function();
            process.Refresh();
            double ns = 100.0 * (process.TotalProcessorTime - start).Ticks;
            sink = last;
            return ns;
        }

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
