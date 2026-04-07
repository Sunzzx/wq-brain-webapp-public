#!/usr/bin/env python3
import argparse
import html
import json
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from main import WQSession
from scripts.generate_submit_target import ensure_files, load_submitted_ids, record_attempt, submit_alpha


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
RUN_LOG = DATA_DIR / "webapp_runner.log"
DEFAULTS = {"target": 10, "rounds": 4, "batch_size": 6, "sleep_between_rounds": 8}


class RunnerState:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.log_handle = None
        self.started_at = None
        self.command = None

    def python_bin(self):
        venv_python = REPO_ROOT / ".venv" / "bin" / "python"
        return str(venv_python if venv_python.exists() else Path(sys.executable))

    def start(self, params):
        with self.lock:
            if self.process and self.process.poll() is None:
                return False, "A batch run is already active."
            ensure_files()
            RUN_LOG.parent.mkdir(parents=True, exist_ok=True)
            self.log_handle = RUN_LOG.open("ab")
            self.command = [
                self.python_bin(),
                "scripts/generate_submit_target.py",
                "--target", str(params["target"]),
                "--rounds", str(params["rounds"]),
                "--batch-size", str(params["batch_size"]),
                "--sleep-between-rounds", str(params["sleep_between_rounds"]),
            ]
            self.process = subprocess.Popen(
                self.command,
                cwd=REPO_ROOT,
                stdout=self.log_handle,
                stderr=subprocess.STDOUT,
            )
            self.started_at = time.time()
            return True, "Batch run started."

    def stop(self):
        with self.lock:
            if not self.process or self.process.poll() is not None:
                self.cleanup()
                return False, "No batch run is active."
            self.process.terminate()
            return True, "Stop signal sent."

    def cleanup(self):
        if self.process and self.process.poll() is not None and self.log_handle:
            self.log_handle.close()
            self.log_handle = None

    def status(self):
        with self.lock:
            self.cleanup()
            active = bool(self.process and self.process.poll() is None)
            return {
                "active": active,
                "pid": self.process.pid if active else None,
                "started_at": self.started_at,
                "command": self.command,
                "returncode": None if active or not self.process else self.process.poll(),
            }


RUNNER = RunnerState()


def latest_csv():
    files = sorted(DATA_DIR.glob("api_*.csv"), key=lambda path: path.stat().st_mtime, reverse=True)
    return files[0] if files else None


def latest_rows(limit=20):
    path = latest_csv()
    if not path:
        return None, []
    import csv
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    return path.name, rows[-limit:]


def attempt_rows(limit=20):
    path = DATA_DIR / "submission_attempts.jsonl"
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(errors="replace").splitlines()[-limit:]:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            rows.append({"raw": line})
    return rows


def read_tail(path, line_count=40):
    if not path.exists():
        return []
    return path.read_text(errors="replace").splitlines()[-line_count:]


def dashboard_state():
    ensure_files()
    csv_name, rows = latest_rows()
    return {
        "runner": RUNNER.status(),
        "submitted_count": len(load_submitted_ids()),
        "latest_csv": csv_name,
        "latest_rows": rows,
        "attempts": attempt_rows(),
        "runner_log": read_tail(RUN_LOG),
    }


def parse_form(body):
    parsed = parse_qs(body.decode("utf-8"))
    return {key: values[0] for key, values in parsed.items()}


def render_page(message=""):
    state = dashboard_state()
    runner = state["runner"]
    started_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(runner["started_at"])) if runner["started_at"] else "-"
    rows_html = "".join(
        "<tr>"
        f"<td>{html.escape(str(row.get('link', '')).split('/')[-1])}</td>"
        f"<td>{html.escape(str(row.get('sharpe', '')))}</td>"
        f"<td>{html.escape(str(row.get('fitness', '')))}</td>"
        f"<td>{html.escape(str(row.get('turnover', '')))}</td>"
        f"<td>{html.escape(str(row.get('weight', '')))}</td>"
        f"<td><code>{html.escape(str(row.get('code', '')))}</code></td>"
        "</tr>"
        for row in reversed(state["latest_rows"])
    )
    attempts_html = "".join(
        "<tr>"
        f"<td>{html.escape(str(item.get('alpha_id', '')))}</td>"
        f"<td>{html.escape(str(item.get('status', '')))}</td>"
        f"<td><code>{html.escape(json.dumps(item.get('failed_checks', item.get('reason', ''))))}</code></td>"
        "</tr>"
        for item in reversed(state["attempts"])
    )
    message_html = f"<div class='message'>{html.escape(message)}</div>" if message else ""
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>WQ Brain Webapp</title>
<style>
body{{margin:0;font-family:Georgia,serif;background:#f6f0e5;color:#201d18}} .wrap{{max-width:1100px;margin:0 auto;padding:28px 18px 48px}}
.panel{{background:#fffaf2;border:1px solid #e7dbc7;border-radius:18px;padding:18px;box-shadow:0 12px 28px rgba(0,0,0,.06)}} .hero,.grid{{display:grid;gap:18px}}
.hero{{grid-template-columns:1.3fr 1fr}} .grid{{grid-template-columns:1.2fr .8fr;margin-top:18px}} .stats{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}
.stat{{background:#fff;border:1px solid #e7dbc7;border-radius:14px;padding:12px}} h1{{font-size:40px;margin:0 0 10px}} h2,h3{{margin:0 0 10px}} p{{color:#695f54}}
form{{display:grid;gap:10px}} .row{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}} input,button{{width:100%;box-sizing:border-box;padding:12px 14px;border-radius:12px;font:inherit}}
input{{border:1px solid #dbcdb6}} button{{border:none;background:#1f1f1a;color:#fff;cursor:pointer}} .alt{{background:#0f766e}} .warn{{background:#d97706}}
table{{width:100%;border-collapse:collapse;font-size:14px}} th,td{{text-align:left;padding:9px 7px;border-bottom:1px solid #eadfcd;vertical-align:top}} code,pre{{font-family:Menlo,monospace;font-size:12px;white-space:pre-wrap;word-break:break-word}}
.message{{margin-bottom:16px;padding:12px 14px;background:#ecfdf5;border:1px solid #a7f3d0;border-radius:12px}}
@media (max-width:900px){{.hero,.grid,.row,.stats{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">{message_html}
<div class="hero">
<section class="panel"><h1>WQ Brain Control Room</h1><p>Run alpha batches, inspect the newest simulation file, and manually submit an alpha.</p>
<div class="stats"><div class="stat"><span>Submitted</span><strong>{state["submitted_count"]}</strong></div><div class="stat"><span>Runner</span><strong>{"running" if runner["active"] else "idle"}</strong></div><div class="stat"><span>Latest CSV</span><strong style="font-size:16px">{html.escape(state["latest_csv"] or "-")}</strong></div></div></section>
<section class="panel"><h2>Batch Run</h2><p>Started: {started_at}</p>
<form method="post" action="/run"><div class="row"><input name="target" type="number" min="1" value="{DEFAULTS["target"]}"><input name="rounds" type="number" min="1" value="{DEFAULTS["rounds"]}"><input name="batch_size" type="number" min="1" value="{DEFAULTS["batch_size"]}"><input name="sleep_between_rounds" type="number" min="0" value="{DEFAULTS["sleep_between_rounds"]}"></div><button class="alt" type="submit">Start Batch Runner</button></form>
<form method="post" action="/stop"><button class="warn" type="submit">Stop Active Runner</button></form>
<h3 style="margin-top:16px">Manual Submit</h3><form method="post" action="/submit"><input name="alpha_id" placeholder="Alpha ID" required><input name="expression" placeholder="Optional expression label"><button type="submit">Submit Alpha</button></form></section></div>
<div class="grid"><section class="panel"><h2>Latest Simulation Rows</h2><table><thead><tr><th>Alpha</th><th>Sharpe</th><th>Fitness</th><th>Turnover</th><th>Weight</th><th>Expression</th></tr></thead><tbody>{rows_html or '<tr><td colspan="6">No simulation rows yet.</td></tr>'}</tbody></table></section>
<section class="panel"><h2>Submission Attempts</h2><table><thead><tr><th>Alpha</th><th>Status</th><th>Checks / Reason</th></tr></thead><tbody>{attempts_html or '<tr><td colspan="3">No submission attempts yet.</td></tr>'}</tbody></table></section></div>
<section class="panel" style="margin-top:18px"><h2>Runner Log Tail</h2><pre>{html.escape(chr(10).join(state["runner_log"])) or 'No runner log yet.'}</pre></section>
</div></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def redirect(self, location):
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", location)
        self.end_headers()

    def send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, body, status=HTTPStatus.OK):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/status":
            self.send_json(dashboard_state())
            return
        message = parse_qs(parsed.query).get("message", [""])[0]
        self.send_html(render_page(message))

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        form = parse_form(self.rfile.read(length))
        if parsed.path == "/run":
            params = {
                "target": int(form.get("target", DEFAULTS["target"])),
                "rounds": int(form.get("rounds", DEFAULTS["rounds"])),
                "batch_size": int(form.get("batch_size", DEFAULTS["batch_size"])),
                "sleep_between_rounds": int(form.get("sleep_between_rounds", DEFAULTS["sleep_between_rounds"])),
            }
            _, message = RUNNER.start(params)
            self.redirect(f"/?message={message.replace(' ', '+')}")
            return
        if parsed.path == "/stop":
            _, message = RUNNER.stop()
            self.redirect(f"/?message={message.replace(' ', '+')}")
            return
        if parsed.path == "/submit":
            alpha_id = form.get("alpha_id", "").strip()
            expression = form.get("expression", "").strip()
            if not alpha_id:
                self.redirect("/?message=Alpha+ID+is+required.")
                return
            try:
                ensure_files()
                session = WQSession()
                result = submit_alpha(
                    session,
                    {"link": f"https://platform.worldquantbrain.com/alpha/{alpha_id}", "code": expression},
                    load_submitted_ids(),
                )
                record_attempt(result)
                message = f"Submit result for {alpha_id}: {result['status']}"
            except Exception as exc:
                message = f"Submit failed for {alpha_id}: {exc}"
            self.redirect(f"/?message={message.replace(' ', '+')}")
            return
        self.send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)


def main():
    parser = argparse.ArgumentParser(description="Run the WQ Brain browser UI.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    ensure_files()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"WQ Brain webapp running at http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
