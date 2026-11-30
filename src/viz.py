import json
import folium
from folium.plugins import MarkerCluster

INPUT_FILE = "alps_peaks.geojson"
OUTPUT_HTML = "peaks_map.html"
MIN_HEIGHT_M = 0
MAX_MARKERS = 200000

with open(INPUT_FILE, "r", encoding="utf-8") as fh:
    data = json.load(fh)

features = data.get("features", [])
filtered = []
for f in features:
    h = f.get("properties", {}).get("height_m")
    if MIN_HEIGHT_M > 0 and (h is None or h < MIN_HEIGHT_M):
        continue
    filtered.append(f)

if len(filtered) > MAX_MARKERS:
    print(f"Capping map markers from {len(filtered)} to {MAX_MARKERS} highest peaks.")
    filtered = filtered[:MAX_MARKERS]

# Default to Esri World Street Map so local HTML viewing doesn't hit OSM tile blocks
m = folium.Map(
    location=[46.4, 11.2],
    zoom_start=7,
    tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
    attr="Tiles © Esri",
    name="Esri World Street Map",
)

folium.TileLayer(
    tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
    attr="Tiles © Esri",
    name="Esri Light Gray Canvas",
).add_to(m)

# Keep standard OSM as an optional toggle layer rather than the default
folium.TileLayer(
    tiles="OpenStreetMap",
    name="OpenStreetMap (light use only)",
    show=False,
).add_to(m)

cluster = MarkerCluster(name=f"Peaks ({len(filtered)})").add_to(m)

for f in filtered:
    lon, lat = f["geometry"]["coordinates"]
    props = f.get("properties", {})
    name = props.get("name") or "Unnamed peak"
    height = props.get("height_m")
    height_str = f"{height} m" if height is not None else "Unknown"
    country = props.get("country") or "Unknown"
    group = props.get("mountain_group") or "—"
    osm_id = props.get("osm_id", "")

    popup_html = f"""
    <div style="font-family: sans-serif; min-width: 170px;">
        <b>{name}</b><br>
        <b>Elevation:</b> {height_str}<br>
        <b>Country:</b> {country}<br>
        <b>Range:</b> {group}<br>
        <b>OSM ID:</b> {osm_id}
    </div>
    """

    folium.CircleMarker(
        location=[lat, lon],
        radius=5,
        color="#1d4ed8",
        weight=1,
        fill=True,
        fill_color="#3b82f6",
        fill_opacity=0.8,
        tooltip=f"{name} ({height_str})",
        popup=folium.Popup(popup_html, max_width=250),
    ).add_to(cluster)

folium.LayerControl().add_to(m)
m.save(OUTPUT_HTML)
print(f"Saved interactive map to {OUTPUT_HTML} with {len(filtered)} peaks.")