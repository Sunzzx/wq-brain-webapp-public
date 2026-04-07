# WQ Brain Webapp

A small local web app for experimenting with WorldQuant Brain alpha batches from the browser.

## What This Repo Includes

- a hardened `requests`-based Brain session client
- a batch runner for generating, simulating, and submitting alpha candidates
- a standard-library web dashboard for:
  - starting and stopping batch runs
  - viewing the latest simulation rows
  - manually submitting an alpha id
  - inspecting recent submission attempts and runner logs

## What This Repo Does Not Include

- any API keys or personal credentials
- historical runtime data
- local result CSVs or logs

## Setup

1. Create a virtualenv.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Create `credentials.json` from the example:

```json
{
  "email": "you@example.com",
  "password": "replace-me"
}
```

4. Start the web app:

```bash
python3 webapp.py --host 127.0.0.1 --port 8080
```

5. Open `http://127.0.0.1:8080`

## Notes

- This project stores runtime artifacts in `data/`, which is gitignored.
- The repository is set up for local experimentation and is not financial advice.
