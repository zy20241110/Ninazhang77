#!/bin/bash
# One PAPER-TRADING cycle (simulated money only). Safe to call from cron/scheduler.
cd "$(dirname "$0")" || exit 1
mkdir -p logs
exec ./venv/bin/python run_cycle.py >> logs/cycle_output.log 2>&1
