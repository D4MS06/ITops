"""Prepare a bounded, resumable IGN map package; application runtime stays offline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from monitoring.services.cartography_backgrounds import map_data_root

ROOT = map_data_root()
WMTS = "https://data.geopf.fr/wmts"


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": "ITops-local-map-preparation/1.0"}), timeout=30) as response:
        return response.read()


def tile_xy(lon, lat, zoom):
    scale = 2 ** zoom
    return int((lon + 180) / 360 * scale), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * scale)


def tile_range(bounds, zoom):
    west, south, east, north = bounds
    left, top = tile_xy(west, north, zoom)
    right, bottom = tile_xy(east, south, zoom)
    return [(zoom, x, y) for x in range(left, right + 1) for y in range(top, bottom + 1)]


def prepare(*, apply=False, max_zoom=16):
    if not 12 <= max_zoom <= 16:
        raise ValueError("Ce paquet communal est limité aux niveaux 12 à 16.")
    commune = json.loads(fetch("https://geo.api.gouv.fr/communes/06161?format=geojson&geometry=contour&fields=nom,code"))
    geometry = commune["geometry"]
    def points(value):
        if isinstance(value[0], (float, int)):
            yield value
        else:
            for child in value:
                yield from points(child)
    coordinates = list(points(geometry["coordinates"]))
    view_bounds = [min(p[0] for p in coordinates)-.003, min(p[1] for p in coordinates)-.003,
              max(p[0] for p in coordinates)+.003, max(p[1] for p in coordinates)+.003]
    # A landscape viewport needs neighbouring imagery on both sides of the town.
    middle_lon=(view_bounds[0]+view_bounds[2])/2
    middle_lat=(view_bounds[1]+view_bounds[3])/2
    width=max(view_bounds[2]-view_bounds[0],(view_bounds[3]-view_bounds[1])*2.6/math.cos(math.radians(middle_lat)))
    bounds=[middle_lon-width/2,view_bounds[1],middle_lon+width/2,view_bounds[3]]
    # Move the initial camera west to keep the blank offshore imagery out of
    # view; extend local coverage on that side instead of exposing an empty strip.
    bounds[0] -= .03
    view_bounds = [view_bounds[0] - .034, view_bounds[1], view_bounds[2] - .034, view_bounds[3]]
    tiles = [tile for z in range(10, max_zoom+1) for tile in tile_range(bounds,z)]
    if len(tiles)*2 > 2500:
        raise ValueError("Paquet trop volumineux : réduire les niveaux de détail.")
    result = {"commune": "Villeneuve-Loubet", "bounds": bounds, "tiles": len(tiles)*2,
              "max_zoom": max_zoom, "apply": apply, "disk_free_mb": int(shutil.disk_usage(ROOT.parent).free/1024**2)}
    if not apply:
        return result
    if result["disk_free_mb"] < 300:
        raise ValueError("Espace disque insuffisant pour préparer les fonds.")
    version = f"ign-06161-{datetime.now(timezone.utc):%Y%m%d}-z{max_zoom}-wide"
    dataset = ROOT / version
    dataset.mkdir(parents=True, exist_ok=True)
    layers = [("plan", "Plan IGN", "GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "png"),
              ("photo", "Vue aérienne IGN", "ORTHOIMAGERY.ORTHOPHOTOS", "jpg")]
    def download(job):
        layer_id, source_layer, extension, tile = job
        z,x,y = tile
        destination = dataset / layer_id / str(z) / str(x) / f"{y}.{extension}"
        if destination.exists():
            return destination.stat().st_size
        params = dict(SERVICE="WMTS", REQUEST="GetTile", VERSION="1.0.0", STYLE="normal", TILEMATRIXSET="PM",
                      TILEMATRIX=z, TILEROW=y, TILECOL=x, LAYER=source_layer,
                      FORMAT="image/png" if extension == "png" else "image/jpeg")
        content = fetch(WMTS+"?"+urlencode(params))
        if not (content.startswith(b"\x89PNG") if extension == "png" else content.startswith(b"\xff\xd8")):
            raise ValueError("Réponse IGN non reconnue comme image ; paquet non publié.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_suffix(destination.suffix+".part")
        partial.write_bytes(content)
        partial.replace(destination)
        return len(content)
    jobs = [(key, layer, extension, tile) for key, _label, layer, extension in layers for tile in tiles]
    total = 0
    with ThreadPoolExecutor(max_workers=4) as executor:
        for offset in range(0,len(jobs),16):
            for size in executor.map(download, jobs[offset:offset+16]):
                total += size
                if total > 100*1024**2:
                    raise ValueError("Paquet supérieur à 100 Mo : préparation interrompue sans publication.")
    (dataset / "commune.geojson").write_text(json.dumps(commune, ensure_ascii=False), encoding="utf-8")
    manifest = {"version": version, "prepared_at": datetime.now(timezone.utc).isoformat(), "bounds": bounds,"view_bounds":view_bounds,
        "source": WMTS, "commune_source": "https://geo.api.gouv.fr/communes/06161", "license": "Licence Ouverte 2.0",
        "layers": [{"id": key, "label": label, "url": f"{version}/{key}/{{z}}/{{x}}/{{y}}.{extension}",
                    "minimumLevel":10,"maximumLevel":max_zoom,"bounds":bounds,"credit":"© IGN – Géoplateforme"}
                   for key,label,_source,extension in layers]}
    staged = ROOT / "manifest.json.part"
    staged.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    staged.replace(ROOT / "manifest.json")
    return {**result, "bytes": total, "directory": str(dataset)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--max-zoom", type=int, default=16)
    args = parser.parse_args()
    print(json.dumps(prepare(apply=args.apply,max_zoom=args.max_zoom), ensure_ascii=False))
