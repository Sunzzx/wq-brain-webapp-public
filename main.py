import csv
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import current_thread

import requests

from parameters import DATA


DATA_DIR = Path("data")


class WQSession(requests.Session):
    def __init__(self, json_fn="credentials.json", request_timeout=60, max_login_attempts=3):
        super().__init__()
        for handler in logging.root.handlers:
            logging.root.removeHandler(handler)
        logging.basicConfig(encoding="utf-8", level=logging.INFO, format="%(asctime)s: %(message)s")
        self.json_fn = json_fn
        self.request_timeout = request_timeout
        self.max_login_attempts = max_login_attempts
        self.login()
        self.login_expired = False
        self.rows_processed = []

    def safe_get(self, *args, **kwargs):
        kwargs.setdefault("timeout", self.request_timeout)
        last_error = None
        for attempt in range(5):
            try:
                return super().get(*args, **kwargs)
            except requests.RequestException as exc:
                last_error = exc
                time.sleep(min(2**attempt, 10))
        raise last_error

    def safe_post(self, *args, **kwargs):
        kwargs.setdefault("timeout", self.request_timeout)
        last_error = None
        for attempt in range(5):
            try:
                return super().post(*args, **kwargs)
            except requests.RequestException as exc:
                last_error = exc
                time.sleep(min(2**attempt, 10))
        raise last_error

    def login(self):
        with open(self.json_fn, "r") as handle:
            creds = json.load(handle)
        self.auth = (creds["email"], creds["password"])

        last_payload = None
        for attempt in range(self.max_login_attempts):
            response = self.safe_post("https://api.worldquantbrain.com/authentication")
            try:
                payload = response.json()
            except ValueError:
                payload = {"message": response.text}
            last_payload = payload
            if "user" in payload:
                logging.info("Logged in to WQBrain!")
                return
            if payload.get("inquiry"):
                raise RuntimeError(
                    f"Biometric authentication required: {response.url}/persona?inquiry={payload['inquiry']}"
                )
            if "rate limit" in str(payload).lower() and attempt + 1 < self.max_login_attempts:
                time.sleep(30 * (attempt + 1))
                continue
            break
        raise RuntimeError(f"Unable to log in to WQBrain: {last_payload}")

    def simulate(self, data):
        self.rows_processed = []
        DATA_DIR.mkdir(parents=True, exist_ok=True)

        def process_simulation(writer, handle, simulation):
            if self.login_expired:
                return

            thread = current_thread().name
            alpha = simulation["code"].strip()
            delay = simulation.get("delay", 1)
            universe = simulation.get("universe", "TOP3000")
            truncation = simulation.get("truncation", 0.1)
            region = simulation.get("region", "USA")
            decay = simulation.get("decay", 6)
            neutralization = simulation.get("neutralization", "SUBINDUSTRY").upper()
            pasteurization = simulation.get("pasteurization", "ON")
            nan = simulation.get("nanHandling", "OFF")
            logging.info("%s -- Simulating alpha: %s", thread, alpha)

            try:
                response = self.safe_post(
                    "https://api.worldquantbrain.com/simulations",
                    json={
                        "regular": alpha,
                        "type": "REGULAR",
                        "settings": {
                            "nanHandling": nan,
                            "instrumentType": "EQUITY",
                            "delay": delay,
                            "universe": universe,
                            "truncation": truncation,
                            "unitHandling": "VERIFY",
                            "pasteurization": pasteurization,
                            "region": region,
                            "language": "FASTEXPR",
                            "decay": decay,
                            "neutralization": neutralization,
                            "visualization": False,
                        },
                    },
                )
                simulation_url = response.headers["Location"]
            except Exception as exc:
                logging.info("%s -- Simulation request failed: %s", thread, exc)
                return

            logging.info("%s -- Obtained simulation link: %s", thread, simulation_url)
            result_payload = None
            while True:
                poll = self.safe_get(simulation_url).json()
                if "alpha" in poll:
                    result_payload = poll
                    break
                if "progress" not in poll:
                    logging.info("%s -- Unexpected response: %s", thread, poll)
                    return
                logging.info("%s -- Waiting for simulation to end (%s%%)", thread, int(100 * poll["progress"]))
                time.sleep(10)

            alpha_link = result_payload["alpha"]
            alpha_data = self.safe_get(f"https://api.worldquantbrain.com/alphas/{alpha_link}").json()
            weight_check = "FAIL"
            subsharpe = -1
            passed = 0
            for check in alpha_data["is"]["checks"]:
                passed += check["result"] == "PASS"
                if check["name"] == "CONCENTRATED_WEIGHT":
                    weight_check = check["result"]
                if check["name"] == "LOW_SUB_UNIVERSE_SHARPE":
                    subsharpe = check.get("value", -1)

            row = [
                passed,
                delay,
                region,
                neutralization,
                decay,
                truncation,
                alpha_data["is"]["sharpe"],
                alpha_data["is"]["fitness"],
                round(100 * alpha_data["is"]["turnover"], 2),
                weight_check,
                subsharpe,
                -1,
                universe,
                f"https://platform.worldquantbrain.com/alpha/{alpha_link}",
                alpha,
            ]
            writer.writerow(row)
            handle.flush()
            self.rows_processed.append(simulation)
            logging.info("%s -- Result added to CSV!", thread)

        csv_file = DATA_DIR / f"api_{str(time.time()).replace('.', '_')}.csv"
        log_file = csv_file.with_suffix(".log")
        for handler in logging.root.handlers:
            logging.root.removeHandler(handler)
        logging.basicConfig(encoding="utf-8", level=logging.INFO, format="%(asctime)s: %(message)s", filename=log_file)
        logging.info("Creating CSV file: %s", csv_file)
        with open(csv_file, "w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                [
                    "passed",
                    "delay",
                    "region",
                    "neutralization",
                    "decay",
                    "truncation",
                    "sharpe",
                    "fitness",
                    "turnover",
                    "weight",
                    "subsharpe",
                    "correlation",
                    "universe",
                    "link",
                    "code",
                ]
            )
            with ThreadPoolExecutor(max_workers=3) as executor:
                list(executor.map(lambda sim: process_simulation(writer, handle, sim), data))
        return [sim for sim in data if sim not in self.rows_processed]


if __name__ == "__main__":
    remaining = DATA
    total = len(remaining)
    while remaining:
        session = WQSession()
        print(f"{total - len(remaining)}/{total} alpha simulations...")
        remaining = session.simulate(remaining)
