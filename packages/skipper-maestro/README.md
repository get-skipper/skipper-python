# skipper-maestro

Run [Maestro](https://maestro.dev) flows, skipping the ones disabled in your Skipper spreadsheet.

```bash
pip install skipper-maestro
export SKIPPER_SPREADSHEET_ID=...
export SKIPPER_CREDENTIALS_FILE=./service-account.json   # or GOOGLE_CREDS_B64 / SKIPPER_ACCESS_TOKEN
skipper-maestro .maestro -- --format junit --output report.xml
```

Everything after `--` is passed to `maestro test`. `SKIPPER_SHEET_NAME` and `SKIPPER_MODE=sync`
work as in the other Skipper integrations. Without `SKIPPER_SPREADSHEET_ID` and credentials,
all flows run.

**Test ID:** `path/from/repository/root.yaml > Flow name` (the `name` in the flow header, or the
file name without extension), for example `.maestro/login.yaml > Login Flow`.

## Behaviour

- The whole flow file is the unit: single steps cannot be disabled.
- Flow discovery follows the workspace `config.yaml`. When something is disabled, Maestro gets a
  temporary copy of it that excludes those flows.
- If every selected flow is disabled, Maestro is not started and the exit code is 0.
- Skipped flows do not appear in Maestro's own reports; they are listed in the Skipper report.
- `maestro cloud` is not supported.
