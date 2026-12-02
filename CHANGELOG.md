# CHANGELOG

All notable changes to homewizard-cli will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.1] - 2026-12-02

- Report the repair that failed instead of the one that was fixed (#83)

## [0.5.0] - 2026-12-02

- Harden the container image further and register this batch's checks (#68-#71)
- Harden the image and stop the docs promising a release that does not exist (#68, #69, #70, #71)
- Register the checks for this batch's fixes (#57-#82)
- Store a reading once when its file write is retried and fail a dropped record (#82)
- Advance the skip snapshot only after a write and keep the header per file (#62, #64)
- Narrow file_path in the rotation closure so the type check passes (#63)
- Cover the 2026-12-02 batch with regression tests and docs (#57-#82)
- Neutralize spreadsheet formulas in the history CSV and TSV export (#76)
- Stream history rows from SQLite and add a --limit option (#72)
- Name the v2 fields in the REST sensors that read the v2 endpoint (#75)
- Stop an alert command that never returns so the watch loop continues (#74)
- Probe discovered devices concurrently instead of one at a time (#73)
- Encode the telegram as UTF-8 so non-ASCII meter text does not abort it (#65)
- Name tariffs 3 and 4 correctly and print a gas reading with no serial (#78, #79)
- Carry the reported total when the meter sends no tariff split (#81)
- Report an upstream meter failure as a failure and bound the proxy cache (#59, #60)
- Write the fixed-schema header once per stream, not once per record (#64)
- Fail with a non-zero exit when mqtt export has no broker or topic (#77)
- Raise when a record cannot be written instead of reporting success (#82)
- Date a rotated archive from the period the file already holds (#63)
- Do not store an unchanged reading when --skip-unchanged is set (#61)
- Treat pid 0 and -1 as stale so a placeholder does not block every start (#58)
- Refuse a pid file that cannot be written safely (#57)
- Compare every field, not only numbers, when skipping unchanged readings (#62)
- Reject non-finite and out-of-range meter numbers (#67)
- Reject an impossible calendar date instead of printing it as meter time (#80)
- Print machine-readable JSON without rich markup parsing (#66)
- Document how to withdraw a bad release (#56)
- Stop publishing to PyPI from the tag workflow (#55)
- Rewrite the README as a product manual

## [0.4.0] - 2026-11-19

- Document the batch and register its checks (#28 and the shared docs)
- Cover the v2 REST sensor credential (#34)
- Build the image from the checkout and give the mypy hook its dependencies (#31, #32)
- Add forbidden-case tests for privileged v2 writes (#35)
- Sign the generated v2 REST sensors (#34)
- Honour config.toml timeout, format and credentials in subcommands (#29, #33)
- Make the history CSV and TSV exports machine-readable (#37, #38)
- Carry the reading time and phase 1 power through the machine formats (#27, #39, #40)
- Charge each tariff's own counter in cost estimates (#24, #25)
- Retry a failed rotation instead of misfiling records (#20)
- Require an inbound token on every serve route (#19)
- Reject a non-timestamp string instead of inventing one (#48)
- Ignore local virtualenv backups so a clean tree can be gated (#46)
- Document the new error, config and tooling behaviour (#30, #36, #41, #42, #44, #45, #46)
- Name the failing request, wrap transport and parse failures, and stop retrying writes (#30, #41, #42, #45, #23, #47)
- Keep bracketed text in error messages (#43)
- Surface the database error when export --db cannot start (#21)
- Print the real gas timestamp in the reconstructed telegram (#26)
- Say when an --alert-cmd failed instead of reporting a delivered alert (#22)
- Type-check the config file, and report a TOML typo instead of ignoring it (#36, #44)
- Write dashboard --db rows while the device-info call is failing (#17)
- Expose the repository's checks so tooling can find them (#46)
- Print raw DSMR power in kW instead of watts (#18)
- Store readings when the serial lookup fails, and refuse a non-positive retention (#16, #17)
- uv lock --upgrade, fix stale requirements.txt (#15)

## [0.3.0] - 2026-08-06

### Fixed
- **CRIT-1:** invalid bundled CA cert crashed every default v2 connection: bundled cert emptied, SSL context loading made fault-tolerant (`ssl.SSLError` no longer escapes), `ws_client` reuses the same context logic
- **CRIT-2:** DSMR CRC validation now includes the terminating `!` (per spec + dsmr_parser reference); `telegram --validate` reports real telegrams as Valid; multi-line OBIS values (power-failure log) parsed correctly
- `--format mqtt` outside `export` now fails with a clear error instead of a TypeError
- `export --format mqtt` now publishes when `--fields`/`--delta` is set (previously silent data loss)
- `MeasurementStore` is now closed in `power`/`energy`/`gas`/`water`/`combined` (SQLite/WAL leak)
- `serve` now honors `--proxy` and reuses a single httpx client per app lifetime (was: new TCP+TLS per request)
- global options before a subcommand are no longer silently ignored: a warning points to the correct placement
- proxy resolution is scheme-aware (HTTPS traffic prefers `HTTPS_PROXY`)
- `hass` sensors for gas/water now read from the `external` array (v2) instead of a nonexistent `total_water_m3`
- `users delete --name` URL-encodes the name; `energy --tariffs` no longer crashes when T3/T4 export is absent
- long JSON lines are no longer wrapped by Rich (was producing invalid JSON for long values)
- Sphinx API docs build with zero warnings (removed nonexistent module stanzas, disambiguated `type`)
- parenthesised `--until` expressions are evaluated correctly: `(a > 0) AND (b < 0)` is no longer stripped into a corrupt inner expression (#7)
- `power --agg` and `export --agg` now produce the rolling mean/min/max/stddev output the README documents (#8)
- `export --fields` honours `--format` (JSON/table narrowing; fixed-schema formats use their canonical fields) and applies `--rotate` when writing to a file (#10)

### Security
- every GitHub Action in the release and CodeQL workflows is pinned to an immutable commit SHA instead of a mutable tag or branch (#9)

### Changed
- Dependencies upgraded: typer 0.27.1, fastapi 0.141.1, uvicorn 0.52.1, zeroconf 0.150.0, pytest 9.1.1, syrupy 5.5.3, hypothesis 6.165.2, websockets 17.0.1, pre-commit 4.6.1, codespell 2.4.3; mypy + ruff added to dev deps (ruff pinned 0.11.x)
- `MeasurementStore` batches commits (default 50 per transaction): one fsync per batch instead of per poll
- missing host raises `DeviceNotFoundError` with actionable guidance instead of a cryptic socket error
- `data --delta` without `--watch`, `--ws --db`, `--agg` formatting, `ping` platform flags, Influx tag escaping, history CSV/TSV escaping, all aligned to documented behavior

## [0.2.0] - 2026-05-29

### Added
- API v2 support with HTTPS, Bearer token auth, and SSL certificate handling
- v2-only commands: `reboot`, `pair`, `users list`, `users delete`, `batteries`
- `--api-version` flag on all commands (default: `v2`)
- `--token` and `--no-verify` options for v2 authentication
- WebSocket support via `data --ws` flag (v2 only, optional `websockets` dep)
- `hass` command for Home Assistant MQTT discovery and REST configuration generation
- `dashboard` command with Rich Live/Layout for real-time TUI display
- `serve` command with FastAPI + uvicorn REST proxy
- `water` command for water meter readings (flow and total consumption)
- `combined` command for parallel multi-endpoint data fetching
- `config` command with `--validate` and `--show` flags
- Multi-device dashboard via `dashboard --all` and `dashboard --hosts`
- Device capability detection with `UnsupportedError` (exit code 8)
- Rolling aggregates (`--agg` flag) with mean/min/max/stddev via `Aggregator` class
- Alert actions: `--alert-webhook`, `--alert-cmd`, `--alert-cooldown`
- Composite expression conditions: `AND`/`OR`/`NOT` boolean operators in `--until`
- Prometheus metrics endpoint (`--metrics-port`) in export command
- PID file support (`--pid-file`) for process management
- File rotation (`--rotate daily|hourly`) in export command
- Go-style template output (`--template`) with `{{.field}}W` syntax
- Delta tracking (`--delta`) with colored green/red rich output
- 3-phase L2/L3 sag/swell counters in `quality` command
- T3/T4 tariff display in `energy --tariffs`
- Export format support: InfluxDB line protocol, Prometheus exposition, MQTT, env
- OBIS service endpoint (`GET /obis/{code}`) in serve command
- JSONPath query support with `--query "$.field_name"`
- Bundled SSL CA certificate for HomeWizard devices
- Hostname verification for v2 client
- Telegram parser robustness for non-ASCII characters
- Pre-commit hooks: ruff, mypy, pytest, codespell, bandit
- Sphinx API documentation with furo theme

### Changed
- Empty `homewizard-cli` (no subcommand) now runs `_default_async` properly
- CLI architecture: all commands top-level, no v1/v2 prefix
- `Measurement` model unifies v1/v2 data using field name mapping
- `DataResponse` is now a backward-compat alias for `Measurement`
- Client factory (`resolve_client`) handles both v1 and v2 polymorphically
- Discovery prefers v2 mDNS (`_homewizard._tcp.local.`) first, falls back to v1
- error `__str__` no longer includes "Error:" prefix
- `system` command supports v2 settings (6 fields vs v1's single `cloud_enabled`)
- `info` command shows different fields based on API version and available data
- `export` option resolution: CLI > config > hardcoded default via `_resolve_export_option()`

### Fixed
- `serve` command now uses correct protocol (https for v2) and passes auth headers
- `pair` command error handling uses `isinstance(e, HttpError) and e.status == 403`
- `energy --tariffs` now displays T3/T4 lines conditionally
- `quality` command now displays L2/L3 sag/swell counts conditionally
- v2 timestamp conversion from ISO 8601 to compact `YYMMDDhhmmss` ints
- v2 `external` device list now properly converted
- All 15 mypy errors resolved (`--check-untyped-defs` clean across 84 source files)
- `TRD.md` stale sections updated to match current state

### Removed
- `--cache` global option (dead code)
- `convert_v2_measurement()` utility function

## [0.1.0] - Initial Release

### Added
- CLI framework with Typer
- v1 API support via HTTP (port 80)
- Commands: `data`, `power`, `energy`, `gas`, `quality`, `telegram`, `info`, `identify`, `ping`, `discover`, `export`, `system`
- Output formats: table (Rich), JSON, CSV, TSV, InfluxDB, Prometheus, minimal, raw
- mDNS discovery via `_hwenergy._tcp.local.`
- Watch mode with configurable polling intervals
- Expression conditions (`--until`) for automated exit
- Configuration file at `~/.config/homewizard-cli/config.toml`
- Shell completions for bash, zsh, fish, PowerShell
