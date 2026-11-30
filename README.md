# Alps Peaks

Build a dataset of mountain peaks across the Alps from OpenStreetMap, enrich it with mountain group (Wikidata), region and province (OSM administrative boundaries), and merge several datasets into one deduplicated file. Everything is configured with [Hydra](https://hydra.cc).

## Contents

| File | Purpose |
|---|---|
| `build_alps_peaks.py` | Downloads peaks tile by tile, enriches them, writes the dataset |
| `join_peaks.py` | Merges multiple datasets and removes duplicates |
| `io_utils.py` | Shared readers/writers (GeoJSON, CSV, Parquet, optional gzip) |
| `conf/config.yaml` | Configuration of the build script |
| `conf/join.yaml` | Configuration of the join script |

## Requirements

- Python 3.9+
- `pip install hydra-core requests shapely pandas pyarrow` (`tqdm` is optional, for progress bars; `shapely>=2` is required for `STRtree`)
- Internet access to `overpass-api.de` and `query.wikidata.org`

## Quick start

```bash
# Full Alps build, default settings (GeoJSON + CSV in the current directory)
python build_alps_peaks.py

# Smaller, more efficient output
python build_alps_peaks.py 'output.formats=[parquet]'

# Small test region, no admin enrichment
python build_alps_peaks.py bbox.lat_max=46.5 tiles.rows=4 admin.enabled=false output.basename=test

# Merge datasets
python join_peaks.py 'inputs=[alps_peaks.parquet,other.csv]' spatial.height_tol_m=30
```

Any value in the YAML files can be overridden on the command line with `key.subkey=value`. Lists need quotes: `'inputs=[a.csv,b.geojson]'`. Run `python build_alps_peaks.py --help` to print the resolved configuration.

## How the build works

1. **Tiling.** The bounding box (`bbox`) is split into `tiles.rows x tiles.cols` tiles.
2. **Peaks.** For each tile, an Overpass query fetches all `natural=peak` nodes. Results are deduplicated by OSM node id, so peaks on tile borders appear once.
3. **Mountain group.** One Wikidata SPARQL query returns peaks with a mountain range (P4552). Each is matched to the nearest OSM peak within `wikidata.match_radius_m` metres.
4. **Region and province.** Administrative boundary relations (`admin_level` 4 and 6 by default) are fetched per tile, converted to polygons, and each peak is assigned by point-in-polygon.
5. **Export.** Peaks are sorted by height (descending) and written in every format listed in `output.formats`.

Enrichment steps are independent: a failure in the Wikidata or admin step prints a message and the dataset is still written.

## Output schema

| Column | Type | Description |
|---|---|---|
| `name` | string | OSM `name` tag (may be empty) |
| `height_m` | integer | OSM `ele`, rounded; empty if missing or unparseable |
| `lat`, `lon` | float | WGS84 (EPSG:4326), 7 decimals |
| `mountain_group` | string | Wikidata mountain range label |
| `region` | string | Name of the enclosing admin level 4 area |
| `province` | string | Name of the enclosing admin level 6 area |
| `osm_id` | integer | OSM node id |
| `wikidata` | string | Wikidata QID from the OSM tag |
| `source` | string | Origin of the record |

In GeoJSON, `lat`/`lon` become the point geometry and the remaining columns become feature properties. The column set is configurable with `output.columns`.

## Output formats and file size

Set `output.formats` to any combination of:

| Format | Notes |
|---|---|
| `geojson` | Most compatible (QGIS, web maps). Largest. Written compactly, without whitespace |
| `csv` | Simple, works everywhere. Large and untyped |
| `parquet` | Columnar and typed, compressed with `output.parquet_compression` (`zstd` default, also `snappy`, `gzip`, `brotli`). Usually several times smaller than CSV and fast to load with pandas, DuckDB or Polars |

`output.gzip=true` additionally gzip-compresses the text formats (`.geojson.gz`, `.csv.gz`), which usually removes most of their size. Parquet is already compressed and is never gzipped. Both scripts read `.gz` and `.parquet` inputs transparently.

Example:

```bash
python build_alps_peaks.py 'output.formats=[parquet,geojson]' output.gzip=true
```

The checkpoint cache is also large for admin boundaries; `checkpoint.compress=true` (default) stores it gzipped.

## Resuming interrupted runs

Each Overpass tile result is written to `checkpoint.dir` (default `cache/`) as soon as it arrives, atomically. If the run fails (for example `RuntimeError: Overpass failed`), rerun the same command: finished tiles are loaded from disk and only missing tiles are requested.

- Cache files are named by tile bbox and query type, so changing `bbox` or `tiles` never reuses stale data. Changing `peak_filter` or the admin levels does **not** invalidate the cache; use `checkpoint.resume=false` or delete `cache/` after such changes.
- `checkpoint.skip_failed=true` finishes the run with the tiles that succeeded and writes the output; a later rerun fills in the gaps. Output from a partial run is incomplete, so check the console for skipped tiles.
- Public Overpass servers rate-limit heavy use. To reduce failures, raise `overpass.backoff`, use smaller tiles (`tiles.rows=6 tiles.cols=8`), or point `overpass.endpoint` at another instance.

## Joining datasets

`join_peaks.py` reads the files in `inputs` (CSV, GeoJSON or Parquet, optionally `.gz`; they must share the column names of the schema above) and removes duplicates in two stages:

1. **Identifier match:** records sharing a non-empty value in any of `id_fields` (`osm_id`, `wikidata`) are the same peak.
2. **Spatial match:** records closer than `spatial.radius_m` metres are the same peak if their normalized names are equal (case, accents and punctuation ignored). Optional: `spatial.height_tol_m` also requires similar heights when both are known; `spatial.allow_missing_name` lets a missing name match.

Matches are chained (A~B and B~C merges all three). Each cluster becomes one record whose fields are the first non-empty value in `inputs` order, so **list the most trusted dataset first**. Missing fields are filled from the other duplicates.

Caveats:
- `spatial.name_match=false` merges any two nearby peaks, which can wrongly join neighbouring summits.
- Records of the same peak under different names in different languages are not merged unless they share an id.
- The spatial stage is deliberately conservative; review `n rows -> m unique` in the log when tuning.

## Configuration reference (build)

| Key | Default | Meaning |
|---|---|---|
| `bbox.*` | 43.5, 4.8, 48.3, 17.0 | Area to download (lat_min, lon_min, lat_max, lon_max) |
| `tiles.rows/cols` | 3 / 4 | Tile grid |
| `overpass.endpoint` | overpass-api.de | Overpass instance |
| `overpass.tries` | 4 | Attempts per request |
| `overpass.backoff` | 5 | Seconds, multiplied by attempt number |
| `overpass.timeout` | 240 | HTTP timeout (s) |
| `overpass.query_timeout` | 180 | Server-side query timeout (s) |
| `overpass.tile_sleep` | 2 | Pause between real requests (s) |
| `overpass.peak_filter` | `"natural"="peak"` | Overpass tag filter |
| `wikidata.enabled` | true | Mountain group enrichment |
| `wikidata.match_radius_m` | 75 | Max distance OSM peak to Wikidata item |
| `admin.enabled` | true | Region/province enrichment |
| `admin.region_level` / `province_level` | 4 / 6 | OSM `admin_level` values |
| `checkpoint.enabled/resume/dir/compress/skip_failed` | true/true/cache/true/false | Resume behaviour |
| `output.basename` | alps_peaks | Output path without extension |
| `output.formats` | [geojson, csv] | Formats to write |
| `output.gzip` | false | Gzip text outputs |
| `output.parquet_compression` | zstd | Parquet codec |
| `output.columns` | see schema | Column order |

The join keys are documented in comments in `conf/join.yaml`.

## Known limitations

- **Admin levels differ by country.** 4 and 6 fit Italy (region, province), and roughly Austria, Switzerland, Germany and France, but meanings vary (for example, French level 6 is the department, Swiss level 4 is the canton). Check the results and adjust `admin.region_level`/`province_level` per country if needed.
- A peak on a boundary or in a disputed area may get no region/province or the first match.
- Boundary geometry is downloaded in full, which is the slowest and heaviest step; disable it with `admin.enabled=false` when not needed.
- Data quality is that of OSM: missing or inconsistent `ele` and `name` tags are common, and the `ele` parser keeps only the leading number.
- The bounding box is a rectangle and includes areas outside the Alps (parts of the Po plain, Slovenia, the Apennines edge); filter afterwards if you need strict Alpine limits.

## Data license and attribution

Peak data is © OpenStreetMap contributors, available under the [ODbL](https://opendatacommons.org/licenses/odbl/). Derived datasets must keep this attribution and share alike. Mountain group labels come from Wikidata (CC0). Follow the usage policies of the [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) and the [Wikidata Query Service](https://www.mediawiki.org/wiki/Wikidata_Query_Service/User_Manual) and set a descriptive `overpass.user_agent`.