"""Role 5 - LOGGER: append every decision (flag / reject / open / close / skip / error) with its reason."""
import csv, json, os
from common import p, iso

FIELDS = ["ts", "cycle", "event", "mint", "symbol", "price", "size_usd", "qty", "pnl_usd", "pnl_pct",
          "slippage_pct", "reason", "details"]


class TradeLog:
    def __init__(self, cfg, cycle):
        self.csv, self.jsonl, self.cycle = p(cfg, "trades_csv"), p(cfg, "trades_jsonl"), cycle
        os.makedirs(os.path.dirname(self.csv), exist_ok=True)

    def write(self, event, mint="", symbol="", price=None, size_usd=None, qty=None, pnl_usd=None,
              pnl_pct=None, slippage_pct=None, reason="", details=None):
        row = {"ts": iso(), "cycle": self.cycle, "event": event, "mint": mint, "symbol": symbol, "price": price,
               "size_usd": size_usd, "qty": qty, "pnl_usd": pnl_usd, "pnl_pct": pnl_pct,
               "slippage_pct": slippage_pct, "reason": reason, "details": details or {}}
        new = not os.path.exists(self.csv)
        with open(self.csv, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if new:
                w.writeheader()
            w.writerow({**row, "details": json.dumps(row["details"], default=str)})
        with open(self.jsonl, "a") as f:
            f.write(json.dumps(row, default=str) + "\n")
        return row
