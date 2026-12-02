"""TSV output formatter."""

from datetime import UTC, datetime

from rich.console import Console

from homewizard_cli.models import DataResponse

from ..util import _meter_timestamp_with_offset


def write_tsv(data: DataResponse, console: Console, header: bool = True):
    """Output one TSV record, with the header row only when asked for (#64)."""
    fields = [
        "timestamp",
        "active_power_w",
        "active_power_l1_w",
        "active_power_l2_w",
        "active_power_l3_w",
        "active_voltage_l1_v",
        "active_voltage_l2_v",
        "active_voltage_l3_v",
        "active_frequency_hz",
        "total_power_import_kwh",
        "total_power_export_kwh",
        "total_gas_m3",
    ]
    values = [
        _meter_timestamp_with_offset(data.timestamp) or datetime.now(UTC).isoformat(),
        str(data.active_power_w),
        str(data.active_power_l1_w) if data.active_power_l1_w is not None else "",
        str(data.active_power_l2_w) if data.active_power_l2_w is not None else "",
        str(data.active_power_l3_w) if data.active_power_l3_w is not None else "",
        str(data.active_voltage_l1_v) if data.active_voltage_l1_v is not None else "",
        str(data.active_voltage_l2_v) if data.active_voltage_l2_v is not None else "",
        str(data.active_voltage_l3_v) if data.active_voltage_l3_v is not None else "",
        str(data.active_frequency_hz) if data.active_frequency_hz is not None else "",
        str(data.total_power_import_kwh),
        str(data.total_power_export_kwh),
        str(data.total_gas_m3) if data.total_gas_m3 is not None else "",
    ]
    lines = ["\t".join(fields)] if header else []
    lines.append("\t".join(values))
    console.file.write("\n".join(lines) + "\n")
