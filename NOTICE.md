# Data Provenance and Licensing Scope Notice

## Upstream Federal Agency Registries

All underlying facility records, capacities, coordinates, and agency identifiers packaged in `data/` originate from official **U.S. federal government agencies**:

- **U.S. Energy Information Administration (EIA):** Form EIA-820 (Refinery Capacity Report), Form EIA-860M (Monthly Electric Generator Inventory), U.S. Liquefaction Capacity Quarterly Workbook, and U.S. State-to-State Natural Gas Pipeline Capacity Workbook.
- **U.S. Environmental Protection Agency (EPA):** Facility Registry Service (FRS) and Greenhouse Gas Reporting Program (GHGRP) via EPA Envirofacts.
- **U.S. Nuclear Regulatory Commission (NRC):** Daily Power Reactor Status Report (rolling 365-day flat file).
- **U.S. Army Corps of Engineers (USACE):** Official Navigation Locks Geospatial Registry (NTAD / FeatureServer).
- **U.S. National Oceanic and Atmospheric Administration (NOAA):** CO-OPS Water-Level Stations Directory.

Works authored by the U.S. federal government are in the public domain in the United States at the source (17 U.S.C. § 105). **OilPriceAPI grants no rights, permissions, or licenses in upstream federal agency data.** That public-domain status comes from the originating federal agencies, not from OilPriceAPI.

Optional `btugraph_company_slug` values reference editorial entity profiles published under `CC-BY-4.0` at [btugraph.com/data](https://btugraph.com/data/). Company names and trademarks remain the property of their respective owners.

## First-Party Authored Materials

- **Crosswalk schema, matching methodology, documentation, and linkage classifications** (`METHODOLOGY.md`, `README.md`, `CONTRIBUTING.md`, `CITATION.cff`, `.zenodo.json`, `data/metadata.json`, `data/source_manifest.json`): licensed under **Creative Commons Attribution 4.0 International (CC-BY-4.0)**.
- **Reference build scripts and verification tests** (`scripts/build_crosswalk.py`, `tests/`): licensed under the **MIT License**.

## Non-Affiliation

OilPriceAPI is an independent energy data infrastructure provider and is not affiliated with, endorsed by, or sponsored by EIA, EPA, NRC, FERC, or DOE. Every upstream source URL and SHA-256 hash is recorded in `data/source_manifest.json`.
