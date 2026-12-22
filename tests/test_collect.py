"""The collector, against replies shaped like the documented ones (Kalshi trade API v2,
TheRundown API v2). No network: http_json is replaced."""

import gzip
import json
from datetime import UTC, datetime

import pytest

import collect

TS = datetime(2026, 11, 15, 14, 7, tzinfo=UTC)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "ROOT", tmp_path)
    monkeypatch.setattr(collect.time, "sleep", lambda s: None)
    return tmp_path


def market(ticker, sub, bid, ask, **extra):
    return {
        "ticker": ticker,
        "event_ticker": ticker.rsplit("-", 1)[0],
        "status": "active",
        "title": "Will Sinner win?",
        "yes_sub_title": sub,
        "yes_bid_dollars": bid,
        "yes_ask_dollars": ask,
        "no_bid_dollars": "0.3300",
        "no_ask_dollars": "0.3400",
        "last_price_dollars": "0.6600",
        "volume_fp": "1520.00",
        "close_time": "2026-11-15T20:00:00Z",
        **extra,
    }


def fake_kalshi(url, headers=None, timeout=30):
    if "/series" in url:
        return {
            "series": [
                {"ticker": "KXATPMATCH", "tags": ["Tennis"]},
                {"ticker": "KXATPSETWINNER", "tags": ["Tennis"]},
                {"ticker": "KXNFLGAME", "tags": ["Football"]},
                {"ticker": "KXLIGAPROMATCH", "tags": ["Table tennis"]},
                {"ticker": "KXATP", "tags": ["Tennis"]},
                {"ticker": "KXATPWTA", "tags": ["Tennis"]},
                {"ticker": "KXITFDOUBLES", "tags": ["Tennis"]},
            ]
        }, {}
    if "series_ticker=KXATPMATCH" in url and "cursor=" not in url:
        return {
            "markets": [
                market("KXATPMATCH-26NOV15SINALC-SIN", "Jannik Sinner", "0.6600", "0.6700")
            ],
            "cursor": "page2",
        }, {}
    if "series_ticker=KXATPMATCH" in url:
        return {
            "markets": [
                market("KXATPMATCH-26NOV15SINALC-ALC", "Carlos Alcaraz", "0.3300", "0.3400")
            ],
            "cursor": "",
        }, {}
    if "series_ticker=KXATPSETWINNER" in url:
        return {
            "markets": [
                market(
                    "KXATPSETWINNER-26NOV15SINALC1-SIN",
                    "Sinner",
                    "0.6100",
                    "0.6300",
                    floor_strike=None,
                )
            ]
        }, {}
    if "series_ticker=" in url:
        return {"markets": []}, {}  # the rest of the fixed list: nothing open
    raise AssertionError(url)


def read(path):
    with gzip.open(path, "rt") as f:
        return f.read().splitlines()


def test_kalshi_snapshot_reads_every_page_and_dollar_prices(isolated):
    n, problems = collect.collect_kalshi(TS, fake_kalshi)
    assert n == 3 and problems == []
    (path,) = list((isolated / "data/kalshi/2026/11/15").glob("*.csv.gz"))
    assert path.name == "140700.csv.gz"
    lines = read(path)
    assert lines[0].split(",")[:4] == ["snapshot_ts", "series_ticker", "event_ticker", "ticker"]
    first = dict(zip(collect.KALSHI_COLS, lines[1].split(","), strict=False))
    assert first["yes_bid"] == "0.66" and first["volume"] == "1520.0"
    state = json.loads((isolated / "state/kalshi_series.json").read_text())
    assert {"KXATPMATCH", "KXATPSETWINNER"} <= set(state["series"])
    for left_out in ("KXNFLGAME", "KXLIGAPROMATCH", "KXATP", "KXATPWTA", "KXITFDOUBLES"):
        assert left_out not in state["series"]  # football, table tennis, futures, doubles


def test_which_series_count_as_tennis_matches():
    keep = [
        "KXATPMATCH",
        "KXWTAMATCH",
        "KXITFWMATCH",
        "KXATPCHALLENGERMATCH",
        "KXATPSETWINNER",
        "KXATPGAMETOTAL",
        "KXATPEXACTMATCH",
        "KXATPTIEBREAK",
    ]
    drop = [
        "KXLIGAPROMATCH",
        "KXATP",
        "KXWTA",
        "KXATPWTA",
        "KXITFDOUBLES",
        "KXATPCHALLENGERDOUBLES",
        "KXUSOPEN",
        "KXNFLGAME",
    ]
    assert all(collect.tennis_series(t) for t in keep)
    assert not any(collect.tennis_series(t) for t in drop)


def test_the_series_list_falls_back_when_the_catalog_fails(isolated):
    def broken(url, headers=None, timeout=30):
        if "/series" in url:
            raise RuntimeError("503")
        return {"markets": []}, {}

    assert collect.kalshi_series(TS, broken) == sorted(collect.KALSHI_FALLBACK)


EVENT = {
    "event_id": "ev1",
    "event_date": "2026-11-15T19:00:00Z",
    "teams": [{"name": "Jannik Sinner"}, {"name": "Carlos Alcaraz"}],
    "markets": [
        {
            "market_id": 1,
            "period_id": 0,
            "participants": [
                {
                    "name": "Jannik Sinner",
                    "lines": [
                        {
                            "value": "",
                            "prices": {
                                "19": {"price": -180, "updated_at": "t"},
                                "23": {"price": -175},
                            },
                        }
                    ],
                },
                {
                    "name": "Carlos Alcaraz",
                    "lines": [{"value": "", "prices": {"19": {"price": 150}, "3": {"price": 160}}}],
                },
            ],
        },  # 3 is no free book: dropped
        {
            "market_id": 3,
            "period_id": 0,
            "participants": [
                {"name": "Over", "lines": [{"value": "22.5", "prices": {"22": {"price": -110}}}]}
            ],
        },
        {
            "market_id": 1,
            "period_id": 1,
            "participants": [  # first set only: dropped
                {
                    "name": "Jannik Sinner",
                    "lines": [{"value": "", "prices": {"19": {"price": -150}}}],
                }
            ],
        },
    ],
}


def fake_rundown(url, headers=None, timeout=30):
    assert headers["X-TheRundown-Key"] == "k"
    assert "affiliate_ids=19%2C22%2C23" in url and "main_line=true" in url
    events = [EVENT] if "/sports/38/" in url and "2026-11-15" in url else []
    return {"events": events}, {"x-datapoints": "40" if events else "0"}


def test_sportsbook_snapshot_keeps_free_books_and_full_match_markets(isolated, monkeypatch):
    monkeypatch.setenv("THERUNDOWN_API_KEY", "k")
    n, problems = collect.collect_rundown(TS, fake_rundown)
    assert n == 4 and problems == []
    (path,) = list((isolated / "data/sportsbooks/2026/11/15").glob("*.csv.gz"))
    rows = [
        dict(zip(collect.RUNDOWN_COLS, line.split(","), strict=False)) for line in read(path)[1:]
    ]
    assert {(r["participant"], r["book"], r["price"]) for r in rows} == {
        ("Jannik Sinner", "draftkings", "-180"),
        ("Jannik Sinner", "fanduel", "-175"),
        ("Carlos Alcaraz", "draftkings", "150"),
        ("Over", "betmgm", "-110"),
    }
    assert all(r["tour"] == "ATP" and r["player_2"] == "Carlos Alcaraz" for r in rows)
    budget = json.loads((isolated / "state/rundown_budget.json").read_text())
    assert budget["days"]["2026-11-15"] == 40 and budget["last_snapshot"] == TS.isoformat()


def test_the_budget_spaces_snapshots_and_respects_the_month():
    day = TS.date().isoformat()
    ok, _ = collect.budget_allows(TS, {})
    assert ok  # nothing used yet
    recent = {"last_snapshot": "2026-11-15T13:00:00+00:00", "days": {day: 100}, "last_cost": 100}
    assert not collect.budget_allows(TS, recent)[0]  # an hour ago: too soon
    spent = {"days": {"2026-11-01": 185_000}, "last_cost": 1000}
    ok, why = collect.budget_allows(TS, spent)
    assert not ok and "share" in why  # 5,000 left over 16 days: about 300 a day
    today_full = {"days": {day: 11_000}, "last_cost": 1000}
    assert not collect.budget_allows(TS, today_full)[0]  # (190,000 - 11,000) / 16 days: ~11,200


def test_no_key_means_no_sportsbook_calls(monkeypatch):
    monkeypatch.delenv("THERUNDOWN_API_KEY", raising=False)

    def never(*a, **k):
        raise AssertionError("called")

    assert collect.collect_rundown(TS, never) == (0, [])


def test_a_run_with_no_open_markets_is_not_a_failure(monkeypatch, isolated):
    monkeypatch.setattr(collect, "now_utc", lambda: TS)
    monkeypatch.setattr(
        collect,
        "http_json",
        lambda url, headers=None, timeout=30: ({"series": [], "markets": []}, {}),
    )
    assert collect.main(["--kalshi-only"]) == 0  # the off-season: nothing listed, nothing wrong
    assert not (isolated / "data/kalshi").exists()


def test_a_list_saved_under_an_older_rule_is_redone(isolated):
    """The first live run saved a list with table tennis and futures in it."""
    old = {"day": TS.date().isoformat(), "series": ["KXLIGAPROMATCH", "KXATP"]}
    (isolated / "state").mkdir(exist_ok=True)
    (isolated / "state/kalshi_series.json").write_text(json.dumps(old))
    series = collect.kalshi_series(TS, fake_kalshi)
    assert "KXLIGAPROMATCH" not in series and "KXATPMATCH" in series


# ---- PropLine ---------------------------------------------------------------------------


def pl_market(key, outcomes, line_type="main", period=None, suspended=None):
    return {"key": key, "line_type": line_type, "period": period, "suspended_at": suspended,
            "last_update": "2026-11-15T14:00:00Z", "outcomes": outcomes}  # fmt: skip


def pl_event(tour="Challenger", start="2026-11-15T18:00:00Z", live=False, home="Jan Novak",
             away="Li Wei", tournament="ATP Challenger Lima Men Singles", books=None):  # fmt: skip
    books = books or [{
        "key": "draftkings", "last_update": "2026-11-15T14:00:00Z",
        "markets": [
            pl_market("h2h", [{"name": "J. Novak", "price": -150, "point": None, "side": "home",
                               "last_change_at": "2026-11-15T09:30:00Z"},
                              {"name": "W. Li", "price": 120, "point": None, "side": "away"}]),
            pl_market("totals", [{"name": "Over", "price": -110, "point": 21.5, "side": None},
                                 {"name": "Under", "price": -110, "point": 21.5, "side": None}]),
            pl_market("spreads", [{"name": "J. Novak", "price": -105, "point": -2.5, "side": "home"},
                                  {"name": "W. Li", "price": -115, "point": 2.5, "side": "away"}],
                      line_type="alternate"),
            pl_market("h2h", [{"name": "J. Novak", "price": -140, "point": None, "side": "home"}],
                      period="s1"),
        ],
    }]  # fmt: skip
    return {"id": "77", "tour": tour, "tournament": tournament, "home_team": home,
            "away_team": away, "commence_time": start, "live": live, "is_outright": False,
            "bookmakers": books}  # fmt: skip


def test_propline_keeps_upcoming_singles_full_match_prices_at_the_kept_books():
    other_book = [{"key": "stoiximan", "markets": [pl_market("totals", [
        {"name": "Over", "price": -110, "point": 21.5, "side": None}])]}]  # fmt: skip
    body = [
        pl_event(),
        pl_event(tour="UTR"),  # a format the results don't cover
        pl_event(live=True),
        pl_event(start="2026-11-15T13:00:00Z"),  # already started
        pl_event(home="A Smith / B Jones"),  # doubles
        pl_event(tournament="ATP Challenger Lima Men Doubles"),
        pl_event(books=other_book),  # not a book a pick could be placed at
    ]
    rows = collect.propline_rows(body, TS)
    assert len(rows) == 6  # moneyline, total and spread, two sides each; the set market is out
    # ITF is kept since Dec 21, 2026; UTR, Team and Exhibition events are not
    assert len(collect.propline_rows([pl_event(tour="ITF")], TS)) == 6
    assert collect.propline_rows([pl_event(tour=t) for t in ("Team", "Exhibition", None)], TS) == []
    assert {r["market"] for r in rows} == {"moneyline", "spread", "total"}
    # a side is named as the match names its players, whatever the book calls them
    ml = [r for r in rows if r["market"] == "moneyline"]
    assert [(r["participant"], r["price"], r["line"]) for r in ml] == [
        ("Jan Novak", -150, ""), ("Li Wei", 120, "")]  # fmt: skip
    spread = [r for r in rows if r["market"] == "spread"]
    assert [(r["participant"], r["line"], r["line_type"]) for r in spread] == [
        ("Jan Novak", -2.5, "alternate"), ("Li Wei", 2.5, "alternate")]  # fmt: skip
    assert {r["participant"] for r in rows if r["market"] == "total"} == {"Over", "Under"}
    assert rows[0]["book"] == "draftkings" and rows[0]["start"] == "2026-11-15T18:00:00Z"
    # when the book last changed the price, where the feed says; else the feed's last look
    assert ml[0]["updated_at"] == "2026-11-15T09:30:00Z"
    assert ml[1]["updated_at"] == "2026-11-15T14:00:00Z"


def test_propline_takes_one_request_a_half_hour_and_leaves_the_nba_models_share(
    isolated, monkeypatch
):
    calls = []

    def fake(left):
        def get(url, headers=None, timeout=30):
            calls.append((url, headers))
            return [pl_event()], {"x-daily-remaining": str(left)}

        return get

    assert collect.collect_propline(TS, fake(900)) == (0, [])  # no key: no request
    assert calls == []
    monkeypatch.setenv("PROPLINE_API_KEY", "k-123")
    n, problems = collect.collect_propline(TS, fake(900))
    assert n == 6 and problems == []
    url, headers = calls[0]
    assert "/sports/tennis/odds?" in url and "k-123" not in url  # the key goes in a header
    assert headers == {"X-API-Key": "k-123"}
    assert (isolated / "data" / "propline" / "2026" / "11" / "15" / "140700.csv.gz").exists()
    assert collect.load_state("propline")["remaining"] == 900
    # ten minutes later: too soon
    assert collect.collect_propline(TS + collect.timedelta(minutes=10), fake(900)) == (0, [])
    assert len(calls) == 1
    # half an hour later it asks again, and learns the NBA model has used most of the day's
    later = TS + collect.timedelta(minutes=30)
    collect.collect_propline(later, fake(350))
    assert len(calls) == 2
    # so it stops for the rest of that UTC day
    assert collect.collect_propline(later + collect.timedelta(hours=2), fake(350)) == (0, [])
    assert len(calls) == 2
    # and starts again the next day, when the count is new
    collect.collect_propline(later + collect.timedelta(hours=12), fake(990))
    assert len(calls) == 3


def test_a_failed_propline_request_is_a_problem_not_a_crash(isolated, monkeypatch):
    monkeypatch.setenv("PROPLINE_API_KEY", "k-123")

    def boom(url, headers=None, timeout=30):
        raise RuntimeError("GET https://api.prop-line.com/v1/sports/tennis/odds failed: timeout")

    n, problems = collect.collect_propline(TS, boom)
    assert n == 0 and len(problems) == 1 and "k-123" not in problems[0]
    assert collect.collect_propline(TS + collect.timedelta(minutes=5), boom) == (0, [])  # waits


def test_propline_snapshots_are_kept_out_of_the_public_repository():
    from pathlib import Path

    ignore = (Path(collect.__file__).resolve().parent / ".gitignore").read_text()
    assert "data/propline/" in ignore.split()
