"""Role 2 - RUG CHECKER: contract/liquidity/holder/honeypot checks. Any failure => reject with reason."""
from common import http_json, jup_quote, USDC, USDC_DEC


def check(cfg, c):
    """Returns (passed: bool, reasons: list[str], info: dict)."""
    r = cfg["rug_check"]
    fails, notes, info = [], [], {}
    rep = http_json(cfg, "rugcheck", f"{cfg['apis']['rugcheck']}/v1/tokens/{c['mint']}/report")
    if not rep:
        if r["fail_closed"]:
            return False, ["RugCheck report unavailable (fail-closed)"], info
        notes.append("RugCheck unavailable")
        rep = {}
    # --- authorities
    if r["require_mint_authority_revoked"] and rep.get("mintAuthority"):
        fails.append(f"mint authority NOT revoked ({rep['mintAuthority'][:8]}…)")
    if r["require_freeze_authority_revoked"] and rep.get("freezeAuthority"):
        fails.append(f"freeze authority NOT revoked ({rep['freezeAuthority'][:8]}…)")
    if rep.get("rugged"):
        fails.append("RugCheck marks token as rugged")
    # --- liquidity
    rc_liq = rep.get("totalMarketLiquidity") or 0
    liq = min(c["liquidity_usd"], rc_liq) if rc_liq else c["liquidity_usd"]
    info["liquidity_usd"] = liq
    if liq < r["min_liquidity_usd"]:
        fails.append(f"liquidity ${liq:,.0f} < min ${r['min_liquidity_usd']:,.0f}")
    # --- LP locked / burned
    markets = rep.get("markets") or []
    curve_types = set(r["bonding_curve_market_types"])
    lp_pcts, only_curve = [], bool(markets)
    for m in markets:
        if m.get("marketType") in curve_types:
            continue
        only_curve = False
        lp = m.get("lp") or {}
        liq_m = (lp.get("quoteUSD") or 0) + (lp.get("baseUSD") or 0)
        if "lpLockedPct" in lp:
            lp_pcts.append((liq_m, lp["lpLockedPct"]))
    if only_curve:
        notes.append("bonding-curve market: no LP token (LP check N/A)")
        info["lp_locked_pct"] = None
    elif lp_pcts:
        lp_pcts.sort(reverse=True)
        pct = lp_pcts[0][1]            # largest pool decides
        info["lp_locked_pct"] = pct
        if pct < r["min_lp_locked_pct"]:
            fails.append(f"LP only {pct:.0f}% locked/burned (< {r['min_lp_locked_pct']}%)")
    else:
        fails.append("LP lock status unknown")
    # --- holder concentration (exclude pools / known AMM & curve accounts)
    pool_owners = set()
    for m in markets:
        pool_owners.add(m.get("pubkey"))
        for k in ("liquidityAAccount", "liquidityBAccount"):
            a = m.get(k) or {}
            pool_owners.update([a.get("owner")])
    for addr, meta in (rep.get("knownAccounts") or {}).items():
        if meta.get("type") in ("AMM", "CREATOR_LP") or "pool" in (meta.get("name") or "").lower():
            pool_owners.add(addr)
    holders = [h for h in (rep.get("topHolders") or [])
               if h.get("owner") not in pool_owners and h.get("address") not in pool_owners]
    pcts = sorted([h.get("pct", 0) for h in holders], reverse=True)
    top1, top10 = (pcts[0] if pcts else 0), sum(pcts[:10])
    insider = sum(h.get("pct", 0) for h in holders if h.get("insider"))
    info.update(top1_pct=round(top1, 2), top10_pct=round(top10, 2), insider_pct=round(insider, 2))
    if not holders:
        fails.append("no holder data from RugCheck")
    if top1 > r["max_top1_holder_pct"]:
        fails.append(f"top holder owns {top1:.1f}% (> {r['max_top1_holder_pct']}%)")
    if top10 > r["max_top10_holder_pct"]:
        fails.append(f"top-10 holders own {top10:.1f}% (> {r['max_top10_holder_pct']}%)")
    if insider > r["max_insider_holder_pct"]:
        fails.append(f"insider-flagged holders own {insider:.1f}%")
    # --- transfer fee / tax
    tf = (rep.get("transferFee") or {}).get("pct") or 0
    info["transfer_fee_pct"] = tf
    if tf > r["max_transfer_fee_pct"]:
        fails.append(f"transfer fee/tax {tf}% (> {r['max_transfer_fee_pct']}%)")
    # --- RugCheck score + danger risks
    score = rep.get("score_normalised")
    info["rugcheck_score"] = score
    if score is not None and score > r["max_rugcheck_score_normalised"]:
        fails.append(f"RugCheck risk score {score} (> {r['max_rugcheck_score_normalised']}; 0 safest)")
    risks = rep.get("risks") or []
    info["risks"] = [f"{x.get('level')}:{x.get('name')}" for x in risks]
    if r["reject_on_danger_risks"]:
        for x in risks:
            if x.get("level") == "danger":
                fails.append(f"RugCheck danger: {x.get('name')} {x.get('value') or ''}".strip())
    for x in risks:
        if "honeypot" in (x.get("name") or "").lower() or "cannot sell" in (x.get("description") or "").lower():
            fails.append(f"honeypot signal: {x.get('name')}")
    # --- honeypot / hidden sell tax proxy: Jupiter buy->sell round-trip QUOTE
    dec = (rep.get("token") or {}).get("decimals")
    if dec is None:
        dec = (rep.get("tokenMeta") or {}).get("decimals")
    c["decimals"] = dec
    if dec is None:
        fails.append("token decimals unknown")
    elif not fails:      # only spend quote calls on tokens that survived the static checks
        usd = r["roundtrip_test_usd"]
        buy = jup_quote(cfg, USDC, c["mint"], usd * 10 ** USDC_DEC)
        if not buy:
            fails.append("no Jupiter buy route (can't be traded)")
        else:
            sell = jup_quote(cfg, c["mint"], USDC, int(buy["outAmount"]))
            if not sell:
                fails.append("no Jupiter SELL route for round trip (honeypot risk)")
            else:
                back = int(sell["outAmount"]) / 10 ** USDC_DEC
                loss = (1 - back / usd) * 100
                info["roundtrip_loss_pct"] = round(loss, 2)
                if loss > r["max_roundtrip_loss_pct"]:
                    fails.append(f"round-trip ${usd:.0f} buy→sell loses {loss:.1f}% (> {r['max_roundtrip_loss_pct']}%): tax/illiquid")
    return (not fails), (fails or ["all checks passed"] + notes), info
