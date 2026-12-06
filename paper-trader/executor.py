"""Role 4 - EXECUTOR (simulated). Opens/closes PAPER positions using Jupiter QUOTES only (no swaps, no wallet)."""
import time
from common import jup_quote, dex_tokens, best_pairs, USDC, USDC_DEC, now_utc, iso
import equity as eqmod


def open_position(cfg, st, log, c, size_usd, size_reason):
    ex = cfg["execution"]
    q = jup_quote(cfg, USDC, c["mint"], size_usd * 10 ** USDC_DEC)
    if not q:
        log.write("skip", c["mint"], c["symbol"], reason="no Jupiter buy quote at size", details={"size_usd": size_usd})
        return None
    impact = q["_impact_pct"]
    qty = int(q["outAmount"]) / 10 ** c["decimals"]
    fill = size_usd / qty
    cost_vs_mid = (fill / c["price_usd"] - 1) * 100
    if impact > ex["max_slippage_pct"]:
        log.write("skip", c["mint"], c["symbol"], price=c["price_usd"], size_usd=size_usd, slippage_pct=round(impact, 3),
                  reason=f"est. slippage {impact:.2f}% > {ex['max_slippage_pct']}% limit")
        return None
    if abs(cost_vs_mid) > ex["max_entry_cost_vs_mid_pct"]:
        log.write("skip", c["mint"], c["symbol"], price=c["price_usd"], size_usd=size_usd, slippage_pct=round(impact, 3),
                  reason=f"quoted fill {cost_vs_mid:+.1f}% away from DexScreener mid (stale/expensive) (> {ex['max_entry_cost_vs_mid_pct']}%)")
        return None
    fee = ex["sim_fee_usd_per_tx"]
    st["cash_usd"] -= size_usd + fee
    st["positions"][c["mint"]] = {
        "mint": c["mint"], "symbol": c["symbol"], "decimals": c["decimals"], "opened": iso(),
        "opened_ts": now_utc().timestamp(), "qty": qty, "cost_usd": size_usd + fee, "entry_fill": fill,
        "entry_mark": c["price_usd"], "last_mark": c["price_usd"], "entry_slippage_pct": impact,
        "close_failures": 0, "pair": c["pair"]}
    log.write("open", c["mint"], c["symbol"], price=fill, size_usd=size_usd, qty=qty, slippage_pct=round(impact, 3),
              reason=f"paper buy via Jupiter quote; fill {cost_vs_mid:+.2f}% vs mid; sizing: {size_reason}; "
                     f"exits TP +{ex['take_profit_pct']}% / SL -{ex['stop_loss_pct']}% / {ex['time_stop_minutes']}min",
              details={"entry_mark": c["price_usd"], "fee_usd": fee})
    return st["positions"][c["mint"]]


def manage_positions(cfg, st, log):
    """Mark open positions, apply TP / SL / time stop, close via sell quote. Returns marks {mint: price}."""
    ex = cfg["execution"]
    marks = {}
    if not st["positions"]:
        return marks
    best = best_pairs(dex_tokens(cfg, list(st["positions"])))
    now = now_utc().timestamp()
    for mint, pos in list(st["positions"].items()):
        pr = best.get(mint)
        liq = ((pr or {}).get("liquidity") or {}).get("usd", 0) if pr else 0
        if pr:
            marks[mint] = pos["last_mark"] = float(pr["priceUsd"])
        px = marks.get(mint)
        age_min = (now - pos["opened_ts"]) / 60
        chg = (px / pos["entry_mark"] - 1) * 100 if px else None
        reason = None
        if chg is not None and chg >= ex["take_profit_pct"]:
            reason = f"take-profit: {chg:+.1f}% >= +{ex['take_profit_pct']}%"
        elif chg is not None and chg <= -ex["stop_loss_pct"]:
            reason = f"stop-loss: {chg:+.1f}% <= -{ex['stop_loss_pct']}%"
        elif age_min >= ex["time_stop_minutes"]:
            reason = f"time stop: held {age_min:.0f} min >= {ex['time_stop_minutes']}"
        elif px is None:
            reason = "price feed lost (pair gone from DexScreener): try to exit"
        if reason:
            close_position(cfg, st, log, pos, reason, px)
    return marks


def close_position(cfg, st, log, pos, reason, mark_px):
    ex = cfg["execution"]
    q = jup_quote(cfg, pos["mint"], USDC, int(pos["qty"] * 10 ** pos["decimals"]))
    if q:
        proceeds = int(q["outAmount"]) / 10 ** USDC_DEC
        impact = q["_impact_pct"]
        if impact > ex["max_slippage_pct"]:
            reason += f" [WARNING exit slippage {impact:.2f}% > limit; closed anyway]"
    else:
        pos["close_failures"] += 1
        if pos["close_failures"] < ex["max_close_failures_before_writeoff"]:
            log.write("skip", pos["mint"], pos["symbol"], reason=f"close wanted ({reason}) but no sell quote; "
                      f"attempt {pos['close_failures']}/{ex['max_close_failures_before_writeoff']}")
            return
        proceeds, impact = 0.0, None
        reason += " [WRITE-OFF: no sell route after repeated attempts, treated as rug/unsellable -> $0]"
    proceeds -= ex["sim_fee_usd_per_tx"] if proceeds > 0 else 0
    pnl = proceeds - pos["cost_usd"]
    st["cash_usd"] += proceeds
    st["realized_pnl_usd"] += pnl
    st["closed_count"] += 1
    del st["positions"][pos["mint"]]
    st["cooldowns"][pos["mint"]] = {"until": now_utc().timestamp() + cfg["scanner"]["traded_cooldown_hours"] * 3600,
                                    "why": "traded"}
    log.write("close", pos["mint"], pos["symbol"], price=(proceeds / pos["qty"] if pos["qty"] else None),
              size_usd=round(proceeds, 4), qty=pos["qty"], pnl_usd=round(pnl, 4),
              pnl_pct=round(pnl / pos["cost_usd"] * 100, 2), slippage_pct=None if impact is None else round(impact, 3),
              reason=reason, details={"mark": mark_px, "entry_mark": pos["entry_mark"], "held_min": round((time.time() - pos["opened_ts"]) / 60, 1)})
    eqmod.record(cfg, st, "close", pos["symbol"], pnl)       # Role 6: immediate equity update
