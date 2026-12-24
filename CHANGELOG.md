# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.5.0] – 2026-12-24

### Fixed

- Sync no longer appends to the primary sheet a test ID that is already listed in a reference sheet.

### Added

- The report shows where the skip list came from (`source`), lists disabled tests with the optional `owner`, `issue` and `reason` columns, and adds `expired_today` and `stale` (`SKIPPER_STALE_DAYS`).
- `SKIPPER_MAX_QUARANTINE_DAYS` / `SKIPPER_MAX_QUARANTINE_FAIL` limit how long a test can be quarantined.
- Sheets reads are retried up to 3 times on 429, 500, 502, 503 and 504, honouring `Retry-After`, otherwise with exponential backoff and jitter; each retry is logged with `SKIPPER_DEBUG`. Writes are never retried.

## [1.4.0] – 2026-12-24

### Added

- **`skipper-maestro`**: runs Maestro flows, skipping the ones disabled in the spreadsheet.

## [1.3.1] – 2026-12-23

### Security

- Refreshed `uv.lock` to patch the open Dependabot advisories. Published dependency
  ranges are unchanged.

## [1.3.0] – 2026-12-15

### Added

- **`SKIPPER_ACCESS_TOKEN`**: a pre-issued OAuth access token (e.g. from GitHub OIDC +
  Workload Identity Federation) replaces the service-account key, so CI needs no stored
  credential. The pytest plugin accepts it without `GOOGLE_CREDS_B64`. See the README (#16).

## [1.2.3] – 2026-12-15

### Security

- **Read-only runs request the `spreadsheets.readonly` scope**: the full
  `spreadsheets` scope is requested only when `SKIPPER_MODE=sync` (and always by
  `SheetsWriter`). A Viewer share is enough for read-only mode (#7).
- Publishing to PyPI now uses trusted publishing (OIDC); no token is stored (#10).

## [1.2.2] – 2026-12-15

### Fixed

- **A malformed `disabledUntil` no longer disables quarantine for the whole suite**:
  the bad row is kept as enabled and an always-printed warning names the row and
  sheet; valid rows still apply (#5).
- **Disk cache is keyed by spreadsheet, sheet and reference sheets**: a cache for
  another configuration, or an old file without a key, is ignored (#6).
- **Sync re-reads the sheet right before writing** and recomputes the ids to
  append and the row indexes to delete, so a concurrent change no longer
  duplicates or deletes the wrong row (#9). Run sync from a single job.

## [1.2.1] – 2026-11-11

### Fixed

- **Sync deletes the right rows when the sheet has blank rows**: entries now
  carry their real sheet row index (`TestEntry.row`), and the writer deletes by
  that index instead of the entry's position in the list (#4).

## [1.2.0] – 2026-06-01

### Added

- **`SKIPPER_FAIL_OPEN`** (default `true`): when the Google Sheets API is
  unreachable and no usable disk cache exists, `initialize()` returns normally
  with an empty cache, allowing all tests to run unblocked.
- **`SKIPPER_CACHE_FILE`** (default `.skipper-cache.json`) and
  **`SKIPPER_CACHE_TTL`** (default `300` seconds): after every successful API
  fetch the resolved cache is persisted to disk. On the next `initialize()` call,
  if the API is unavailable the file is used as a fallback as long as it is
  younger than the configured TTL.
- **`SKIPPER_SYNC_ALLOW_DELETE`** (default `false`): orphaned rows in the
  Google Sheet are no longer deleted automatically during a sync. Set to `true`
  to opt-in to the previous pruning behaviour and avoid accidental data loss.
- **Quarantine debt CI summary** (`skipper_core.report`): at the end of every
  test session a structured report is emitted — to `GITHUB_STEP_SUMMARY` when
  running on GitHub Actions, otherwise to stdout — and written to
  `skipper-report.json`. The report includes: number of currently suppressed
  tests, tests expiring this week, tests re-enabled in this run, and a
  *quarantine-days debt* score (sum of `disabled_until − today` across all
  active rows). Wired into `skipper-pytest` (`pytest_sessionfinish`),
  `skipper-unittest` (`tearDownClass`), and `skipper-playwright`
  (`teardown_class`).

### Fixed

- **Strict `disabledUntil` date parsing**: replaced the lenient multi-format
  parser with a strict `YYYY-MM-DD`-only implementation. Partial dates, locale
  formats, and datetime strings are now rejected immediately with a row-numbered
  error instead of being silently ignored.
- **Timezone-consistent expiry**: dates are parsed in UTC and stored as
  midnight UTC of the day *after* the given date (e.g. `2026-04-01` expires at
  `2026-04-02T00:00:00Z`). All CI runners reach the same expiry instant
  regardless of their local timezone.
- Empty or whitespace `disabledUntil` values continue to be treated as "not
  disabled" (no error).

## [1.0.0] – 2026-03-18

### Added

- Initial release: `skipper-core` package with `SkipperResolver`,
  `SheetsClient`, `SheetsWriter`, `CacheManager`, credential helpers
  (`FileCredentials`, `Base64Credentials`, `ServiceAccountCredentials`), and
  test-ID normalisation utilities.
- `skipper-pytest`: pytest plugin (registered via `pytest11` entry point) with
  automatic test skipping and sync mode.
- `skipper-unittest`: `SkipperTestCase(unittest.TestCase)` mixin for standard
  unittest-based suites.
- `skipper-playwright`: `SkipperSyncTest` base class for pytest-playwright
  synchronous tests.
- `SKIPPER_MODE` env var (`read-only` / `sync`).
- `SKIPPER_DEBUG` env var for verbose logging.
- Reference-sheet support for shared disabled-test lists across multiple sheets.
- xdist support: resolver cache serialised and shared across worker processes
  via `SKIPPER_WORKER_CACHE_FILE`.

[Unreleased]: https://github.com/get-skipper/skipper-python/compare/v1.5.0...HEAD
[1.5.0]: https://github.com/get-skipper/skipper-python/compare/v1.4.0...v1.5.0
[1.2.0]: https://github.com/get-skipper/skipper-python/compare/v1.0.0...v1.2.0
[1.0.0]: https://github.com/get-skipper/skipper-python/releases/tag/v1.0.0
