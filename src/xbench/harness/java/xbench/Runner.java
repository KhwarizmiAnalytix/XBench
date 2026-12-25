// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

package xbench;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.lang.management.ManagementFactory;
import java.lang.management.ThreadMXBean;
import java.lang.reflect.Array;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.function.Supplier;

/** The Java harness of xbench. It writes the same JSON as the C++, Python and C# ones. */
public final class Runner {
    private static final ThreadMXBean THREADS = ManagementFactory.getThreadMXBean();

    /** Every result goes here, so that the JIT compiler cannot drop the call. */
    private static volatile Object sink;

    private final String suite;
    private final String language;
    private final Set<String> names = new HashSet<>();
    private final Map<String, String> cases = new LinkedHashMap<>();
    private final String filter = setting("XBENCH_FILTER", "");
    private final boolean valuesOnly = setting("XBENCH_VALUES_ONLY", "0").equals("1");
    private final int repetitions = Integer.parseInt(setting("XBENCH_REPETITIONS", "5"));
    private final double minTimeNs =
            1e6 * Double.parseDouble(setting("XBENCH_MIN_TIME_MS", "100"));

    public Runner(String suite) {
        this(suite, "java");
    }

    public Runner(String suite, String language) {
        this.suite = suite;
        this.language = language;
    }

    /**
     * Records what {@code function} returns, then times it. Do the set-up outside it. A case
     * whose name does not contain XBENCH_FILTER is left out.
     */
    public void run(String name, Supplier<?> function) {
        if (!names.add(name)) {
            throw new IllegalArgumentException("xbench: case defined twice: " + name);
        }
        if (!name.contains(filter)) {
            return;
        }
        var out = new StringBuilder("{\"value\":");
        append(out, function.get());
        out.append(",\"samples_ns\":");
        append(out, valuesOnly ? new double[0] : time(function));
        cases.put(name, out.append('}').toString());
    }

    /** Writes the results to the file XBENCH_OUTPUT names, or to standard output without it. */
    public void write() {
        var out = new StringBuilder("{\"schema\":1,\"suite\":");
        append(out, suite);
        out.append(",\"language\":");
        append(out, language);
        out.append(",\"environment\":");
        append(out, "Java " + System.getProperty("java.vm.version"));
        out.append(",\"optimized\":true,\"cases\":{");
        String separator = "";
        for (var entry : cases.entrySet()) {
            out.append(separator);
            append(out, entry.getKey());
            out.append(':').append(entry.getValue());
            separator = ",";
        }
        out.append("}}\n");
        String path = setting("XBENCH_OUTPUT", "");
        if (path.isEmpty()) {
            System.out.print(out);
            return;
        }
        try {
            Files.writeString(Path.of(path), out);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    private double[] time(Supplier<?> function) {
        // Grow the loop until it lasts the minimum time: this is the warm-up too.
        long count = 1;
        for (double ns = elapsed(function, count); ns < minTimeNs; ns = elapsed(function, count)) {
            double growth = 1.2 * minTimeNs / Math.max(ns, 1.0);
            count *= (long) Math.ceil(Math.min(Math.max(growth, 2.0), 10.0));
        }
        var samples = new double[repetitions];
        for (int i = 0; i < repetitions; i++) {
            samples[i] = elapsed(function, count) / count;
        }
        return samples;
    }

    private static double elapsed(Supplier<?> function, long count) {
        long start = THREADS.getCurrentThreadCpuTime();
        for (long i = 0; i < count; i++) {
            sink = function.get();
        }
        return THREADS.getCurrentThreadCpuTime() - start;
    }

    private static String setting(String name, String fallback) {
        String value = System.getenv(name);
        return value != null ? value : fallback;
    }

    private static void append(StringBuilder out, Object value) {
        if (value == null) {
            out.append("null");
        } else if (value instanceof Double || value instanceof Float) {
            double number = ((Number) value).doubleValue();
            if (Double.isNaN(number) || Double.isInfinite(number)) {
                out.append('"').append(number).append('"');
            } else {
                out.append(value);
            }
        } else if (value instanceof Number || value instanceof Boolean) {
            out.append(value);
        } else if (value instanceof CharSequence text) {
            appendText(out, text);
        } else if (value instanceof Map<?, ?> map) {
            String separator = "{";
            for (var entry : map.entrySet()) {
                out.append(separator);
                appendText(out, entry.getKey().toString());
                out.append(':');
                append(out, entry.getValue());
                separator = ",";
            }
            out.append(map.isEmpty() ? "{}" : "}");
        } else if (value instanceof Iterable<?> items) {
            out.append('[');
            String separator = "";
            for (Object item : items) {
                out.append(separator);
                append(out, item);
                separator = ",";
            }
            out.append(']');
        } else if (value.getClass().isArray()) {
            out.append('[');
            for (int i = 0; i < Array.getLength(value); i++) {
                out.append(i == 0 ? "" : ",");
                append(out, Array.get(value, i));
            }
            out.append(']');
        } else {
            throw new IllegalArgumentException("xbench cannot record a " + value.getClass());
        }
    }

    private static void appendText(StringBuilder out, CharSequence text) {
        out.append('"');
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c == '"' || c == '\\') {
                out.append('\\').append(c);
            } else if (c < 0x20) {
                out.append(String.format("\\u%04x", (int) c));
            } else {
                out.append(c);
            }
        }
        out.append('"');
    }
}
