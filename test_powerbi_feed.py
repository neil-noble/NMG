"""The Power BI feed must say exactly what the fuel page says."""
import base64
import json
from datetime import date, datetime, timedelta

import pytest

import generate_fuel_dashboard as page
import powerbi_feed

NOW = datetime(2027, 3, 31, 5, 6, tzinfo=page.AWST)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(page, "datetime", Clock)


def tanks(one, two):
    return [{"Description": f"Fuelfix 1 Tank {n}", "Volume": v, "Capacity": 110000, "Volume Percent": v / 1100,
             "Status": "Offline", "Last Updated": "2027-03-31 04:22:07"} for n, v in ((1, one), (2, two))]


def month(y, m, days, litres):
    return {"1": {date(y, m, d): float(litres + d * 37.4) for d in range(1, days + 1)}}


# SmartFill's previous month also carries the 1st of this month (seen live 2027-01-02)
SPILL = {"1": {**month(2027, 2, 28, 8056)["1"], date(2027, 3, 1): 4048.0}}
CASES = {
    "previous month runs over": (tanks(76883, 80700), month(2027, 3, 2, 3981), SPILL, {date(2027, 3, 1): 7694.0}),
    "plenty": (tanks(76883, 80700), month(2027, 3, 31, 3981), month(2027, 2, 28, 9000), {date(2027, 3, d): 7694.0 for d in range(1, 31)}),
    "used more": (tanks(40000, 45000), month(2027, 3, 1, 9000), month(2027, 2, 28, 100), {date(2027, 3, 1): 5000.0}),
    "order soon": (tanks(30000, 20000), month(2027, 3, 9, 10), month(2027, 2, 28, 1), {date(2027, 3, 1): 9000.0}),
    "order now": (tanks(9000, 9000), month(2027, 3, 9, 10), month(2027, 2, 28, 1), {date(2027, 3, 1): 100.0}),
    "nothing used": (tanks(90000, 90000), {}, month(2027, 2, 28, 1), {}),
    "no matching days": (tanks(90000, 90000), {"1": {date(2027, 3, 31): 5.0}}, month(2027, 2, 28, 1), {}),
}


@pytest.fixture(params=CASES)
def case(request):
    args = CASES[request.param]
    html = page.build_html(*args)
    feed = powerbi_feed.build_feed(*args, now=NOW)
    return request.param, html, powerbi_feed.plain(html.split("</style>")[1]), feed, {r["Panel"]: r["Value"] for r in feed["Texts"]}


def test_every_wording_and_figure_is_on_the_page(case):
    name, _, shown, feed, texts = case
    for panel, value in texts.items():
        if panel.endswith(("level", "tone")) or (not feed_has_change(texts) and panel.startswith("Change") and panel != "Change empty"):
            continue
        assert " ".join(value.split()) in shown, panel
    for cell in feed["Forecast"][0].values():
        assert cell in shown
    for row in feed["Tanks"]:
        assert f"{row['Percent']:.0f}% {row['Litres']:,.0f} L {row['Tank']}" in shown


def feed_has_change(texts):
    return bool(texts["Change lead"])


def test_colours_follow_the_page(case):
    name, html, _, _, texts = case
    banner = {"low": "banner-warn", "watch": "banner-info", "ok": "banner-ok"}[texts["Banner level"]]
    assert f'class="banner {banner}"' in html
    assert f'<tr class="{ {"low": "row-red", "watch": "row-amber", "ok": ""}[texts["Row level"]]}">' in html
    if feed_has_change(texts):
        assert f'<b style="color:{page.RED if texts["Change tone"] == "more" else page.GREEN}">' in html
    assert texts["Banner level"] == {"order soon": "low", "order now": "low", "used more": "watch"}.get(name, "ok")


def test_pictures_are_the_pages_own_drawings(case):
    _, html, _, feed, texts = case
    pictures = {r["Panel"]: r["Picture"] for r in feed["Pictures"]}
    assert len([p for p in pictures if p.startswith("Gauge")]) == 3
    for panel, value in pictures.items():
        assert len(value) < 32000   # Power BI cuts longer text
        if value:
            drawing = base64.b64decode(value.split(",", 1)[1]).decode()
            assert drawing[drawing.index(">"):] in html
            assert 'width="100%"' not in drawing and "style=" not in drawing.split(">")[0]
    assert bool(pictures["Usage"]) != bool(texts["Usage empty"])
    assert bool(pictures["Change"]) != bool(texts["Change empty"])


def test_schema(case):
    for table, columns in powerbi_feed.SCHEMA.items():
        for row in case[3][table]:
            assert list(row) == list(columns)


def test_build_never_stops(monkeypatch, tmp_path, capsys):
    args = CASES["plenty"]
    monkeypatch.delenv("POWERBI_FEED", raising=False)
    page._write_power_bi_feed(args)
    monkeypatch.setenv("POWERBI_FEED", str(tmp_path / "fuel.feed.json"))
    page._write_power_bi_feed(args)
    assert [p.name for p in tmp_path.iterdir()] == ["fuel.feed.json"]
    assert list(json.loads((tmp_path / "fuel.feed.json").read_text(encoding="utf-8"))["tables"]) == list(powerbi_feed.SCHEMA)
    monkeypatch.setattr(powerbi_feed, "write_feed", lambda *a: 1 / 0)
    page._write_power_bi_feed(args)
    assert "not written (ZeroDivisionError)" in capsys.readouterr().out
