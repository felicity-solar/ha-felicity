"""Plant aggregate merge: the plant value wins, per-phase stays untouched."""

from __future__ import annotations

from custom_components.felicity_energy.api_cloud import (
    FelicitySnapshot,
    _merge_plant_power,
)
from custom_components.felicity_energy.const import GRID_SIGN_POSITIVE_EXPORT
from custom_components.felicity_energy.open_api import PlantPower, parse_plant_power


def test_plant_power_parses_the_ct_value() -> None:
    power = parse_plant_power({"gridPower": "0", "ctPower": "2400"})

    assert power.grid_power_w == 2400.0
    assert power.ct_power_w == 2400.0


def test_plant_aggregate_replaces_the_device_values() -> None:
    legacy = FelicitySnapshot(
        solar_power_w=100.0,
        battery_power_w=50.0,
        grid_power_w=900.0,
        grid_import_power_w=900.0,
        home_power_w=700.0,
        battery_soc=48.0,
    )
    power = PlantPower(
        pv_power_w=3000.0,
        battery_power_w=-400.0,
        grid_power_w=2500.0,
        battery_soc=52.0,
        load_power_w=1200.0,
    )

    merged = _merge_plant_power(legacy, power)

    assert merged.solar_power_w == 3000.0
    assert merged.battery_power_w == -400.0
    assert merged.grid_power_w == 2500.0
    assert merged.grid_import_power_w == 2500.0
    assert merged.home_power_w == 1200.0
    assert merged.battery_soc == 52.0
    assert merged.open_grid_power_w == 2500.0


def test_plant_aggregate_honours_the_display_sign() -> None:
    merged = _merge_plant_power(
        FelicitySnapshot(),
        PlantPower(grid_power_w=2500.0),
        grid_power_sign=GRID_SIGN_POSITIVE_EXPORT,
    )

    assert merged.grid_power_w == -2500.0
    assert merged.grid_import_power_w == 2500.0


def test_plant_zero_yields_to_the_ct() -> None:
    merged = _merge_plant_power(
        FelicitySnapshot(), PlantPower(grid_power_w=0.0, ct_power_w=2400.0)
    )

    assert merged.grid_power_w == 2400.0


def test_missing_plant_values_keep_the_device_value() -> None:
    merged = _merge_plant_power(
        FelicitySnapshot(solar_power_w=100.0, battery_soc=48.0), PlantPower()
    )

    assert merged.solar_power_w == 100.0
    assert merged.battery_soc == 48.0
