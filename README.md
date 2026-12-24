# skipper-python

A Python test-gating library that dynamically enables and disables tests via a Google Spreadsheet — without modifying test code.

Supported frameworks: **pytest**, **unittest**, **Playwright**, **Maestro** (see [skipper-maestro](packages/skipper-maestro/README.md)).

---

## How It Works

Skipper reads a Google Sheet at test startup and checks each test against a `disabledUntil` date:

- If the date is in the **future**, the test is **skipped**.
- If the date is in the **past**, empty, or the test is **not in the sheet**, it **runs normally**.

This means you can temporarily disable a flaky test by entering a future date in the spreadsheet, without touching any code or CI pipeline.

Skipper operates in two modes:

| Mode | Behaviour |
|------|-----------|
| `read-only` (default) | Fetches the spreadsheet at test startup; skips disabled tests. |
| `sync` | Also reconciles the spreadsheet: adds new test IDs and removes stale ones. Run `sync` from a single job: parallel jobs (matrix shards) can still race on the sheet, although Skipper re-reads it right before writing. |

---

## Spreadsheet Schema

| Column | Required | Default header | Description |
|--------|----------|----------------|-------------|
| Test ID | ✅ | `testId` | Canonical test identifier (see format below) |
| Disabled Until | ❌ | `disabledUntil` | ISO date (`YYYY-MM-DD`); empty = test is enabled |
| Notes | ❌ | `notes` | Free-text notes |

**Test ID format:** `path/to/test_file.py > ClassName > test_method_name`

---

## Installation

```bash
pip install skipper-pytest       # for pytest
pip install skipper-unittest     # for unittest
pip install skipper-playwright   # for Playwright
pip install skipper-maestro      # for Maestro flows
```

---

## Google Sheets Setup

1. Create a Google Cloud project and enable the **Google Sheets API**.
2. Create a **Service Account** and download the JSON key.
3. Share your spreadsheet with the service account email (Editor access).
4. Store the key as a file (`service-account.json`) or as a base64-encoded secret:
   ```bash
   base64 -i service-account.json | tr -d '\n'
   ```

---

## pytest Setup

```python
# tests/conftest.py
from skipper_pytest import configure_skipper
from skipper_core import SkipperConfig, FileCredentials

configure_skipper(
    SkipperConfig(
        spreadsheet_id="YOUR_SPREADSHEET_ID",
        credentials=FileCredentials("./service-account-skipper-bot.json"),
        sheet_name="skipper-python",
    )
)
```

Or via environment variables (no `conftest.py` changes needed):

```bash
SKIPPER_SPREADSHEET_ID=... \
SKIPPER_CREDENTIALS_FILE=./service-account-skipper-bot.json \
SKIPPER_SHEET_NAME=skipper-python \
pytest
```

---

## unittest Setup

```python
from skipper_unittest import SkipperTestCase
from skipper_core import SkipperConfig, FileCredentials


class AuthTests(SkipperTestCase):
    skipper_config = SkipperConfig(
        spreadsheet_id="YOUR_SPREADSHEET_ID",
        credentials=FileCredentials("./service-account-skipper-bot.json"),
        sheet_name="skipper-python",
    )

    def test_login(self): ...  # auto-skipped when disabled in the spreadsheet
```

---

## Playwright Setup

```python
from skipper_playwright import SkipperSyncTest
from skipper_core import SkipperConfig, FileCredentials
from playwright.sync_api import Page


class LoginTests(SkipperSyncTest):
    skipper_config = SkipperConfig(
        spreadsheet_id="YOUR_SPREADSHEET_ID",
        credentials=FileCredentials("./service-account-skipper-bot.json"),
        sheet_name="skipper-python",
    )

    def test_login(self, page: Page): ...
```

---

## Configuration Reference

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `spreadsheet_id` | `str` | — | Google Spreadsheet ID (from URL) |
| `credentials` | `Credentials` | — | Service account credentials |
| `sheet_name` | `str \| None` | First sheet | Target sheet tab name |
| `reference_sheets` | `tuple[str, ...]` | `()` | Read-only sheets merged into the resolver |
| `test_id_column` | `str` | `"testId"` | Column header for test IDs |
| `disabled_until_column` | `str` | `"disabledUntil"` | Column header for dates |

---

## Credential variables

Every Skipper port and [`doctor`](https://github.com/get-skipper/doctor) use the same names. Some integrations read them on their own; where configuration is written in code, pass these variables to it.

| Variable | Value |
|---|---|
| `SKIPPER_SPREADSHEET_ID` | Spreadsheet ID |
| `SKIPPER_CREDENTIALS_FILE` | Path to the service-account JSON file (local development) |
| `GOOGLE_CREDS_B64` | Base64-encoded service-account JSON (CI secrets) |
| `SKIPPER_ACCESS_TOKEN` | Pre-issued OAuth access token; replaces the service-account key |
| `SKIPPER_SHEET_NAME` | Sheet tab name |

## Quarantine report

`skipper-report.json` and the Markdown summary include where the skip list came from (`source`:
`api`, `cache` or `fail-open`), the disabled tests (`tests`), those that run again from today
(`expired_today`) and, when `SKIPPER_STALE_DAYS` is set, those expired longer than that (`stale`).

Optional spreadsheet columns `owner`, `issue` and `reason` are listed per test; rename them with
`owner_column`, `issue_column` and `reason_column` in `SkipperConfig`.

`SKIPPER_MAX_QUARANTINE_DAYS` warns when a date is further away than that many days; with
`SKIPPER_MAX_QUARANTINE_FAIL=true` the run fails instead. Both are off by default.

## Environment Variables

| Variable | Description |
|----------|-------------|
| `SKIPPER_MODE` | `"read-only"` (default) or `"sync"` |
| `SKIPPER_SPREADSHEET_ID` | Spreadsheet ID (alternative to code config) |
| `SKIPPER_CREDENTIALS_FILE` | Path to service account JSON |
| `GOOGLE_CREDS_B64` | Base64-encoded service account JSON |
| `SKIPPER_ACCESS_TOKEN` | Pre-issued OAuth access token (e.g. from Workload Identity Federation); replaces the service account key when set |
| `SKIPPER_SHEET_NAME` | Sheet tab name |
| `SKIPPER_DEBUG` | Any value enables debug logging |

---

## CI Example (GitHub Actions)

```yaml
# .github/workflows/ci.yml
- name: Run tests (read-only)
  run: pytest
  env:
    SKIPPER_SPREADSHEET_ID: ${{ secrets.SKIPPER_SPREADSHEET_ID }}
    GOOGLE_CREDS_B64: ${{ secrets.GOOGLE_CREDS_B64 }}
    SKIPPER_SHEET_NAME: skipper-python

# .github/workflows/sync.yml (runs on merge to main)
- name: Run tests (sync)
  run: pytest
  env:
    SKIPPER_MODE: sync
    SKIPPER_SPREADSHEET_ID: ${{ secrets.SKIPPER_SPREADSHEET_ID }}
    GOOGLE_CREDS_B64: ${{ secrets.GOOGLE_CREDS_B64 }}
    SKIPPER_SHEET_NAME: skipper-python
```

### Keyless CI (Workload Identity Federation)

A service-account key is a long-lived credential. In GitHub Actions you can avoid storing one: set up
[Workload Identity Federation](https://github.com/google-github-actions/auth#preferred-direct-workload-identity-federation),
let the service account be impersonated, and pass a short-lived token via `SKIPPER_ACCESS_TOKEN`
(it replaces the key when set; no `credentials` needed with the pytest plugin).

```yaml
permissions:
  contents: read
  id-token: write
steps:
  - id: auth
    uses: google-github-actions/auth@v2
    with:
      workload_identity_provider: projects/<number>/locations/global/workloadIdentityPools/<pool>/providers/<provider>
      service_account: <name>@<project>.iam.gserviceaccount.com
      token_format: access_token
      # .../auth/spreadsheets.readonly is enough for read-only runs
      access_token_scopes: https://www.googleapis.com/auth/spreadsheets
  - run: pytest
    env:
      SKIPPER_SPREADSHEET_ID: ${{ secrets.SKIPPER_SPREADSHEET_ID }}
      SKIPPER_ACCESS_TOKEN: ${{ steps.auth.outputs.access_token }}
```

---

## Development

```bash
make install    # uv sync --all-packages
make test       # run unit tests
make lint       # ruff check + format
make typecheck  # mypy
make build      # build all wheels
```

---

## License

MIT — see [LICENSE](LICENSE).
