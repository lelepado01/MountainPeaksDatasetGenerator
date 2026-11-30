import csv, gzip, json


def _open(path, mode):
    if path.endswith(".gz"):
        return gzip.open(path, mode + "t", encoding="utf-8", newline="")
    return open(path, mode, encoding="utf-8", newline="")


def read_rows(path):
    p = path.lower().removesuffix(".gz")
    if p.endswith(".parquet"):
        import pandas as pd
        df = pd.read_parquet(path)
        return df.astype(object).where(df.notna(), None).to_dict("records")
    with _open(path, "r") as fh:
        if p.endswith((".geojson", ".json")):
            return [{**f["properties"], "lon": f["geometry"]["coordinates"][0],
                     "lat": f["geometry"]["coordinates"][1]}
                    for f in json.load(fh)["features"]]
        return list(csv.DictReader(fh))


def write_outputs(o, rows, cols, meta):
    ext = ".gz" if o.gzip else ""
    props = [k for k in cols if k not in ("lat", "lon")]
    for fmt in o.formats:
        if fmt == "geojson":
            path = f"{o.basename}.geojson{ext}"
            gj = {"type": "FeatureCollection", "metadata": meta,
                  "features": [{"type": "Feature",
                                "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                                "properties": {k: r.get(k) for k in props}} for r in rows]}
            with _open(path, "w") as fh:
                json.dump(gj, fh, ensure_ascii=False, separators=(",", ":"))
        elif fmt == "csv":
            path = f"{o.basename}.csv{ext}"
            with _open(path, "w") as fh:
                w = csv.DictWriter(fh, cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)
        elif fmt == "parquet":
            import pandas as pd
            path = f"{o.basename}.parquet"
            df = pd.DataFrame(rows, columns=cols)
            for k in ("height_m", "osm_id"):
                if k in df:
                    df[k] = df[k].astype("Int64")
            df.to_parquet(path, compression=o.parquet_compression, index=False)
        else:
            raise ValueError(f"Unknown format: {fmt}")
        print("wrote", path)