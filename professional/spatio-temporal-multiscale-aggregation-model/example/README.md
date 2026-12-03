# monthly-index

A small, generic re-implementation of a production idea, with extra robustness features added: a **monthly raster
index** lands in an object store, one file per month, and a set of jobs turns
it into a **per-parcel time series** plus **1-month and 12-month anomaly
assessments**. Everything runs offline on synthetic data.

```
index/year=YYYY/month=MM/index_YYYYMM.{npy,json}   <- one raster per month
        |
        v
manifest      which months exist (and a fingerprint of each)
        |
        v
backfill      zonal statistics per (parcel, month), resumable and idempotent
        |
        v
assessments   z-score vs the same calendar month in earlier years
        ^
scheduler     monthly tick: previous full month, wait if unpublished, catch up
```

## Run it

```bash
uv run pytest                                 # offline test suite
uv run monthly-index demo --out /tmp/mi-demo  # end-to-end on synthetic data
```

## Layout

| Module | Responsibility |
|---|---|
| `months.py` | `Month` value type, ranges, "last complete month" |
| `bucket.py` | local directory used as a flat object store, atomic writes |
| `raster.py` | `.npy` + JSON sidecar format, nodata sentinel, fingerprints |
| `manifest.py` | lists complete months, reports orphans and gaps |
| `zonal.py` | point-in-polygon masks (holes, multipart), masked statistics |
| `results.py` | one result object per (parcel, month), ledger high-water mark |
| `assess.py` | seasonal baseline, z-score, explicit non-OK statuses |
| `backfill.py` | resumable stats job from the collection start |
| `scheduler.py` | monthly trigger with publish-lag and catch-up handling |
| `synthetic.py` | deterministic test data: seasonality, a lake of valid zeros, clouds, a disturbance |

## Design notes

- **Zero is data.** The index is a ratio in [0, 1]; missing pixels use a
  `-9999` sentinel so a lake's genuine zeros are never masked.
- **Checkpoint = the result itself.** A (parcel, month) is skipped only if its
  stored result carries the fingerprint of the raster the manifest lists now.
  No separate progress file can disagree with reality.
- **Baselines look backwards only.** A month is compared with the same month in
  strictly earlier years, so re-running history gives identical answers.
- **Non-answers are typed.** `no_data`, `insufficient_history` and
  `flat_baseline` are statuses, not a silent `0.0`.

## Limitations

Pixel-centre rasterisation (no partial-pixel weighting); a single fixed grid
per month; sequential execution; a local directory instead of a real object
store. See the project's deep-dive page for the trade-offs.
