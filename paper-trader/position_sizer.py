"""Role 3 - POSITION SIZER: size from CURRENT simulated equity, never a fixed dollar amount."""


def size_position(cfg, eq, open_value, cash, n_open, liquidity_usd):
    """Returns (size_usd, reason). size_usd == 0 means skip."""
    z, ex = cfg["sizing"], cfg["execution"]
    if n_open >= z["max_open_positions"]:
        return 0.0, f"max open positions reached ({z['max_open_positions']})"
    risk_usd = eq * z["risk_per_trade_pct"] / 100.0
    by_risk = risk_usd / (ex["stop_loss_pct"] / 100.0)          # loss at stop == risk_usd
    cap_trade = eq * z["max_position_pct"] / 100.0
    room = eq * z["max_total_exposure_pct"] / 100.0 - open_value
    cap_liq = liquidity_usd * z["max_pct_of_pool_liquidity"] / 100.0
    size = min(by_risk, cap_trade, room, cap_liq, cash - ex["sim_fee_usd_per_tx"] * 2)
    parts = {"risk": by_risk, "per_trade_cap": cap_trade, "exposure_room": room, "liq_cap": cap_liq, "cash": cash}
    binding = min(parts, key=parts.get) if size > 0 else "none"
    if size < z["min_position_usd"]:
        return 0.0, f"size ${max(size,0):.2f} below min ${z['min_position_usd']} (binding limit: {binding}; equity ${eq:.2f})"
    return round(size, 2), (f"equity ${eq:.2f}; risk {z['risk_per_trade_pct']}% = ${risk_usd:.2f} / stop {ex['stop_loss_pct']}% "
                            f"-> ${by_risk:.2f}; binding limit: {binding}")
