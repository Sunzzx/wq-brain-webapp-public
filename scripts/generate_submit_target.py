#!/usr/bin/env python3
import argparse
import csv
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
SUBMITTED_FILE = DATA_DIR / "submitted_ids.txt"
ATTEMPTS_FILE = DATA_DIR / "submission_attempts.jsonl"
sys.path.insert(0, str(REPO_ROOT))

from commands import all_expressions
from main import WQSession


def ensure_files():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SUBMITTED_FILE.touch(exist_ok=True)
    ATTEMPTS_FILE.touch(exist_ok=True)


def load_submitted_ids():
    return {line.strip() for line in SUBMITTED_FILE.read_text().splitlines() if line.strip()} if SUBMITTED_FILE.exists() else set()


def append_submitted_id(alpha_id):
    with SUBMITTED_FILE.open("a") as handle:
        handle.write(f"{alpha_id}\n")


def record_attempt(payload):
    with ATTEMPTS_FILE.open("a") as handle:
        handle.write(json.dumps(payload) + "\n")


def latest_csv():
    files = sorted(DATA_DIR.glob("api_*.csv"), key=lambda path: path.stat().st_mtime, reverse=True)
    return files[0] if files else None


def latest_csv_after(previous_mtime):
    files = sorted(DATA_DIR.glob("api_*.csv"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in files:
        if path.stat().st_mtime > previous_mtime:
            return path
    return None


def build_batch(batch_size, offset):
    expressions = all_expressions()
    settings = [
        {"neutralization": "SUBINDUSTRY", "decay": 4, "truncation": 0.08, "delay": 1, "universe": "TOP3000", "region": "USA"},
        {"neutralization": "SUBINDUSTRY", "decay": 6, "truncation": 0.1, "delay": 1, "universe": "TOP3000", "region": "USA"},
        {"neutralization": "SECTOR", "decay": 4, "truncation": 0.08, "delay": 1, "universe": "TOP3000", "region": "USA"},
        {"neutralization": "SECTOR", "decay": 6, "truncation": 0.1, "delay": 1, "universe": "TOP3000", "region": "USA"},
        {"neutralization": "INDUSTRY", "decay": 6, "truncation": 0.08, "delay": 1, "universe": "TOP3000", "region": "USA"},
    ]
    batch = []
    index = offset
    while len(batch) < batch_size and index < len(expressions) * len(settings):
        expr = expressions[index % len(expressions)]
        setting = settings[(index // len(expressions)) % len(settings)].copy()
        setting["code"] = expr
        batch.append(setting)
        index += 1
    return batch


def read_results(csv_path):
    with csv_path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    winners = []
    for row in rows:
        try:
            sharpe = float(row.get("sharpe") or 0)
            fitness = float(row.get("fitness") or 0)
            turnover = float(row.get("turnover") or 0)
        except ValueError:
            continue
        row["sharpe"] = sharpe
        row["fitness"] = fitness
        row["turnover"] = turnover
        if sharpe >= 1.25 and fitness >= 1.0 and 1 <= turnover <= 70 and row.get("weight") == "PASS":
            winners.append(row)
    winners.sort(key=lambda row: (row["fitness"], row["sharpe"]), reverse=True)
    return rows, winners


def submit_alpha(session, row, submitted_ids):
    alpha_link = row.get("link", "")
    alpha_id = alpha_link.rstrip("/").split("/")[-1]
    if not alpha_id or alpha_id in submitted_ids:
        return {"alpha_id": alpha_id, "status": "skipped", "reason": "already_recorded"}

    session.safe_post(f"https://api.worldquantbrain.com/alphas/{alpha_id}/submit")
    time.sleep(3)
    deadline = time.time() + 90
    payload = None
    while time.time() < deadline:
        response = session.safe_get(f"https://api.worldquantbrain.com/alphas/{alpha_id}/submit")
        if response.status_code == 404:
            return {"alpha_id": alpha_id, "status": "skipped", "reason": "already_submitted_or_missing"}
        if response.content:
            payload = response.json()
            break
        time.sleep(5)

    if payload is None:
        return {"alpha_id": alpha_id, "status": "failed", "reason": "submit_poll_timeout"}

    checks = payload.get("is", {}).get("checks", [])
    failed_checks = [check for check in checks if check.get("result") != "PASS"]
    result = {
        "alpha_id": alpha_id,
        "status": "submitted" if not failed_checks else "failed",
        "failed_checks": failed_checks,
        "expression": row.get("code", ""),
        "metrics": {
            "sharpe": row.get("sharpe"),
            "fitness": row.get("fitness"),
            "turnover": row.get("turnover"),
        },
    }
    if result["status"] == "submitted":
        append_submitted_id(alpha_id)
        submitted_ids.add(alpha_id)
    return result


def main():
    parser = argparse.ArgumentParser(description="Generate WQ alpha batches and submit successful candidates.")
    parser.add_argument("--target", type=int, default=10)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=6)
    parser.add_argument("--sleep-between-rounds", type=int, default=8)
    args = parser.parse_args()

    ensure_files()
    submitted_ids = load_submitted_ids()
    session = WQSession()
    total_success = len(submitted_ids)
    offset = 0
    print(f"starting_submitted={total_success}")

    for round_no in range(1, args.rounds + 1):
        if total_success >= args.target:
            break
        batch = build_batch(args.batch_size, offset)
        offset += len(batch)
        if not batch:
            break
        print(f"round={round_no} batch_size={len(batch)}")
        prior_csv = latest_csv()
        prior_mtime = prior_csv.stat().st_mtime if prior_csv else 0
        pending = session.simulate(batch)
        csv_path = latest_csv_after(prior_mtime)
        print(f"latest_csv={csv_path}")
        print(f"pending_after_simulate={len(pending)}")
        if not csv_path:
            time.sleep(args.sleep_between_rounds)
            continue
        _, winners = read_results(csv_path)
        print(f"strict_winners={len(winners)}")
        for winner in winners:
            result = submit_alpha(session, winner, submitted_ids)
            record_attempt(result)
            print(json.dumps(result))
            if result["status"] == "submitted":
                total_success += 1
                print(f"submitted_total={total_success}")
                if total_success >= args.target:
                    break
        if total_success < args.target:
            time.sleep(args.sleep_between_rounds)
    print(f"final_submitted={total_success}")


if __name__ == "__main__":
    main()
