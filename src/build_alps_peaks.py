import requests, json, time, re, csv, os
import hydra, shapely
from omegaconf import DictConfig
from shapely.geometry import Point, LineString
from shapely.ops import polygonize, unary_union
import gzip

from io_utils import write_outputs

try:
    from tqdm import tqdm
except ImportError:
    tqdm = None


def ovp(c, q, timeout=None):
    o = c.overpass
    for i in range(o.tries):
        try:
            r = requests.post(o.endpoint, data=q, headers={"User-Agent": o.user_agent}, timeout=timeout or o.timeout)
            if r.status_code == 200 and r.text.strip().startswith("{"):
                return r.json()
        except Exception as e:
            print(f"Retry {i+1}/{o.tries}: {e}")
        time.sleep(o.backoff * (i + 1))
    raise RuntimeError("Overpass failed")


def cached_ovp(c, name, bbox, q, timeout=None):
    k = c.checkpoint
    path = os.path.join(k.dir, f"{name}_{bbox}.json" + (".gz" if k.compress else ""))
    op = gzip.open if k.compress else open
    if k.enabled and k.resume and os.path.exists(path):
        with op(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    els = ovp(c, q, timeout)["elements"]
    if k.enabled:
        os.makedirs(k.dir, exist_ok=True)
        with op(path + ".tmp", "wt", encoding="utf-8") as fh:
            json.dump(els, fh, separators=(",", ":"))
        os.replace(path + ".tmp", path)
        time.sleep(c.overpass.tile_sleep)
    return els

def make_tiles(lat0, lon0, lat1, lon1, rows, cols):
    dlat, dlon = (lat1 - lat0) / rows, (lon1 - lon0) / cols
    return [f"{round(lat0 + r*dlat, 4)},{round(lon0 + c*dlon, 4)},"
            f"{round(lat0 + (r+1)*dlat, 4)},{round(lon0 + (c+1)*dlon, 4)}"
            for r in range(rows) for c in range(cols)]


def parse_ele(v):
    if not v:
        return None
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)", str(v).replace(",", "."))
    return round(float(m.group(1))) if m else None


def rel_geom(rel):
    lines = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
             for m in rel.get("members", [])
             if m["type"] == "way" and m["role"] in ("outer", "") and len(m.get("geometry", [])) > 1]
    polys = list(polygonize(unary_union(lines))) if lines else []
    return unary_union(polys) if polys else None


def assign_admin(c, tiles, feats, pts):
    a = c.admin
    levels = {"region": str(a.region_level), "province": str(a.province_level)}
    rx = "^(" + "|".join(sorted(set(levels.values()))) + ")$"
    rels = {}
    for bbox in (tqdm(tiles, desc="Fetching admin areas") if tqdm else tiles):
        q = (f'[out:json][timeout:{a.query_timeout}];'
             f'relation["boundary"="administrative"]["admin_level"~"{rx}"]({bbox});out geom;')
        try:
            els = cached_ovp(c, "admin", bbox, q, a.query_timeout + 60)
        except RuntimeError:
            if not c.checkpoint.skip_failed:
                raise
            print(f"Admin tile {bbox} failed, skipped")
            continue
        for el in els:
            rels[el["id"]] = el
        time.sleep(c.overpass.tile_sleep)
        
    for key, lvl in levels.items():
        geoms, names = [], []
        for r in rels.values():
            t = r.get("tags", {})
            if t.get("admin_level") != lvl:
                continue
            g = rel_geom(r)
            if g is not None:
                geoms.append(g)
                names.append(t.get(a.name_tag) or t.get("name"))
        if not geoms:
            continue
        pi, gi = shapely.STRtree(geoms).query(pts, predicate="within")
        for p, g in zip(pi, gi):
            if feats[p]["properties"][key] is None:
                feats[p]["properties"][key] = names[g]
        print(f"{key}: {len(geoms)} areas")


def enrich_wikidata(c, feats, pts):
    w, b = c.wikidata, c.bbox
    tree = shapely.STRtree(pts)
    q = f"""SELECT ?coord ?rangeLabel WHERE {{
      ?peak wdt:P625 ?coord; wdt:P31/wdt:P279* wd:Q8502.
      FILTER(geof:latitude(?coord) > {b.lat_min} && geof:latitude(?coord) < {b.lat_max} &&
             geof:longitude(?coord) > {b.lon_min} && geof:longitude(?coord) < {b.lon_max})
      ?peak wdt:P4552 ?range.
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "{w.languages}". }} }}"""
    r = requests.get(w.endpoint, params={"query": q, "format": "json"},
                     headers={"User-Agent": c.overpass.user_agent}, timeout=w.timeout)
    for bd in json.loads(r.text, strict=False)["results"]["bindings"]:
        m = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", bd["coord"]["value"])
        if not m:
            continue
        qlon, qlat = float(m.group(1)), float(m.group(2))
        for i in tree.query(Point(qlon, qlat).buffer(w.search_buffer_deg)):
            flon, flat = feats[i]["geometry"]["coordinates"]
            dx = (flon - qlon) * 111320 * w.lon_scale
            dy = (flat - qlat) * 111320
            if (dx*dx + dy*dy) ** 0.5 < w.match_radius_m:
                feats[i]["properties"]["mountain_group"] = bd["rangeLabel"]["value"]


@hydra.main(version_base=None, config_path="conf", config_name="config")
def main(c: DictConfig):
    b = c.bbox
    tiles = make_tiles(b.lat_min, b.lon_min, b.lat_max, b.lon_max, c.tiles.rows, c.tiles.cols)
    peaks = {}
    for idx, bbox in enumerate(tqdm(tiles, desc="Fetching Alps tiles") if tqdm else tiles, 1):
        if not tqdm:
            print(f"Fetching tile {idx}/{len(tiles)} ({bbox})...")
        q = f'[out:json][timeout:{c.overpass.query_timeout}];node[{c.overpass.peak_filter}]({bbox});out body;'
        try:
            els = cached_ovp(c, "peaks", bbox, q)
        except RuntimeError:
            if not c.checkpoint.skip_failed:
                raise
            print(f"Tile {bbox} failed, skipped")
            continue
        for el in els:
            peaks[el["id"]] = el
        time.sleep(c.overpass.tile_sleep)
    print(f"Total unique peaks fetched: {len(peaks)}")

    feats = []
    for p in peaks.values():
        t = p.get("tags", {})
        feats.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(p["lon"], 7), round(p["lat"], 7)]},
            "properties": {"name": t.get("name"), "height_m": parse_ele(t.get("ele")),
                           "mountain_group": None, "region": None, "province": None,
                           "osm_id": p["id"], "wikidata": t.get("wikidata"),
                           "source": c.output.source}})

    if feats:
        pts = [Point(f["geometry"]["coordinates"]) for f in feats]
        if c.wikidata.enabled:
            try:
                print("Enriching mountain groups from Wikidata...")
                enrich_wikidata(c, feats, pts)
            except Exception as e:
                print("Wikidata enrichment skipped:", e)
        if c.admin.enabled:
            try:
                print("Assigning region/province from OSM boundaries...")
                assign_admin(c, tiles, feats, pts)
            except Exception as e:
                print("Admin enrichment skipped:", e)

    feats.sort(key=lambda f: (f["properties"]["height_m"] or 0), reverse=True)
    o = c.output
    rows = [{**f["properties"], "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1]} for f in feats]
    write_outputs(o, rows, list(o.columns), {"crs": o.crs, "license": o.license, "description": o.description})
    print(len(feats), "peaks written")


if __name__ == "__main__":
    main()