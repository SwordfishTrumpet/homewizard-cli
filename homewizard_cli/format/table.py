"""Rich table output formatter."""

from rich.console import Console
from rich.table import Table

from homewizard_cli.config import load_config
from homewizard_cli.models import DataResponse

from ..util import format_p1_timestamp


#: DSMR names the four tariffs: T1/T3 are peak, T2/T4 off-peak. A two-tariff
#: meter is only the common case, so T3 and T4 are not "the same as T2" (#78).
_TARIFF_NAMES = {
    1: "Peak (T1)",
    2: "Off-peak (T2)",
    3: "Peak (T3)",
    4: "Off-peak (T4)",
}


def write_table(data: DataResponse, console: Console):
    """Output data as a formatted table."""
    table = Table(
        title=f"P1 Meter — {data.meter_model}",
        show_header=True,
        header_style="bold magenta",
    )
    table.add_column("Field", style="cyan", no_wrap=True)
    table.add_column("Value", style="green")

    # Core fields
    table.add_row("WiFi", f"{data.wifi_ssid} ({data.wifi_strength}%)")
    table.add_row("DSMR", str(data.smr_version))
    table.add_row("Tariff", _TARIFF_NAMES.get(data.active_tariff, "Unknown"))
    table.add_row("Power", f"{data.active_power_w} W")

    if data.active_voltage_l1_v is not None:
        table.add_row("Voltage", f"{data.active_voltage_l1_v} V")
    if data.active_current_l1_a is not None:
        table.add_row("Current", f"{data.active_current_l1_a} A")

    table.add_row("Import Total", f"{data.total_power_import_kwh} kWh")
    table.add_row("Export Total", f"{data.total_power_export_kwh} kWh")

    if data.total_gas_m3 is not None:
        table.add_row("Gas", f"{data.total_gas_m3} m³")

    if data.gas_timestamp is not None:
        ts_fmt = load_config().timestamp_format
        table.add_row("Gas Time", format_p1_timestamp(data.gas_timestamp, ts_fmt))

    console.print(table)
