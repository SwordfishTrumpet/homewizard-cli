"""Raw DSMR telegram formatter (reconstructed from API data)."""

from rich.console import Console

from homewizard_cli.models import Measurement

from ..util import _crc16, _iso_to_compact_timestamp


def write_raw(data: Measurement, console: Console):
    """Output raw DSMR telegram reconstructed from available API data."""
    lines = [f"/{data.meter_model}"]
    lines.append("")
    # The meter's own reading time (v2 reports it; v1 does not). Without it the
    # telegram looks like it was read at the moment it was printed (#40).
    if data.timestamp:
        compact_ts = _iso_to_compact_timestamp(data.timestamp)
        if compact_ts is not None:
            lines.append(f"0-0:1.0.0({compact_ts}S)")
    lines.append(f"1-3:0.2.8({data.smr_version})")
    lines.append(f"0-0:96.1.1({data.unique_id})")
    # API v2 reports a total with no tariff split. Two zero counters would claim
    # the meter imported nothing, so the telegram carries the total it does
    # know instead (#81).
    if (
        data.total_power_import_t1_kwh == 0.0
        and data.total_power_import_t2_kwh == 0.0
        and data.total_power_import_kwh
    ):
        lines.append(f"1-0:1.8.0({data.total_power_import_kwh:06.3f}*kWh)")
    else:
        lines.append(f"1-0:1.8.1({data.total_power_import_t1_kwh:06.3f}*kWh)")
        lines.append(f"1-0:1.8.2({data.total_power_import_t2_kwh:06.3f}*kWh)")
    if data.total_power_import_t3_kwh is not None:
        lines.append(f"1-0:1.8.3({data.total_power_import_t3_kwh:06.3f}*kWh)")
    if data.total_power_import_t4_kwh is not None:
        lines.append(f"1-0:1.8.4({data.total_power_import_t4_kwh:06.3f}*kWh)")
    if (
        data.total_power_export_t1_kwh == 0.0
        and data.total_power_export_t2_kwh == 0.0
        and data.total_power_export_kwh
    ):
        lines.append(f"1-0:2.8.0({data.total_power_export_kwh:06.3f}*kWh)")
    else:
        lines.append(f"1-0:2.8.1({data.total_power_export_t1_kwh:06.3f}*kWh)")
        lines.append(f"1-0:2.8.2({data.total_power_export_t2_kwh:06.3f}*kWh)")
    if data.total_power_export_t3_kwh is not None:
        lines.append(f"1-0:2.8.3({data.total_power_export_t3_kwh:06.3f}*kWh)")
    if data.total_power_export_t4_kwh is not None:
        lines.append(f"1-0:2.8.4({data.total_power_export_t4_kwh:06.3f}*kWh)")
    # 1, 2, 3 and 4 are four distinct tariffs; only 1 and 2 used to exist here,
    # so T3 and T4 were transmitted as T2 (#78).
    lines.append(f"0-0:96.14.0({data.active_tariff:04d})")
    if data.active_power_w >= 0:
        lines.append(f"1-0:1.7.0({data.active_power_w / 1000:06.3f}*kW)")
    else:
        lines.append(f"1-0:2.7.0({abs(data.active_power_w) / 1000:06.3f}*kW)")
    if data.active_power_l1_w is not None:
        val = abs(data.active_power_l1_w) / 1000
        if data.active_power_l1_w >= 0:
            lines.append(f"1-0:21.7.0({val:06.3f}*kW)")
        else:
            lines.append(f"1-0:22.7.0({val:06.3f}*kW)")
    if data.active_power_l2_w is not None:
        val = abs(data.active_power_l2_w) / 1000
        if data.active_power_l2_w >= 0:
            lines.append(f"1-0:41.7.0({val:06.3f}*kW)")
        else:
            lines.append(f"1-0:42.7.0({val:06.3f}*kW)")
    if data.active_power_l3_w is not None:
        val = abs(data.active_power_l3_w) / 1000
        if data.active_power_l3_w >= 0:
            lines.append(f"1-0:61.7.0({val:06.3f}*kW)")
        else:
            lines.append(f"1-0:62.7.0({val:06.3f}*kW)")
    if data.active_voltage_l1_v is not None:
        lines.append(f"1-0:32.7.0({data.active_voltage_l1_v}*V)")
    if data.active_voltage_l2_v is not None:
        lines.append(f"1-0:52.7.0({data.active_voltage_l2_v}*V)")
    if data.active_voltage_l3_v is not None:
        lines.append(f"1-0:72.7.0({data.active_voltage_l3_v}*V)")
    if data.active_current_l1_a is not None:
        lines.append(f"1-0:31.7.0({abs(data.active_current_l1_a):03.3f}*A)")
    if data.active_current_l2_a is not None:
        lines.append(f"1-0:51.7.0({abs(data.active_current_l2_a):03.3f}*A)")
    if data.active_current_l3_a is not None:
        lines.append(f"1-0:71.7.0({abs(data.active_current_l3_a):03.3f}*A)")
    if data.active_frequency_hz is not None:
        lines.append(f"1-0:14.7.0({data.active_frequency_hz:05.3f}*Hz)")
    if data.voltage_sag_l1_count is not None:
        lines.append(f"1-0:32.32.0({data.voltage_sag_l1_count:05d})")
    if data.voltage_sag_l2_count is not None:
        lines.append(f"1-0:52.32.0({data.voltage_sag_l2_count:05d})")
    if data.voltage_sag_l3_count is not None:
        lines.append(f"1-0:72.32.0({data.voltage_sag_l3_count:05d})")
    if data.voltage_swell_l1_count is not None:
        lines.append(f"1-0:32.36.0({data.voltage_swell_l1_count:05d})")
    if data.voltage_swell_l2_count is not None:
        lines.append(f"1-0:52.36.0({data.voltage_swell_l2_count:05d})")
    if data.voltage_swell_l3_count is not None:
        lines.append(f"1-0:72.36.0({data.voltage_swell_l3_count:05d})")
    if data.any_power_fail_count is not None:
        lines.append(f"0-0:96.7.21({data.any_power_fail_count:05d})")
    if data.long_power_fail_count is not None:
        lines.append(f"0-0:96.7.9({data.long_power_fail_count:05d})")
    # The gas serial is optional metadata; the reading is not. Dropping the
    # whole meter entry because the serial is absent hid a real reading (#79).
    if data.total_gas_m3 is not None:
        lines.append("0-1:24.1.0(003)")
        if data.gas_unique_id:
            lines.append(f"0-1:96.1.0({data.gas_unique_id})")
        gas_ts = f"{data.gas_timestamp}" if data.gas_timestamp else "0000000000"
        lines.append(f"0-1:24.2.1({gas_ts}W)({data.total_gas_m3:06.3f}*m3)")
    if data.active_power_average_w is not None:
        lines.append(f"1-0:15.7.0({data.active_power_average_w / 1000:06.3f}*kW)")
    if data.monthly_power_peak_w is not None:
        lines.append(f"1-0:16.7.0({data.monthly_power_peak_w / 1000:06.3f}*kW)")
    if data.text_message:
        lines.append(f"0-0:96.13.0({data.text_message})")
    lines.append("!")
    telegram_text = "\n".join(lines)
    # DSMR spec: CRC covers the telegram up to and INCLUDING '!'. The meter's
    # free text fields can carry a non-ASCII character, and one of those used to
    # abort the whole command with a codec error (#65).
    crc_val = _crc16(telegram_text.encode("utf-8"))
    telegram_text += f"{crc_val:04X}"
    console.print(telegram_text, soft_wrap=True)
