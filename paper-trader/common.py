"""Shared helpers: config, HTTP, state, time. PAPER TRADING ONLY."""
import fcntl, json, os, time, datetime as dt
import requests, yaml

BASE = os.path.dirname(os.path.abspath(__file__))
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDC_DEC = 6
API_FAILURES = []   # (api, url, error) collected for the cycle report


def load_config(path=None):
    with open(path or os.environ.get("PAPER_CONFIG") or os.path.join(BASE, "config.yaml")) as f:
        return yaml.safe_load(f)


def p(cfg, key):
    return os.path.join(BASE, cfg["paths"][key])


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def iso(t=None):
    return (t or now_utc()).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_json(cfg, name, url, params=None):
    a = cfg["apis"]
    last = None
    for i in range(a.get("retries", 3)):
        try:
            r = requests.get(url, params=params, timeout=a.get("timeout_s", 20),
                             headers={"User-Agent": "paper-trader/1.0"})
            if r.status_code == 429:
                time.sleep(2 + 2 * i); last = "HTTP 429"; continue
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}: {r.text[:120]}"
            if r.status_code in (400, 404):
                break          # no point retrying
            time.sleep(1 + i)
        except Exception as e:  # noqa
            last = repr(e)[:160]; time.sleep(1 + i)
    API_FAILURES.append((name, url, last))
    return None


def dex_tokens(cfg, mints):
    """DexScreener pairs for up to many solana mints (30 per call)."""
    out = []
    mints = list(dict.fromkeys(mints))
    for i in range(0, len(mints), 30):
        chunk = mints[i:i + 30]
        d = http_json(cfg, "dexscreener", f"{cfg['apis']['dexscreener']}/tokens/v1/solana/{','.join(chunk)}")
        if isinstance(d, list):
            out += d
        time.sleep(0.25)
    return out


def best_pairs(pairs, quote_symbols=None):
    """mint -> highest-liquidity pair where the mint is the base token."""
    best = {}
    for pr in pairs:
        if pr.get("chainId") != "solana":
            continue
        if quote_symbols and (pr.get("quoteToken") or {}).get("symbol") not in quote_symbols:
            continue
        m = pr["baseToken"]["address"]
        liq = (pr.get("liquidity") or {}).get("usd", 0) or 0
        if m not in best or liq > ((best[m].get("liquidity") or {}).get("usd", 0) or 0):
            best[m] = pr
    return best


def jup_quote(cfg, in_mint, out_mint, amount_raw):
    """Jupiter QUOTE ONLY (never builds or sends a swap). Returns dict or None."""
    params = {"inputMint": in_mint, "outputMint": out_mint, "amount": str(int(amount_raw)),
              "slippageBps": cfg["execution"]["quote_slippage_bps"]}
    for key in ("jupiter_quote", "jupiter_quote_fallback"):
        d = http_json(cfg, "jupiter", cfg["apis"][key], params)
        if d and d.get("outAmount"):
            d["_impact_pct"] = float(d.get("priceImpactPct") or 0) * 100.0  # API returns a fraction
            return d
        time.sleep(0.3)
    return None


# ---------------- state ----------------
def new_state(cfg):
    return {"cash_usd": cfg["starting_equity_usd"], "start_equity_usd": cfg["starting_equity_usd"],
            "positions": {}, "cooldowns": {}, "realized_pnl_usd": 0.0, "closed_count": 0,
            "cycle_count": 0, "created": iso()}


def load_state(cfg):
    path = p(cfg, "state")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return new_state(cfg)


def save_state(cfg, st):
    path = p(cfg, "state")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, path)


class RunLock:
    def __init__(self):
        self.f = open(os.path.join(BASE, ".run.lock"), "w")
    def __enter__(self):
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("another cycle is already running")
        return self
    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)


def equity(st, marks=None):
    """cash + open positions valued at latest mark price (fallback: last known mark, then entry)."""
    v = 0.0
    for m, pos in st["positions"].items():
        px = (marks or {}).get(m) or pos.get("last_mark") or pos["entry_mark"]
        v += pos["qty"] * px
    return st["cash_usd"] + v, v
