"""Prometheus exposition format formatter."""

from rich.console import Console

from homewizard_cli.models import DataResponse


def write_prometheus(data: DataResponse, console: Console, header: bool = True):
    """Output one Prometheus exposition record.

    ``export --watch --file`` writes many records into one stream, so the
    ``# HELP``/``# TYPE`` lines belong to the first record and not to each
    (issue #64).
    """
    lines: list[str] = []

    def metric(name: str, kind: str, value: object, help_text: str) -> None:
        if header:
            lines.append(f"# HELP {name} {help_text}")
            lines.append(f"# TYPE {name} {kind}")
        lines.append(f"{name} {value}")
        lines.append("")

    metric(
        "p1_active_power_w",
        "gauge",
        data.active_power_w,
        "Current active power in watts",
    )
    metric(
        "p1_total_power_import_kwh",
        "counter",
        data.total_power_import_kwh,
        "Total imported energy in kWh",
    )
    metric(
        "p1_total_power_export_kwh",
        "counter",
        data.total_power_export_kwh,
        "Total exported energy in kWh",
    )

    optional = (
        ("p1_active_power_l1_w", "gauge", data.active_power_l1_w, "Phase 1 active power in watts"),
        ("p1_active_power_l2_w", "gauge", data.active_power_l2_w, "Phase 2 active power in watts"),
        ("p1_active_power_l3_w", "gauge", data.active_power_l3_w, "Phase 3 active power in watts"),
        ("p1_active_voltage_l1_v", "gauge", data.active_voltage_l1_v, "Phase 1 voltage"),
        ("p1_active_voltage_l2_v", "gauge", data.active_voltage_l2_v, "Phase 2 voltage"),
        ("p1_active_voltage_l3_v", "gauge", data.active_voltage_l3_v, "Phase 3 voltage"),
        ("p1_active_frequency_hz", "gauge", data.active_frequency_hz, "Line frequency in Hz"),
        ("p1_total_gas_m3", "counter", data.total_gas_m3, "Total gas consumption in m3"),
    )
    for name, kind, value, help_text in optional:
        if value is not None:
            metric(name, kind, value, help_text)

    console.file.write("\n".join(lines).rstrip("\n") + "\n")
