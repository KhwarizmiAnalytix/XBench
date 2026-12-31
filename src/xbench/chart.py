# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Draw the speed of several runs relative to the first, as text and as SVG.

It judges nothing: what it draws is decided in ``compare``.
"""

from __future__ import annotations

from collections.abc import Sequence
from xml.sax.saxutils import escape

from xbench.compare import Relative

# Categorical colours in their fixed order, for a light and for a dark surface.
LIGHT = ("#257de0", "#f47230", "#00b894", "#f2a600")
DARK = ("#338ced", "#e76624", "#00a888", "#d28e05")
MAX_GROUPS = len(LIGHT)

_TEXT_BAR = 40  # characters of the longest bar


def _title(labels: Sequence[str]) -> str:
    return f"Median CPU time relative to {labels[0]} (lower is faster)"


def as_text(labels: Sequence[str], data: Relative) -> str:
    longest = max(ratio for row in data.ratios for ratio in row)
    wide = max(len(label) for label in labels)
    lines = [_title(labels)]
    for group, row in zip(data.groups, data.ratios):
        lines.append(f"\n{group} ({data.cases[group]} cases)")
        for label, ratio in zip(labels, row):
            bar = "█" * max(1, round(ratio / longest * _TEXT_BAR))
            lines.append(f"  {label:{wide}}  {ratio:6.2f}  {bar}")
    return "\n".join(lines)


MOST_FAILURES = 20  # bars of the chart of a run's failures
_HALF = 20  # characters from zero to the reference


def of_failures(failed: Sequence[tuple[str, float]]) -> list[tuple[str, str]]:
    """A bar for each measure outside tolerance: the run divided by the reference.

    ``failed`` holds the name and that ratio. The lines, each with the name it is about
    (empty for the others), come farthest from the reference first; ``|`` marks it.
    """
    if not failed:
        return []

    def distance(item: tuple[str, float]) -> float:
        return max(item[1], 1 / item[1]) if item[1] > 0 else float("inf")

    worst = sorted(failed, key=distance, reverse=True)[:MOST_FAILURES]
    wide = max(len(name) for name, _ in worst)
    longest = max(1.0, *(ratio for _, ratio in worst))
    scale = min(_HALF, _TEXT_BAR / longest)  # characters for a ratio of 1
    mark = round(scale)
    lines = [("", "Outside tolerance, relative to the reference (| = 1.00):")]
    for name, ratio in worst:
        size = max(1, round(ratio * scale))
        bar = list(("█" * size).ljust(mark + 1))
        bar[mark] = "|"
        lines.append((name, f"  {name:{wide}}  {ratio:6.2f}  {''.join(bar).rstrip()}"))
    if len(failed) > len(worst):
        lines.append(("", f"  and {len(failed) - len(worst)} more, closer to it"))
    return lines


def _bar(x: float, y: float, width: float, height: float) -> str:
    """A bar that is square at the baseline and rounded at its end."""
    round_ = min(4.0, width, height / 2)
    return (
        f"M{x:g},{y:g}h{width - round_:.2f}a{round_:g},{round_:g} 0 0 1 "
        f"{round_:g},{round_:g}v{height - 2 * round_:g}a{round_:g},{round_:g} 0 0 1 "
        f"{-round_:g},{round_:g}h{-(width - round_):.2f}z"
    )


def as_svg(labels: Sequence[str], data: Relative) -> str:
    bar, gap, space, plot = 16, 2, 14, 460
    left = 24 + 7 * max(len(label) for label in labels)
    width = left + plot + 64
    top = 40 + (22 * len(data.groups) if len(data.groups) > 1 else 0)
    band = len(data.groups) * (bar + gap) + space
    height = top + band * len(labels) + 8
    longest = max(1.0, *(ratio for row in data.ratios for ratio in row))
    scale = plot / longest
    series = range(len(data.groups))
    light = "".join(f".s{i}{{fill:{LIGHT[i]}}}" for i in series)
    dark = "".join(f".s{i}{{fill:{DARK[i]}}}" for i in series)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" font-family="system-ui,sans-serif" '
        'font-size="12">',
        f"<style>.bg{{fill:#ffffff}}text{{fill:#191919}}.sub{{fill:#666666}}{light}"
        ".one{stroke:#666666}.value{paint-order:stroke;stroke:#ffffff;stroke-width:4px}"
        "@media (prefers-color-scheme: dark){.bg{fill:#191919}"
        f"text{{fill:#efefef}}.sub{{fill:#9c9c9c}}{dark}.one{{stroke:#9c9c9c}}.value{{stroke:#191919}}}}"
        "</style>",
        f'<rect class="bg" width="{width}" height="{height}"/>',
        f'<text x="12" y="22" font-weight="600">{escape(_title(labels))}</text>',
    ]
    if len(data.groups) > 1:
        for i, group in enumerate(data.groups):
            y = 36 + 22 * i
            out.append(f'<rect class="s{i}" x="12" y="{y}" width="10" height="10"/>')
            out.append(
                f'<text x="28" y="{y + 9}">{escape(group)} '
                f"({data.cases[group]} cases)</text>"
            )
    # Under the value labels, whose outline keeps them readable across it.
    one = left + scale
    line = (
        f'<line class="one" x1="{one:.1f}" y1="{top - 6}" x2="{one:.1f}" '
        f'y2="{height - 6}" stroke-width="1.5" stroke-dasharray="6 4"/>'
    )
    values: list[str] = []
    for j, label in enumerate(labels):
        start = top + band * j
        middle = start + (band - space) / 2 + 4
        out.append(
            f'<text class="sub" x="{left - 8}" y="{middle:g}" text-anchor="end">'
            f"{escape(label)}</text>"
        )
        for i, group in enumerate(data.groups):
            ratio, y = data.ratios[i][j], start + i * (bar + gap)
            size = max(1.0, ratio * scale)
            tip = escape(f"{label}, {group}: {ratio:.3f} x {labels[0]}")
            out.append(
                f'<path class="s{i}" d="{_bar(left, y, size, bar)}">'
                f"<title>{tip}</title></path>"
            )
            values.append(
                f'<text class="value" x="{left + size + 6:.1f}" y="{y + 12}">'
                f"{ratio:.2f}</text>"
            )
    out += [line, *values, "</svg>"]
    return "\n".join(out) + "\n"
