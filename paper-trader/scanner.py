"""Role 1 - SCANNER: find new Solana pairs with sudden volume spikes. Flags only; never trades."""
import time
from common import http_json, dex_tokens, best_pairs, now_utc


def _candidate_mints(cfg):
    ds, rc = cfg["apis"]["dexscreener"], cfg["apis"]["rugcheck"]
    mints = {}
    for name, url, key in [
        ("dexscreener", f"{ds}/token-profiles/latest/v1", "tokenAddress"),
        ("dexscreener", f"{ds}/token-boosts/latest/v1", "tokenAddress"),
        ("rugcheck", f"{rc}/v1/stats/new_tokens", "mint"),
        ("rugcheck", f"{rc}/v1/stats/recent", "mint"),
    ]:
        d = http_json(cfg, name, url)
        for x in d or []:
            if name == "dexscreener" and x.get("chainId") != "solana":
                continue
            if x.get(key):
                mints[x[key]] = url.split("/")[-2] if "dexscreener" in url else "rugcheck_" + url.split("/")[-1]
    return mints


def scan(cfg, state, log):
    """Returns list of flagged candidates (dicts), strongest spike first."""
    s = cfg["scanner"]
    cands = _candidate_mints(cfg)
    pairs = dex_tokens(cfg, list(cands))
    best = best_pairs(pairs, s["quote_symbols"])
    now_ms = now_utc().timestamp() * 1000
    flagged, stats = [], {"candidates": len(cands), "with_pairs": len(best), "too_old": 0,
                          "low_liq_or_vol": 0, "no_spike": 0, "cooldown": 0, "held": 0}
    for mint, pr in best.items():
        sym = pr["baseToken"].get("symbol")
        if mint in state["positions"]:
            stats["held"] += 1; continue
        cd = state["cooldowns"].get(mint)
        if cd and cd["until"] > now_ms / 1000:
            stats["cooldown"] += 1; continue
        created = pr.get("pairCreatedAt")
        if not created:
            continue
        age_h = (now_ms - created) / 3.6e6
        if age_h > s["max_pair_age_hours"] or age_h < 0:
            stats["too_old"] += 1; continue
        liq = (pr.get("liquidity") or {}).get("usd", 0) or 0
        v = pr.get("volume") or {}
        m5, h1, h6 = v.get("m5", 0) or 0, v.get("h1", 0) or 0, v.get("h6", 0) or 0
        if liq < s["min_liquidity_usd"] or h1 < s["min_volume_h1_usd"]:
            stats["low_liq_or_vol"] += 1; continue
        floor = s["baseline_floor_usd_per_h"]
        # prior hourly baseline: previous 5h if the pair is older than 1h, else the earlier 55 min of the hour
        if age_h > 1.0 and h6 > h1:
            base_h = max((h6 - h1) / 5.0, floor)
        else:
            base_h = max((h1 - m5) * 12.0 / 11.0, floor)
        r5 = (m5 * 12.0) / base_h
        r1 = h1 / base_h if age_h > 1.0 and h6 > h1 else 0.0
        tx = (pr.get("txns") or {}).get("h1") or {}
        b, sl = tx.get("buys", 0), tx.get("sells", 0)
        buy_ratio = b / (b + sl) if (b + sl) else 0
        spike = (r5 >= s["spike_ratio_5m"] and m5 >= s["min_volume_m5_usd"]) or r1 >= s["spike_ratio_1h"]
        if not spike or buy_ratio < s["min_buy_ratio"]:
            stats["no_spike"] += 1; continue
        c = {"mint": mint, "symbol": sym, "name": pr["baseToken"].get("name"), "pair": pr["pairAddress"],
             "dex": pr.get("dexId"), "source": cands.get(mint), "price_usd": float(pr["priceUsd"]),
             "liquidity_usd": liq, "age_h": round(age_h, 2), "vol_m5": m5, "vol_h1": h1, "vol_h6": h6,
             "baseline_h": round(base_h, 1), "ratio_5m": round(r5, 2), "ratio_1h": round(r1, 2),
             "buy_ratio": round(buy_ratio, 2), "url": pr.get("url"),
             "price_change_h1": (pr.get("priceChange") or {}).get("h1"), "fdv": pr.get("fdv")}
        flagged.append(c)
    flagged.sort(key=lambda c: max(c["ratio_5m"], c["ratio_1h"]), reverse=True)
    flagged = flagged[: s["max_flagged_per_cycle"]]
    for c in flagged:
        log.write("flag", mint=c["mint"], symbol=c["symbol"], price=c["price_usd"],
                  reason=(f"volume spike: 5m ${c['vol_m5']:.0f} (x12 = {c['ratio_5m']}x prior-hourly baseline ${c['baseline_h']}/h), "
                          f"1h ${c['vol_h1']:.0f} ({c['ratio_1h']}x baseline), age {c['age_h']}h, liq ${c['liquidity_usd']:.0f}, buy ratio {c['buy_ratio']}"),
                  details=c)
    return flagged, stats
