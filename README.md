# Canonical U.S. Energy Infrastructure Entity Crosswalk (`v1.1`)

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24665046.svg)](https://doi.org/10.5281/zenodo.24665046)

A reproducible, provenance-tracked open crosswalk unifying official **U.S. federal energy infrastructure identifiers** across operable petroleum refineries, commercial nuclear power plants/units, U.S. LNG export liquefaction terminals/trains, interstate natural gas pipelines, USACE inland waterway navigation locks, and coastal NOAA CO-OPS port stations — eliminating federal URL rot and disjoint agency primary keys.

> **Open to feedback:** We built this crosswalk to be audited, criticized, and improved by energy economists, grid/emissions modelers, policy analysts, and developers. Every unresolved facility is transparently listed in [`data/unmatched_review_queue.csv`](data/unmatched_review_queue.csv). Please open an [issue](https://github.com/OilpriceAPI/us-energy-infrastructure-crosswalk/issues) or PR to report a mismatch, resolve an unmatched ID, or request the next federal registry for `v1.2+` — see [CONTRIBUTING.md](CONTRIBUTING.md).

## Dataset Summary (`v1.1.0`, Built `2026-11-29`)

| File | Format | Rows | Coverage & Highlights |
| --- | --- | ---: | --- |
| [`data/energy_assets_v1.parquet`](data/energy_assets_v1.parquet) (`.csv`) | Parquet & CSV | **`205`** | Master facility spine (`opa_asset_id`): `130` refineries (`83.8%` EPA FRS), `56` nuclear plants (`100.0%` EPA FRS), `19` LNG export terminals (`47.4%` EPA FRS), **`81` coastal facilities linked to nearest NOAA CO-OPS station (`<= 50 km`)**, `68` linked to [BTU Graph](https://btugraph.com/data/) |
| [`data/nuclear_units_v1.parquet`](data/nuclear_units_v1.parquet) (`.csv`) | Parquet & CSV | **`96`** | Unit-level crosswalk linking `EIA-860M` (`Plant ID`, `Generator ID`, `MW`, `Balancing Authority`) ↔ **`NRC` Daily Power Reactor Status (`95/96` = `99.0%`)** ↔ `EPA FRS` |
| [`data/lng_trains_v1.parquet`](data/lng_trains_v1.parquet) (`.csv`) | Parquet & CSV | **`47`** | Train & phase-level U.S. LNG liquefaction capacity (`Bcf/d`, `Mtpa`, status, in-service dates) from EIA `2026 Q3` |
| [`data/eia_interstate_gas_pipelines_v1.parquet`](data/eia_interstate_gas_pipelines_v1.parquet) (`.csv`) | Parquet & CSV | **`169`** | Active U.S. interstate natural gas pipelines (`opa_pipeline_id`, `2025` total border capacity `MMcf/d`, states/regions served) from EIA State-to-State Capacity |
| [`data/eia_pipeline_state_crossings_v1.parquet`](data/eia_pipeline_state_crossings_v1.parquet) (`.csv`) | Parquet & CSV | **`653`** | State-to-state & county-to-county interstate pipeline border capacity crossings (`2025`, `MMcf/d`) keyed by `opa_pipeline_id` |
| [`data/usace_navigation_locks_v1.parquet`](data/usace_navigation_locks_v1.parquet) (`.csv`) | Parquet & CSV | **`234`** | Official USACE inland waterway navigation locks (`opa_lock_id`, `NDCCODE`, `RIVERCD`, `LOCKCD`, river, mile, chamber dimensions, `100%` WGS84 coordinates) |
| [`data/noaa_coops_stations_v1.parquet`](data/noaa_coops_stations_v1.parquet) (`.csv`) | Parquet & CSV | **`303`** | Official NOAA CO-OPS water-level & coastal port stations joined within `50 km` to coastal refineries, nuclear plants, and LNG terminals |
| [`data/unmatched_review_queue.csv`](data/unmatched_review_queue.csv) | CSV | **`31`** | Every facility/unit left `null` rather than guessed (`20` refineries, `10` pre-construction/offshore LNG projects, `1` restarting nuclear unit: Crane Clean Energy Center / TMI-1) |
| [`data/source_manifest.json`](data/source_manifest.json) | JSON | — | Exact upstream federal `.gov` URLs and SHA-256 digests of every source file |
| [`data/metadata.json`](data/metadata.json) | JSON | — | Build receipt and automated coverage scorecard |
| [`METHODOLOGY.md`](METHODOLOGY.md) | Markdown | — | Full matching rules, Subpart MM deduplication analysis, provenance taxonomy, and `v1.2+` roadmap |
| [`SHA256SUMS`](SHA256SUMS) | Text | — | SHA-256 integrity manifest for all files in `data/` |

## Quick Start

### Python (`pandas` / `pyarrow`)
```python
import pandas as pd

assets = pd.read_parquet("data/energy_assets_v1.parquet")
print(assets.groupby("asset_class")[["opa_asset_id", "epa_frs_id", "btugraph_company_slug"]].count())

nuc = pd.read_parquet("data/nuclear_units_v1.parquet")
print(nuc[["opa_asset_id", "eia_plant_id", "eia_generator_id", "nrc_unit_name", "balancing_authority", "nameplate_mw"]].head())
```

### DuckDB
```sql
SELECT asset_class, COUNT(*) AS facilities,
       COUNT(epa_frs_id) AS with_epa_frs,
       ROUND(100.0 * COUNT(epa_frs_id) / COUNT(*), 1) AS frs_pct
FROM 'data/energy_assets_v1.parquet'
GROUP BY asset_class
ORDER BY facilities DESC;
```

### Reproduce from Official Federal Sources
```bash
uv run --with openpyxl --with pandas --with pyarrow python scripts/build_crosswalk.py --refresh
uv run --with openpyxl --with pandas --with pyarrow --with pytest pytest -q tests/
shasum -a 256 -c SHA256SUMS
```

## Companion OilPriceAPI Open Datasets & Live Feeds
- **U.S. Energy Supply Constraints (`v0.4`):** [`OilpriceAPI/us-energy-supply-constraints-data`](https://github.com/OilpriceAPI/us-energy-supply-constraints-data)
- **BTU Graph Energy Company Knowledge Graph:** [`OilpriceAPI/btugraph-data`](https://github.com/OilpriceAPI/btugraph-data) · [btugraph.com/data](https://btugraph.com/data/)
- **Live Energy Market Data & AI Agent MCP:** [oilpriceapi.com](https://www.oilpriceapi.com) · `pip install oilpriceapi` · `https://mcp.oilpriceapi.com/mcp`

## Data Provenance & Licensing

All underlying federal registries (EIA-820, EIA-860M, EIA Liquefaction Capacity, EPA FRS, EPA GHGRP, NRC) are **U.S. federal government works** (public domain at the source under 17 U.S.C. § 105). **OilPriceAPI grants no rights in upstream agency data.** OilPriceAPI's crosswalk schema, matching methodology, linkage classifications, and documentation are licensed under **CC-BY-4.0**, and the reference scripts/tests are licensed under **MIT**. See [NOTICE.md](NOTICE.md) and [LICENSE](LICENSE).

## Citation

Machine-readable citation metadata is provided in [`CITATION.cff`](CITATION.cff) and [`.zenodo.json`](.zenodo.json).
