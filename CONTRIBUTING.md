# Contributing & Community Feedback

**This crosswalk is explicitly open to feedback.** Energy infrastructure identifiers drift across federal agencies whenever facilities change corporate ownership, expand trains, idle capacity, or re-file under a different subsidiary name.

## How You Can Help

1. **Resolve an entry in [`data/unmatched_review_queue.csv`](data/unmatched_review_queue.csv):**
   We deliberately leave uncertain federal links as `null` rather than guessing. If you can verify an EPA FRS ID, EPA GHGRP Facility ID, or NRC unit name with an official federal source URL, open a [Crosswalk Correction issue](https://github.com/OilpriceAPI/us-energy-infrastructure-crosswalk/issues/new?template=crosswalk-correction.yml) or submit a PR.
2. **Report a mismatch or ownership transfer:**
   Flag any facility where EIA-820/EIA-860M and EPA FRS/GHGRP disagree, or where a plant closed/restarted.
3. **Propose v1.1+ federal registries:**
   Tell us which federal open registries you most want linked next onto `opa_asset_id` (e.g., **FERC Interstate Gas Pipelines / NAESB TSP DUNS ↔ PHMSA Operator ID**, **USACE Inland Waterway Locks**, **NOAA PORTS stations**, **EIA-860 large natural gas power plants**). Open a [Registry Request](https://github.com/OilpriceAPI/us-energy-infrastructure-crosswalk/issues/new?template=registry-request.yml).

## Verification Standards

- Every proposed federal ID link must cite an official `.gov` registry URL or verifiable federal identifier.
- Only public-domain federal agency works or verified open-licensed reference data are accepted (see [NOTICE.md](NOTICE.md)).
- Before opening a PR, run `pytest -q tests/` and `shasum -a 256 -c SHA256SUMS`.
