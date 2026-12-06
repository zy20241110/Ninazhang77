# Paper trader (Solana)

仅模拟交易：虚拟资金，不连接钱包、不签名、不进行真实兑换。

Simulated-money Solana paper trader. It scans new pairs, checks rug risk, sizes positions from current equity, and opens or closes paper positions. No wallet, no signing, no real swaps, no Phantom. Jupiter is used for quotes only.

## Install

From this directory:

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

## Run one cycle

```bash
./venv/bin/python run_cycle.py
```

Or `./run_cycle.sh`, which runs the same cycle and appends the summary line to `logs/cycle_output.log`. Suggested schedule: every 5 minutes.

Config: `config.yaml`. State: `state/state.json` (delete it to reset to $1000). Logs: `logs/trades_log.csv`, `logs/trades_log.jsonl`, `logs/equity_curve.csv`, `logs/equity_curve.png`.

Roles: `scanner.py`, `rug_checker.py`, `position_sizer.py`, `executor.py`, `trade_logger.py`, `equity.py`. Orchestrator: `run_cycle.py`.
