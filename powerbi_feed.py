"""The fuel page's figures as flat tables, for its Power BI copy.

The gauges and charts are the page's own drawings and the figures follow the page's own rules
(generate_fuel_dashboard); test_powerbi_feed.py holds the two together."""
import base64
import html
import json
import os
import re
from datetime import datetime, timedelta

import generate_fuel_dashboard as page

VERSION = 1
SCHEMA = {
    "Texts": {"Panel": "text", "Value": "text"},
    "Pictures": {"Panel": "text", "Picture": "text"},
    "Tanks": {"Tank": "text", "TankOrder": "int", "Litres": "number", "Capacity": "number", "Percent": "number"},
    "Forecast": {"Fuel": "text", "Current": "text", "CurrentPercent": "text", "AverageDaily": "text",
                 "Projected": "text", "ProjectedPercent": "text", "DaysToEmpty": "text"},
}


def picture(svg):
    """One of the page's drawings as an image address Power BI can show."""
    if not svg.startswith("<svg"):   # the page shows a sentence when there is nothing to draw
        return ""
    w, h = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups()
    size = f'<svg xmlns="http://www.w3.org/2000/svg" width="{float(w) * 2:g}" height="{float(h) * 2:g}" '
    svg = re.sub(r' (width="100%"|style="[^"]*")', "", svg, count=2)
    return "data:image/svg+xml;base64," + base64.b64encode(svg.replace("<svg ", size, 1).encode("utf-8")).decode("ascii")


def plain(fragment):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def _level(percent):
    return "low" if percent < 20 else "watch" if percent < 40 else "ok"


def _tanks(tanks, texts, pictures):
    rows = [(page.short_name(t["Description"]), float(t["Volume"]), float(t["Capacity"]), float(t["Volume Percent"]))
            for t in tanks]
    volume, capacity = sum(r[1] for r in rows), sum(r[2] for r in rows)
    rows.append(("Total", volume, capacity, volume / capacity * 100 if capacity else 0))
    notes = [f"Status: {t['Status']}\nUpdated: {t['Last Updated']}" for t in tanks]
    notes.append(f"Combined of {len(tanks)} tanks\nCapacity: {capacity:,.0f} L")
    for (name, vol, cap, pct), note in zip(rows, notes):
        pictures[f"Gauge {name}"] = picture(page.gauge_svg(name, vol, cap, pct))
        texts[f"Note {name}"] = note
    return [{"Tank": n, "TankOrder": i, "Litres": v, "Capacity": c, "Percent": p} for i, (n, v, c, p) in enumerate(rows)]


def _forecast(total, combined, today, texts):
    days, sunday = page.next_sunday(today)
    volume, capacity, percent = total["Litres"], total["Capacity"], total["Percent"]
    used = [v for v in combined.values() if v > 0]
    average = sum(used) / len(used) if used else 0
    projected = max(volume - average * days, 0)
    after = projected / capacity * 100 if capacity else 0
    if percent < 20:
        level, words = "low", f"⚠️ Combined fuel is already below 20% ({percent:.1f}%). Order fuel now."
    elif after < 20:
        level, words = "low", f"⚠️ Combined fuel projected below 20% by end of week ({after:.1f}%). Order fuel."
    elif after < 40:
        level, words = "watch", f"ℹ️ Combined fuel projected at {after:.1f}% by end of week."
    else:
        level, words = "ok", f"✅ Combined fuel projected at {after:.1f}% by end of week — no order needed."
    texts.update({"Banner": words, "Banner level": level, "Row level": _level(after),
                  "End of week": f"End-of-week forecast date: {sunday:%a %d %b %Y}",
                  "Forecast note": "Tank 1 dispenses fuel and is fed by Tank 2, so the reorder decision is based on the "
                                   "combined total. Forecast uses average daily site consumption (combined drawdown, days "
                                   f"with usage only). End of week = Sunday {sunday:%d %b %Y} ({days} day(s) remaining)."})
    return [{"Fuel": "Combined (all tanks)", "Current": f"{volume:,.0f}", "CurrentPercent": f"{percent:.1f}%",
             "AverageDaily": f"{average:,.0f}", "Projected": f"{projected:,.0f}", "ProjectedPercent": f"{after:.1f}%",
             "DaysToEmpty": f"{volume / average:.1f}" if average > 0 else "N/A"}]


def _by_day(dates):
    """Litres by day of the month, added up where two dates share a day number, as the page does."""
    days = {}
    for d, v in dates.items():
        days[d.day] = days.get(d.day, 0) + v
    return days


def _usage(current, previous, now, texts, pictures):
    tank = page.PRIMARY_TANK
    usage = sorted(current.get(tank, {}).items())
    cur, prev = _by_day(current.get(tank, {})), _by_day(previous.get(tank, {}))
    this, last = now.strftime("%B %Y"), (now.date().replace(day=1) - timedelta(days=1)).strftime("%B %Y")
    texts["Usage title"] = f"Daily Usage — {this} (Tank 1)"
    chart = page.bar_chart_svg([(d.day, v) for d, v in usage], page.GOLD) if usage else ""
    used = [v for _, v in usage if v > 0]
    texts.update({"Usage empty": "" if cur else "No dip data this month yet.",
                  "Usage average": f"{sum(used) / len(used) if used else 0:,.0f}" if cur else "",
                  "Usage total": f"{sum(v for _, v in usage):,.0f}" if cur else ""})
    pictures["Usage"] = picture(chart)

    common = sorted(set(cur) & set(prev))
    blank = ("Insufficient data for month-on-month comparison." if not cur or not prev
             else "" if common else "No overlapping days to compare yet.")
    texts.update({"Change empty": blank, "Change lead": "", "Change tone": "less", "Change current": "", "Change previous": "",
                  "Change average": "", "Change current label": f"Avg Daily ({this[:3]})",
                  "Change previous label": f"Avg Daily ({last[:3]})", "Change more label": f"used more than {last}"})
    pictures["Change"] = ""
    if common:
        a, b = (sum(m[d] for d in common) / len(common) for m in (cur, prev))
        gap = a - b
        span = f"day {common[0]}" if len(common) == 1 else f"days {common[0]}–{common[-1]}"
        texts.update({"Change tone": "more" if gap > 0 else "less", "Change current": f"{a:,.0f}",
                      "Change previous": f"{b:,.0f}", "Change average": f"{gap:+,.0f}",
                      "Change lead": f"On average {abs(gap):,.0f} L/day {'more' if gap > 0 else 'less'} this month than {last} "
                                     f"(comparing matching {span})."})
        pictures["Change"] = picture(page.diff_chart_svg([(d, cur[d] - prev[d]) for d in common]))


def build_feed(tanks, cur_consumption, prev_consumption, cur_combined, now=None):
    now = now or datetime.now(page.AWST)
    texts = {"Date": now.strftime("%A, %d %B %Y"), "Updated": now.strftime("%d %b %Y, %I:%M %p AWST").lstrip("0")}
    pictures = {}
    levels = _tanks(tanks, texts, pictures)
    forecast = _forecast(levels[-1], cur_combined, now.date(), texts)
    _usage(cur_consumption, prev_consumption, now, texts, pictures)
    return {"Texts": [{"Panel": k, "Value": v} for k, v in texts.items()],
            "Pictures": [{"Panel": k, "Picture": v} for k, v in pictures.items()],
            "Tanks": levels, "Forecast": forecast}


def write_feed(path, *args, **kwargs):
    """Write the feed whole or not at all."""
    part = f"{path}.part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump({"version": VERSION, "tables": build_feed(*args, **kwargs)}, f, ensure_ascii=False)
    os.replace(part, path)
