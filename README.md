# MountainPeaksDatasetGenerator

Build a dataset of mountain peaks across the Alps from OpenStreetMap, enrich it with mountain group (Wikidata), region and province (OSM administrative boundaries), and merge several datasets into one deduplicated file. Everything is configured with [Hydra](https://hydra.cc).

![example](assets/example.png)

The `peaks.parquet` file currently contains a subset of Europe, including France, Spain and Italy. 

## Requirements

- Python 3.9+
- `pip install hydra-core requests shapely pandas pyarrow` (`tqdm` is optional, for progress bars; `shapely>=2` is required for `STRtree`)
- Internet access to `overpass-api.de` and `query.wikidata.org`

## Quick start

```bash
python src/build_alps_peaks.py
```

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

## Data license and attribution

Peak data is © OpenStreetMap contributors, available under the [ODbL](https://opendatacommons.org/licenses/odbl/). Derived datasets must keep this attribution and share alike. Mountain group labels come from Wikidata (CC0). Follow the usage policies of the [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) and the [Wikidata Query Service](https://www.mediawiki.org/wiki/Wikidata_Query_Service/User_Manual) and set a descriptive `overpass.user_agent`.
