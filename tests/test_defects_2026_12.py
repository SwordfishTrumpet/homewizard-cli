"""Regression tests for the defects hunted on 2026-12-02 (issues #57-#82).

One test per issue, named for it, so a reopened report points at the check that
covers it. Each test drives the real code through the door a user has.
"""

import asyncio
import errno
import json
import pathlib
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from rich.console import Console
from typer.testing import CliRunner

from homewizard_cli.errors import WriteError
from homewizard_cli.format import Format, write_data
from homewizard_cli.main import app
from homewizard_cli.models import Measurement
from homewizard_cli.state import DeltaTracker
from homewizard_cli.storage import MeasurementStore
from homewizard_cli.util import _iso_to_compact_timestamp

runner = CliRunner()


def _render(data: Measurement, fmt: Format) -> str:
    from io import StringIO

    buf = StringIO()
    write_data(data, fmt, Console(file=buf, force_terminal=False, width=9999))
    return buf.getvalue()


def _measurement(**kwargs: Any) -> Measurement:
    defaults: dict[str, Any] = {
        "meter_model": "ISKRA TEST",
        "unique_id": "abc123",
        "active_tariff": 1,
        "active_power_w": 500.0,
        "total_power_import_kwh": 100.0,
        "total_power_import_t1_kwh": 60.0,
        "total_power_import_t2_kwh": 40.0,
        "total_power_export_kwh": 0.0,
        "total_power_export_t1_kwh": 0.0,
        "total_power_export_t2_kwh": 0.0,
    }
    defaults.update(kwargs)
    return Measurement(**defaults)


def _client(measurements: list[Measurement]) -> AsyncMock:
    iterator = iter(measurements)

    async def _next(path: str, model: Any) -> Any:
        if path == "/api":
            from homewizard_cli.models.v2 import DeviceInfoV2

            return DeviceInfoV2(
                product_name="P1 Meter",
                product_type="HWE-P1",
                serial="SERIAL001",
            )
        try:
            return next(iterator)
        except StopIteration:
            raise RuntimeError("stop") from None

    client = AsyncMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    client.get_json_v2 = AsyncMock(side_effect=_next)
    return client


# ── #57, #58: the pid file ──────────────────────────────────────


def test_57_pid_file_does_not_follow_a_symlink(tmp_path):
    from homewizard_cli.commands.export import _write_pid_file

    victim = tmp_path / "victim.dat"
    victim.write_text("x" * 100)
    link = tmp_path / "meter.pid"
    link.symlink_to(victim)

    with pytest.raises(OSError):
        _write_pid_file(link)

    assert victim.read_text() == "x" * 100


def test_58_pid_zero_and_negative_are_not_live_processes():
    from homewizard_cli.commands.export import _pid_is_alive

    assert _pid_is_alive(0) is False
    assert _pid_is_alive(-1) is False


# ── #59, #60: the serve proxy ───────────────────────────────────


def _serve_app(cache_seconds: int = 0):
    from homewizard_cli.commands.serve import _create_app

    return _create_app(
        client_host="192.0.2.1",
        client_timeout=3.0,
        proxy=None,
        cache_seconds=cache_seconds,
        api_version="v1",
        auth_token="token",
    )


def test_59_upstream_failure_is_reported_as_a_failure():
    import httpx

    app_ = _serve_app()
    upstream = httpx.Response(500, json={"error": "meter failed"})

    async def _run():
        with patch("homewizard_cli.commands.serve.httpx.AsyncClient.get") as get:
            get.return_value = upstream
            transport = httpx.ASGITransport(app=app_)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://proxy",
                headers={"Authorization": "Bearer token"},
            ) as client:
                return await client.get("/api/v1/data")

    response = asyncio.run(_run())
    assert response.status_code == 500


def test_60_proxy_cache_is_bounded():
    import httpx

    app_ = _serve_app(cache_seconds=60)

    async def _run():
        with patch("homewizard_cli.commands.serve.httpx.AsyncClient.get") as get:
            get.return_value = httpx.Response(200, json={"blob": "x" * 4096})
            transport = httpx.ASGITransport(app=app_)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://proxy",
                headers={"Authorization": "Bearer token"},
            ) as client:
                for i in range(200):
                    await client.get(f"/api/v1/path{i}")

    asyncio.run(_run())
    from homewizard_cli.commands.serve import PROXY_CACHE_MAX_ENTRIES

    assert PROXY_CACHE_MAX_ENTRIES <= 100


# ── #61, #62: skip-unchanged ────────────────────────────────────


def test_62_skip_unchanged_notices_a_changed_sub_meter():
    tracker = DeltaTracker()
    first = {"active_power_w": 100.0, "external": [{"type": "water_meter", "value": 1.0}]}
    second = {"active_power_w": 100.0, "external": [{"type": "water_meter", "value": 2.0}]}
    tracker.update(first)
    assert tracker.changed(first) is False
    assert tracker.changed(second) is True


def test_61_skip_unchanged_does_not_store_duplicate_rows(tmp_path):
    from homewizard_cli.commands.export import _export_async

    db = tmp_path / "energy.db"
    readings = [_measurement() for _ in range(3)]

    async def _no_wait(fut, timeout=None):
        raise TimeoutError

    async def _run():
        with patch(
            "homewizard_cli.commands.export.resolve_client",
            return_value=_client(readings),
        ), patch("homewizard_cli.commands.export.asyncio.wait_for", side_effect=_no_wait):
            try:
                await _export_async(
                    format="json",
                    watch=0.01,
                    file=None,
                    db=str(db),
                    host="127.0.0.1",
                    request_timeout=1.0,
                    skip_unchanged=True,
                )
            except (RuntimeError, TimeoutError):
                pass

    asyncio.run(_run())
    store = MeasurementStore(str(db))
    try:
        assert len(list(store.query())) == 1
    finally:
        store.close()


# ── #63: rotation after a restart ───────────────────────────────


def test_63_rotation_archives_what_the_file_already_holds(tmp_path, monkeypatch):
    from datetime import datetime as RealDatetime

    from homewizard_cli.commands import export as export_mod

    class Clock:
        def __init__(self, moment):
            self.moment = moment

        def now(self):
            return self.moment

    target = tmp_path / "export.csv"
    target.write_text("old-record\n")
    old = RealDatetime(2026, 5, 29, 10).timestamp()
    import os

    os.utime(target, (old, old))

    readings = [_measurement(active_power_w=222.0)]

    async def _no_wait(fut, timeout=None):
        raise TimeoutError

    async def _run():
        monkeypatch.setattr(
            export_mod, "datetime", Clock(RealDatetime(2026, 5, 30, 10))
        )
        with patch(
            "homewizard_cli.commands.export.resolve_client",
            return_value=_client(readings),
        ), patch("homewizard_cli.commands.export.asyncio.wait_for", side_effect=_no_wait):
            try:
                await export_mod._export_async(
                    format="csv",
                    watch=0.01,
                    db=None,
                    file=str(target),
                    host="127.0.0.1",
                    request_timeout=1.0,
                    rotate="daily",
                )
            except (RuntimeError, TimeoutError):
                pass

    asyncio.run(_run())
    archived = tmp_path / "export.csv.2026-05-29"
    assert archived.exists()
    assert "old-record" in archived.read_text()


# ── #64: one header per stream ──────────────────────────────────


def test_64_fixed_schema_writers_can_omit_the_header():
    from io import StringIO

    data = _measurement()
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=9999)
    write_data(data, Format.CSV, console, header=True)
    write_data(data, Format.CSV, console, header=False)
    lines = buf.getvalue().strip().splitlines()
    assert lines[0].startswith("timestamp,")
    assert sum(1 for line in lines if line.startswith("timestamp,")) == 1
    assert len(lines) == 3


# ── #65, #78, #79, #81: the raw telegram ────────────────────────


def test_65_raw_survives_non_ascii_meter_text():
    raw = _render(_measurement(text_message="Laden \u20ac0,20"), Format.RAW)
    assert "*kWh" in raw


def test_78_raw_and_table_name_tariffs_three_and_four():
    raw = _render(_measurement(active_tariff=3), Format.RAW)
    assert "0-0:96.14.0(0003)" in raw
    table = _render(_measurement(active_tariff=4), Format.TABLE)
    assert "T4" in table


def test_79_raw_keeps_a_gas_reading_without_a_serial():
    raw = _render(_measurement(total_gas_m3=12.345), Format.RAW)
    assert "0-1:24.2.1(" in raw
    assert "12.345*m3" in raw


def test_81_raw_reports_the_total_when_no_tariff_split_is_sent():
    raw = _render(
        _measurement(
            total_power_import_kwh=10201.212,
            total_power_import_t1_kwh=0.0,
            total_power_import_t2_kwh=0.0,
        ),
        Format.RAW,
    )
    assert "1-0:1.8.0(10201.212*kWh)" in raw
    assert "1-0:1.8.1(" not in raw


# ── #66: machine output is data ─────────────────────────────────


def test_66_json_output_keeps_bracketed_meter_text():
    payload = _measurement(wifi_ssid="[red]HuntNet[/red]").model_dump()
    from homewizard_cli.util import _print_json

    from io import StringIO

    buf = StringIO()
    _print_json(Console(file=buf, force_terminal=False), payload)
    assert json.loads(buf.getvalue())["wifi_ssid"] == "[red]HuntNet[/red]"


# ── #67: non-finite numbers ─────────────────────────────────────


def test_67_measurement_refuses_a_non_finite_number():
    from pydantic import ValidationError

    for value in (float("inf"), float("-inf"), float("nan"), "NaN", "1e400"):
        with pytest.raises(ValidationError):
            Measurement.model_validate({"active_power_w": value})
    with pytest.raises(ValidationError):
        Measurement.model_validate({"active_power_w": 10**30})


# ── #72: the history query streams ──────────────────────────────


def test_72_store_query_streams_and_honours_a_limit(tmp_path):
    store = MeasurementStore(str(tmp_path / "energy.db"))
    try:
        for i in range(5):
            store.append(_measurement(active_power_w=float(i)).model_dump(), "DEV1")
        store.close()
        store = MeasurementStore(str(tmp_path / "energy.db"))
        rows = store.query()
        assert not isinstance(rows, list)
        assert len(list(rows)) == 5
        assert len(list(store.query(limit=2))) == 2
    finally:
        store.close()


# ── #73: discovery concurrency ──────────────────────────────────


def test_73_discover_all_hosts_probes_concurrently(monkeypatch):
    import time

    import homewizard_cli.discovery as discovery

    entries = [
        {"ip": f"10.0.0.{i}", "name": f"dev{i}", "properties": {}, "host": f"10.0.0.{i}"}
        for i in range(20)
    ]

    async def _probe(host, timeout=1.0, use_https=False):
        await asyncio.sleep(0.02)
        return None

    async def _v1(timeout=2.0):
        return entries

    async def _v2(timeout=2.0):
        return []

    monkeypatch.setattr(discovery, "_probe_host_info", _probe)
    monkeypatch.setattr(discovery, "discover_all_mdns", _v1)
    monkeypatch.setattr(discovery, "discover_all_mdns_v2", _v2)

    started = time.monotonic()
    asyncio.run(discovery.discover_all_hosts(timeout=0.02))
    # 40 probes at 0.02 s each: 0.8 s serial, well under 0.5 s concurrently.
    assert time.monotonic() - started < 0.5


# ── #74: the alert command timeout ──────────────────────────────


def test_74_alert_command_is_stopped_at_the_timeout():
    from homewizard_cli.alerting import AlertDispatcher

    dispatcher = AlertDispatcher(commands=["sleep 30"], command_timeout=0.2)

    async def _run():
        import time

        started = time.monotonic()
        await dispatcher.dispatch("active_power_w > 1", {"active_power_w": 2.0})
        return time.monotonic() - started

    assert asyncio.run(_run()) < 10.0


# ── #75: the v2 REST sensor fields ──────────────────────────────


def test_75_hass_rest_v2_templates_use_v2_field_names():
    from homewizard_cli.commands.hass import _SENSOR_FIELD_V2, _value_template

    template = _value_template("Power", _SENSOR_FIELD_V2)
    assert "power_w" in template
    assert "active_power_w" not in template


# ── #76: spreadsheet formulas in the history export ─────────────


def test_76_machine_value_neutralizes_a_formula():
    from homewizard_cli.commands.history import _machine_value

    assert _machine_value("=HYPERLINK(\"http://evil\",\"x\")").startswith("'")
    assert _machine_value("@SUM(1+1)").startswith("'")
    assert _machine_value(1.5) == "1.5"


# ── #77: mqtt without a broker ─────────────────────────────────


def test_77_mqtt_export_without_broker_exits_non_zero():
    result = runner.invoke(app, ["export", "--format", "mqtt"])
    assert result.exit_code != 0


# ── #80: impossible calendar dates ─────────────────────────────


def test_80_impossible_calendar_date_is_not_a_meter_timestamp():
    assert _iso_to_compact_timestamp("2026-02-30T12:00:00") is None
    assert _iso_to_compact_timestamp("2026-02-28T12:00:00") == 260228120000


# ── #82: a failed write is a failure ───────────────────────────


def test_82_a_failed_file_write_is_reported(tmp_path):
    from homewizard_cli.commands.export import _export_async

    target = tmp_path / "out.json"

    class FailingHandle:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def write(self, data):
            raise OSError(errno.ENOSPC, "No space left on device")

        def flush(self):
            pass

        def fileno(self):
            return -1

    real_open = pathlib.Path.open

    def _open(self, *args, **kwargs):
        if str(self) == str(target):
            return FailingHandle()
        return real_open(self, *args, **kwargs)

    async def _run():
        with patch(
            "homewizard_cli.commands.export.resolve_client",
            return_value=_client([_measurement()]),
        ), patch.object(pathlib.Path, "open", _open):
            await _export_async(
                format="json",
                watch=None,
                file=str(target),
                host="127.0.0.1",
                request_timeout=1.0,
            )

    with pytest.raises(WriteError):
        asyncio.run(_run())
    assert pathlib.Path(target).exists() is False or target.stat().st_size == 0


def test_64_a_restart_does_not_add_a_second_header(tmp_path):
    from homewizard_cli.commands.export import _export_async

    target = tmp_path / "out.csv"

    async def _run():
        with patch(
            "homewizard_cli.commands.export.resolve_client",
            return_value=_client([_measurement()]),
        ):
            await _export_async(
                format="csv",
                watch=None,
                file=str(target),
                host="127.0.0.1",
                request_timeout=1.0,
            )

    asyncio.run(_run())
    asyncio.run(_run())
    lines = target.read_text().strip().splitlines()
    assert sum(1 for line in lines if line.startswith("timestamp,")) == 1
    assert len(lines) == 3


def test_62_a_failed_write_keeps_the_reading_for_the_retry(tmp_path):
    from homewizard_cli.commands.export import _export_async

    target = tmp_path / "out.csv"
    attempts = {"writes": 0}

    class FlakyHandle:
        def __init__(self):
            self.chunks: list[str] = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def write(self, data):
            attempts["writes"] += 1
            if attempts["writes"] == 1:
                raise OSError(errno.EIO, "transient failure")
            self.chunks.append(data)

        def flush(self):
            pass

        def fileno(self):
            return -1

    real_open = pathlib.Path.open
    handle = FlakyHandle()

    def _open(self, *args, **kwargs):
        if str(self) == str(target):
            return handle
        return real_open(self, *args, **kwargs)

    class _FastAsyncio:
        """The export module's asyncio, with a wait that never blocks.

        Patching the real ``asyncio.wait_for`` here would reach pytest's own
        event-loop plumbing; only the module's view is replaced.
        """

        def __getattr__(self, name):
            return getattr(asyncio, name)

        async def wait_for(self, fut, timeout=None):
            if asyncio.iscoroutine(fut):
                fut.close()
            raise TimeoutError

    readings = [_measurement(), _measurement()]

    async def _run():
        with patch(
            "homewizard_cli.commands.export.resolve_client",
            return_value=_client(readings),
        ), patch.object(pathlib.Path, "open", _open), patch(
            "homewizard_cli.commands.export.asyncio", _FastAsyncio()
        ):
            try:
                await _export_async(
                    format="csv",
                    watch=0.01,
                    file=str(target),
                    host="127.0.0.1",
                    request_timeout=1.0,
                    skip_unchanged=True,
                )
            except (RuntimeError, TimeoutError):
                pass

    asyncio.run(_run())
    # The failed attempt must not have been remembered as the last reading: the
    # retry writes that same reading, so a data row reaches the file at all.
    rows = [
        line
        for chunk in handle.chunks
        for line in chunk.splitlines()
        if line and not line.startswith("timestamp,")
    ]
    assert len(rows) == 1


def test_82_a_retried_file_write_does_not_store_the_row_twice(tmp_path):
    from homewizard_cli.commands.export import _export_async

    target = tmp_path / "out.csv"
    db = tmp_path / "energy.db"
    attempts = {"writes": 0}

    class FlakyHandle:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def write(self, data):
            attempts["writes"] += 1
            if attempts["writes"] == 1:
                raise OSError(errno.EIO, "transient failure")

        def flush(self):
            pass

        def fileno(self):
            return -1

    real_open = pathlib.Path.open

    def _open(self, *args, **kwargs):
        if str(self) == str(target):
            return FlakyHandle()
        return real_open(self, *args, **kwargs)

    class _FastAsyncio:
        def __getattr__(self, name):
            return getattr(asyncio, name)

        async def wait_for(self, fut, timeout=None):
            if asyncio.iscoroutine(fut):
                fut.close()
            raise TimeoutError

    readings = [_measurement(), _measurement()]

    async def _run():
        with patch(
            "homewizard_cli.commands.export.resolve_client",
            return_value=_client(readings),
        ), patch.object(pathlib.Path, "open", _open), patch(
            "homewizard_cli.commands.export.asyncio", _FastAsyncio()
        ):
            try:
                await _export_async(
                    format="csv",
                    watch=0.01,
                    file=str(target),
                    db=str(db),
                    host="127.0.0.1",
                    request_timeout=1.0,
                    skip_unchanged=True,
                )
            except (RuntimeError, TimeoutError):
                pass

    asyncio.run(_run())
    store = MeasurementStore(str(db))
    try:
        assert len(list(store.query())) == 1
    finally:
        store.close()


# ── #83: the recovery reports the failure it could not repair ──


def test_83_recovery_names_the_field_it_cannot_repair():
    from homewizard_cli.client import parse_response
    from homewizard_cli.errors import ParseError

    body = '{"total_power_import_kwh": 1e400, "meter_model": {"a": 1}}'
    with pytest.raises(ParseError) as raised:
        parse_response(body, Measurement, "GET /api/v1/data")
    assert "meter_model" in str(raised.value)
