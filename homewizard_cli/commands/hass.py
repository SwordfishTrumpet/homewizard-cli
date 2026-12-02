"""homewizard-cli hass command — Home Assistant discovery configuration."""

import asyncio

import typer

from ..util import _loads_json, _print_json
from rich.console import Console

from ..client_factory import API_VERSIONS, resolve_client
from ..config import resolve_host, resolve_no_verify, resolve_token
from ..models import Measurement
from ..models.v2 import DeviceInfoV2, SystemV2

app = typer.Typer()

_MQTT_SENSORS = (
    ("Power", "power", "measurement", "W", "mdi:lightning-bolt"),
    (
        "Energy Import",
        "energy",
        "total_increasing",
        "kWh",
        "mdi:transmission-tower-import",
    ),
    (
        "Energy Export",
        "energy",
        "total_increasing",
        "kWh",
        "mdi:transmission-tower-export",
    ),
    ("Gas", "gas", "total_increasing", "m\u00b3", "mdi:gas-cylinder"),
    ("Water", "water", "total_increasing", "m\u00b3", "mdi:water"),
    ("Voltage L1", "voltage", "measurement", "V", "mdi:flash"),
    ("Current L1", "current", "measurement", "A", "mdi:current-ac"),
)

#: The canonical measurement names. MQTT mode publishes this shape, and the v1
#: REST endpoint returns it.
_SENSOR_FIELD = {
    "Power": "active_power_w",
    "Energy Import": "total_power_import_kwh",
    "Energy Export": "total_power_export_kwh",
    "Gas": "total_gas_m3",
    "Voltage L1": "active_voltage_l1_v",
    "Current L1": "active_current_l1_a",
}

#: A v2 REST sensor reads ``/api/measurement`` itself, and that endpoint speaks
#: its own field names: a template written with the canonical names asked for
#: keys the payload never has, so every sensor read "unknown" (issue #75).
_SENSOR_FIELD_V2 = {
    "Power": "power_w",
    "Energy Import": "energy_import_kwh",
    "Energy Export": "energy_export_kwh",
    "Gas": "total_gas_m3",
    "Voltage L1": "voltage_l1_v",
    "Current L1": "current_l1_a",
}

# Sub-meters (gas/water) live in the ``external`` array on API v2 (and are
# mirrored there on v1). ``total_gas_m3`` exists as a flat field only on v1;
# water has NO flat field at all (MED-4).
_EXTERNAL_TYPE = {
    "Gas": "gas_meter",
    "Water": "water_meter",
}


def _value_template(
    name: str, fields: dict[str, str] | None = None
) -> str:
    """Build the Home Assistant value_template for a sensor.

    Flat fields cover power/energy/voltage/current. Gas prefers the flat field
    and falls back to the ``external`` sub-meter; Water is read exclusively from
    ``external``. *fields* names the payload the sensor will actually read, so a
    v2 REST sensor asks for v2 names (issue #75).
    """
    field = (_SENSOR_FIELD if fields is None else fields).get(name)
    external_type = _EXTERNAL_TYPE.get(name)
    if field is not None and external_type is not None:
        return (
            f"{{{{ value_json.{field} if value_json.{field} is not none else "
            f"(value_json.external | selectattr('type', 'equalto', '{external_type}') "
            f"| map(attribute='value') | list | first | default(0)) }}}}"
        )
    if external_type is not None:
        return (
            f"{{{{ value_json.external | selectattr('type', 'equalto', '{external_type}') "
            f"| map(attribute='value') | list | first | default(0) }}}}"
        )
    return f"{{{{ value_json.{field} }}}}"


@app.callback(invoke_without_command=True)
def hass(
    mqtt: bool = typer.Option(False, "--mqtt", help="Output MQTT discovery topics"),
    rest: bool = typer.Option(False, "--rest", help="Output REST configuration.yaml"),
    topic_prefix: str = typer.Option(
        "homewizard", "--topic-prefix", help="MQTT state topic prefix"
    ),
    host: str | None = typer.Option(None, "--host", "-H", help="P1 meter IP"),
    timeout: float | None = typer.Option(
        None, "--timeout", "-t", help="HTTP timeout (default: config, else 3.0 s)"
    ),
    proxy: str | None = typer.Option(None, "--proxy", help="HTTP proxy URL"),
    api_version: str = typer.Option(
        "v2", "--api-version", help=f"API version ({'|'.join(API_VERSIONS)})"
    ),
    token: str | None = typer.Option(None, "--token", help="API v2 auth token"),
    no_verify: bool = typer.Option(
        False, "--no-verify", help="Disable SSL cert verification (v2 only)"
    ),
):
    """Generate Home Assistant discovery configuration."""
    asyncio.run(
        _hass_async(
            mqtt,
            rest,
            topic_prefix,
            host,
            request_timeout=timeout,
            proxy=proxy,
            api_version=api_version,
            token=token,
            no_verify=no_verify,
        )
    )


async def _hass_async(
    mqtt: bool,
    rest: bool,
    topic_prefix: str,
    host: str | None,
    request_timeout: float | None,
    proxy: str | None,
    api_version: str = "v2",
    token: str | None = None,
    no_verify: bool = False,
):
    console = Console()
    host = resolve_host(host)
    token = resolve_token(token)
    no_verify = resolve_no_verify(no_verify)
    client = resolve_client(
        api_version,
        host,
        request_timeout,
        token=token,
        verify_cert=not no_verify,
        proxy=proxy,
    )

    async with client as c:
        if api_version == "v2":
            device = await c.get_json_v2("/api", DeviceInfoV2)
            await c.get_json_v2("/api/measurement", Measurement)
            await c.get_json_v2("/api/system", SystemV2)
        else:
            raw = await c.get("/api/")
            device = DeviceInfoV2(**_loads_json(raw))

    serial = device.serial or "unknown"
    device_cfg = {
        "identifiers": [serial],
        "name": device.product_name or "P1 Meter",
        "model": device.product_type or "HWE-P1",
        "manufacturer": "HomeWizard",
    }

    use_mqtt = mqtt or not rest

    if use_mqtt:
        for name, device_class, state_class, unit, icon in _MQTT_SENSORS:
            field = _SENSOR_FIELD.get(name) or name.lower().replace(" ", "_")
            payload = {
                "name": f"{device_cfg['name']} {name}",
                "state_topic": f"{topic_prefix}/{serial}/state",
                "value_template": _value_template(name),
                "unit_of_measurement": unit,
                "device_class": device_class,
                "state_class": state_class,
                "icon": icon,
                "unique_id": f"{serial}_{field}",
                "device": device_cfg,
            }
            topic = f"homeassistant/sensor/{serial}/{field}/config"
            _print_json(console, {"topic": topic, "payload": payload}, indent=True)
    else:
        sensors = []
        _protocol = "https" if api_version == "v2" else "http"
        _endpoint = "/api/measurement" if api_version == "v2" else "/api/v1/data"
        _headers: dict[str, str] | None = None
        if api_version == "v2":
            if token:
                # The generated sensors read the meter themselves, so they need
                # the same credential this command used; without it every sensor
                # answers 401 and the integration never shows a value (#34).
                _headers = {"Authorization": f"Bearer {token}"}
            else:
                console.print(
                    "Warning: v2 REST sensors need an Authorization header. "
                    "Pass --token (or set 'token' in config.toml) to include "
                    "one, or add it to each sensor by hand.",
                    style="yellow",
                )
        for name, device_class, state_class, unit, icon in _MQTT_SENSORS:
            field = _SENSOR_FIELD.get(name) or name.lower().replace(" ", "_")
            sensor = {
                "platform": "rest",
                "name": name,
                "device_class": device_class,
                "state_class": state_class,
                "unit_of_measurement": unit,
                "icon": icon,
                "value_template": _value_template(
                    name, _SENSOR_FIELD_V2 if api_version == "v2" else _SENSOR_FIELD
                ),
                "resource": f"{_protocol}://{host}{_endpoint}",
                "device": device_cfg,
            }
            if _headers is not None:
                sensor["headers"] = _headers
            sensors.append(sensor)
        _print_json(console, {"sensor": sensors}, indent=True)
