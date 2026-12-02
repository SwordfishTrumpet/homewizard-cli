"""homewizard-cli export command."""

import asyncio
import contextlib
import errno
import os
import signal
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import typer
from rich.console import Console

from ..alerting import AlertDispatcher
from ..client_factory import API_VERSIONS, resolve_client
from ..config import load_config, resolve_host
from ..errors import P1Error, WriteError
from ..expr import evaluate_until, is_valid_expression
from ..format import Format, get_format, write_data
from ..models import Measurement
from ..state import Aggregator, DeltaTracker
from ..storage import MeasurementStore, _setup_store
from ..util import _dumps_json, _print_json

app = typer.Typer()


def _install_signal_handlers(shutdown_event: asyncio.Event):
    """Install SIGINT and SIGTERM handlers that set shutdown_event."""
    loop = asyncio.get_running_loop()

    def _handler(signum, frame):
        loop.call_soon_threadsafe(shutdown_event.set)

    signal.signal(signal.SIGINT, _handler)
    signal.signal(signal.SIGTERM, _handler)


def _pid_is_alive(pid: int) -> bool:
    """True when *pid* is a running process.

    Signal 0 to 0 or -1 addresses the caller's own process group or every
    process and always succeeds, so a pid file holding a placeholder ``0``
    blocked every start (#58).
    """
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _write_pid_file(path: Path) -> None:
    """Write our pid without following a symlink planted at the path.

    ``Path.write_text`` follows a symlink and truncates whatever it points at,
    and the pid path is a name the user chose (#57).
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    flags |= getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(str(os.getpid()))


def _period_key(when: datetime, rotate: str | None) -> str | None:
    """The rotation period a moment belongs to."""
    if rotate == "daily":
        return when.strftime("%Y-%m-%d")
    if rotate == "hourly":
        return when.strftime("%Y-%m-%dT%H")
    return None


def _period_key_from_timestamp(stamp: float, rotate: str | None) -> str | None:
    """The period a file last written at *stamp* belongs to."""
    fmt = {"daily": "%Y-%m-%d", "hourly": "%Y-%m-%dT%H"}.get(rotate or "")
    if fmt is None:
        return None
    return time.strftime(fmt, time.localtime(stamp))


class _MetricsServer:
    """Tiny Prometheus metrics HTTP server."""

    def __init__(self):
        self.readings_total = 0
        self.errors_total = 0
        self.last_poll_timestamp = 0.0
        self._server = None

    async def _handle_request(self, reader, writer):
        request_data = await reader.read(1024)
        request = request_data.decode("utf-8", errors="ignore")
        if "GET /metrics" in request:
            body = self._format_metrics()
            response = (
                f"HTTP/1.1 200 OK\r\n"
                f"Content-Type: text/plain; version=0.0.4\r\n"
                f"Content-Length: {len(body)}\r\n"
                f"\r\n"
                f"{body}"
            )
        else:
            body = "404 Not Found\n"
            response = (
                f"HTTP/1.1 404 Not Found\r\nContent-Length: {len(body)}\r\n\r\n{body}"
            )
        writer.write(response.encode())
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    def _format_metrics(self) -> str:
        lines = [
            "# HELP homewizard_readings_total Total readings exported",
            "# TYPE homewizard_readings_total counter",
            f"homewizard_readings_total {self.readings_total}",
            "",
            "# HELP homewizard_errors_total Total fetch/write errors",
            "# TYPE homewizard_errors_total counter",
            f"homewizard_errors_total {self.errors_total}",
            "",
            "# HELP homewizard_last_poll_timestamp_seconds "
            "Unix timestamp of last successful poll",
            "# TYPE homewizard_last_poll_timestamp_seconds gauge",
            f"homewizard_last_poll_timestamp_seconds {self.last_poll_timestamp}",
            "",
        ]
        return "\n".join(lines)

    async def start(self, port: int):
        self._server = await asyncio.start_server(
            self._handle_request, "127.0.0.1", port
        )

    async def stop(self):
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()


def _resolve_export_option(cli_value, config_value, default=None):
    """CLI arg overrides config, config overrides hardcoded default."""
    if cli_value is not None:
        return cli_value
    if config_value is not None:
        return config_value
    return default


@app.callback(invoke_without_command=True)
def export(
    format: str | None = typer.Option(None, "--format", "-f", help="Output format"),
    watch: float | None = typer.Option(None, "--watch", "-w", help="Poll interval"),
    file: str | None = typer.Option(None, "--file", help="Output file path"),
    rotate: str | None = typer.Option(
        None, "--rotate", help="File rotation strategy (daily, hourly)"
    ),
    host: str | None = typer.Option(None, "--host", "-H", help="P1 meter IP"),
    timeout: float | None = typer.Option(
        None, "--timeout", "-t", help="HTTP timeout (default: config, else 3.0 s)"
    ),
    proxy: str | None = typer.Option(None, "--proxy", help="HTTP proxy URL"),
    broker: str | None = typer.Option(None, "--broker", help="MQTT broker URL"),
    topic: str | None = typer.Option(None, "--topic", help="MQTT topic"),
    qos: int | None = typer.Option(None, "--qos", help="MQTT QoS level"),
    api_version: str = typer.Option(
        "v2", "--api-version", help=f"API version ({'|'.join(API_VERSIONS)})"
    ),
    token: str | None = typer.Option(None, "--token", help="API v2 auth token"),
    no_verify: bool = typer.Option(
        False, "--no-verify", help="Disable SSL cert verification (v2 only)"
    ),
    skip_unchanged: bool | None = typer.Option(
        None, "--skip-unchanged", help="Skip write if data unchanged"
    ),
    fields: str | None = typer.Option(
        None,
        "--fields",
        help=(
            "Comma-separated field list (narrows JSON/table output; "
            "fixed-schema formats use their canonical fields)"
        ),
    ),
    delta: bool | None = typer.Option(
        None, "--delta", help="Show only changed fields (requires --watch)"
    ),
    agg: bool = typer.Option(
        False,
        "--agg",
        help="Show rolling aggregates (mean/min/max/stddev) when watching",
    ),
    until: str | None = typer.Option(
        None, "--until", help="Exit when expression is true"
    ),
    metrics_port: int | None = typer.Option(
        None, "--metrics-port", help="Prometheus metrics HTTP port (0=disabled)"
    ),
    pid_file: str | None = typer.Option(
        None, "--pid-file", help="Path to write PID file"
    ),
    alert_webhook: str | None = typer.Option(
        None,
        "--alert-webhook",
        help="Webhook URL to POST when --until condition fires",
    ),
    alert_cmd: str | None = typer.Option(
        None,
        "--alert-cmd",
        help="Shell command to run when --until condition fires",
    ),
    alert_cooldown: float = typer.Option(
        0.0,
        "--alert-cooldown",
        help="Minimum seconds between alert dispatches",
    ),
    db: str | None = typer.Option(
        None, "--db", help="SQLite database path for historical storage"
    ),
    retain_days: int | None = typer.Option(
        None,
        "--retain-days",
        help="Auto-prune rows older than N days (requires --db)",
    ),
):
    """Export data in machine-readable formats."""
    asyncio.run(
        _export_async(
            format,
            watch,
            file,
            host,
            request_timeout=timeout,
            proxy=proxy,
            rotate=rotate,
            broker=broker,
            topic=topic,
            qos=qos,
            api_version=api_version,
            token=token,
            no_verify=no_verify,
            skip_unchanged=skip_unchanged,
            fields=fields,
            delta=delta,
            agg=agg,
            until=until,
            metrics_port=metrics_port,
            pid_file=pid_file,
            alert_webhook=alert_webhook,
            alert_cmd=alert_cmd,
            alert_cooldown=alert_cooldown,
            db=db,
            retain_days=retain_days,
        )
    )


def _filter_fields(data: Measurement, fields_str: str | None) -> dict | None:
    if not fields_str:
        return None
    wanted = {f.strip() for f in fields_str.split(",")}
    return {k: v for k, v in data.model_dump().items() if k in wanted}


async def _export_async(
    format: str | None,
    watch: float | None,
    file: str | None,
    host: str | None,
    request_timeout: float | None,
    proxy: str | None = None,
    rotate: str | None = None,
    broker: str | None = None,
    topic: str | None = None,
    qos: int | None = None,
    api_version: str = "v2",
    token: str | None = None,
    no_verify: bool = False,
    skip_unchanged: bool | None = None,
    fields: str | None = None,
    delta: bool | None = None,
    agg: bool = False,
    until: str | None = None,
    metrics_port: int | None = None,
    pid_file: str | None = None,
    alert_webhook: str | None = None,
    alert_cmd: str | None = None,
    alert_cooldown: float = 0.0,
    db: str | None = None,
    retain_days: int | None = None,
):
    console = Console()
    host = resolve_host(host)

    if retain_days is not None and retain_days < 1:
        raise P1Error(
            f"--retain-days must be at least 1 day (got {retain_days}): "
            "refusing to prune history",
            code=2,
        )

    # Load config and resolve export-specific defaults
    cfg = load_config()
    export_cfg = cfg.export if cfg.export else None
    def cfg_val(key: str):
        return getattr(export_cfg, key, None) if export_cfg else None

    format = _resolve_export_option(format, cfg_val("format"), "influx")
    watch = _resolve_export_option(watch, cfg_val("watch"))
    file = _resolve_export_option(file, cfg_val("file"))
    rotate = _resolve_export_option(rotate, cfg_val("rotate"))
    broker = _resolve_export_option(broker, cfg_val("broker"))
    topic = _resolve_export_option(topic, cfg_val("topic"))
    qos = _resolve_export_option(qos, cfg_val("qos"))
    skip_unchanged = _resolve_export_option(
        skip_unchanged, cfg_val("skip_unchanged"), False
    )
    fields = _resolve_export_option(fields, cfg_val("fields"))
    delta = _resolve_export_option(delta, cfg_val("delta"), False)
    metrics_port = _resolve_export_option(metrics_port, cfg_val("metrics_port"), 0)
    pid_file = _resolve_export_option(pid_file, cfg_val("pid_file"))

    if watch is not None and watch < 1.0:
        console.print(
            f"Warning: Polling interval {watch}s is below recommended minimum (1.0s).\n"
            "         Device may become unresponsive.",
            style="yellow",
        )
    output_format = get_format(format, console.is_terminal)
    if until and not is_valid_expression(until):
        console.print(
            f"Invalid --until expression: {until}\n"
            "         Expected e.g. 'active_power_w > 500 AND total_gas_m3 < 10'.",
            style="red",
        )
        raise typer.Exit(code=5)

    webhook_urls = [alert_webhook] if alert_webhook else None
    alert_commands = [alert_cmd] if alert_cmd else None
    dispatcher = AlertDispatcher(
        webhook_urls=webhook_urls,
        commands=alert_commands,
        cooldown_seconds=alert_cooldown,
    )

    # PID file handling
    pid_file_path = None
    if pid_file:
        pid_file_path = Path(pid_file)
        if pid_file_path.exists():
            try:
                old_pid = int(pid_file_path.read_text().strip())
            except (ValueError, OSError) as e:
                console.print(f"Error reading PID file {pid_file}: {e}", style="yellow")
            else:
                if _pid_is_alive(old_pid):
                    console.print(
                        f"PID file {pid_file} exists; process {old_pid} still running",
                        style="red",
                    )
                    raise typer.Exit(code=1)
        try:
            _write_pid_file(pid_file_path)
        except OSError as e:
            console.print(f"Cannot write PID file {pid_file}: {e}", style="red")
            raise typer.Exit(code=2) from e

    # Start metrics server
    metrics_server = None
    if metrics_port and metrics_port > 0:
        metrics_server = _MetricsServer()
        await metrics_server.start(metrics_port)

    file_handle = None
    file_path = None
    last_rotation_key = None
    file_stack = contextlib.ExitStack()
    # The header of a fixed-schema format belongs to the first record in the
    # stream, not to every record (#64).
    first_file_record = True

    if file:
        file_path = Path(file)
        if rotate is not None and file_path.exists():
            # A restart mid-period must not misfile what the file already
            # holds: the period of its last write is where those records
            # belong when the file is archived (#63).
            try:
                last_rotation_key = _period_key_from_timestamp(
                    file_path.stat().st_mtime, rotate
                )
            except OSError:
                last_rotation_key = None
        file_handle = file_stack.enter_context(file_path.open("a"))
        try:
            already_written = file_path.stat().st_size > 0
        except OSError:
            already_written = False
        if already_written:
            # The file already carries a header, so a restart must not add a
            # second one (#64).
            first_file_record = False

    def _check_rotation():
        nonlocal file_handle, last_rotation_key, first_file_record
        if rotate is None or file_handle is None or file_path is None:
            return
        current_key = _period_key(datetime.now(), rotate)
        if current_key is None:
            return

        if last_rotation_key is None:
            last_rotation_key = current_key
            return
        if current_key == last_rotation_key:
            return

        rotated = file_path.with_name(f"{file_path.name}.{last_rotation_key}")
        # Two attempts: a rename that fails once is usually transient, and the
        # handle still owns the current path so nothing is lost by retrying.
        for _attempt in (1, 2):
            try:
                file_handle.flush()
                os.fsync(file_handle.fileno())
                file_path.rename(rotated)
            except OSError as e:
                console.print(f"  Rotation error: {e}", style="red")
                continue
            try:
                new_handle = file_path.open("a")
            except OSError as reopen_err:
                console.print(
                    f"Failed to reopen {file_path} after rotation: {reopen_err}",
                    style="red",
                )
                # Put the archive back under the current name: the handle still
                # points at that inode, so later records keep landing in a file
                # named for the current period instead of a rotated one (#20).
                try:
                    rotated.rename(file_path)
                except OSError as rollback_err:
                    console.print(
                        f"Could not restore {file_path}: {rollback_err}",
                        style="red",
                    )
                    console.print(
                        "Refusing to write: the open file is a rotated period",
                        style="red",
                    )
                    file_handle = None
                    return
                continue
            file_handle = file_stack.enter_context(new_handle)
            last_rotation_key = current_key
            # A fresh file needs its own header (#64).
            first_file_record = True
            console.print(f"  Rotated to {rotated.name}", style="green")
            return
        # Both attempts failed. last_rotation_key stays on the old period, so
        # the rotation is retried on the next write rather than being treated
        # as done while every later record is misfiled.

    def _safe_write(buf: str) -> None:
        """Append one record, or raise: a write that did not happen is a failure.

        Returning quietly left the command reporting success with an empty file
        (issue #82), and a rotation it could not undo left the record dropped
        without a word. One trailing newline per record keeps a run of records
        in one stream readable (#64).
        """
        if file_handle is None:
            if file_path is None:
                return
            raise WriteError(
                f"Refusing to write {file_path}: the open file is a rotated period"
            )
        try:
            file_handle.write(buf.rstrip("\n") + "\n")
            file_handle.flush()
        except OSError as e:
            reason = "disk full" if e.errno == errno.ENOSPC else str(e)
            raise WriteError(f"Cannot write to {file_path}: {reason}") from e

    client = resolve_client(
        api_version,
        host,
        request_timeout,
        token=token,
        verify_cert=not no_verify,
        proxy=proxy,
    )

    backoff = 1.0
    max_backoff = 60.0
    tracker = DeltaTracker() if skip_unchanged else None
    delta_tracker = (
        DeltaTracker(fields=[f.strip() for f in fields.split(",")])
        if (delta and fields)
        else (DeltaTracker() if delta else None)
    )
    aggregator = Aggregator() if agg else None

    mqtt_client = None
    if format == "mqtt":
        if broker is None or topic is None:
            # Exit non-zero: a script that exported nothing must not read as a
            # successful export (issue #77).
            console.print(
                "--broker and --topic required for mqtt format",
                style="red",
            )
            raise typer.Exit(code=2)
        from ..format.mqtt import PersistentMqttClient

        mqtt_client = PersistentMqttClient(broker=broker, topic=topic, qos=qos or 0)

    shutdown_event = asyncio.Event()
    _install_signal_handlers(shutdown_event)

    # Declared before the try so the finally block can run every cleanup step
    # even when _setup_store fails; referencing an unassigned name there masked
    # the real database error with an UnboundLocalError and skipped the PID
    # file removal (issue #21).
    store: MeasurementStore | None = None
    #: The reading already appended to SQLite, so retrying its file write does
    #: not store it twice (#82).
    appended_snapshot: dict[str, Any] | None = None

    try:
        async with client as c:
            store, serial = await _setup_store(db, api_version, c)
            prune_counter = 0
            while not shutdown_event.is_set():
                try:
                    if api_version == "v2":
                        data = await c.get_json_v2("/api/measurement", Measurement)
                    else:
                        data = await c.get_json("/api/v1/data", Measurement)
                except P1Error as e:
                    if metrics_server:
                        metrics_server.errors_total += 1
                    console.print(
                        f"Export fetch error: {e} (retrying in {backoff:.0f}s)",
                        style="red",
                    )
                    if watch is None:
                        raise
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(shutdown_event.wait(), timeout=backoff)
                    backoff = min(backoff * 2, max_backoff)
                    continue

                # Reset backoff after successful fetch
                backoff = 1.0

                if metrics_server:
                    metrics_server.readings_total += 1
                    metrics_server.last_poll_timestamp = datetime.now().timestamp()

                # --skip-unchanged is about the reading, so the database write
                # is one of the outputs it governs: the same reading used to be
                # stored on every poll (#61).
                snapshot = data.model_dump()
                # The snapshot advances only once this reading has been written;
                # advancing it first would skip the retry of a failed write (#62).
                unchanged = (
                    tracker is not None
                    and bool(tracker._previous)
                    and not tracker.changed(snapshot)
                )

                if store and not unchanged and snapshot != appended_snapshot:
                    store.append(snapshot, serial)
                    appended_snapshot = snapshot
                    prune_counter += 1
                    if retain_days is not None and prune_counter % 60 == 0:
                        deleted = store.retain(retain_days)
                        if deleted:
                            console.print(
                                f"Pruned {deleted} old rows (>{retain_days}d)",
                                style="green",
                            )

                if until and evaluate_until(data.model_dump(), until):
                    console.print(f"Condition met: {until}", style="green")
                    if dispatcher.configured:
                        await dispatcher.dispatch(until, data.model_dump())
                    if watch is None or not dispatcher.configured:
                        raise typer.Exit(code=10)

                if aggregator is not None:
                    agg_dict = aggregator.update(data.model_dump())
                    if agg_dict:
                        merged = {**data.model_dump(), **agg_dict}
                        if mqtt_client is not None:
                            ok = await mqtt_client.publish(merged)
                            if not ok:
                                console.print(
                                    f"MQTT publish failed "
                                    f"({mqtt_client.pending} buffered)",
                                    style="yellow",
                                )
                        else:
                            try:
                                if file_handle:
                                    _check_rotation()
                                    _safe_write(
                                        _dumps_json(merged, indent=True) + "\n"
                                    )
                                if not file:
                                    _print_json(console, merged, indent=True)
                            except WriteError as agg_err:
                                # The aggregate stream fails the same way as the
                                # record stream: retry in watch mode, stop when
                                # this was a single run (#82).
                                if metrics_server:
                                    metrics_server.errors_total += 1
                                console.print(
                                    f"Export write error: {agg_err} "
                                    f"(retrying in {backoff:.0f}s)",
                                    style="red",
                                )
                                if watch is None:
                                    raise
                                with contextlib.suppress(TimeoutError):
                                    await asyncio.wait_for(
                                        shutdown_event.wait(), timeout=backoff
                                    )
                                backoff = min(backoff * 2, max_backoff)
                                continue
                        if watch is None:
                            break
                        with contextlib.suppress(TimeoutError):
                            await asyncio.wait_for(
                                shutdown_event.wait(), timeout=watch
                            )
                        continue

                if unchanged:
                    if watch is None:
                        break
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(shutdown_event.wait(), timeout=watch)
                    continue

                def _written() -> None:
                    """Remember this reading as the one the next poll compares to."""
                    if tracker is not None:
                        tracker.update(snapshot)

                payload_dict = data.model_dump()

                if delta and delta_tracker is not None:
                    changes = delta_tracker.update(payload_dict)
                    if changes:
                        from rich.table import Table

                        t = Table(show_header=True, header_style="bold magenta")
                        t.add_column("Field", style="cyan")
                        t.add_column("Value")
                        for k, (old, new, diff) in changes.items():
                            style = "green" if diff >= 0 else "red"
                            t.add_row(
                                k,
                                (
                                    f"[{style}]{old} \u2192 {new} "
                                    f"(\u0394{diff:+.1f})[/{style}]"
                                ),
                            )
                        console.print(t)
                    if mqtt_client is None:
                        _written()
                        if watch is None:
                            break
                        with contextlib.suppress(TimeoutError):
                            await asyncio.wait_for(shutdown_event.wait(), timeout=watch)
                        continue

                filtered = _filter_fields(data, fields)
                if filtered is not None and not filtered:
                    # Every requested field was excluded/unknown — nothing to emit
                    _written()
                    if watch is None:
                        break
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(shutdown_event.wait(), timeout=watch)
                    continue

                try:
                    if mqtt_client is not None:
                        payload = filtered if filtered is not None else data
                        ok = await mqtt_client.publish(payload)
                        if not ok:
                            console.print(
                                f"MQTT publish failed ({mqtt_client.pending} buffered)",
                                style="yellow",
                            )
                    elif filtered is not None and output_format in (
                        Format.JSON,
                        Format.TABLE,
                    ):
                        # --fields narrows the schema-less formats (JSON, table).
                        # Fixed-schema formats fall through to the canonical
                        # writer below so the requested format is honoured.
                        if not file:
                            if output_format == Format.TABLE:
                                from rich.table import Table

                                t = Table(show_header=True, header_style="bold magenta")
                                t.add_column("Field", style="cyan")
                                t.add_column("Value", style="green")
                                for k, v in filtered.items():
                                    t.add_row(k, str(v))
                                console.print(t)
                            else:
                                _print_json(console, filtered, indent=True)
                        if file_handle:
                            _check_rotation()
                            _safe_write(_dumps_json(filtered, indent=True) + "\n")
                    else:
                        if file_handle:
                            _check_rotation()

                            from io import StringIO

                            buf = StringIO()
                            file_console = Console(file=buf, force_terminal=False)
                            write_data(
                                data,
                                output_format,
                                file_console,
                                header=first_file_record,
                            )
                            _safe_write(buf.getvalue())
                            first_file_record = False
                        if not file:
                            write_data(data, output_format, console)
                except P1Error as e:
                    if metrics_server:
                        metrics_server.errors_total += 1
                    console.print(
                        f"Export write error: {e} (retrying in {backoff:.0f}s)",
                        style="red",
                    )
                    if watch is None:
                        raise
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(shutdown_event.wait(), timeout=backoff)
                    backoff = min(backoff * 2, max_backoff)
                    continue

                _written()
                if watch is None:
                    break
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(shutdown_event.wait(), timeout=watch)
    finally:
        shutdown_event.set()
        if store:
            store.close()
        if mqtt_client is not None:
            await mqtt_client.close()
        file_stack.close()
        if metrics_server is not None:
            await metrics_server.stop()
        if pid_file_path is not None:
            try:
                pid_file_path.unlink()
            except OSError as e:
                console.print(
                    f"Error removing PID file {pid_file}: {e}", style="yellow"
                )
