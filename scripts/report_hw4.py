"""Verify the stored local load test and render its client-side metrics as SVG."""

import json
import math
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.load_hw4 import CASES, summarize  # noqa: E402

REPORT = ROOT / "reports/hw4"


def verify(level):
    rows = level["rows"]
    stored = level["summary"]
    if not rows or len(rows) % len(CASES) or stored["duration_s"] <= 0:
        raise ValueError("Incomplete load test")
    for i, row in enumerate(rows):
        if row["seq"] != i or row["case"] != CASES[i % len(CASES)]:
            raise ValueError(f"Unexpected request at position {i}")
        if not row["error"] and row["http"] != 200:
            raise ValueError(f"Invalid HTTP status at position {i}")
    actual = summarize(rows, stored["duration_s"])
    # Duration is stored to microseconds and rates to four decimal places.
    for name in ("rps", "ok_rps"):
        rounding = 0.0001 + abs(actual[name]) * 0.0000005 / stored["duration_s"]
        if math.isclose(actual[name], stored[name], abs_tol=rounding):
            actual[name] = stored[name]
    if actual != stored:
        raise ValueError(f"Summary mismatch for {level['users']} clients")
    return level["users"], actual


def chart(data):
    ready = data["ready"]
    if ready["provider"] != "local" or data["cases"] != list(CASES):
        raise ValueError("Expected the local inference benchmark")
    levels = [verify(level) for level in data["levels"]]
    peak = max(s["p95_ok_ms"] or 0 for _, s in levels) or 1
    rate = max(s["ok_rps"] for _, s in levels) or 1
    bottom = 148 + len(levels) * 50
    title = "Задержка и пропускная способность API"
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 {bottom + 56}" '
        f'width="1024" height="{bottom + 56}" role="img" aria-labelledby="title description">',
        f'<title id="title">{title}</title>',
        '<desc id="description">Длина полос показывает задержку и число ответов '
        "HTTP 200 в секунду. Отказы HTTP 429 указаны отдельно.</desc>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<g font-family="Arial, Helvetica, sans-serif" fill="#183449">',
    ]

    def label(x, y, value, size=17, color="#183449", weight=400, anchor="start"):
        svg.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
            f'font-weight="{weight}" fill="{color}">{escape(str(value))}</text>'
        )

    def bar(x, y, value, maximum, color, precision):
        if value is not None:
            width = 193 * value / maximum
            svg.append(
                f'<rect x="{x}" y="{y - 9}" width="{width:.2f}" height="18" rx="3" fill="{color}"/>'
            )
        number = "—" if value is None else f"{value:.{precision}f}".replace(".", ",")
        label(x + 265, y + 6, number, 19, color, 700, "end")

    label(30, 40, title, 27, weight=700)
    subtitle = f"POST /v1/infer  ·  {ready['method']}  ·  {ready['model']}  ·  без учёта прогрева"
    label(31, 70, subtitle, 17, "#476174")
    for x, name in [
        (30, "Клиенты"),
        (149, "Задержка p95, с"),
        (460, "Ответов HTTP 200 в секунду"),
        (775, "HTTP 200"),
        (900, "HTTP 429"),
    ]:
        label(x, 109, name, 17, weight=700)
    svg.append('<path d="M30 123H994" stroke="#b3c4ce"/>')
    for index, (users, s) in enumerate(levels):
        y = 149 + index * 50
        if s["http_429"]:
            svg.append(f'<rect x="18" y="{y - 24}" width="988" height="48" fill="#fff1e9"/>')
        label(65, y + 6, users, 19, weight=700, anchor="middle")
        delay = None if not s["ok"] else s["p95_ok_ms"] / 1000
        bar(149, y, delay, peak / 1000, "#245e9d", 2)
        bar(460, y, s["ok_rps"], rate, "#007761", 3)
        label(814, y + 6, f"{s['ok']} / {s['n']}", 18, weight=700, anchor="middle")
        color = "#ae350e" if s["http_429"] else "#476174"
        label(940, y + 6, s["http_429"], 19, color, 700, "middle")
    users, last = levels[-1]
    label(30, bottom + 12, "Задержка p95 учитывает только ответы HTTP 200.", 17, "#476174")
    if last["http_429"]:
        note = f"При {users} клиентах в расчёт вошло {last['ok']} из {last['n']} запросов."
        label(30, bottom + 36, note, 17, "#ae350e", 700)
    return "\n".join([*svg, "</g>", "</svg>", ""])


if __name__ == "__main__":
    for path in sorted(REPORT.glob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        if path.name == "local.json":
            (REPORT / "load.svg").write_text(chart(report), encoding="utf-8", newline="\n")
        else:
            for level in report["levels"]:
                verify(level)
        print(path.name, "OK")
