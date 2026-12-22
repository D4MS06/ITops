"""Read-only adapters. No caller-supplied HTTP path, headers or query."""

import asyncio
import json
import math
import re
import ssl
from functools import lru_cache

import httpx

# Selector, label and unit. Only numeric node properties are exposed.
NODE_FIELDS = {
    "cpu": ("Processeur", "%"),
    "memory": ("Mémoire occupée", "%"),
    "storage": ("Stockage racine occupé", "%"),
    "uptime": ("Depuis le démarrage", "s"),
}

# Only whitelisted fields leave the API adapter. Empty unit denotes text.
PVE_FIELDS = {
    "version": ("Hôte", "Version", "", "pveversion"),
    "processor": ("Hôte", "Modèle CPU", "", "cpuinfo.model"),
    "threads": ("Hôte", "CPU logiques", "vCPU", "cpuinfo.cpus"),
    "total_ram": ("Hôte", "Mémoire physique", "Gio", "memory.total"),
    "swap_used": ("Hôte", "Swap utilisé", "Gio", "swap.used"),
    "kernel": ("Hôte", "Noyau", "", "current-kernel.release"),
    "guest_name": ("VM et LXC", "Nom", "", "name"),
    "guest_status": ("VM et LXC", "État", "", "status"),
    "guest_cpu": ("VM et LXC", "CPU", "%", "cpu"),
    "guest_ram": ("VM et LXC", "RAM utilisée", "Gio", "mem"),
    "guest_limit": ("VM et LXC", "RAM allouée", "Gio", "maxmem"),
    "guest_uptime": ("VM et LXC", "Depuis le démarrage", "s", "uptime"),
    "pool_status": ("Stockage", "État", "", "status"),
    "pool_used": ("Stockage", "Occupé", "Gio", "disk"),
    "pool_size": ("Stockage", "Capacité", "Gio", "maxdisk"),
    "pool_usage": ("Stockage", "Utilisation", "%", "disk"),
    "drive_model": ("Disques", "Modèle", "", "model"),
    "drive_health": ("Disques", "Santé", "", "health"),
    "drive_size": ("Disques", "Capacité", "Gio", "size"),
    "rx": ("Réseau", "Réception cumulée", "Mio", "in"),
    "tx": ("Réseau", "Émission cumulée", "Mio", "out"),
    "backup_start": ("Sauvegardes", "Début", "epoch", "starttime"),
    "backup_status": ("Sauvegardes", "Résultat", "", "status"),
}
NODE_FIELDS.update({k: (label, unit) for k, (_, label, unit, _) in PVE_FIELDS.items()})


def pve_rows(category, instance, source, metrics, quality="ok"):
    for metric in metrics:
        if metric.key not in PVE_FIELDS or PVE_FIELDS[metric.key][0] != category:
            continue
        row = dict(
            metric=metric.key,
            instance=instance,
            unit=metric.unit,
            quality=quality,
            value=None,
        )
        if quality == "ok":
            try:
                obj = source
                *path, key = PVE_FIELDS[metric.key][3].split(".")
                for part in path:
                    obj = obj[part]
                if not metric.unit:
                    value = obj[key]
                    if not isinstance(value, str) or not value:
                        raise ValueError
                    value = value[:128]
                    if metric.key == "backup_status":
                        value = "Réussie" if value == "OK" else "À vérifier"
                else:
                    if (
                        metric.unit == "Mio"
                        and isinstance(obj[key], str)
                        and re.fullmatch(r"[0-9]{1,20}", obj[key])
                    ):
                        value = int(obj[key])
                    else:
                        value = _number(obj, key)
                    if metric.key == "pool_usage":
                        value /= _number(obj, "maxdisk")
                    if metric.unit == "%" and value > 1:
                        raise ValueError
                    value = round(
                        value
                        * {"%": 100, "Gio": 2**-30, "Mio": 2**-20}.get(metric.unit, 1),
                        2,
                    )
                row["value"] = value
            except (TypeError, KeyError, ValueError, ZeroDivisionError, OverflowError):
                row["quality"] = "unavailable"
        yield row


SWITCH_MODELS = {
    "1920": "HP 1920",
    "2530": "HP 2530",
    "5120": "HP A5120",
    "5130": "HPE 5130",
    "1820": "OfficeConnect 1820",
    "6000": "Aruba CX 6000",
    "1930": "Instant On 1930",
    "1960": "Instant On 1960",
    "3120": "D-Link DGS-3120-24PC",
}
IDENTITY = {"sys_descr": "1.3.6.1.2.1.1.1.0", "sys_object_id": "1.3.6.1.2.1.1.2.0"}


# ARUBAWIRED-NETWORKING-OID R8N85A .. R8N89B, R9Y03A and D-Link product MIB.
PRODUCTS = {f"1.3.6.1.4.1.47196.4.1.1.1.{i}": "6000" for i in range(270, 281)}
PRODUCTS["1.3.6.1.4.1.171.10.117.1.2"] = "3120"


def recognize_switch(description, object_id):
    """Avoid inferring a product from the enterprise number or an ambiguous string."""
    oid = str(object_id or "").lstrip(".")
    text = str(description or "").upper()
    exact = PRODUCTS.get(oid)
    matches = set()
    if re.search(r"\bDGS[- ]3120[- ]24PC\b", text):
        matches.add("3120")
    if re.search(
        r"\b(?:HP|HPE|ARUBA|HEWLETT[- ]PACKARD|OFFICECONNECT|INSTANT ON)\b", text
    ):
        matches.update(
            re.findall(
                r"\bA?(1920|2530|5120|5130|1820|6000|1930|1960)(?=$|[- ,G])", text
            )
        )
    if exact:
        matches.add(exact)
    if len(matches) != 1:
        return None
    model = matches.pop()
    allowed = ("171",) if model == "3120" else ("11", "25506", "14823", "47196", "8072")
    if oid and not oid.startswith(tuple("1.3.6.1.4.1." + v + "." for v in allowed)):
        return None
    return model


@lru_cache(maxsize=1)
def _tls():
    return ssl.create_default_context()


def _number(row, key):
    value = row[key]
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not 0 <= value < 2**53
    ):
        raise ValueError
    return value


def node_values(nodes, metrics):
    if not isinstance(nodes, list) or not 0 < len(nodes) <= 256:
        raise ValueError
    result = []
    seen = set()
    for node in nodes:
        if not isinstance(node, dict) or node.get("type") != "node":
            raise ValueError
        name = node["node"]
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[a-zA-Z0-9._-]{1,63}", name)
            or name in seen
        ):
            raise ValueError
        seen.add(name)
        for metric in metrics:
            row = dict(metric=metric.key, instance=name, unit=metric.unit, quality="ok")
            try:
                if node.get("status") != "online":
                    raise ValueError
                key = metric.key
                if key == "uptime":
                    value = int(_number(node, key))
                else:
                    if key == "cpu":
                        ratio = _number(node, key)
                    else:
                        field = "mem" if key == "memory" else "disk"
                        ratio = _number(node, field) / _number(node, "max" + field)
                    if ratio > 1:
                        raise ValueError
                    value = round(ratio * 100, 2)
                row["value"] = value
            except (KeyError, ValueError, OverflowError, ZeroDivisionError):
                row.update(quality="unavailable", value=None)
            result.append(row)
    return result


async def proxmox(ip, access, metrics):
    host = f"[{ip}]" if ":" in ip else ip
    base = f"https://{host}:8006/api2/json"
    categories = {PVE_FIELDS[m.key][0] for m in metrics if m.key in PVE_FIELDS}
    url = (
        base
        + "/cluster/resources"
        + ("" if categories & {"VM et LXC", "Stockage"} else "?type=node")
    )
    headers = {
        "Authorization": "PVEAPIToken=" + access["username"] + "=" + access["auth"],
        "Accept-Encoding": "identity",
    }
    from monitoring.services.collector_tls import pinned_context

    pem = access.get("trusted_certificate")
    tls = (
        await asyncio.to_thread(pinned_context, pem)
        if pem
        else await asyncio.to_thread(_tls)
    )
    try:
        async with (
            asyncio.timeout(access["timeout_s"]) as budget,
            httpx.AsyncClient(
                verify=tls,
                trust_env=False,
                follow_redirects=False,
                timeout=access["timeout_s"],
            ) as client,
        ):

            async def fetch(url):
                async with client.stream("GET", url, headers=headers) as response:
                    if response.status_code in (401, 403):
                        raise PermissionError
                    if (
                        response.status_code != 200
                        or response.headers.get("content-encoding", "identity")
                        != "identity"
                    ):
                        raise ValueError
                    body = bytearray()
                    async for part in response.aiter_bytes():
                        if len(body) + len(part) > 1048576:
                            raise ValueError
                        body.extend(part)
                    return json.loads(body)["data"]

            try:
                resources = await fetch(url)
            except PermissionError:
                return [dict(metric=m.key, quality="auth_error") for m in metrics]
            if (
                not isinstance(resources, list)
                or len(resources) > 2048
                or any(not isinstance(r, dict) for r in resources)
            ):
                raise ValueError
            nodes = [r for r in resources if r.get("type") == "node"]
            result = node_values(nodes, [m for m in metrics if m.key not in PVE_FIELDS])
            for r in resources:
                kind = r.get("type")
                if kind in ("qemu", "lxc", "storage") and r.get("id"):
                    category = "Stockage" if kind == "storage" else "VM et LXC"
                    result.extend(pve_rows(category, str(r["id"])[:128], r, metrics))

            async def details(node, category, path, field):
                name = node["node"]
                try:
                    async with asyncio.timeout_at(deadline):
                        data = await fetch(base + "/nodes/" + name + "/" + path)
                    records = [data] if field is None else data
                    if not isinstance(records, list) or any(
                        not isinstance(r, dict) for r in records
                    ):
                        raise ValueError
                    rows = []
                    for r in records[:128]:
                        if field and not r.get(field):
                            continue
                        instance = (
                            name if not field else name + " · " + str(r[field])[:60]
                        )
                        if field == "dev" and r.get("vmid") is not None:
                            instance = (
                                name
                                + " · VM "
                                + str(r["vmid"])[:12]
                                + " · "
                                + str(r[field])[:40]
                            )
                        rows.extend(pve_rows(category, instance, r, metrics))
                    if len(records) > 128:
                        rows.extend(pve_rows(category, name, {}, metrics, "truncated"))
                    return rows
                except (
                    PermissionError,
                    ValueError,
                    KeyError,
                    TypeError,
                    httpx.HTTPError,
                    TimeoutError,
                ):
                    return list(pve_rows(category, name, {}, metrics, "unavailable"))

            paths = {
                "Hôte": ("status", None),
                "Disques": ("disks/list", "devpath"),
                "Réseau": ("netstat", "dev"),
                "Sauvegardes": ("tasks?typefilter=vzdump&limit=10", "starttime"),
            }
            # Keep completed measurements if a secondary endpoint stalls.
            deadline = budget.when()
            budget.reschedule(None)
            for node in nodes:
                if (
                    node.get("status") == "online"
                    and node["node"] not in (".", "..")
                    and asyncio.get_running_loop().time() < deadline
                ):
                    for rows in await asyncio.gather(
                        *(
                            details(node, k, *v)
                            for k, v in paths.items()
                            if k in categories
                        )
                    ):
                        result.extend(rows)
                else:
                    for category in categories.intersection(paths):
                        result.extend(
                            pve_rows(category, node["node"], {}, metrics, "unavailable")
                        )
            # Record an attempt even for a legitimately empty table.
            present = {r["metric"] for r in result}
            result.extend(
                dict(metric=m.key, quality="ok", skipped=True, value=None)
                for m in metrics
                if m.key not in present
            )
            return result
    except httpx.TimeoutException:
        raise TimeoutError from None

    except httpx.ConnectError as exc:
        # HTTPX wraps the OpenSSL failure through httpcore. Expose a stable
        # diagnostic, never the request, its headers or raw exception text.
        cause = exc
        for _ in range(6):
            if isinstance(cause, ssl.SSLCertVerificationError):
                break
            cause = cause.__cause__ or cause.__context__
            if cause is None:
                raise
        else:
            raise
        code = getattr(cause, "verify_code", None)
        if pem and code not in (9, 10):
            quality = "tls_changed"
        elif code in (18, 19, 20, 21):
            quality = "tls_untrusted"
        elif code in (62, 64):
            quality = "tls_identity"
        elif code in (9, 10):
            quality = "tls_expired"
        else:
            quality = "tls_invalid"
        return [dict(metric=m.key, quality=quality) for m in metrics]
