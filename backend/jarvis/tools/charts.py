"""Gráficos SVG sobrios para informes: marcas finas, un solo eje y etiquetas donde ayudan."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from html import escape
from typing import Any, Literal

Kind = Literal["bar", "line", "scatter", "histogram"]

# Orden fijo, comprobado para daltonismo sobre fondo blanco. Nunca se recicla: el resto va a «Otros».
SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600")
INK, MUTED, GRID, AXIS, SURFACE = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#ffffff"
FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"
WIDTH = 760


@dataclass
class Series:
    name: str
    values: list[float | None]


@dataclass
class Chart:
    kind: Kind
    title: str
    labels: list[Any]
    series: list[Series]
    subtitle: str = ""
    x_label: str = ""
    y_label: str = ""
    notes: list[str] = field(default_factory=list)


def number(value: float) -> str:
    """1234567.5 → «1.234.567,5» (formato español)."""
    if value == 0:
        return "0"
    digits = 0 if abs(value) >= 1000 or float(value).is_integer() else 1 if abs(value) >= 100 else 2 if abs(value) >= 0.01 else 4
    text = f"{value:,.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(",", "·").replace(".", ",").replace("·", ".")


def compact(value: float) -> str:
    for limit, suffix in ((1e9, " mil M"), (1e6, " M"), (1e4, "")):
        if abs(value) >= limit:
            return f"{number(round(value / limit, 1))}{suffix}" if suffix else f"{number(round(value / 1000, 1))} mil"
    return number(value)


def ticks(low: float, high: float, count: int = 5) -> list[float]:
    if high <= low:
        high = low + 1
    raw = (high - low) / count
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw)
    start = math.floor(low / step) * step
    values: list[float] = []
    while start <= high + step * 1e-9 or len(values) < 2:
        values.append(round(start, 10))
        start += step
    if values[-1] < high:
        values.append(round(start, 10))
    return values


def _text(
    x: float, y: float, content: str, *, size: int = 12, fill: str = MUTED, anchor: str = "start", weight: int = 400, extra: str = ""
) -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
        f'font-weight="{weight}" {extra}>{escape(content)}</text>'
    )


def _short(text: Any, limit: int) -> str:
    value = number(text) if isinstance(text, (int, float)) and not isinstance(text, bool) else str(text)
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _header(chart: Chart) -> tuple[list[str], float]:
    parts = [_text(24, 34, _short(chart.title, 90), size=17, fill=INK, weight=600)]
    y = 34.0
    if chart.subtitle:
        y += 20
        parts.append(_text(24, y, _short(chart.subtitle, 120), size=12))
    if len(chart.series) > 1:
        y += 24
        x = 24.0
        for index, series in enumerate(chart.series):
            name = _short(series.name, 28)
            parts.append(f'<rect x="{x:.1f}" y="{y - 9:.1f}" width="10" height="10" rx="2" fill="{SERIES[index]}"/>')
            parts.append(_text(x + 15, y, name))
            x += 34 + len(name) * 6.8
    return parts, y + 22


def _bars_horizontal(chart: Chart, top: float) -> tuple[list[str], float]:
    """Barras tumbadas: los nombres largos se leen sin girar la cabeza."""
    count = len(chart.series)
    thick = 18 if count == 1 else 12
    band = thick * count + 2 * (count - 1) + 14
    left = min(230, 34 + max((len(_short(lb, 28)) for lb in chart.labels), default=4) * 6.9)
    right = WIDTH - 84
    values = [v for s in chart.series for v in s.values if v is not None] or [0]
    low, high = min(0, *values), max(0, *values)
    scale = ticks(low, high)
    x_of = lambda v: left + (v - scale[0]) / (scale[-1] - scale[0]) * (right - left)  # noqa: E731
    height = band * len(chart.labels)
    parts = []
    for tick in scale:
        parts.append(
            f'<line x1="{x_of(tick):.1f}" x2="{x_of(tick):.1f}" y1="{top:.1f}" y2="{top + height:.1f}" '
            f'stroke="{AXIS if tick == 0 else GRID}"/>'
        )
        parts.append(_text(x_of(tick), top + height + 18, compact(tick), size=11, anchor="middle"))
    for row, label in enumerate(chart.labels):
        y = top + row * band + 7
        parts.append(_text(left - 10, y + (band - 14) / 2 + 4, _short(label, 28), anchor="end", fill=INK))
        for index, series in enumerate(chart.series):
            value = series.values[row]
            if value is None:
                continue
            y0 = y + index * (thick + 2)
            x0, x1 = x_of(0), x_of(value)
            width, radius = abs(x1 - x0), min(4, abs(x1 - x0))
            sign = 1 if x1 >= x0 else -1
            path = (
                f"M{x0:.1f} {y0}h{sign * (width - radius):.1f}q{sign * radius} 0 {sign * radius} {radius}"
                f"v{thick - 2 * radius}q0 {radius} {-sign * radius} {radius}h{-sign * (width - radius):.1f}z"
            )
            parts.append(
                f'<path d="{path}" fill="{SERIES[index]}"><title>{escape(str(label))} · {escape(series.name)}: '
                f"{number(value)}</title></path>"
            )
            if count <= 2:
                parts.append(
                    _text(x1 + 6 * sign, y0 + thick / 2 + 4, compact(value), size=11, fill=INK, anchor="start" if sign > 0 else "end")
                )
    bottom = top + height + 26
    if chart.y_label:
        bottom += 14
        parts.append(_text((left + right) / 2, bottom, chart.y_label, size=11, anchor="middle"))
    return parts, bottom + 14


def _plane(chart: Chart, top: float, low: float, high: float) -> tuple[list[str], dict[str, Any]]:
    left, right, height = 74, WIDTH - 40, 300
    if chart.y_label:
        top += 14
    scale = ticks(low, high)
    y_of = lambda v: top + height - (v - scale[0]) / (scale[-1] - scale[0]) * height  # noqa: E731
    parts = []
    if chart.y_label:
        parts.append(_text(24, top - 14, chart.y_label, size=11))
    for tick in scale:
        y = y_of(tick)
        parts.append(f'<line x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{AXIS if tick == scale[0] else GRID}"/>')
        parts.append(_text(left - 8, y + 4, compact(tick), size=11, anchor="end"))
    return parts, {"left": left, "right": right, "bottom": top + height, "y": y_of}


def _x_labels(chart: Chart, xs: list[float], bottom: float) -> list[str]:
    room = max(1, (xs[-1] - xs[0]) if len(xs) > 1 else 200)
    longest = max(len(_short(lb, 14)) for lb in chart.labels) * 6.6 + 14
    every = max(1, math.ceil(len(xs) * longest / (room + longest)))
    shown = [i for i in range(len(xs)) if i % every == 0]
    return [_text(xs[i], bottom + 18, _short(chart.labels[i], 14), size=11, anchor="middle") for i in shown]


def _line(chart: Chart, top: float) -> tuple[list[str], float]:
    values = [v for s in chart.series for v in s.values if v is not None] or [0]
    low, high = min(values), max(values)
    low = 0 if low >= 0 and low < high * 0.6 else low  # solo se recorta el cero si aplastaría la forma
    parts, area = _plane(chart, top, low, high)
    n = len(chart.labels)
    span = area["right"] - area["left"] - 70
    xs = [area["left"] + 14 + (span * i / (n - 1) if n > 1 else span / 2) for i in range(n)]
    for index, series in enumerate(chart.series):
        path, pen = [], "M"
        for x, value in zip(xs, series.values, strict=True):
            if value is None:
                pen = "M"
                continue
            path.append(f"{pen}{x:.1f} {area['y'](value):.1f}")
            pen = "L"
        parts.append(
            f'<path d="{" ".join(path)}" fill="none" stroke="{SERIES[index]}" stroke-width="2" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
        )
        last = max((i for i, v in enumerate(series.values) if v is not None), default=None)
        for i, value in enumerate(series.values):
            if value is None:
                continue
            visible = i == last or n <= 12
            parts.append(
                f'<circle cx="{xs[i]:.1f}" cy="{area["y"](value):.1f}" r="4" fill="{SERIES[index]}" stroke="{SURFACE}" '
                f'stroke-width="2" opacity="{1 if visible else 0}"><title>{escape(str(chart.labels[i]))} · '
                f"{escape(series.name)}: {number(value)}</title></circle>"
            )
        if last is not None and len(chart.series) == 1:
            value = series.values[last]
            assert value is not None
            parts.append(_text(xs[last] + 9, area["y"](value) + 4, compact(value), fill=INK, weight=600))
    parts += _x_labels(chart, xs, area["bottom"])
    return _axis_title(chart, parts, area)


def _axis_title(chart: Chart, parts: list[str], area: dict[str, Any]) -> tuple[list[str], float]:
    bottom = area["bottom"] + 26
    if chart.x_label:
        bottom += 14
        parts.append(_text((area["left"] + area["right"]) / 2, bottom, chart.x_label, size=11, anchor="middle"))
    return parts, bottom + 14


def _scatter(chart: Chart, top: float) -> tuple[list[str], float]:
    points = [(float(x), y) for x, y in zip(chart.labels, chart.series[0].values, strict=True) if x is not None and y is not None]
    ys = [y for _, y in points] or [0]
    parts, area = _plane(chart, top, min(ys), max(ys))
    x_scale = ticks(min(x for x, _ in points), max(x for x, _ in points)) if points else [0, 1]
    x_of = lambda v: area["left"] + 8 + (v - x_scale[0]) / (x_scale[-1] - x_scale[0]) * (area["right"] - area["left"] - 16)  # noqa: E731
    for tick in x_scale:
        parts.append(_text(x_of(tick), area["bottom"] + 18, compact(tick), size=11, anchor="middle"))
    for x, y in points:
        parts.append(
            f'<circle cx="{x_of(x):.1f}" cy="{area["y"](y):.1f}" r="4.5" fill="{SERIES[0]}" fill-opacity="0.75" '
            f'stroke="{SURFACE}" stroke-width="1.5"><title>{number(x)} · {number(y)}</title></circle>'
        )
    return _axis_title(chart, parts, area)


def _histogram(chart: Chart, top: float) -> tuple[list[str], float]:
    values = sorted(float(v) for v in chart.series[0].values if v is not None)
    if not values:
        raise ValueError("No hay valores numéricos que representar")
    edges = ticks(values[0], values[-1], min(20, max(5, round(math.sqrt(len(values))))))
    counts = [0] * (len(edges) - 1)
    for value in values:
        index = min(len(counts) - 1, max(0, int((value - edges[0]) / (edges[1] - edges[0]))))
        counts[index] += 1
    parts, area = _plane(chart, top, 0, max(counts))
    slot = (area["right"] - area["left"]) / len(counts)
    for i, count in enumerate(counts):
        if not count:
            continue
        x, y = area["left"] + i * slot + 1, area["y"](count)
        height, radius = area["bottom"] - y, min(4, area["bottom"] - y)
        w = slot - 2
        path = (
            f"M{x:.1f} {area['bottom']:.1f}v{-(height - radius):.1f}q0 {-radius} {radius} {-radius}"
            f"h{w - 2 * radius:.1f}q{radius} 0 {radius} {radius}v{height - radius:.1f}z"
        )
        parts.append(f'<path d="{path}" fill="{SERIES[0]}"><title>{number(edges[i])} a {number(edges[i + 1])}: {count}</title></path>')
    every = max(1, math.ceil(len(edges) / 10))
    for i, edge in enumerate(edges):
        if i % every == 0:
            parts.append(_text(area["left"] + i * slot, area["bottom"] + 18, compact(edge), size=11, anchor="middle"))
    return _axis_title(chart, parts, area)


def render(chart: Chart) -> str:
    if not chart.labels or not chart.series:
        raise ValueError("No hay datos que representar")
    if len(chart.series) > len(SERIES):
        raise ValueError(f"Demasiadas series ({len(chart.series)}): usa como máximo {len(SERIES)} o agrupa el resto en «Otros»")
    if chart.kind == "bar" and len(chart.labels) > 40:
        raise ValueError(f"Demasiadas categorías ({len(chart.labels)}): quédate con las 15 principales o usa un histograma")
    parts, top = _header(chart)
    body, bottom = {"bar": _bars_horizontal, "line": _line, "scatter": _scatter, "histogram": _histogram}[chart.kind](chart, top + 6)
    for note in chart.notes:
        bottom += 4
        body.append(_text(24, bottom, note, size=11))
        bottom += 12
    height = bottom + 6
    description = f"{chart.kind}: {len(chart.labels)} elementos, {len(chart.series)} series"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height:.0f}" width="{WIDTH}" height="{height:.0f}" '
        f'font-family="{FONT}" role="img"><title>{escape(chart.title)}</title><desc>{escape(description)}</desc>'
        f'<rect width="100%" height="100%" fill="{SURFACE}"/>{"".join([*parts, *body])}</svg>'
    )
