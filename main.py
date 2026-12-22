#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GLOBE ORACLE — 米国株オラクル CLI

使い方:
  python main.py report   # 日次: ユニバース取得→スコア→docs/ 一式生成
  python main.py report --if-stale   # 最新の取引日の終値で生成済みなら何もしない（定期実行の予備用）
  python main.py open     # 米国市場が開いている（または1時間以内に開く）なら終了コード 0、他は 1
  python main.py prices   # ライブ価格: 表示中銘柄＋指数＋USDJPY を prices.json へ
"""
import sys
import report as R


def _usage() -> None:
    print(__doc__)


def main() -> int:
    if len(sys.argv) < 2:
        _usage()
        return 1
    cmd = sys.argv[1].strip().lower()
    if cmd == "open":
        return 0 if R.market_live() else 1
    if cmd == "report":
        if "--if-stale" in sys.argv[2:] and not R.needs_report():
            print("[globe] 最新の取引日の終値で生成済みのため、何もしません")
            return 0
        try:
            path = R.write_dashboard()
        except R.DashboardSkipped as e:
            print(f"[globe] dashboard 更新を中止: {e}", file=sys.stderr)
            return 2
        print(f"[globe] dashboard 生成完了: {path}")
        return 0
    if cmd == "prices":
        try:
            data = R.write_prices()
        except R.PricesFailed as e:
            print(f"[globe] prices 更新を中止: {e}", file=sys.stderr)
            return 2
        n = len((data or {}).get("px", {}))
        print(f"[globe] prices 更新完了: {n} 銘柄 + 指数/為替")
        return 0
    _usage()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
