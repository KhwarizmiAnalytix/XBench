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
import java.util.function.DoubleSupplier;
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
    private final Map<String, Object> context = new LinkedHashMap<>();
    private final Map<String, DoubleSupplier> counters = new LinkedHashMap<>();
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
        if (THREADS instanceof com.sun.management.ThreadMXBean threads
                && threads.isThreadAllocatedMemorySupported()) {
            counter("allocated_bytes", threads::getCurrentThreadAllocatedBytes);
        }
    }

    /** Records what else the speeds depend on, such as the number of threads. */
    public void context(String name, Object value) {
        context.put(name, value);
    }

    /**
     * Adds a measure that the harness cannot take itself, "gpu_time_ns" or "allocations", or
     * replaces "allocated_bytes", which it takes for the calling thread. {@code total} returns
     * the total so far, once the work it counts is done.
     */
    public void counter(String measure, DoubleSupplier total) {
        counters.put(measure, total);
    }

    /**
     * Records what {@code function} returns, then times it. Do the set-up outside it. A case
     * whose name does not contain XBENCH_FILTER is left out.
     */
    public void run(String name, Supplier<?> function) {
        run(name, function, 0);
    }

    /**
     * Also gives the number of things that one call handles, so that the report shows how many
     * it handles a second.
     */
    public void run(String name, Supplier<?> function, long items) {
        if (!names.add(name)) {
            throw new IllegalArgumentException("xbench: case defined twice: " + name);
        }
        if (!name.contains(filter)) {
            return;
        }
        var out = new StringBuilder("{\"value\":");
        append(out, function.get());
        if (valuesOnly) {
            out.append(",\"samples_ns\":[]");
        } else {
            time(out, function);
        }
        if (items != 0) {
            out.append(",\"items\":").append(items);
        }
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
        out.append(",\"context\":");
        append(out, context);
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

    private void time(StringBuilder out, Supplier<?> function) {
        var totals = counters.values().toArray(new DoubleSupplier[0]);
        // Grow the loop until it lasts the minimum time: this is the warm-up too.
        long count = 1;
        double ns = progress(measure(function, count, totals));
        while (ns < minTimeNs) {
            double growth = 1.2 * minTimeNs / Math.max(ns, 1.0);
            count *= (long) Math.ceil(Math.min(Math.max(growth, 2.0), 10.0));
            ns = progress(measure(function, count, totals));
        }
        var samples = new double[totals.length + 2][repetitions];
        for (int i = 0; i < repetitions; i++) {
            double[] loop = measure(function, count, totals);
            for (int j = 0; j < loop.length; j++) {
                samples[j][i] = loop[j] / count;
            }
        }
        var measures = new LinkedHashMap<String, Object>();
        measures.put("real_time_ns", samples[1]);
        int next = 2;
        for (String name : counters.keySet()) {
            measures.put(name, samples[next++]);
        }
        out.append(",\"samples_ns\":");
        append(out, samples[0]);
        out.append(",\"measures\":");
        append(out, measures);
        out.append(",\"iterations\":").append(count);
    }

    /**
     * What {@code count} calls take in total: the CPU time of this thread, the elapsed time, then
     * what each counter adds. Nothing is allocated between the two readings of the counters.
     */
    private static double[] measure(Supplier<?> function, long count, DoubleSupplier[] totals) {
        var before = new double[totals.length];
        var loop = new double[totals.length + 2];
        long real = System.nanoTime();
        long cpu = THREADS.getCurrentThreadCpuTime();
        for (int i = 0; i < totals.length; i++) {
            before[i] = totals[i].getAsDouble();
        }
        for (long i = 0; i < count; i++) {
            sink = function.get();
        }
        for (int i = 0; i < totals.length; i++) {
            loop[i + 2] = totals[i].getAsDouble() - before[i];
        }
        loop[0] = THREADS.getCurrentThreadCpuTime() - cpu;
        loop[1] = System.nanoTime() - real;
        return loop;
    }

    /**
     * How much of the minimum time a loop has lasted: its elapsed time, but only the CPU time when
     * the thread did not run all along. A fifth of the elapsed time is enough when it waits.
     */
    private static double progress(double[] loop) {
        return Math.min(loop[1], Math.max(loop[0], loop[1] / 5));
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
