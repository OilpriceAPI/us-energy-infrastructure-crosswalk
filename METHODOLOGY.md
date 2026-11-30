# Canonical U.S. Energy Infrastructure Entity Crosswalk — Methodology (v1.1)

**Version:** `1.1.0` (built `2026-11-29`; Zenodo Concept DOI [`10.5281/zenodo.24665046`](https://doi.org/10.5281/zenodo.24665046))  
**Publisher:** OilPriceAPI Research ([oilpriceapi.com](https://www.oilpriceapi.com))  
**Feedback:** Open to peer review, mismatch corrections, and registry expansion requests — see [CONTRIBUTING.md](CONTRIBUTING.md).  
**License:** Methodology, schema, and linkage classifications `CC-BY-4.0`; reference code `MIT`; underlying federal registries are U.S. federal government works (public domain at the source under 17 U.S.C. § 105; see [NOTICE.md](NOTICE.md)).

---

## 1. Problem Statement

Empirical energy research, emissions accounting, grid-reliability modeling, and AI-agent workflows routinely stall on two structural friction points across U.S. federal energy datasets:

1. **Federal URL and schema drift:** Operable refinery capacities (`EIA-820`), electric generator inventories (`EIA-860M`), LNG liquefaction train tables (`EIA`), nuclear daily operating statuses (`NRC`), and facility emissions/coordinates (`EPA FRS` / `EPA GHGRP`) live across six separate `.gov` portals with incompatible file formats (`.xlsx`, pipe-delimited `.txt`, REST JSON) and shifting column layouts.
2. **Disjoint federal primary keys:** No two federal agencies share a universal asset identifier across fuels. Linking an EIA-820 refinery (`SITE` + `COMPANY_NAME`) to its EPA FRS Registry ID and GHGRP Facility ID, or linking an EIA-860M nuclear unit (`Plant ID` + `Generator ID`) to its NRC Daily Power Reactor Status unit name, requires explicit disambiguation rules — and naive joins silently introduce double-counts or false matches.

This dataset establishes a **single, versioned, provenance-tracked entity spine (`opa_asset_id`)** across **`205` foundational U.S. physical energy facilities** (`130` refineries, `56` operating nuclear plants / `96` units, `19` LNG export liquefaction terminals / `47` trains or phases), ready to join with longitudinal operational measurements and market-data pipelines.

---

## 2. Authoritative Federal Inputs

Every raw upstream file downloaded during build is hashed (`SHA-256`) and recorded in [`data/source_manifest.json`](data/source_manifest.json):

| Asset Class | Primary Federal Registry | Secondary Federal Registries | Non-Federal Cross-Link |
| --- | --- | --- | --- |
| **Petroleum Refineries (`130`)** | U.S. EIA Form **EIA-820** (`refcap26.xlsx`, 2026 Refinery Capacity Report) | U.S. EPA **GHGRP** (`PUB_DIM_FACILITY`, `NAICS 324110`, Year `2023`) & **EPA FRS** (`frs_id`) | [BTU Graph](https://btugraph.com/data/) (`btugraph_company_slug`, `CC-BY-4.0`) |
| **Commercial Nuclear Plants (`56` plants / `96` units)** | U.S. EIA Form **EIA-860M** (`october_generator2026.xlsx`, `Operating` sheet) | U.S. EPA **FRS** (`FRS_PROGRAM_FACILITY/PGM_SYS_ACRNM/EIA-860`) & U.S. **NRC** Daily Power Reactor Status (`365-day` flat file) | BTU Graph (`btugraph_company_slug`) |
| **LNG Export Liquefaction Terminals (`19` terminals / `47` trains)** | U.S. EIA **U.S. Liquefaction Capacity** (`2026 Q3`, released `2026-10-01`; `Existing & Under Construction` + `Approved` tabs) | U.S. EPA **GHGRP** (`PUB_DIM_FACILITY`, Year `2023`, same-state LNG facilities) & **EPA FRS** (`frs_id`) | BTU Graph (`btugraph_company_slug`) |

---

## 3. Canonical Primary Key (`opa_asset_id`)

Each facility receives a deterministic, URL-safe canonical identifier designed to remain stable across future editions and serve as a foreign key for child tables (`nuclear_units_v1`, `lng_trains_v1`) and downstream operational event streams:

- **Nuclear plants:** `us-nuc-eia-{eia_plant_id}` (anchored directly to the immutable EIA-860 Plant ID, e.g., `us-nuc-eia-46` for Browns Ferry).
- **Refineries:** `us-ref-{state}-{site_slug}-{company_prefix}` (e.g., `us-ref-tx-port-arthur-motiva`), deduplicated deterministically if two operators share a site and prefix.
- **LNG terminals:** `us-lng-{state}-{terminal_slug}` (e.g., `us-lng-la-sabine-pass`), collapsing multi-phase/stage expansions (e.g., `Plaquemines LNG Phase 1` + `Phase 2`, `Corpus Christi` + `Stage 3` + `Midscale`) onto their physical terminal while preserving full train/phase granularity in `lng_trains_v1`.

---

## 4. Matching Rules and Provenance Taxonomy

**Core invariant: never guess silently.** Every cross-registry link records `match_method`, `match_confidence` (`high`, `medium`, or `none`), and human-readable `match_notes`. Every facility whose secondary federal ID cannot be established unambiguously is left `null` and listed in [`data/unmatched_review_queue.csv`](data/unmatched_review_queue.csv) for transparent community review.

### 4.1 Petroleum Refineries (`EIA-820` ↔ `EPA GHGRP` / `EPA FRS`)

1. **Subpart MM Deduplication (Key Methodological Finding):**  
   A naive query of EPA GHGRP `NAICS 324110` returns **179 rows** for ~130 U.S. refineries because EPA assigns *separate* GHGRP Facility IDs to **Subpart MM** (Petroleum Product Suppliers / Import-Export reporting) alongside **Subpart Y** (physical petroleum refineries) — often on the exact same `frs_id` (e.g., Chevron El Segundo, Chevron Richmond, Chevron Pascagoula, United Refining Warren, American Refining Bradford). Filtering out pure Subpart MM / Import-Export rows and prioritizing Subpart Y records with valid `frs_id` eliminates double-counting and raises unambiguous match coverage from `72.3%` to **`83.8%` (`109/130` EPA FRS; `110/130` EPA GHGRP + coordinates)**.
2. **Strict Same-State Matching Cascade:**
   - `exact_state_city_company` (`high`): Identical normalized `(state, city/site)` (normalizing `ST`→`SAINT`, `FT`→`FORT`, `MT`→`MOUNT`) plus unique highest company/parent token overlap.
   - `unique_state_city` (`high`): Exactly one refinery in `(state, city)` in both EIA-820 and filtered EPA GHGRP.
   - `exact_state_company_name` (`high`): Exact normalized legal operating company name in the same state (cleanly resolves suburban municipality discrepancies such as EIA's `Toledo, OH` vs. EPA's `Oregon, OH`).
   - `state_site_and_company_tokens` (`medium`): Same-state overlap on both site tokens (including directional qualifiers such as `East` / `West` in Tulsa, OK) and company/parent tokens with a strict uniqueness margin (`>= 0.25`) over the second-best candidate.
   - `unmatched` (`none`): Explicitly left `null` and placed in `data/unmatched_review_queue.csv` (typically small asphalt/condensate splitters, North Slope topping units, or facilities reporting under chemical/petrochemical NAICS codes outside `324110`).

### 4.2 Commercial Nuclear Plants & Units (`EIA-860M` ↔ `EPA FRS` ↔ `NRC`)

1. **Plant-Level Exact Federal Key (`100.0%` coverage):**  
   Every one of the **`56` operating U.S. commercial nuclear plants** in EIA-860M (`october_generator2026.xlsx`) is joined to EPA FRS via EPA's official `FRS_PROGRAM_FACILITY` exact program-ID endpoint (`PGM_SYS_ACRNM=EIA-860`, `PGM_SYS_ID={eia_plant_id}`). Result: **`56 / 56` (`100.0%`)** exact federal `epa_frs_id` matches with coordinates (`match_method = "exact_federal_id"`, `match_confidence = "high"`).
2. **Unit-Level NRC Matching (`99.0%` coverage):**  
   EIA-860M lists **`96` operating nuclear generator units**, while NRC's Daily Power Reactor Status file lists **`95` reporting units**. Normalizing known agency naming variants (e.g., `Arkansas Nuclear One` ↔ `Arkansas Nuclear`, `Donald C Cook` ↔ `D C Cook`, `Edwin I Hatch` ↔ `Hatch`, `Virgil C Summer` ↔ `Summer`) yields **`95 / 96` (`99.0%`)** exact unit matches.
   - **Documented 1-Unit Divergence:** The single unmatched EIA-860M unit is **`Crane Clean Energy Center Unit 1` (`EIA Plant ID 8011`, PA — the restarted Three Mile Island Unit 1)**, which appears in EIA-860M (`october_generator2026.xlsx`) but has not yet appeared in NRC's rolling 365-day Daily Power Reactor Status flat file. It is transparently recorded in `unmatched_review_queue.csv`.

### 4.3 LNG Export Liquefaction Terminals & Trains (`EIA` ↔ `EPA GHGRP` / `EPA FRS`)

1. **Dual-Tab Normalization:**  
   EIA's quarterly `U.S. Liquefaction Capacity` workbook uses different column structures on `Existing & Under Construction` versus `Approved` (where `Location (state)` sits in column I and `Project operator` in column B, and footnote letters are occasionally concatenated onto names such as `Gulf LNGE` or `Cameron LNG Train 4A`). The builder parses each sheet explicitly, strips footnote suffixes, preserves all **`47` trains/phases** in `lng_trains_v1`, and rolls them up into **`19` deduplicated physical terminals** in `energy_assets_v1`.
2. **EPA GHGRP / FRS Linkage (`9 / 19` terminals):**  
   Matching same-state EPA GHGRP LNG facilities (`2023` reporting year) yields **`9 / 19` (`47.4%`)** matches — covering the operating U.S. commercial export fleet reporting emissions in 2023. The `10` unmatched entries are pre-construction, under-construction, or offshore projects (e.g., `Port Arthur LNG`, `Rio Grande LNG`, `Woodside Louisiana LNG`, `Commonwealth LNG`, `Delfin FLNG`, `Alaska LNG`, `Texas LNG`) that are not expected to appear in 2023 EPA GHGRP operational emissions filings.

### 4.4 `v1.1.0` Additions — Coastal Port Proximity, Inland Locks & Interstate Gas Pipelines

1. **NOAA CO-OPS Coastal Marine Station Proximity (`<= 50.0 km` haversine threshold):**  
   Every geocoded facility in `energy_assets_v1` is evaluated against all **`303`** official U.S. NOAA CO-OPS water-level stations (`api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations.json?type=waterlevels`). When the nearest station lies within `50.0 km`, `nearest_noaa_station_id`, `nearest_noaa_station_name`, and `nearest_noaa_distance_km` are populated (`81` coastal facilities linked: **`9/9`** geocoded LNG terminals, **`52`** coastal refineries, and **`20`** coastal/Great-Lakes nuclear plants). Inland facilities beyond `50 km` remain explicitly `null`.
2. **USACE Official Navigation Locks (`usace_navigation_locks_v1`):**  
   All **`234`** official U.S. Army Corps of Engineers navigation locks from the federal NTAD/USACE FeatureServer (`NDCCODE`, `RIVERCD`, `LOCKCD`, river, mile marker, chamber length/width, year opened, district/division, and `100%` WGS84 coordinates), assigned deterministic `opa_lock_id` keys (`us-lock-{river_code}-{lock_code}`).
3. **EIA Interstate Natural Gas Pipelines (`eia_interstate_gas_pipelines_v1` + `eia_pipeline_state_crossings_v1`):**  
   Normalized from EIA's official `EIA-StatetoStateCapacity.xlsx` (`Pipeline State2State Capacity` sheet, latest year **`2025`**): **`169`** active interstate natural gas pipelines (`opa_pipeline_id`, states/regions served, aggregate border capacity in `MMcf/d`) backed by **`653`** county- and state-level border crossings.

---

## 5. Coverage Scorecard (`v1.1.0`, `2026-11-29`)

| Asset Class / Table | Total Rows | Matched EPA FRS | EPA FRS % | Coordinates | NOAA `<= 50 km` | BTU Graph Link |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `refinery` | `130` | `109` *(110 GHGRP)* | `83.8%` | `110` | `52` | `41` |
| `nuclear_plant` | `56` | `56` | **`100.0%`** | `56` | `20` | `21` |
| `lng_terminal` | `19` | `9` *(operating fleet)* | `47.4%` | `9` | `9` | `6` |
| **Master `energy_assets_v1`** | **`205`** | **`174`** | **`84.9%`** | **`175`** | **`81`** | **`68`** |
| `nuclear_units_v1` (child) | `96` | `96` (via plant) | `100.0%` | — | — | — (`95/96` NRC = `99.0%`) |
| `lng_trains_v1` (child) | `47` | — | — | — | — | — |
| `usace_navigation_locks_v1` | `234` | — | — | `234` (`100%`) | — | — |
| `eia_interstate_gas_pipelines_v1` | `169` | — | — | — | — | `3` (`653` border crossings) |
| `noaa_coops_stations_v1` | `303` | — | — | `303` (`100%`) | — | — |
| `unmatched_review_queue.csv` | `31` | — | — | — | — | — *(20 ref + 10 LNG + 1 nuc unit)* |

---

## 6. Roadmap & Open Invitation for Feedback

Planned `v1.2+` additions (prioritized by community feedback):
- **NAESB / FERC TSP DUNS ↔ PHMSA Operator ID** linkage onto `opa_pipeline_id`.
- **Manual resolution of `unmatched_review_queue.csv`** via cited `.gov` evidence PRs.
- **Longitudinal measurement tables (`v2.0`):** Once multi-week operational captures mature, federal outage/derate/disruption time series will join directly onto `opa_asset_id` and `opa_lock_id`.

We warmly welcome corrections, missing federal IDs, and schema suggestions via [GitHub Issues](https://github.com/OilpriceAPI/us-energy-infrastructure-crosswalk/issues).
