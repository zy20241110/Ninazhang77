#!/usr/bin/env python3
"""One full PAPER-TRADING cycle: manage exits -> scan -> rug-check -> size -> open (simulated) -> log -> equity.
SIMULATED MONEY ONLY. No wallet, no signing, no swaps. Jupiter is called for quotes only."""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common
from common import load_config, load_state, save_state, RunLock, equity, now_utc
import scanner, rug_checker, position_sizer, executor
import equity as eqmod
from trade_logger import TradeLog


def main():
    cfg = load_config()
    with RunLock():
        st = load_state(cfg)
        st["cycle_count"] += 1
        log = TradeLog(cfg, st["cycle_count"])
        rep = {"opened": [], "closed_before": st["closed_count"], "rejected": [], "flagged": []}
        try:
            # 4/6: manage existing positions first (exits are checked before new entries)
            marks = executor.manage_positions(cfg, st, log)
            # 1: scan
            flagged, sstats = scanner.scan(cfg, st, log)
            rep["flagged"], rep["scan_stats"] = flagged, sstats
            for c in flagged:
                # 2: rug check
                ok, reasons, info = rug_checker.check(cfg, c)
                if not ok:
                    log.write("reject", c["mint"], c["symbol"], price=c["price_usd"], reason="; ".join(reasons), details=info)
                    st["cooldowns"][c["mint"]] = {"until": now_utc().timestamp() + cfg["scanner"]["reject_cooldown_hours"] * 3600, "why": "rejected"}
                    rep["rejected"].append((c["symbol"], c["mint"], reasons))
                    continue
                log.write("pass", c["mint"], c["symbol"], price=c["price_usd"], reason="rug checks passed: " + ", ".join(reasons), details=info)
                # 3: size from current equity
                eq, ov = equity(st, marks)
                size, why = position_sizer.size_position(cfg, eq, ov, st["cash_usd"], len(st["positions"]), info.get("liquidity_usd", c["liquidity_usd"]))
                if size <= 0:
                    log.write("skip", c["mint"], c["symbol"], price=c["price_usd"], reason="sizer: " + why)
                    continue
                # 4: simulated open
                pos = executor.open_position(cfg, st, log, c, size, why)
                if pos:
                    rep["opened"].append((c["symbol"], c["mint"], size))
        except Exception as e:  # noqa - never lose state/log on a crash
            log.write("error", reason=repr(e), details={"trace": traceback.format_exc()[-1500:]})
            rep["error"] = repr(e)
        for name, url, err in common.API_FAILURES:
            log.write("error", reason=f"API failure: {name}: {err}", details={"url": url})
        # 6: cycle snapshot (closes already recorded immediately); keeps chart/CSV fresh every run
        eq = eqmod.record(cfg, st, "cycle", marks=locals().get("marks"))
        save_state(cfg, st)
    print(f"cycle {st['cycle_count']} | flagged {len(rep['flagged'])} | rejected {len(rep['rejected'])} | "
          f"opened {len(rep['opened'])} | closed {st['closed_count'] - rep['closed_before']} | "
          f"open {len(st['positions'])} | equity ${eq:,.2f} | api failures {len(common.API_FAILURES)}")
    return rep


if __name__ == "__main__":
    main()
