import csv, json, math, re, unicodedata
import hydra, shapely
from omegaconf import DictConfig
from shapely.geometry import Point

from io_utils import read_rows, write_outputs

def load(path, fields):
    rows = []
    out = []
    rows = read_rows(path)
    for r in rows:
        r = {k: (None if r.get(k) in ("", None) else r.get(k)) for k in fields}
        r["lat"], r["lon"] = float(r["lat"]), float(r["lon"])
        if r["height_m"] is not None:
            r["height_m"] = int(float(r["height_m"]))
        if r["osm_id"] is not None:
            r["osm_id"] = int(float(r["osm_id"]))
        out.append(r)
    return out


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


@hydra.main(version_base=None, config_path="conf", config_name="join")
def main(c: DictConfig):
    F = list(c.fields)
    recs = []
    for p in c.inputs:
        rs = load(p, F)
        print(f"{p}: {len(rs)} rows")
        recs += rs
    n = len(recs)

    parent = list(range(n))
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)   # lowest index = highest priority

    # 1) identical IDs
    for fld in c.id_fields:
        seen = {}
        for i, r in enumerate(recs):
            v = r.get(fld)
            if v is not None:
                union(i, seen.setdefault((fld, v), i))

    # 2) spatial (+ name/height) matching
    s = c.spatial
    if s.enabled:
        pts = [Point(r["lon"], r["lat"]) for r in recs]
        tree = shapely.STRtree(pts)
        buf = s.radius_m / 111320 * 2
        names = [norm(r["name"]) for r in recs]
        for i, r in enumerate(recs):
            for j in tree.query(pts[i].buffer(buf)):
                if j <= i or find(i) == find(j):
                    continue
                q = recs[j]
                k = math.cos(math.radians(r["lat"])) if s.lon_scale == "auto" else float(s.lon_scale)
                d = math.hypot((r["lon"] - q["lon"]) * 111320 * k, (r["lat"] - q["lat"]) * 111320)
                if d > s.radius_m:
                    continue
                if s.name_match:
                    if names[i] and names[j]:
                        if names[i] != names[j]:
                            continue
                    elif not s.allow_missing_name:
                        continue
                if s.height_tol_m is not None and r["height_m"] is not None and q["height_m"] is not None \
                        and abs(r["height_m"] - q["height_m"]) > s.height_tol_m:
                    continue
                union(i, j)

    # 3) merge clusters: first non-null value per field, in input order
    merged = {}
    for i, r in enumerate(recs):
        m = merged.setdefault(find(i), {k: None for k in F})
        for k in F:
            if m[k] is None and r[k] is not None:
                m[k] = r[k]
    out = sorted(merged.values(), key=lambda m: m["height_m"] or 0, reverse=True)
    print(f"{n} rows -> {len(out)} unique ({n - len(out)} duplicates removed)")

    o = c.output
    write_outputs(o, out, F, {"crs": o.crs, "license": o.license})

if __name__ == "__main__":
    main()