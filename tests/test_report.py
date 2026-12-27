"""report.py の回帰テスト（通信なし・標準ライブラリだけ）。
実行: python -m unittest discover -s tests
"""
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import report as R  # noqa: E402


def et(y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=R.ET)


def bars(rows, start):
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"],
                        index=pd.bdate_range(start, periods=len(rows)))


class Session(unittest.TestCase):
    def test_last_complete_session(self):
        f = R._signal_session
        self.assertEqual(f(et(2026, 12, 15, 10, 34)), date(2026, 12, 14))   # 取引時間中 → 前営業日
        self.assertEqual(f(et(2026, 12, 15, 16, 4)), date(2026, 12, 14))    # 引け直後は値が固まっていない
        self.assertEqual(f(et(2026, 12, 15, 16, 30)), date(2026, 12, 15))
        self.assertEqual(f(et(2026, 12, 19, 12)), date(2026, 12, 18))       # 土曜
        self.assertEqual(f(et(2026, 11, 27, 13, 30)), date(2026, 11, 27))   # 感謝祭翌日は13時引け
        self.assertEqual(f(et(2026, 11, 26, 20)), date(2026, 11, 25))       # 休場日

    def test_holidays(self):
        self.assertFalse(R._is_trading_day(date(2028, 1, 17)))
        self.assertFalse(R._is_trading_day(date(2026, 12, 25)))
        self.assertTrue(R._is_trading_day(date(2026, 12, 24)))


class Freshness(unittest.TestCase):
    def test_market_live(self):
        for t, want in [(et(2026, 12, 15, 7, 15), False), (et(2026, 12, 15, 7, 45), True), (et(2026, 12, 15, 12), True),
                        (et(2026, 12, 15, 16), False), (et(2026, 11, 27, 13, 30), False), (et(2026, 12, 25, 12), False)]:
            with mock.patch.object(R, "_et_now", return_value=t):
                self.assertEqual(R.market_live(), want, t)

    def test_needs_report(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as t, mock.patch.object(R, "DOCS", Path(t)), \
                mock.patch.object(R, "_et_now", return_value=et(2026, 12, 15, 21)):
            self.assertTrue(R.needs_report())                                 # ファイルが無い
            for ses, want in [("2026-12-15", False), ("2026-12-14", True), (None, True)]:
                (Path(t) / "stocks.json").write_text(json.dumps({"session": ses}), encoding="utf-8")
                self.assertEqual(R.needs_report(), want, ses)

    def test_prices_not_overwritten_when_empty(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as t, mock.patch.object(R, "DOCS", Path(t)), \
                mock.patch("yfinance.download", return_value=pd.DataFrame()):
            (Path(t) / "stocks.json").write_text(json.dumps({"shown": ["X"]}), encoding="utf-8")
            (Path(t) / "prices.json").write_text("keep", encoding="utf-8")
            with self.assertRaises(R.PricesFailed):
                R.write_prices()
            self.assertEqual((Path(t) / "prices.json").read_text(encoding="utf-8"), "keep")


class PartialBar(unittest.TestCase):
    """取引時間中に動いた回で、途中の日足を終値として扱わない（12/2・12/15 に実際に起きた）。"""

    def test_today_dropped_while_open(self):
        df = bars([[1, 2, 1, 2]] * 3, "2026-12-11")                          # 12/11, 14, 15
        self.assertEqual(len(R._complete_bars(df, et(2026, 12, 15, 10, 34))), 2)
        self.assertEqual(len(R._complete_bars(df, et(2026, 12, 15, 17))), 3)
        self.assertEqual(len(R._complete_bars(df, et(2026, 12, 16, 3))), 3)

    def test_download_uses_complete_bars(self):
        df = bars([[1, 2, 1, 2]] * 3, "2026-12-11")
        multi = pd.concat({"X": df}, axis=1)
        with mock.patch("yfinance.download", return_value=multi), \
                mock.patch.object(R, "_et_now", return_value=et(2026, 12, 15, 10, 34)):
            self.assertEqual(len(R._download_batch(["X"])["X"]), 2)


class Track(unittest.TestCase):
    E = staticmethod(lambda **k: dict({"c": "X", "sd": "2026-10-30", "p": 100, "lim": 100, "t": 104, "s": 97, "xd": 3}, **k))

    def ev(self, rows, **k):
        return R._track_eval(self.E(**k), bars(rows, "2026-11-02"))

    def test_rules(self):
        self.assertEqual(self.ev([[101, 103, 100.5, 102]])["st"], "nofill")
        e = self.ev([[99.5, 101, 99, 100], [100, 104.2, 99.8, 104]])
        self.assertEqual((e["st"], e["ep"], e["xp"], e["days"]), ("win", 99.5, 104, 2))
        self.assertEqual(self.ev([[99.5, 101, 99, 100], [95, 96, 94, 95]])["xp"], 95)      # 窓下げは寄り値
        self.assertEqual(self.ev([[99.5, 101, 99, 100], [100, 105, 96, 100]])["st"], "loss")  # 同日両方→損切
        flat = [[99.5, 101, 99, 100]] + [[100, 101, 99, 100.5]] * 25
        self.assertEqual((self.ev(flat)["st"], self.ev(flat)["days"]), ("time", 20))
        self.assertEqual(self.ev(flat[:5])["st"], "open")

    def test_open_outside_levels_is_skipped(self):
        """寄り付きで既に損切り割れ／利確超えなら買わない（以前は「0%で損切り」と数えていた）。"""
        self.assertEqual(self.ev([[96, 97, 95, 96]])["st"], "nofill")
        self.assertEqual(self.ev([[104.5, 105, 99, 100]])["st"], "nofill")

    def test_split_adjusts_levels(self):
        """Yahoo が分割で過去の値を書き換えたら、保存した利確/損切も同じ比率で直す（CTVA の例）。"""
        df = pd.concat([bars([[20, 20, 20, 20]], "2026-10-30"),              # 1:5分割で 100 → 20
                        bars([[19.9, 20.2, 19.8, 20], [20, 20.9, 19.9, 20.8]], "2026-11-02")])
        e = R._track_eval(self.E(), df)
        self.assertEqual((e["st"], e["days"]), ("win", 2))
        self.assertAlmostEqual(e["ret"], 20.8 / 19.9 - 1, places=4)
        normal = pd.concat([bars([[100, 100, 100, 100]], "2026-10-30"), bars([[99, 100, 92, 93]], "2026-11-02")])
        self.assertEqual(R._corp_action_ratio(normal, date(2026, 10, 30), 97.5), 1.0)   # 普通の値動きは補正しない

    def test_no_duplicate_while_open(self):
        fr = {"X": bars([[99.5, 101, 99, 100]] * 5, "2026-11-02"), "SPY": bars([[500, 501, 499, 500]] * 30, "2026-10-30")}
        p = [{"c": "X", "p": 100, "lim": 100, "t": 104, "s": 97}]
        d = R.track_update(p, fr, date(2026, 10, 30), {"entries": []})
        d = R.track_update(p, fr, date(2026, 11, 3), d)
        self.assertEqual(len(d["entries"]), 1)


class Verdict(unittest.TestCase):
    def v(self, rets, bm=0.0):
        return R._track_verdict({"entries": [{"st": "win" if r > 0 else "loss", "ret": r, "bm": bm, "days": 3} for r in rets]})

    def test_verdict(self):
        self.assertEqual(self.v([0.05] * 29), "")                                 # 件数不足では何も言わない
        self.assertIn("勝てています", self.v([0.05, 0.04] * 20))
        self.assertIn("負けています", self.v([-0.05, 0.02] * 40))
        self.assertIn("まだ言えません", self.v([0.06, -0.04] * 20))                # 0をまたぐ
        self.assertIn("負けています", self.v([0.005, 0.006] * 20))                 # 手数料より小さい勝ち
        self.assertEqual(R._track_verdict(None), "")


class Holdings(unittest.TestCase):
    def test_parse(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "h.txt"
            f.write_text("# c\nCCL,29.51,49株\nAAPL,180,210,165\nMSFT,400,5 株,450,380,2026/12/1\nBAD,x\n", encoding="utf-8")
            with mock.patch.object(R, "HOLDINGS_FILE", f):
                h = R.load_holdings()
        self.assertEqual(h[0], {"code": "CCL", "avg": 29.51, "qty": 49.0})
        self.assertEqual(h[1], {"code": "AAPL", "avg": 180.0, "tgt": 210.0, "stp": 165.0})
        self.assertEqual(h[2], {"code": "MSFT", "avg": 400.0, "qty": 5.0, "since": "2026-12-01", "tgt": 450.0, "stp": 380.0})
        self.assertEqual(len(h), 3)


class Sec(unittest.TestCase):
    def run_codes(self, codes):
        rs = [mock.Mock(status_code=c, text="x", json=lambda: {"hits": {"hits": [1]}}) for c in codes]
        with mock.patch.object(R.requests, "get", side_effect=rs) as g, mock.patch("time.sleep"):
            try:
                return R._sec_search("q", "8-K", "a", "b"), g.call_count
            except RuntimeError as e:
                return str(e)[:8], g.call_count

    def test_retry(self):
        self.assertEqual(self.run_codes([500, 503, 200]), ([1], 3))      # 一時的な障害は取り直す
        self.assertEqual(self.run_codes([500] * 4), ("HTTP 500", 4))     # 続くなら諦めて理由を残す
        self.assertEqual(self.run_codes([403]), ("HTTP 403", 1))         # 設定の誤りは繰り返さない


class Hero(unittest.TestCase):
    def test_split(self):
        """動くものは前面だけ・動かないものは背景だけに分かれ、何も失われない。"""
        import re
        out = R._split_hero(R.HERO_SVG)
        back, front = out.split("</svg>")[:2]
        self.assertNotIn("<animate", back)
        self.assertEqual(front.count("<animate"), R.HERO_SVG.count("<animate"))
        self.assertNotIn("filter", R.HERO_SVG)                                  # 毎コマのぼかし計算を戻さない
        ids = re.findall(r'\bid="([^"]+)"', out)
        self.assertEqual(len(ids), len(set(ids)))
        for ref in set(re.findall(r'url\(#([^)]+)\)', out)) | {"hTicker", "hLive", "hDot"}:
            self.assertIn(ref, ids)

    def test_no_fake_numbers(self):
        """絵の中に架空の指数や、常に LIVE の表示を入れない。"""
        self.assertNotRegex(R.HERO_SVG, r"[▲▼]\s*\d|LIVE")


class Page(unittest.TestCase):
    def test_build_dashboard(self):
        """画面を丸ごと生成できる。外部由来の文字はエスケープされる。"""
        a = R.Analysis("GPN", "<b>Evil</b>", "Financials", 97.0)
        a.sc, a.g, a.tgt, a.stp, a.rr = 60, "BUY", 105.9, 90.4, 1.3
        a.fund = {"target_pct": 12, "target_mean": 110, "fair": 120, "valuation": "割安", "fair_gap": 20}
        a.bt = {"win_rate": 45, "loss_rate": 38, "n": 250, "avg_days": 7.8, "avg_days_loss": 5.1}
        with mock.patch.object(R, "_et_now", return_value=et(2026, 12, 15, 21)):
            meta = R.market_window()
            meta["session"] = "2026-12-14"
            tr = {"since": "2026-07-10", "entries": [dict(c="X", n="X", sd="2026-12-01", st="loss", ret=-0.03, bm=0.0, days=3)] * 40}
            html, st = R.build_dashboard([a], meta, 155.0, [{"code": "GPN", "avg": 95.0, "qty": 3.0}], [], {}, [], {}, {"records": []}, tr)
        self.assertNotIn("<b>Evil</b>", html)
        self.assertIn("負けています", html)
        self.assertIn("1日古い判定", html)
        self.assertEqual(st["session"], "2026-12-14")
        for key in ("hold", "buy", "track", "coach"):
            self.assertIn(f'data-key="{key}"', html)


if __name__ == "__main__":
    unittest.main()
