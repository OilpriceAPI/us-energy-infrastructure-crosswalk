#!/usr/bin/env python3
"""
Build the Canonical U.S. Energy Infrastructure Entity Crosswalk (v1.0).

Unifies official U.S. federal public-domain facility registries into a single
versioned crosswalk with explicit match provenance:
  1. U.S. Operable Petroleum Refineries: EIA-820 (refcap26.xlsx) <-> EPA GHGRP (NAICS 324110) / EPA FRS
  2. U.S. Commercial Nuclear Power Plants & Units: EIA-860M (october_generator2026.xlsx)
     <-> EPA FRS (exact EIA-860 program ID) <-> NRC Daily Power Reactor Status
  3. U.S. LNG Export Liquefaction Terminals & Trains: EIA U.S. Liquefaction Capacity (2026 Q3)
     <-> EPA GHGRP / EPA FRS (where operating/reporting)

Plus optional non-authoritative cross-links to BTU Graph (https://btugraph.com/companies.csv)
where corporate parent/operator names match unambiguously.

Provenance & Rights Notice:
  All underlying federal registries (EIA-820, EIA-860M, EIA LNG, EPA FRS, EPA GHGRP, NRC)
  are U.S. federal government works (public domain at the source under 17 U.S.C. 105).
  OilPriceAPI grants no rights in upstream agency data. OilPriceAPI's crosswalk schema,
  matching methodology, documentation, and reference code are released under CC-BY-4.0 / MIT.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import pathlib
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import openpyxl
import pandas as pd

SCHEMA_VERSION = "1.1.0"
USER_AGENT = "OilPriceAPI-Infrastructure-Crosswalk/1.1 (+https://www.oilpriceapi.com)"

EIA_820_URL = "https://www.eia.gov/petroleum/refinerycapacity/refcap26.xlsx"
EIA_860M_URL = "https://www.eia.gov/electricity/data/eia860m/xls/october_generator2026.xlsx"
EIA_LNG_URL = "https://www.eia.gov/naturalgas/importsexports/liquefactioncapacity/U.S.liquefactioncapacity_2026_Q3.xlsx"
EIA_PIPELINES_URL = "https://www.eia.gov/naturalgas/pipelines/EIA-StatetoStateCapacity.xlsx"
NRC_STATUS_URL = "https://www.nrc.gov/reading-rm/doc-collections/event-status/reactor-status/powerreactorstatusforlast365days.txt"
USACE_LOCKS_URL = "https://services7.arcgis.com/n1YM8pTrFmm7L4hs/arcgis/rest/services/Locks/FeatureServer/0/query?where=1%3D1&outFields=*&outSR=4326&f=json"
NOAA_COOPS_URL = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations.json?type=waterlevels"
EPA_GHGRP_REF_URL = "https://data.epa.gov/efservice/PUB_DIM_FACILITY/NAICS_CODE/324110/YEAR/2023/ROWS/0:500/JSON"
EPA_FRS_EIA860_URL_TMPL = "https://data.epa.gov/efservice/FRS_PROGRAM_FACILITY/PGM_SYS_ACRNM/EIA-860/PGM_SYS_ID/{plant_id}/JSON"
EPA_GHGRP_LNG_URL_TMPL = "https://data.epa.gov/efservice/PUB_DIM_FACILITY/STATE/{state}/YEAR/2023/FACILITY_NAME/CONTAINING/LNG/ROWS/0:200/JSON"
BTUGRAPH_COMPANIES_URL = "https://btugraph.com/companies.csv"
NOAA_COASTAL_THRESHOLD_KM = 50.0

STATE_NAME_TO_ABBR: Dict[str, str] = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR", "CALIFORNIA": "CA",
    "COLORADO": "CO", "CONNECTICUT": "CT", "DELAWARE": "DE", "DISTRICT OF COLUMBIA": "DC",
    "FLORIDA": "FL", "GEORGIA": "GA", "HAWAII": "HI", "IDAHO": "ID", "ILLINOIS": "IL",
    "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS", "KENTUCKY": "KY", "LOUISIANA": "LA",
    "MAINE": "ME", "MARYLAND": "MD", "MASSACHUSETTS": "MA", "MICHIGAN": "MI", "MINNESOTA": "MN",
    "MISSISSIPPI": "MS", "MISSOURI": "MO", "MONTANA": "MT", "NEBRASKA": "NE", "NEVADA": "NV",
    "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM", "NEW YORK": "NY",
    "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK", "OREGON": "OR",
    "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC", "SOUTH DAKOTA": "SD",
    "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT", "VERMONT": "VT", "VIRGINIA": "VA",
    "WASHINGTON": "WA", "WEST VIRGINIA": "WV", "WISCONSIN": "WI", "WYOMING": "WY",
    "PUERTO RICO": "PR", "U.S. VIRGIN ISLANDS": "VI", "VIRGIN ISLANDS": "VI",
}

STATE_TO_PADD: Dict[str, str] = {
    # PADD 1 (East Coast)
    **{s: "PADD 1" for s in ("CT", "DE", "DC", "FL", "GA", "ME", "MD", "MA", "NH", "NJ", "NY", "NC", "PA", "RI", "SC", "VT", "VA", "WV")},
    # PADD 2 (Midwest)
    **{s: "PADD 2" for s in ("IL", "IN", "IA", "KS", "KY", "MI", "MN", "MO", "NE", "ND", "OH", "OK", "SD", "TN", "WI")},
    # PADD 3 (Gulf Coast)
    **{s: "PADD 3" for s in ("AL", "AR", "LA", "MS", "NM", "TX")},
    # PADD 4 (Rocky Mountain)
    **{s: "PADD 4" for s in ("CO", "ID", "MT", "UT", "WY")},
    # PADD 5 (West Coast)
    **{s: "PADD 5" for s in ("AK", "AZ", "CA", "HI", "NV", "OR", "WA")},
}

CORP_STOPWORDS = {
    "INC", "LLC", "LP", "LLP", "LTD", "CO", "CORP", "CORPORATION", "COMPANY", "HOLDINGS",
    "HOLDING", "REFINING", "REFINERY", "PETROLEUM", "ENERGY", "OIL", "USA", "US", "THE",
    "OF", "AND", "ENTERPRISES", "OPERATING", "PARTNERS", "RESOURCES", "CHEMICALS", "CHEMICAL",
    "PLANT", "COMPLEX", "TERMINAL", "FACILITY", "STATION", "GENERATING", "POWER", "NUCLEAR",
    "UNIT", "LNG", "LIQUEFACTION", "PROJECT", "PHASE", "TRAIN", "EXPORT", "PRODUCTS", "MARKETING",
}


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return re.sub(r"-{2,}", "-", s)


def norm_tokens(text: str, drop_stopwords: bool = True) -> Set[str]:
    clean = re.sub(r"[^A-Z0-9]+", " ", (text or "").upper()).strip()
    toks = [t for t in clean.split() if len(t) >= 2]
    if drop_stopwords:
        filtered = {t for t in toks if t not in CORP_STOPWORDS}
        if filtered:
            return filtered
    return set(toks)


def norm_city(text: str) -> str:
    s = re.sub(r"[^A-Z0-9]+", " ", (text or "").upper()).strip()
    # Common abbreviations in EIA-820 vs EPA GHGRP
    s = re.sub(r"\bST\b", "SAINT", s)
    s = re.sub(r"\bFT\b", "FORT", s)
    s = re.sub(r"\bMT\b", "MOUNT", s)
    return s


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_cached(url: str, cache_path: pathlib.Path, refresh: bool = False, use_curl: bool = False) -> bytes:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists() and not refresh:
        return cache_path.read_bytes()
    if use_curl:
        res = subprocess.run(
            ["curl", "-fsSL", "-A", USER_AGENT, url],
            check=True,
            capture_output=True,
            timeout=45,
        )
        data = res.stdout
    else:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = resp.read()
    cache_path.write_bytes(data)
    return data


def load_btugraph_companies(cache_dir: pathlib.Path, refresh: bool) -> Tuple[Dict[str, str], str]:
    raw = fetch_cached(BTUGRAPH_COMPANIES_URL, cache_dir / "btugraph_companies.csv", refresh=refresh)
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8", errors="replace")))
    lookup: Dict[str, str] = {}
    for row in reader:
        profile_url = (row.get("profile_url") or "").strip()
        slug = (row.get("slug") or "").strip()
        if not slug and "/companies/" in profile_url:
            slug = profile_url.rstrip("/").split("/")[-1]
        name = (row.get("name") or "").strip()
        if not slug or not name:
            continue
        lookup[name.upper()] = slug
        # Also index distinctive primary token if unambiguous (length >= 6)
        toks = sorted(norm_tokens(name, drop_stopwords=True))
        if len(toks) == 1 and len(toks[0]) >= 6:
            lookup.setdefault(f"TOK:{toks[0]}", slug)
    return lookup, sha256_bytes(raw)


def match_btugraph_slug(company_candidates: Sequence[str], btu_lookup: Dict[str, str]) -> Optional[str]:
    for cand in company_candidates:
        if not cand:
            continue
        up = cand.strip().upper()
        if up in btu_lookup:
            return btu_lookup[up]
        for btu_name, slug in btu_lookup.items():
            if btu_name.startswith("TOK:"):
                continue
            btu_toks = norm_tokens(btu_name, drop_stopwords=True)
            cand_toks = norm_tokens(up, drop_stopwords=True)
            if btu_toks and btu_toks.issubset(cand_toks):
                return slug
        for tok in norm_tokens(up, drop_stopwords=True):
            if f"TOK:{tok}" in btu_lookup:
                return btu_lookup[f"TOK:{tok}"]
    return None


def build_refineries(
    cache_dir: pathlib.Path, refresh: bool, btu_lookup: Dict[str, str]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    b820 = fetch_cached(EIA_820_URL, cache_dir / "refcap26.xlsx", refresh=refresh)
    bghg = fetch_cached(EPA_GHGRP_REF_URL, cache_dir / "epa_ghgrp_324110_2023.json", refresh=refresh)
    ghg_rows: List[Dict[str, Any]] = json.loads(bghg.decode("utf-8"))

    # Group physical EPA GHGRP 324110 refineries by state.
    # EPA GHGRP emits separate Subpart MM (petroleum product supplier / import-export)
    # reporting IDs alongside Subpart Y (physical petroleum refinery) records on the
    # same FRS ID. Restricting to Subpart Y physical refineries (or non-MM records
    # with an FRS ID) eliminates duplicate supplier rows cleanly.
    ghg_by_state: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    seen_frs_per_state: Dict[str, Set[str]] = defaultdict(set)
    # Sort so Subpart Y facilities with coordinates come first
    def _ghg_priority(g: Dict[str, Any]) -> Tuple[int, int, int]:
        subs = {s.strip().upper() for s in str(g.get("reported_subparts") or "").split(",")}
        is_y = 1 if "Y" in subs else 0
        is_pure_mm = 1 if (subs == {"MM"} or "SUBPART MM" in str(g.get("facility_name") or "").upper() or " MM " in str(g.get("facility_name") or "").upper() or "IMPORT/EXPORT" in str(g.get("facility_name") or "").upper()) else 0
        has_frs = 1 if g.get("frs_id") else 0
        return (is_y, -is_pure_mm, has_frs)

    for g in sorted(ghg_rows, key=_ghg_priority, reverse=True):
        st = (g.get("state") or "").strip().upper()
        if not st:
            continue
        subs = {s.strip().upper() for s in str(g.get("reported_subparts") or "").split(",")}
        fname_up = str(g.get("facility_name") or "").upper()
        if subs == {"MM"} or "IMPORT/EXPORT" in fname_up or "SUBPART MM" in fname_up or " MM " in fname_up:
            continue
        frs_val = str(g.get("frs_id") or "").strip()
        if frs_val and frs_val in seen_frs_per_state[st]:
            continue
        if frs_val:
            seen_frs_per_state[st].add(frs_val)
        ghg_by_state[st].append(g)

    wb = openpyxl.load_workbook(io.BytesIO(b820), read_only=True, data_only=True)
    ws = wb["refcap26"]
    rows = list(ws.iter_rows(values_only=True))

    grouped: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for r in rows[1:]:
        corp = str(r[0] or "").strip()
        company = str(r[3] or "").strip()
        rdist = str(r[4] or "").strip()
        state_name = str(r[5] or "").strip()
        site = str(r[6] or "").strip()
        padd_num = str(r[7] or "").strip()
        product = str(r[8] or "").strip().upper()
        supply = str(r[9] or "").strip().upper()
        qty = r[10]
        if not company or not state_name or not site:
            continue
        st = STATE_NAME_TO_ABBR.get(state_name.upper(), state_name.upper()[:2])
        key = (st, site.upper(), company.upper())
        rec = grouped.setdefault(
            key,
            {
                "corporation": corp,
                "company_name": company,
                "refining_district": rdist,
                "state": st,
                "site": site,
                "padd": f"PADD {padd_num}" if padd_num.isdigit() else STATE_TO_PADD.get(st),
                "operating_bpd": 0.0,
                "idle_bpd": 0.0,
                "operable_bpd": 0.0,
                "has_atm_crude": False,
            },
        )
        if "ATMOSPHERIC CRUDE DISTILLATION CAPACITY (BARRELS PER CALENDAR DAY)" in supply and isinstance(qty, (int, float)):
            rec["has_atm_crude"] = True
            if product == "OPERATING CAPACITY":
                rec["operating_bpd"] += float(qty)
            elif product == "IDLE CAPACITY":
                rec["idle_bpd"] += float(qty)
            elif product == "TOTAL OPERABLE CAPACITY":
                rec["operable_bpd"] += float(qty)

    # Count EIA refineries per (state, normalized city) for unambiguous unique-city matching
    eia_city_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    for rec in grouped.values():
        eia_city_counts[(rec["state"], norm_city(rec["site"]))] += 1

    assets: List[Dict[str, Any]] = []
    unmatched: List[Dict[str, Any]] = []
    used_asset_ids: Set[str] = set()

    for (_, _, _), rec in sorted(grouped.items()):
        st = rec["state"]
        site_slug = slugify(rec["site"])
        comp_slug = slugify(rec["company_name"].split()[0])
        base_id = f"us-ref-{st.lower()}-{site_slug}-{comp_slug}"
        asset_id = base_id
        suffix = 2
        while asset_id in used_asset_ids:
            asset_id = f"{base_id}-{suffix}"
            suffix += 1
        used_asset_ids.add(asset_id)

        # Match against EPA GHGRP NAICS 324110 in the exact same state
        eia_city = norm_city(rec["site"])
        eia_corp_toks = norm_tokens(rec["company_name"]) | norm_tokens(rec["corporation"])
        eia_site_toks = norm_tokens(rec["site"], drop_stopwords=False)
        candidates = ghg_by_state.get(st, [])

        # City-matched candidates
        city_matches = [g for g in candidates if norm_city(g.get("city") or "") == eia_city]
        matched_g: Optional[Dict[str, Any]] = None
        match_method = "unmatched"
        match_confidence = "none"
        match_notes = "No unambiguous EPA GHGRP (NAICS 324110) match in same state."

        if city_matches:
            # Prefer company/parent token overlap within exact city
            scored = []
            for g in city_matches:
                g_toks = norm_tokens(g.get("facility_name") or "") | norm_tokens(g.get("parent_company") or "")
                overlap = len(eia_corp_toks & g_toks)
                scored.append((overlap, g))
            scored.sort(key=lambda x: x[0], reverse=True)
            if scored[0][0] > 0 and (len(scored) == 1 or scored[0][0] > scored[1][0]):
                matched_g = scored[0][1]
                match_method = "exact_state_city_company"
                match_confidence = "high"
                match_notes = f"Matched same state+city ({eia_city}) and company token overlap."
            elif len(city_matches) == 1 and eia_city_counts[(st, eia_city)] == 1:
                matched_g = city_matches[0]
                match_method = "unique_state_city"
                match_confidence = "high"
                match_notes = f"Unique refinery in ({st}, {eia_city}) across both EIA-820 and EPA GHGRP."

        if matched_g is None:
            # Fallback 1: exact normalized company name match in same state (handles suburban city names like Toledo vs Oregon, OH)
            eia_comp_norm = re.sub(r"[^A-Z0-9]+", " ", rec["company_name"].upper()).strip()
            exact_comp_hits = [
                g for g in candidates
                if re.sub(r"[^A-Z0-9]+", " ", (g.get("facility_name") or "").upper()).strip() == eia_comp_norm
            ]
            if len(exact_comp_hits) == 1:
                matched_g = exact_comp_hits[0]
                match_method = "exact_state_company_name"
                match_confidence = "high"
                match_notes = f"Exact same-state company/facility name match (EPA city: {matched_g.get('city')})."

        if matched_g is None:
            # Fallback 2: facility name/city shares site tokens + company tokens in same state (e.g. Tulsa East / Tulsa West)
            scored = []
            for g in candidates:
                g_name_toks = norm_tokens(g.get("facility_name") or "", drop_stopwords=False)
                g_city_toks = norm_tokens(g.get("city") or "", drop_stopwords=False)
                g_comp_toks = norm_tokens(g.get("facility_name") or "") | norm_tokens(g.get("parent_company") or "")
                site_overlap = len(eia_site_toks & (g_name_toks | g_city_toks))
                comp_overlap = len(eia_corp_toks & g_comp_toks)
                if site_overlap > 0 and comp_overlap > 0:
                    score = (site_overlap / max(1, len(eia_site_toks))) * 2.0 + (comp_overlap / max(1, len(eia_corp_toks)))
                    scored.append((score, g))
            scored.sort(key=lambda x: x[0], reverse=True)
            if scored and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.25):
                matched_g = scored[0][1]
                match_method = "state_site_and_company_tokens"
                match_confidence = "medium"
                match_notes = f"Same-state match on site tokens + company overlap (EPA city: {matched_g.get('city')})."

        operable = rec["operable_bpd"] if rec["operable_bpd"] > 0 else (rec["operating_bpd"] + rec["idle_bpd"])
        status = "operating" if rec["operating_bpd"] > 0 else ("idle" if rec["idle_bpd"] > 0 else "reported_other")
        btu_slug = match_btugraph_slug(
            [rec["corporation"], rec["company_name"], matched_g.get("parent_company") if matched_g else ""],
            btu_lookup,
        )

        asset = {
            "opa_asset_id": asset_id,
            "asset_class": "refinery",
            "asset_name": f"{rec['company_name']} - {rec['site'].title()} Refinery",
            "state": st,
            "padd": rec["padd"],
            "city_or_site": rec["site"].title(),
            "county": matched_g.get("county") if matched_g else None,
            "county_fips": str(matched_g["county_fips"]) if (matched_g and matched_g.get("county_fips")) else None,
            "latitude": float(matched_g["latitude"]) if (matched_g and matched_g.get("latitude") is not None) else None,
            "longitude": float(matched_g["longitude"]) if (matched_g and matched_g.get("longitude") is not None) else None,
            "status": status,
            "capacity_value": round(operable, 1) if operable > 0 else None,
            "capacity_unit": "barrels_per_calendar_day",
            "operating_company": rec["company_name"],
            "parent_corporation": rec["corporation"],
            "balancing_authority": None,
            "eia_plant_id": None,
            "eia_refining_district": rec["refining_district"],
            "epa_frs_id": str(matched_g["frs_id"]) if (matched_g and matched_g.get("frs_id")) else None,
            "epa_ghgrp_id": str(matched_g["facility_id"]) if (matched_g and matched_g.get("facility_id")) else None,
            "nrc_unit_names": None,
            "btugraph_company_slug": btu_slug,
            "match_method": match_method,
            "match_confidence": match_confidence,
            "match_notes": match_notes,
            "primary_source_agency": "U.S. EIA (Form EIA-820)",
            "primary_source_url": EIA_820_URL,
            "secondary_source_agency": "U.S. EPA (GHGRP / FRS)" if matched_g else None,
            "secondary_source_url": EPA_GHGRP_REF_URL if matched_g else None,
        }
        assets.append(asset)
        if matched_g is None:
            unmatched.append(
                {
                    "opa_asset_id": asset_id,
                    "asset_class": "refinery",
                    "asset_name": asset["asset_name"],
                    "state": st,
                    "missing_registry": "epa_frs_id / epa_ghgrp_id",
                    "reason": match_notes,
                }
            )

    sources = [
        {"name": "EIA-820 Refinery Capacity Report (2026)", "agency": "U.S. EIA", "url": EIA_820_URL, "sha256": sha256_bytes(b820)},
        {"name": "EPA GHGRP Facilities (NAICS 324110, 2023)", "agency": "U.S. EPA", "url": EPA_GHGRP_REF_URL, "sha256": sha256_bytes(bghg)},
    ]
    return assets, unmatched, sources


def fetch_nrc_units(cache_dir: pathlib.Path, refresh: bool) -> Tuple[List[str], str]:
    local_snapshot = pathlib.Path("/Users/karlwaldman/data/snapshots/nrc-reactor-status")
    cache_txt = cache_dir / "nrc_power_reactor_status_365d.txt"
    if not cache_txt.exists() or refresh:
        try:
            raw = fetch_cached(NRC_STATUS_URL, cache_txt, refresh=refresh, use_curl=True)
        except Exception:
            gz_files = sorted(local_snapshot.glob("*.gz"))
            if not gz_files:
                raise
            raw = gzip.decompress(gz_files[-1].read_bytes())
            cache_txt.write_bytes(raw)
    else:
        raw = cache_txt.read_bytes()

    lines = raw.decode("utf-8", errors="ignore").splitlines()
    units = sorted({ln.split("|")[1].strip() for ln in lines[1:] if "|" in ln and ln.split("|")[1].strip()})
    return units, sha256_bytes(raw)


def normalize_nuclear_name(name: str) -> str:
    s = (name or "").upper()
    # Explicit well-known EIA-860 <-> NRC naming conventions
    replacements = [
        ("ARKANSAS NUCLEAR ONE", "ARKANSAS NUCLEAR"),
        ("ARKANSAS NUCLEAR", "ARKANSAS NUCLEAR"),
        ("DONALD C COOK", "D C COOK"),
        ("EDWIN I HATCH", "HATCH"),
        ("JOSEPH M FARLEY", "FARLEY"),
        ("R E GINNA", "GINNA"),
        ("ROBERT EMMETT GINNA", "GINNA"),
        ("H B ROBINSON", "ROBINSON"),
        ("VIRGIL C SUMMER", "SUMMER"),
        ("V C SUMMER", "SUMMER"),
        ("WILLIAM B MCGUIRE", "MCGUIRE"),
        ("JAMES A FITZPATRICK", "FITZPATRICK"),
        ("ENRICO FERMI", "FERMI"),
        ("MONTICELLO NUCLEAR", "MONTICELLO"),
        ("LIMERICK GENERATING", "LIMERICK"),
        ("PEACH BOTTOM ATOMIC", "PEACH BOTTOM"),
        ("NINE MILE POINT NUCLEAR", "NINE MILE POINT"),
        ("CALVERT CLIFFS NUCLEAR", "CALVERT CLIFFS"),
        ("WOLF CREEK GENERATING", "WOLF CREEK"),
        ("SOUTH TEXAS PROJECT", "SOUTH TEXAS"),
        ("COMANCHE PEAK", "COMANCHE PEAK"),
        ("ST LUCIE", "SAINT LUCIE"),
        ("SAINT LUCIE", "SAINT LUCIE"),
        ("LASALLE COUNTY", "LASALLE"),
        ("LA SALLE", "LASALLE"),
        ("CLINTON POWER", "CLINTON"),
        ("DRESDEN GENERATING", "DRESDEN"),
        ("QUAD CITIES GENERATING", "QUAD CITIES"),
        ("BYRON GENERATING", "BYRON"),
        ("BRAIDWOOD GENERATION", "BRAIDWOOD"),
        ("OCONEE", "OCONEE"),
        ("CATAWBA", "CATAWBA"),
        ("SEQUOYAH", "SEQUOYAH"),
        ("WATTS BAR", "WATTS BAR"),
        ("BROWNS FERRY", "BROWNS FERRY"),
        ("TURKEY POINT", "TURKEY POINT"),
        ("POINT BEACH", "POINT BEACH"),
        ("PRAIRIE ISLAND", "PRAIRIE ISLAND"),
        ("PALO VERDE", "PALO VERDE"),
        ("DIABLO CANYON", "DIABLO CANYON"),
        ("COLUMBIA GENERATING", "COLUMBIA GENERATING"),
        ("HOPE CREEK GENERATING", "HOPE CREEK"),
        ("SALEM GENERATING", "SALEM"),
        ("SEABROOK", "SEABROOK"),
        ("MILLSTONE", "MILLSTONE"),
        ("SUSQUEHANNA", "SUSQUEHANNA"),
        ("BEAVER VALLEY", "BEAVER VALLEY"),
        ("DAVIS BESSE", "DAVIS BESSE"),
        ("PERRY", "PERRY"),
        ("CALLAWAY", "CALLAWAY"),
        ("COOPER NUCLEAR", "COOPER"),
        ("GRAND GULF", "GRAND GULF"),
        ("RIVER BEND", "RIVER BEND"),
        ("WATERFORD", "WATERFORD"),
        ("VOGTLE", "VOGTLE"),
        ("SHEARON HARRIS", "HARRIS"),
        ("HARRIS", "HARRIS"),
        ("NORTH ANNA", "NORTH ANNA"),
        ("SURRY", "SURRY"),
        ("BRUNSWICK", "BRUNSWICK"),
        ("PALISADES", "PALISADES"),
    ]
    s_clean = re.sub(r"[^A-Z0-9]+", " ", s).strip()
    for src, dst in replacements:
        if src in s_clean:
            return dst
    # Generic cleanup
    s_clean = re.sub(r"\b(NUCLEAR|POWER|GENERATING|GENERATION|ATOMIC|ENERGY|STATION|PLANT|CENTER|FACILITY|STEAM|ELECTRIC)\b", "", s_clean)
    return re.sub(r"\s+", " ", s_clean).strip()


def build_nuclear(
    cache_dir: pathlib.Path, refresh: bool, btu_lookup: Dict[str, str]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    b860 = fetch_cached(EIA_860M_URL, cache_dir / "eia860m_october_2026.xlsx", refresh=refresh)
    nrc_units, nrc_sha = fetch_nrc_units(cache_dir, refresh=refresh)

    # Index NRC units by (normalized plant stem, trailing unit number if any)
    nrc_index: Dict[Tuple[str, str], str] = {}
    nrc_by_stem: Dict[str, List[str]] = defaultdict(list)
    for u in nrc_units:
        m = re.match(r"^(.*?)(?:\s+(\d+))?$", u.strip())
        stem_raw = m.group(1) if m else u
        unit_num = m.group(2) if (m and m.group(2)) else ""
        stem = normalize_nuclear_name(stem_raw)
        nrc_index[(stem, unit_num)] = u
        nrc_by_stem[stem].append(u)

    wb = openpyxl.load_workbook(io.BytesIO(b860), read_only=True, data_only=True)
    ws = wb["Operating"]
    headers: List[str] = []
    plant_units: Dict[int, List[Dict[str, Any]]] = defaultdict(list)

    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 2:
            headers = [str(c or "").strip() for c in row]
            continue
        if i <= 2 or not row or len(row) < 16:
            continue
        rec = dict(zip(headers, row))
        tech = str(rec.get("Technology") or "")
        if "Nuclear" not in tech:
            continue
        plant_id = int(rec["Plant ID"])
        plant_units[plant_id].append(rec)

    assets: List[Dict[str, Any]] = []
    unit_rows: List[Dict[str, Any]] = []
    unmatched: List[Dict[str, Any]] = []
    frs_cache_file = cache_dir / "epa_frs_eia860_nuclear.json"
    frs_map: Dict[str, Optional[str]] = {}
    if frs_cache_file.exists() and not refresh:
        frs_map = json.loads(frs_cache_file.read_text())

    # Batch-fetch missing exact EIA-860 Plant ID -> EPA FRS Registry ID links concurrently
    missing_pids = [str(pid) for pid in sorted(plant_units.keys()) if str(pid) not in frs_map]
    if missing_pids:
        def _lookup_frs(pid_str: str) -> Tuple[str, Optional[str]]:
            url = EPA_FRS_EIA860_URL_TMPL.format(plant_id=pid_str)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    arr = json.loads(resp.read().decode("utf-8"))
                return pid_str, (str(arr[0]["registry_id"]) if arr and arr[0].get("registry_id") else None)
            except Exception:
                return pid_str, None

        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_lookup_frs, pid_s) for pid_s in missing_pids]
            for fut in as_completed(futs):
                pid_s, rid = fut.result()
                frs_map[pid_s] = rid
        frs_cache_file.write_text(json.dumps(frs_map, indent=2, sort_keys=True) + "\n")

    for plant_id in sorted(plant_units.keys()):
        units = plant_units[plant_id]
        first = units[0]
        plant_name = str(first["Plant Name"]).strip()
        entity_name = str(first["Entity Name"]).strip()
        st = str(first["Plant State"]).strip().upper()
        county = str(first.get("County") or "").strip() or None
        ba = str(first.get("Balancing Authority Code") or "").strip() or None
        lat = float(first["Latitude"]) if first.get("Latitude") is not None else None
        lon = float(first["Longitude"]) if first.get("Longitude") is not None else None

        pid_str = str(plant_id)
        frs_id = frs_map.get(pid_str)
        opa_asset_id = f"us-nuc-eia-{plant_id}"
        stem = normalize_nuclear_name(plant_name)

        matched_nrc_names: List[str] = []
        total_mw = 0.0
        for u in units:
            gen_id = str(u["Generator ID"]).strip()
            gen_digits = re.sub(r"[^0-9]", "", gen_id)
            mw = float(u["Nameplate Capacity (MW)"]) if u.get("Nameplate Capacity (MW)") is not None else 0.0
            net_summer = float(u["Net Summer Capacity (MW)"]) if u.get("Net Summer Capacity (MW)") is not None else None
            op_yr = int(u["Operating Year"]) if u.get("Operating Year") is not None else None
            total_mw += mw

            nrc_match = nrc_index.get((stem, gen_digits))
            nrc_method = "exact_plant_and_unit"
            if nrc_match is None and len(nrc_by_stem.get(stem, [])) == 1 and len(units) == 1:
                nrc_match = nrc_by_stem[stem][0]
                nrc_method = "exact_single_unit_plant"
            elif nrc_match is None:
                nrc_method = "unmatched"
                unmatched.append(
                    {
                        "opa_asset_id": f"{opa_asset_id}-u{slugify(gen_id)}",
                        "asset_class": "nuclear_unit",
                        "asset_name": f"{plant_name} Unit {gen_id}",
                        "state": st,
                        "missing_registry": "nrc_unit_name",
                        "reason": f"Normalized stem '{stem}' + unit '{gen_digits}' not found in NRC 365-day status file.",
                    }
                )
            if nrc_match:
                matched_nrc_names.append(nrc_match)

            unit_rows.append(
                {
                    "opa_asset_id": opa_asset_id,
                    "eia_plant_id": plant_id,
                    "eia_generator_id": gen_id,
                    "plant_name": plant_name,
                    "state": st,
                    "balancing_authority": ba,
                    "nameplate_mw": round(mw, 1),
                    "net_summer_mw": round(net_summer, 1) if net_summer is not None else None,
                    "operating_year": op_yr,
                    "nrc_unit_name": nrc_match,
                    "nrc_match_method": nrc_method,
                    "epa_frs_id": frs_id,
                }
            )

        if frs_id is None:
            unmatched.append(
                {
                    "opa_asset_id": opa_asset_id,
                    "asset_class": "nuclear_plant",
                    "asset_name": plant_name,
                    "state": st,
                    "missing_registry": "epa_frs_id",
                    "reason": f"EPA FRS returned no EIA-860 record for Plant ID {plant_id}.",
                }
            )

        btu_slug = match_btugraph_slug([entity_name], btu_lookup)
        assets.append(
            {
                "opa_asset_id": opa_asset_id,
                "asset_class": "nuclear_plant",
                "asset_name": plant_name,
                "state": st,
                "padd": STATE_TO_PADD.get(st),
                "city_or_site": county,
                "county": county,
                "county_fips": None,
                "latitude": lat,
                "longitude": lon,
                "status": "operating",
                "capacity_value": round(total_mw, 1),
                "capacity_unit": "nameplate_mw",
                "operating_company": entity_name,
                "parent_corporation": entity_name,
                "balancing_authority": ba,
                "eia_plant_id": str(plant_id),
                "eia_refining_district": None,
                "epa_frs_id": frs_id,
                "epa_ghgrp_id": None,
                "nrc_unit_names": "; ".join(sorted(matched_nrc_names)) if matched_nrc_names else None,
                "btugraph_company_slug": btu_slug,
                "match_method": "exact_federal_id" if frs_id else "unmatched_epa_frs",
                "match_confidence": "high" if frs_id else "none",
                "match_notes": (
                    f"Exact EIA-860 Plant ID ({plant_id}) -> EPA FRS lookup; "
                    f"{len(matched_nrc_names)}/{len(units)} units matched to NRC status feed."
                ),
                "primary_source_agency": "U.S. EIA (Form EIA-860M)",
                "primary_source_url": EIA_860M_URL,
                "secondary_source_agency": "U.S. EPA (FRS) & U.S. NRC",
                "secondary_source_url": NRC_STATUS_URL,
            }
        )

    frs_cache_file.write_text(json.dumps(frs_map, indent=2, sort_keys=True) + "\n")
    sources = [
        {"name": "EIA-860M Monthly Electric Generator Inventory (Oct 2026)", "agency": "U.S. EIA", "url": EIA_860M_URL, "sha256": sha256_bytes(b860)},
        {"name": "NRC Daily Power Reactor Status Report (365-day)", "agency": "U.S. NRC", "url": NRC_STATUS_URL, "sha256": nrc_sha},
        {"name": "EPA FRS Program Facility API (EIA-860)", "agency": "U.S. EPA", "url": "https://data.epa.gov/efservice/FRS_PROGRAM_FACILITY/PGM_SYS_ACRNM/EIA-860", "sha256": sha256_file(frs_cache_file)},
    ]
    return assets, unit_rows, unmatched, sources


def clean_lng_project_name(raw_name: str) -> str:
    # Strip EIA trailing footnote letters like "Cameron LNG Train 4A" -> "Cameron LNG Train 4" or "Gulf LNGE" -> "Gulf LNG"
    s = raw_name.strip()
    s = re.sub(r"(LNG)[A-Z]$", r"\1", s)
    s = re.sub(r"(Train\s+\d+)[A-Z]$", r"\1", s)
    return s.strip()


def canonical_lng_terminal(project_name: str) -> str:
    """Group multi-phase / stage expansion entries onto their physical terminal."""
    p = clean_lng_project_name(project_name)
    for prefix in (
        "Sabine Pass", "Cove Point", "Elba Island", "Cameron", "Freeport",
        "Corpus Christi", "Calcasieu Pass", "Plaquemines LNG", "Golden Pass",
        "Port Arthur LNG", "Rio Grande LNG", "Woodside Louisiana LNG",
        "Venture Global CP2", "Commonwealth LNG", "Delfin FLNG",
        "Lake Charles LNG", "Texas LNG", "Gulf LNG", "Alaska LNG",
    ):
        if p.lower().startswith(prefix.lower()):
            return prefix
    return p


def build_lng(
    cache_dir: pathlib.Path, refresh: bool, btu_lookup: Dict[str, str]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    blng = fetch_cached(EIA_LNG_URL, cache_dir / "eia_us_liquefaction_2026_q3.xlsx", refresh=refresh)
    wb = openpyxl.load_workbook(io.BytesIO(blng), read_only=True, data_only=True)

    train_rows: List[Dict[str, Any]] = []
    by_terminal: Dict[Tuple[str, str], Dict[str, Any]] = {}

    for sheet_name, category in (("Existing & Under Construction", "existing_or_under_construction"), ("Approved", "approved_not_under_construction")):
        ws = wb[sheet_name]
        is_approved = (sheet_name == "Approved")
        start_row = 4 if is_approved else 3
        for i, r in enumerate(ws.iter_rows(values_only=True)):
            if i < start_row or not r or not r[0]:
                continue
            raw_proj = str(r[0]).strip()
            if is_approved:
                # Approved sheet columns: [0]=Project name, [1]=Operator, [2]=Cap/train Bcf/d, [3]=Mtpa,
                # [4]=Num trains, [5]=Total Bcf/d, [6]=Total Mtpa, [7]=Status, [8]=Location (state)
                baseload_bcfd = r[5] if len(r) > 5 and isinstance(r[5], (int, float)) else (r[2] if len(r) > 2 and isinstance(r[2], (int, float)) else None)
                mtpa_raw = r[6] if len(r) > 6 else None
                baseload_mtpa = float(str(mtpa_raw).replace("^", "").strip()) if (mtpa_raw is not None and re.match(r"^\d+(\.\d+)?\^?$", str(mtpa_raw).strip())) else None
                peak_bcfd = None
                peak_mtpa = None
                st_raw = str(r[8] or "").strip().upper() if len(r) > 8 else ""
                train_label = f"{r[4]} trains (proposed)" if (len(r) > 4 and r[4]) else "Proposed"
                operator_hint = str(r[1] or "").strip() if len(r) > 1 else None
                status = str(r[7] or "").strip() if len(r) > 7 else ""
                in_service = None
                comm_start = None
            else:
                # Existing & Under Construction columns: [0]=Project, [1]=Train, [2]=Baseload Bcf/d, [3]=Baseload Mtpa,
                # [4]=Peak Bcf/d, [5]=Peak Mtpa, [7]=Status, [8]=In-service, [9]=Commercial start, [10]=State
                baseload_bcfd = r[2] if len(r) > 2 and isinstance(r[2], (int, float)) else None
                baseload_mtpa = r[3] if len(r) > 3 and isinstance(r[3], (int, float)) else None
                peak_bcfd = r[4] if len(r) > 4 and isinstance(r[4], (int, float)) else None
                peak_mtpa = r[5] if len(r) > 5 and isinstance(r[5], (int, float)) else None
                st_raw = str(r[10] or "").strip().upper() if len(r) > 10 else ""
                train_label = str(r[1] or "").strip()
                operator_hint = None
                status = str(r[7] or "").strip() if len(r) > 7 else ""
                in_service = r[8].date().isoformat() if (len(r) > 8 and isinstance(r[8], dt.datetime)) else (str(r[8]).strip() if len(r) > 8 and r[8] else None)
                comm_start = r[9].date().isoformat() if (len(r) > 9 and isinstance(r[9], dt.datetime)) else (str(r[9]).strip() if len(r) > 9 and r[9] else None)

            if baseload_bcfd is None and peak_bcfd is None:
                continue
            st_match = re.search(r"\b([A-Z]{2})\b", st_raw)
            st = st_match.group(1) if st_match else "US"

            proj_clean = clean_lng_project_name(raw_proj)
            terminal = canonical_lng_terminal(proj_clean)
            opa_asset_id = f"us-lng-{st.lower()}-{slugify(terminal)}"

            train_rows.append(
                {
                    "opa_asset_id": opa_asset_id,
                    "terminal_name": terminal,
                    "eia_project_name": proj_clean,
                    "train": train_label,
                    "state": st,
                    "eia_sheet_category": category,
                    "project_status": status,
                    "baseload_bcfd": round(float(baseload_bcfd), 3) if baseload_bcfd is not None else None,
                    "baseload_mtpa": round(float(baseload_mtpa), 3) if baseload_mtpa is not None else None,
                    "peak_bcfd": round(float(peak_bcfd), 3) if peak_bcfd is not None else None,
                    "peak_mtpa": round(float(peak_mtpa), 3) if peak_mtpa is not None else None,
                    "in_service_date": in_service,
                    "commercial_start_date": comm_start,
                }
            )

            agg = by_terminal.setdefault(
                (st, terminal),
                {
                    "opa_asset_id": opa_asset_id,
                    "terminal": terminal,
                    "state": st,
                    "baseload_bcfd": 0.0,
                    "peak_bcfd": 0.0,
                    "statuses": set(),
                    "train_count": 0,
                    "operator_hint": operator_hint,
                },
            )
            if operator_hint and not agg.get("operator_hint"):
                agg["operator_hint"] = operator_hint
            if baseload_bcfd is not None:
                agg["baseload_bcfd"] += float(baseload_bcfd)
            if peak_bcfd is not None:
                agg["peak_bcfd"] += float(peak_bcfd)
            if status:
                agg["statuses"].add(status)
            agg["train_count"] += 1

    # Query EPA GHGRP LNG facilities per state present in our LNG list
    lng_states = sorted({st for st, _ in by_terminal.keys() if len(st) == 2 and st != "US"})
    ghg_lng_by_state: Dict[str, List[Dict[str, Any]]] = {}
    for st in lng_states:
        url = EPA_GHGRP_LNG_URL_TMPL.format(state=st)
        try:
            b = fetch_cached(url, cache_dir / f"epa_ghgrp_lng_{st}_2023.json", refresh=refresh)
            ghg_lng_by_state[st] = json.loads(b.decode("utf-8"))
        except Exception:
            ghg_lng_by_state[st] = []

    assets: List[Dict[str, Any]] = []
    unmatched: List[Dict[str, Any]] = []

    for (st, terminal), agg in sorted(by_terminal.items()):
        term_toks = norm_tokens(terminal, drop_stopwords=True)
        matched_g: Optional[Dict[str, Any]] = None
        match_method = "unmatched"
        match_confidence = "none"
        match_notes = "No matching EPA GHGRP 2023 LNG facility found in same state (expected for pre-construction/offshore projects)."

        scored = []
        for g in ghg_lng_by_state.get(st, []):
            g_toks = norm_tokens(g.get("facility_name") or "", drop_stopwords=True)
            overlap = len(term_toks & g_toks)
            if overlap > 0:
                # Prefer liquefaction / terminal over unrelated pipelines
                bonus = 0.5 if any(k in (g.get("facility_name") or "").upper() for k in ("LIQUEFACTION", "TERMINAL", "EXPORT", "LNG")) else 0.0
                scored.append((overlap + bonus, g))
        scored.sort(key=lambda x: x[0], reverse=True)
        if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            matched_g = scored[0][1]
            match_method = "exact_state_lng_name_tokens"
            match_confidence = "high"
            match_notes = f"Matched EPA GHGRP LNG facility '{matched_g.get('facility_name')}' in {st}."

        statuses = sorted(agg["statuses"])
        if any("commercial" in s.lower() or "operating" in s.lower() for s in statuses):
            summary_status = "operating"
        elif any("construction" in s.lower() or "commissioning" in s.lower() for s in statuses):
            summary_status = "under_construction"
        else:
            summary_status = "approved"

        parent = matched_g.get("parent_company") if matched_g else agg.get("operator_hint")
        btu_slug = match_btugraph_slug([terminal, parent or "", agg.get("operator_hint") or ""], btu_lookup)

        assets.append(
            {
                "opa_asset_id": agg["opa_asset_id"],
                "asset_class": "lng_terminal",
                "asset_name": terminal if "LNG" in terminal.upper() else f"{terminal} LNG Terminal",
                "state": st,
                "padd": STATE_TO_PADD.get(st),
                "city_or_site": matched_g.get("city").title() if (matched_g and matched_g.get("city")) else None,
                "county": matched_g.get("county") if matched_g else None,
                "county_fips": str(matched_g["county_fips"]) if (matched_g and matched_g.get("county_fips")) else None,
                "latitude": float(matched_g["latitude"]) if (matched_g and matched_g.get("latitude") is not None) else None,
                "longitude": float(matched_g["longitude"]) if (matched_g and matched_g.get("longitude") is not None) else None,
                "status": summary_status,
                "capacity_value": round(agg["baseload_bcfd"], 2) if agg["baseload_bcfd"] > 0 else None,
                "capacity_unit": "baseload_bcfd",
                "operating_company": (matched_g.get("facility_name") if matched_g else None) or agg.get("operator_hint"),
                "parent_corporation": parent,
                "balancing_authority": None,
                "eia_plant_id": None,
                "eia_refining_district": None,
                "epa_frs_id": str(matched_g["frs_id"]) if (matched_g and matched_g.get("frs_id")) else None,
                "epa_ghgrp_id": str(matched_g["facility_id"]) if (matched_g and matched_g.get("facility_id")) else None,
                "nrc_unit_names": None,
                "btugraph_company_slug": btu_slug,
                "match_method": match_method,
                "match_confidence": match_confidence,
                "match_notes": match_notes,
                "primary_source_agency": "U.S. EIA (U.S. Liquefaction Capacity 2026 Q3)",
                "primary_source_url": EIA_LNG_URL,
                "secondary_source_agency": "U.S. EPA (GHGRP / FRS)" if matched_g else None,
                "secondary_source_url": EPA_GHGRP_LNG_URL_TMPL.format(state=st) if matched_g else None,
            }
        )
        if matched_g is None:
            unmatched.append(
                {
                    "opa_asset_id": agg["opa_asset_id"],
                    "asset_class": "lng_terminal",
                    "asset_name": terminal,
                    "state": st,
                    "missing_registry": "epa_frs_id / epa_ghgrp_id",
                    "reason": match_notes,
                }
            )

    sources = [
        {"name": "EIA U.S. Liquefaction Capacity (2026 Q3)", "agency": "U.S. EIA", "url": EIA_LNG_URL, "sha256": sha256_bytes(blng)},
    ]
    return assets, train_rows, unmatched, sources


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(math.sqrt(a))


def build_noaa_coops_stations(cache_dir: pathlib.Path, refresh: bool) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    raw = fetch_cached(NOAA_COOPS_URL, cache_dir / "noaa_coops_waterlevels.json", refresh=refresh)
    data = json.loads(raw.decode("utf-8"))
    rows: List[Dict[str, Any]] = []
    for st in data.get("stations", []):
        sid = str(st.get("id") or "").strip()
        lat = st.get("lat")
        lng = st.get("lng")
        if not sid or lat is None or lng is None:
            continue
        state = str(st.get("state") or "").strip().upper() or None
        rows.append(
            {
                "noaa_station_id": sid,
                "station_name": str(st.get("name") or "").strip(),
                "state": state,
                "padd": STATE_TO_PADD.get(state) if state else None,
                "latitude": float(lat),
                "longitude": float(lng),
                "tide_type": str(st.get("tideType") or "").strip() or None,
                "time_zone_corr": st.get("timezonecorr"),
                "source_agency": "U.S. NOAA (CO-OPS)",
                "source_url": NOAA_COOPS_URL,
            }
        )
    sources = [
        {"name": "NOAA CO-OPS Water-Level Stations Directory", "agency": "U.S. NOAA", "url": NOAA_COOPS_URL, "sha256": sha256_bytes(raw)},
    ]
    return rows, sources


def attach_nearest_noaa_station(assets: List[Dict[str, Any]], noaa_stations: List[Dict[str, Any]]) -> None:
    for a in assets:
        lat, lon = a.get("latitude"), a.get("longitude")
        if lat is None or lon is None:
            a["nearest_noaa_station_id"] = None
            a["nearest_noaa_station_name"] = None
            a["nearest_noaa_distance_km"] = None
            continue
        best_dist = float("inf")
        best_st: Optional[Dict[str, Any]] = None
        for st in noaa_stations:
            d = haversine_km(float(lat), float(lon), st["latitude"], st["longitude"])
            if d < best_dist:
                best_dist = d
                best_st = st
        if best_st is not None and best_dist <= NOAA_COASTAL_THRESHOLD_KM:
            a["nearest_noaa_station_id"] = best_st["noaa_station_id"]
            a["nearest_noaa_station_name"] = best_st["station_name"]
            a["nearest_noaa_distance_km"] = round(best_dist, 2)
        else:
            a["nearest_noaa_station_id"] = None
            a["nearest_noaa_station_name"] = None
            a["nearest_noaa_distance_km"] = None


def build_usace_locks(cache_dir: pathlib.Path, refresh: bool) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    raw = fetch_cached(USACE_LOCKS_URL, cache_dir / "usace_ntad_locks.json", refresh=refresh)
    data = json.loads(raw.decode("utf-8"))
    rows: List[Dict[str, Any]] = []
    used_ids: Set[str] = set()
    for feat in data.get("features", []):
        attr = feat.get("attributes") or {}
        geom = feat.get("geometry") or {}
        river_cd = str(attr.get("RIVERCD") or "").strip().upper()
        lock_cd = str(attr.get("LOCKCD") or "").strip().upper()
        ndc_code = str(attr.get("NDCCODE") or "").strip() or None
        name = str(attr.get("PMSNAME") or attr.get("NAVSTR") or "").strip()
        if not name and not ndc_code:
            continue
        st = str(attr.get("STATE") or "").strip().upper() or None
        base_id = f"us-lock-{river_cd.lower()}-{lock_cd.lower()}" if (river_cd and lock_cd) else f"us-lock-{slugify(ndc_code or name)}"
        lock_id = base_id
        n = 2
        while lock_id in used_ids:
            lock_id = f"{base_id}-{n}"
            n += 1
        used_ids.add(lock_id)
        rows.append(
            {
                "opa_lock_id": lock_id,
                "usace_ndc_code": ndc_code,
                "usace_river_code": river_cd or None,
                "usace_lock_code": lock_cd or None,
                "lock_name": name.title() if name else None,
                "river_name": str(attr.get("RIVER") or "").strip().title() or None,
                "river_mile": float(attr["RIVERMI"]) if attr.get("RIVERMI") is not None else None,
                "state": st,
                "padd": STATE_TO_PADD.get(st) if st else None,
                "county": str(attr.get("COUNTY1") or "").strip().title() or None,
                "town": str(attr.get("TOWN") or "").strip().title() or None,
                "usace_district": str(attr.get("DISTRICT") or "").strip() or None,
                "usace_division": str(attr.get("DIVISION") or "").strip() or None,
                "chamber_length_ft": float(attr["LENGTH"]) if attr.get("LENGTH") is not None else None,
                "chamber_width_ft": float(attr["WIDTH"]) if attr.get("WIDTH") is not None else None,
                "year_opened": int(attr["YEAROPEN"]) if (attr.get("YEAROPEN") is not None and str(attr.get("YEAROPEN")).isdigit() and int(attr["YEAROPEN"]) > 1700) else None,
                "status_code": str(attr.get("STATUS") or "").strip() or None,
                "latitude": round(float(geom["y"]), 6) if geom.get("y") is not None else None,
                "longitude": round(float(geom["x"]), 6) if geom.get("x") is not None else None,
                "source_agency": "U.S. Army Corps of Engineers (USACE / NTAD)",
                "source_url": USACE_LOCKS_URL,
            }
        )
    sources = [
        {"name": "USACE Official Navigation Locks Geospatial Registry", "agency": "U.S. Army Corps of Engineers", "url": USACE_LOCKS_URL, "sha256": sha256_bytes(raw)},
    ]
    return rows, sources


def build_eia_interstate_pipelines(
    cache_dir: pathlib.Path, refresh: bool, btu_lookup: Dict[str, str]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    raw = fetch_cached(EIA_PIPELINES_URL, cache_dir / "eia_state_to_state_capacity.xlsx", refresh=refresh)
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    ws = wb["Pipeline State2State Capacity"]
    all_rows = list(ws.iter_rows(values_only=True))

    # Determine latest year dynamically
    years = [int(r[0]) for r in all_rows[2:] if r and isinstance(r[0], (int, float))]
    latest_year = max(years)

    crossings: List[Dict[str, Any]] = []
    by_pipe: Dict[str, Dict[str, Any]] = {}

    for r in all_rows[2:]:
        if not r or not isinstance(r[0], (int, float)) or int(r[0]) != latest_year:
            continue
        pipe = str(r[1] or "").strip()
        if not pipe:
            continue
        reg_from = str(r[2] or "").strip() or None
        reg_to = str(r[3] or "").strip() or None
        st_from_raw = str(r[4] or "").strip()
        cnty_from = str(r[5] or "").strip() or None
        st_to_raw = str(r[6] or "").strip()
        cnty_to = str(r[7] or "").strip() or None
        cap = float(r[8]) if isinstance(r[8], (int, float)) else 0.0
        if cap <= 0:
            continue
        st_from = STATE_NAME_TO_ABBR.get(st_from_raw.upper(), st_from_raw)
        st_to = STATE_NAME_TO_ABBR.get(st_to_raw.upper(), st_to_raw)
        opa_pipe_id = f"us-pipe-{slugify(pipe)}"

        crossings.append(
            {
                "opa_pipeline_id": opa_pipe_id,
                "eia_pipeline_name": pipe,
                "year": latest_year,
                "region_from": reg_from,
                "region_to": reg_to,
                "state_from": st_from,
                "county_from": cnty_from,
                "state_to": st_to,
                "county_to": cnty_to,
                "capacity_mmcfd": round(cap, 1),
            }
        )

        agg = by_pipe.setdefault(
            opa_pipe_id,
            {
                "opa_pipeline_id": opa_pipe_id,
                "eia_pipeline_name": pipe,
                "latest_year": latest_year,
                "states": set(),
                "regions": set(),
                "crossings_count": 0,
                "total_border_capacity_mmcfd": 0.0,
            },
        )
        if st_from:
            agg["states"].add(st_from)
        if st_to:
            agg["states"].add(st_to)
        if reg_from and reg_from != "Intra-regional":
            agg["regions"].add(reg_from)
        if reg_to and reg_to != "Intra-regional":
            agg["regions"].add(reg_to)
        agg["crossings_count"] += 1
        agg["total_border_capacity_mmcfd"] += cap

    pipelines: List[Dict[str, Any]] = []
    for pid, agg in sorted(by_pipe.items()):
        states_sorted = sorted(agg["states"])
        regions_sorted = sorted(agg["regions"])
        btu_slug = match_btugraph_slug([agg["eia_pipeline_name"]], btu_lookup)
        pipelines.append(
            {
                "opa_pipeline_id": pid,
                "eia_pipeline_name": agg["eia_pipeline_name"],
                "latest_year": agg["latest_year"],
                "state_count": len(states_sorted),
                "states_served": "; ".join(states_sorted),
                "border_crossings_count": agg["crossings_count"],
                "total_border_capacity_mmcfd": round(agg["total_border_capacity_mmcfd"], 1),
                "regions_connected": "; ".join(regions_sorted) if regions_sorted else None,
                "btugraph_company_slug": btu_slug,
                "source_agency": "U.S. EIA (State-to-State Natural Gas Pipeline Capacity)",
                "source_url": EIA_PIPELINES_URL,
            }
        )

    sources = [
        {"name": f"EIA State-to-State Natural Gas Pipeline Capacity ({latest_year})", "agency": "U.S. EIA", "url": EIA_PIPELINES_URL, "sha256": sha256_bytes(raw)},
    ]
    return pipelines, crossings, sources


def main() -> int:
    parser = argparse.ArgumentParser(description="Build U.S. Energy Infrastructure Entity Crosswalk v1.1.")
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parents[1])
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    root = args.root
    cache_dir = root / ".cache" / "federal"
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    btu_lookup, btu_sha = load_btugraph_companies(cache_dir, refresh=args.refresh)
    ref_assets, ref_unmatched, ref_sources = build_refineries(cache_dir, refresh=args.refresh, btu_lookup=btu_lookup)
    nuc_assets, nuc_units, nuc_unmatched, nuc_sources = build_nuclear(cache_dir, refresh=args.refresh, btu_lookup=btu_lookup)
    lng_assets, lng_trains, lng_unmatched, lng_sources = build_lng(cache_dir, refresh=args.refresh, btu_lookup=btu_lookup)
    noaa_stations, noaa_sources = build_noaa_coops_stations(cache_dir, refresh=args.refresh)
    usace_locks, usace_sources = build_usace_locks(cache_dir, refresh=args.refresh)
    eia_pipes, eia_crossings, pipe_sources = build_eia_interstate_pipelines(cache_dir, refresh=args.refresh, btu_lookup=btu_lookup)

    all_assets = ref_assets + nuc_assets + lng_assets
    attach_nearest_noaa_station(all_assets, noaa_stations)
    all_unmatched = ref_unmatched + nuc_unmatched + lng_unmatched

    assets_df = pd.DataFrame(all_assets).sort_values(["asset_class", "state", "opa_asset_id"]).reset_index(drop=True)
    nuc_units_df = pd.DataFrame(nuc_units).sort_values(["eia_plant_id", "eia_generator_id"]).reset_index(drop=True)
    lng_trains_df = pd.DataFrame(lng_trains).sort_values(["state", "terminal_name", "eia_project_name", "train"]).reset_index(drop=True)
    noaa_df = pd.DataFrame(noaa_stations).sort_values(["state", "noaa_station_id"]).reset_index(drop=True)
    locks_df = pd.DataFrame(usace_locks).sort_values(["state", "river_name", "opa_lock_id"]).reset_index(drop=True)
    pipes_df = pd.DataFrame(eia_pipes).sort_values(["total_border_capacity_mmcfd", "opa_pipeline_id"], ascending=[False, True]).reset_index(drop=True)
    crossings_df = pd.DataFrame(eia_crossings).sort_values(["eia_pipeline_name", "state_from", "state_to"]).reset_index(drop=True)
    unmatched_df = pd.DataFrame(all_unmatched).sort_values(["asset_class", "state", "opa_asset_id"]).reset_index(drop=True)

    outputs: List[Tuple[str, pd.DataFrame]] = [
        ("energy_assets_v1", assets_df),
        ("nuclear_units_v1", nuc_units_df),
        ("lng_trains_v1", lng_trains_df),
        ("noaa_coops_stations_v1", noaa_df),
        ("usace_navigation_locks_v1", locks_df),
        ("eia_interstate_gas_pipelines_v1", pipes_df),
        ("eia_pipeline_state_crossings_v1", crossings_df),
    ]
    artifact_files: List[pathlib.Path] = []
    for stem, df in outputs:
        pq = data_dir / f"{stem}.parquet"
        cs = data_dir / f"{stem}.csv"
        df.to_parquet(pq, index=False, compression="snappy")
        df.to_csv(cs, index=False)
        artifact_files.extend([pq, cs])

    unmatched_csv = data_dir / "unmatched_review_queue.csv"
    unmatched_df.to_csv(unmatched_csv, index=False)
    artifact_files.append(unmatched_csv)

    # Compute match coverage scorecard
    scorecard = {}
    for cls, grp in assets_df.groupby("asset_class"):
        total = int(len(grp))
        with_frs = int(grp["epa_frs_id"].notna().sum())
        with_geo = int((grp["latitude"].notna() & grp["longitude"].notna()).sum())
        with_noaa = int(grp["nearest_noaa_station_id"].notna().sum())
        with_btu = int(grp["btugraph_company_slug"].notna().sum())
        scorecard[cls] = {
            "total_facilities": total,
            "matched_epa_frs": with_frs,
            "epa_frs_match_pct": round(with_frs / total * 100.0, 1) if total else 0.0,
            "with_coordinates": with_geo,
            "linked_noaa_coastal_station_50km": with_noaa,
            "matched_btugraph_company": with_btu,
        }
    scorecard["nuclear_units"] = {
        "total_units": int(len(nuc_units_df)),
        "matched_nrc_unit_name": int(nuc_units_df["nrc_unit_name"].notna().sum()),
        "nrc_match_pct": round(nuc_units_df["nrc_unit_name"].notna().sum() / len(nuc_units_df) * 100.0, 1) if len(nuc_units_df) else 0.0,
    }
    scorecard["lng_trains"] = {
        "total_trains_or_phases": int(len(lng_trains_df)),
    }
    scorecard["noaa_coops_stations"] = {
        "total_stations": int(len(noaa_df)),
        "coastal_facilities_linked_within_50km": int(assets_df["nearest_noaa_station_id"].notna().sum()),
    }
    scorecard["usace_navigation_locks"] = {
        "total_locks": int(len(locks_df)),
        "with_coordinates": int((locks_df["latitude"].notna() & locks_df["longitude"].notna()).sum()),
    }
    scorecard["eia_interstate_gas_pipelines"] = {
        "total_active_pipelines": int(len(pipes_df)),
        "total_state_border_crossings": int(len(crossings_df)),
        "latest_year": int(pipes_df["latest_year"].max()) if len(pipes_df) else None,
        "matched_btugraph_company": int(pipes_df["btugraph_company_slug"].notna().sum()),
    }

    sources = ref_sources + nuc_sources + lng_sources + noaa_sources + usace_sources + pipe_sources + [
        {"name": "BTU Graph Companies Directory", "agency": "OilPriceAPI / BTU Graph (CC-BY-4.0)", "url": BTUGRAPH_COMPANIES_URL, "sha256": btu_sha}
    ]
    src_path = data_dir / "source_manifest.json"
    src_path.write_text(json.dumps({"schema_version": SCHEMA_VERSION, "sources": sources}, indent=2) + "\n")
    artifact_files.append(src_path)

    metadata = {
        "dataset": "Canonical U.S. Energy Infrastructure Entity Crosswalk (v1.1)",
        "schema_version": SCHEMA_VERSION,
        "built_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_facilities": int(len(assets_df)),
        "total_usace_locks": int(len(locks_df)),
        "total_eia_interstate_pipelines": int(len(pipes_df)),
        "total_noaa_coops_stations": int(len(noaa_df)),
        "unmatched_review_queue_rows": int(len(unmatched_df)),
        "coverage_scorecard": scorecard,
        "source_rights_notice": (
            "Underlying federal registries (EIA-820, EIA-860M, EIA Liquefaction Capacity, EIA State-to-State Pipeline Capacity, "
            "EPA FRS, EPA GHGRP, NRC, USACE Navigation Locks, NOAA CO-OPS) are U.S. government works (public domain at the "
            "source under 17 U.S.C. 105). OilPriceAPI grants no rights in upstream agency data. OilPriceAPI's crosswalk schema, "
            "linkage classifications, documentation, and reference scripts are released under CC-BY-4.0 and MIT."
        ),
    }
    meta_path = data_dir / "metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2) + "\n")
    artifact_files.append(meta_path)

    sums = [f"{sha256_file(p)}  {p.relative_to(root).as_posix()}" for p in sorted(artifact_files, key=lambda x: x.relative_to(root).as_posix())]
    (root / "SHA256SUMS").write_text("\n".join(sums) + "\n")

    print(json.dumps(metadata, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
