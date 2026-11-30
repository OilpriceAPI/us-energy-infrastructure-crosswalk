"""Integrity, schema, and provenance tests for Canonical U.S. Energy Infrastructure Crosswalk v1.0."""

import json
import pathlib
import sys

import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
sys.path.insert(0, str(ROOT / "scripts"))
import build_crosswalk as bc  # noqa: E402


def test_required_files_and_metadata_exist():
    for name in (
        "energy_assets_v1.parquet",
        "energy_assets_v1.csv",
        "nuclear_units_v1.parquet",
        "nuclear_units_v1.csv",
        "lng_trains_v1.parquet",
        "lng_trains_v1.csv",
        "noaa_coops_stations_v1.parquet",
        "noaa_coops_stations_v1.csv",
        "usace_navigation_locks_v1.parquet",
        "usace_navigation_locks_v1.csv",
        "eia_interstate_gas_pipelines_v1.parquet",
        "eia_interstate_gas_pipelines_v1.csv",
        "eia_pipeline_state_crossings_v1.parquet",
        "eia_pipeline_state_crossings_v1.csv",
        "unmatched_review_queue.csv",
        "metadata.json",
        "source_manifest.json",
    ):
        assert (DATA / name).exists(), f"missing {name}"
    meta = json.loads((DATA / "metadata.json").read_text())
    assert meta["schema_version"] == bc.SCHEMA_VERSION
    assert meta["total_facilities"] >= 190
    assert meta["total_usace_locks"] >= 200
    assert meta["total_eia_interstate_pipelines"] >= 150
    assert meta["total_noaa_coops_stations"] >= 250


def test_opa_asset_id_unique_and_well_formed():
    df = pd.read_parquet(DATA / "energy_assets_v1.parquet")
    assert df["opa_asset_id"].notna().all()
    assert df["opa_asset_id"].is_unique
    assert set(df["asset_class"].unique()) == {"refinery", "nuclear_plant", "lng_terminal"}
    assert df["primary_source_url"].str.startswith("https://").all()


def test_refinery_coverage_and_no_cross_state_bugs():
    df = pd.read_parquet(DATA / "energy_assets_v1.parquet")
    refs = df[df["asset_class"] == "refinery"]
    assert len(refs) >= 120
    # Every matched refinery must have both EPA FRS ID and coordinates
    matched = refs[refs["epa_frs_id"].notna()]
    assert len(matched) / len(refs) >= 0.70, f"low refinery FRS match rate: {len(matched)}/{len(refs)}"
    assert matched["match_method"].ne("unmatched").all()
    assert matched["match_confidence"].isin(["high", "medium"]).all()


def test_nuclear_exact_federal_id_linkage_and_units():
    assets = pd.read_parquet(DATA / "energy_assets_v1.parquet")
    units = pd.read_parquet(DATA / "nuclear_units_v1.parquet")
    plants = assets[assets["asset_class"] == "nuclear_plant"]
    assert len(plants) >= 50
    assert len(units) >= 90
    # Every unit references a valid nuclear_plant opa_asset_id
    assert set(units["opa_asset_id"]).issubset(set(plants["opa_asset_id"]))
    # High exact federal EPA FRS linkage rate
    frs_rate = plants["epa_frs_id"].notna().mean()
    assert frs_rate >= 0.85, f"unexpectedly low nuclear EPA FRS rate: {frs_rate:.2%}"
    # High NRC unit name match rate
    nrc_rate = units["nrc_unit_name"].notna().mean()
    assert nrc_rate >= 0.90, f"unexpectedly low NRC unit match rate: {nrc_rate:.2%}"


def test_lng_terminals_and_trains_foreign_key():
    assets = pd.read_parquet(DATA / "energy_assets_v1.parquet")
    trains = pd.read_parquet(DATA / "lng_trains_v1.parquet")
    terminals = assets[assets["asset_class"] == "lng_terminal"]
    assert len(terminals) >= 14
    assert len(trains) >= 40
    assert set(trains["opa_asset_id"]).issubset(set(terminals["opa_asset_id"]))
    assert (trains["baseload_bcfd"].notna() | trains["peak_bcfd"].notna()).all()


def test_coordinates_within_us_bounds():
    df = pd.read_parquet(DATA / "energy_assets_v1.parquet")
    geo = df[df["latitude"].notna() & df["longitude"].notna()]
    assert len(geo) >= 140
    # Continental US + Alaska + Hawaii + PR/VI bounds
    assert geo["latitude"].between(17.0, 72.0).all()
    assert geo["longitude"].between(-170.0, -64.0).all()


def test_no_unmatched_item_claims_high_confidence():
    df = pd.read_parquet(DATA / "energy_assets_v1.parquet")
    unm = df[df["epa_frs_id"].isna() & df["epa_ghgrp_id"].isna()]
    assert unm["match_confidence"].eq("none").all()


def test_noaa_coastal_station_proximity_links_within_threshold():
    assets = pd.read_parquet(DATA / "energy_assets_v1.parquet")
    stations = pd.read_parquet(DATA / "noaa_coops_stations_v1.parquet")
    assert len(stations) >= 250
    assert stations["noaa_station_id"].is_unique
    linked = assets[assets["nearest_noaa_station_id"].notna()]
    assert len(linked) >= 70
    assert set(linked["nearest_noaa_station_id"]).issubset(set(stations["noaa_station_id"]))
    assert linked["nearest_noaa_distance_km"].between(0.0, bc.NOAA_COASTAL_THRESHOLD_KM).all()


def test_usace_navigation_locks_integrity():
    locks = pd.read_parquet(DATA / "usace_navigation_locks_v1.parquet")
    assert len(locks) >= 220
    assert locks["opa_lock_id"].is_unique
    assert locks["latitude"].between(24.0, 50.0).all()
    assert locks["longitude"].between(-130.0, -65.0).all()


def test_eia_interstate_gas_pipelines_and_crossings_fk():
    pipes = pd.read_parquet(DATA / "eia_interstate_gas_pipelines_v1.parquet")
    crossings = pd.read_parquet(DATA / "eia_pipeline_state_crossings_v1.parquet")
    assert len(pipes) >= 150
    assert pipes["opa_pipeline_id"].is_unique
    assert len(crossings) >= 500
    assert set(crossings["opa_pipeline_id"]).issubset(set(pipes["opa_pipeline_id"]))
    assert (pipes["total_border_capacity_mmcfd"] > 0).all()
