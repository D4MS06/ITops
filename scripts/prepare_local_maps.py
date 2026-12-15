"""Prepare a bounded, resumable IGN map package; application runtime stays offline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
import re
import shlex
import time
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from monitoring.services.cartography_backgrounds import local_backgrounds, map_data_root
from scripts.install_runtime_assets import contained, sha256

ROOT = map_data_root()
DEPLOYMENT = Path(__file__).resolve().parents[1] / "deployment"
WMTS = "https://data.geopf.fr/wmts"


def fetch(url):
    request = Request(url, headers={"User-Agent": "ITops-local-map-preparation/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                content = response.read(2 * 1024 * 1024 + 1)
                if len(content) > 2 * 1024 * 1024:
                    raise ValueError("Réponse cartographique supérieure à 2 Mo.")
                return content
        except (URLError, TimeoutError) as error:
            if attempt == 2 or (isinstance(error, HTTPError) and error.code not in {429, 500, 502, 503, 504}):
                raise
            time.sleep(2 ** attempt)


def tile_xy(lon, lat, zoom):
    scale = 2 ** zoom
    return int((lon + 180) / 360 * scale), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * scale)


def tile_range(bounds, zoom):
    west, south, east, north = bounds
    left, top = tile_xy(west, north, zoom)
    right, bottom = tile_xy(east, south, zoom)
    if (right-left+1) * (bottom-top+1) > 1250:
        raise ValueError("Emprise trop grande pour le paquet communal.")
    return [(zoom, x, y) for x in range(left, right + 1) for y in range(top, bottom + 1)]


def valid_image(content, extension):
    if extension == "png":
        return content.startswith(b"\x89PNG\r\n\x1a\n") and content.endswith(b"IEND\xae\x42\x60\x82")
    return content.startswith(b"\xff\xd8") and content.endswith(b"\xff\xd9")


def valid_tile(path):
    return (path.is_file() and path.stat().st_size <= 2 * 1024 * 1024
            and valid_image(path.read_bytes(), path.suffix[1:]))


def installed_tiles(root=None):
    """Check the same manifest the viewer uses, without contacting IGN."""
    root = root or ROOT
    package = local_backgrounds(root)
    layers = package["backgrounds"]
    if {layer["id"] for layer in layers} != {"plan", "photo"} or not package.get("boundary"):
        return 0
    boundary = root / package["boundary"]["url"].removeprefix("cartography-data/")
    try:
        if not json.loads(boundary.read_text(encoding="utf-8"))["geometry"]["coordinates"]:
            return 0
        count = 0
        for layer in layers:
            template = layer["url"].removeprefix("cartography-data/")
            for zoom in range(layer["minimumLevel"], layer["maximumLevel"] + 1):
                for z, x, y in tile_range(layer["bounds"], zoom):
                    if not valid_tile(root / template.format(z=z, x=x, y=y)):
                        return 0
                    count += 1
        return count
    except (ValueError, KeyError, TypeError, OSError):
        return 0


def install_bundle(archive, spec):
    """Validate the entire offline package before publishing the local manifest."""
    if sha256(archive) != spec["sha256"]:
        raise ValueError("Empreinte SHA-256 du paquet IGN incorrecte. Vérifiez le dépôt de déploiement.")
    version = spec["version"]
    if not re.fullmatch(r"ign-06161-[0-9]{8}-z16-wide", version):
        raise ValueError("Version de fonds IGN invalide.")
    if shutil.disk_usage(ROOT).free < 100 * 1024**2:
        raise ValueError("100 Mo libres nécessaires pour installer les fonds IGN.")
    with TemporaryDirectory(dir=ROOT, prefix=".ign-") as directory:
        stage = Path(directory)
        with tarfile.open(archive, "r:gz") as bundle:
            for member in bundle:
                if not member.isfile() or not (member.name == "manifest.json" or member.name.startswith(version + "/")):
                    raise ValueError("Entrée inattendue dans le paquet IGN.")
                path = contained(stage, member.name)
                path.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(member) as source, path.open("xb") as target:
                    shutil.copyfileobj(source, target)
        manifest = stage / "manifest.json"
        # Keep the existing dataset available to readers until the manifest switches.
        destination = ROOT / version
        if destination.exists():
            replacement = version + "-" + stage.name.removeprefix(".ign-")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["version"] = replacement
            for layer in data["layers"]:
                layer["url"] = replacement + "/" + layer["url"].split("/", 1)[1]
            manifest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            (stage / version).rename(stage / replacement)
            destination = ROOT / replacement
        if installed_tiles(stage) != spec["tiles"]:
            raise ValueError("Paquet IGN local incomplet.")
        (stage / destination.name).rename(destination)
        manifest.replace(ROOT / "manifest.json")
    return {"directory": str(ROOT), "tiles": spec["tiles"], "downloaded": False, "source": "archive"}


def ensure_maps(*, max_zoom=16):
    count = installed_tiles()
    if count:
        return {"directory": str(ROOT), "tiles": count, "downloaded": False}
    ROOT.mkdir(parents=True, exist_ok=True)
    if max_zoom == 16:
        spec = json.loads((DEPLOYMENT / "runtime-assets.json").read_text(encoding="utf-8"))["maps"]
        archive = contained(DEPLOYMENT, spec["archive"])
        if archive.is_file():
            print("Installation des fonds IGN depuis le paquet local vérifié.", file=sys.stderr)
            return install_bundle(archive, spec)
    # Keep the automatic cache stable across midnight and repair older dated packages in place.
    version = f"ign-06161-auto-z{max_zoom}-wide"
    layers = local_backgrounds(ROOT)["backgrounds"]
    if layers:
        current = layers[0]["url"].split("/")[1]
        if re.fullmatch(rf"ign-06161-[0-9]{{8}}-z{max_zoom}-wide", current):
            version = current
    result = prepare(apply=True, max_zoom=max_zoom, version=version)
    if installed_tiles() != result["tiles"]:
        raise ValueError("Fonds IGN incomplets après préparation.")
    return {**result, "directory": str(ROOT), "downloaded": True}


def prepare(*, apply=False, max_zoom=16, version=None):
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
    version = version or f"ign-06161-{datetime.now(timezone.utc):%Y%m%d}-z{max_zoom}-wide"
    dataset = ROOT / version
    dataset.mkdir(parents=True, exist_ok=True)
    layers = [("plan", "Plan IGN", "GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "png"),
              ("photo", "Vue aérienne IGN", "ORTHOIMAGERY.ORTHOPHOTOS", "jpg")]
    def download(job):
        layer_id, source_layer, extension, tile = job
        z,x,y = tile
        destination = dataset / layer_id / str(z) / str(x) / f"{y}.{extension}"
        if valid_tile(destination):
            return destination.stat().st_size
        params = dict(SERVICE="WMTS", REQUEST="GetTile", VERSION="1.0.0", STYLE="normal", TILEMATRIXSET="PM",
                      TILEMATRIX=z, TILEROW=y, TILECOL=x, LAYER=source_layer,
                      FORMAT="image/png" if extension == "png" else "image/jpeg")
        url = WMTS + "?" + urlencode(params)
        try:
            try:
                content = fetch(url)
            except HTTPError as error:
                if error.code != 404:
                    raise
                error.close()
                # Retry the same tile with the literal MIME separator used by WMTS clients.
                url = WMTS + "?" + urlencode(params, safe="/")
                print(f"IGN HTTP 404 : nouvelle tentative {layer_id} {z}/{x}/{y}", file=sys.stderr)
                content = fetch(url)
        except (URLError, TimeoutError) as error:
            raise RuntimeError(
                f"IGN {layer_id} {z}/{x}/{y} : {error}\n{url}\n"
                "Les tuiles valides sont conservées. Relancez la préparation pour reprendre."
            ) from None
        if not valid_image(content, extension):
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
            if offset % 256 == 0:
                print(f"Fonds IGN : {offset}/{len(jobs)} tuiles vérifiées", file=sys.stderr)
            for size in executor.map(download, jobs[offset:offset+16]):
                total += size
                if total > 100*1024**2:
                    raise ValueError("Paquet supérieur à 100 Mo : préparation interrompue sans publication.")
    boundary = dataset / "commune.geojson.part"
    boundary.write_text(json.dumps(commune, ensure_ascii=False), encoding="utf-8")
    boundary.replace(dataset / "commune.geojson")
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
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--apply", action="store_true")
    modes.add_argument("--ensure", action="store_true")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--max-zoom", type=int, default=16)
    args = parser.parse_args()
    if args.env_file:
        # Read only the map path. Never execute the service environment file.
        for line in args.env_file.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == "NMP_CARTOGRAPHY_DIR":
                paths = shlex.split(value)
                if len(paths) > 1:
                    parser.error("Répertoire cartographique ambigu.")
                if paths and paths[0]:
                    ROOT = Path(paths[0]).resolve()
    result = ensure_maps(max_zoom=args.max_zoom) if args.ensure else prepare(apply=args.apply, max_zoom=args.max_zoom)
    print(json.dumps(result, ensure_ascii=False))
