"""Role 6 - EQUITY UPDATER: on each close, append to equity curve CSV and regenerate the PNG."""
import csv, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import datetime as dt
from common import p, iso, equity

FIELDS = ["ts", "event", "symbol", "pnl_usd", "cash_usd", "open_value_usd", "equity_usd"]


def record(cfg, st, event, symbol="", pnl_usd=None, marks=None):
    eq, ov = equity(st, marks)
    path = p(cfg, "equity_csv")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(FIELDS)
        w.writerow([iso(), event, symbol, "" if pnl_usd is None else round(pnl_usd, 4),
                    round(st["cash_usd"], 4), round(ov, 4), round(eq, 4)])
    plot(cfg)
    return eq


def plot(cfg):
    rows = list(csv.DictReader(open(p(cfg, "equity_csv"))))
    if not rows:
        return
    t = [dt.datetime.strptime(r["ts"], "%Y-%m-%dT%H:%M:%SZ") for r in rows]
    y = [float(r["equity_usd"]) for r in rows]
    fig, ax = plt.subplots(figsize=(9, 4.5))
    ax.plot(t, y, "-", color="#2563eb", lw=1.6)
    ax.axhline(cfg["starting_equity_usd"], color="gray", ls="--", lw=1, label="start")
    for ti, yi, r in zip(t, y, rows):
        if r["event"] == "close":
            ax.plot(ti, yi, "o", color="#16a34a" if float(r["pnl_usd"] or 0) >= 0 else "#dc2626", ms=6)
    ax.set_title(f"PAPER equity curve (simulated) - now ${y[-1]:,.2f}")
    ax.set_ylabel("USD"); ax.grid(alpha=.3); ax.legend(loc="best")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
    fig.autofmt_xdate(); fig.tight_layout()
    fig.savefig(p(cfg, "equity_png"), dpi=110); plt.close(fig)
