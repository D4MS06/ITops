"""Read-only, local imagery configuration. No runtime network access."""
import json
import os
from pathlib import Path
import re


def map_data_root() -> Path:
    return Path(os.environ.get("NMP_CARTOGRAPHY_DIR") or Path(__file__).resolve().parents[2] / ".map-data").resolve()


def local_backgrounds(root: Path | None = None) -> dict:
    root = root or map_data_root()
    path = root / "manifest.json"
    if not path.is_file():
        return {"backgrounds": []}
    try:
        if path.stat().st_size > 65536:
            raise ValueError
        manifest = json.loads(path.read_text(encoding="utf-8"))
        layers = []
        for layer in manifest["layers"]:
            url = layer["url"]
            if not re.fullmatch(r"[a-z0-9_-]+/[a-z0-9_-]+/\{z\}/\{x\}/\{y\}\.(png|jpg)", url):
                raise ValueError
            bounds = layer["bounds"]
            if (len(bounds) != 4 or not all(isinstance(n,(float,int)) for n in bounds)
                    or not -180 <= bounds[0] < bounds[2] <= 180 or not -85 <= bounds[1] < bounds[3] <= 85
                    or not 0 <= layer["minimumLevel"] <= layer["maximumLevel"] <= 20):
                raise ValueError
            layers.append({"id": str(layer["id"]), "label": str(layer["label"]), "url": "cartography-data/"+url,
                "minimumLevel": layer["minimumLevel"], "maximumLevel": layer["maximumLevel"],
                "bounds": bounds, "credit": str(layer.get("credit") or "© IGN – Géoplateforme")})
        result = {"backgrounds": layers}
        if "view_bounds" in manifest:
            view = manifest["view_bounds"]
            if len(view)!=4 or not all(isinstance(n,(float,int)) for n in view) or not -180<=view[0]<view[2]<=180 or not -85<=view[1]<view[3]<=85:
                raise ValueError
            result["view_bounds"] = view
        if layers:
            relative = manifest["layers"][0]["url"].split("/",1)[0]+"/commune.geojson"
            if (root / relative).is_file():
                result["boundary"] = {"url":"cartography-data/"+relative,"label":"Limite communale","color":"#e5641b"}
        return result
    except (ValueError, KeyError, TypeError, OSError):
        return {"backgrounds": [], "background_error": "Le paquet cartographique local est invalide ou inaccessible."}
