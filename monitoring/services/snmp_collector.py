"""Read-only SNMP collection. No inventory or HTTP dependencies."""

import asyncio

from monitoring.services.collector_protocols import (
    IDENTITY,
    SWITCH_MODELS,
    recognize_switch,
)

# Preserve the original import paths used by integrations.
from monitoring.services.collector_models import (
    Contract as Contract,
    Conversion as Conversion,
    Threshold as Threshold,
    Metric as Metric,
    Overrides as Overrides,
    Profile as Profile,
    destination as destination,
)


async def collect(metrics, read):
    values = []
    remaining = 1024 * 1024
    family = None
    identity = {}
    for m in sorted(metrics, key=lambda m: m.key not in IDENTITY):
        if m._family and m._family != family:
            values.append(
                dict(metric=m.key, instance="", quality="ok", value=None, skipped=True)
            )
            continue
        root = tuple(map(int, m.oid.split(".")))
        cursor = root
        start = len(values)
        for _ in range(256):
            quality, oid, raw = await read(cursor, m.kind)
            if quality == "ok" and m.kind == "table":
                if oid[: len(root)] != root:
                    quality = "unsupported"
                elif oid <= cursor:
                    quality = "invalid"
            elif quality == "ok" and oid != root:
                quality = "invalid"
            if quality == "unsupported" and len(values) > start:
                break
            instance = ".".join(map(str, oid[len(root) :])) if quality == "ok" else ""
            value = None
            if quality == "ok":
                try:
                    value = m.convert(raw)
                except (TypeError, ValueError):
                    quality = "invalid"
            if quality == "ok" and IDENTITY.get(m.key) == m.oid:
                identity[m.key] = value
                family = recognize_switch(
                    identity.get("sys_descr"), identity.get("sys_object_id", "")
                )
            remaining -= len(str(value).encode()) + len(instance) + 128
            if remaining < 0:
                return normalize(
                    metrics, values + [dict(metric=m.key, quality="truncated")]
                )
            values.append(
                dict(
                    metric=m.key,
                    instance=instance,
                    quality=quality,
                    value=value,
                    unit=m.unit,
                )
            )
            if (quality != "ok" and not instance) or m.kind == "scalar":
                break
            cursor = oid
        else:
            values.append(dict(metric=m.key, quality="truncated"))
    if identity and IDENTITY.keys() <= {m.key for m in metrics}:
        for row in values:
            if row["metric"] in IDENTITY and row["quality"] == "ok":
                row["model"] = SWITCH_MODELS.get(family, "Switch générique")
    return normalize(metrics, values)


def normalize(metrics, values):
    seen = {v["metric"] for v in values}
    values.extend(
        dict(metric=m.key, quality="truncated") for m in metrics if m.key not in seen
    )
    ratios = {m.key: m.conversion for m in metrics if m.conversion.dependencies()}
    index = {
        (r["metric"], r["instance"]): r["value"] for r in values if r["quality"] == "ok"
    }
    for row in values:
        conversion = ratios.get(row["metric"])
        if not conversion or row["quality"] != "ok" or row.get("skipped"):
            continue
        total, *parts = [
            index.get((key, row["instance"])) for key in conversion.dependencies()
        ]
        if (
            not total
            or total < 0
            or any(v is None or v < 0 for v in parts)
            or row["value"] < 0
        ):
            row.update(quality="invalid", value=None)
            continue
        amount = row["value"] + sum(parts)
        if amount > total:
            row.update(quality="invalid", value=None)
        else:
            used = total - amount if conversion.kind == "used_percent" else amount
            row["value"] = round(used * 100 / total, 2)
    return values


async def poll(ip, access, metrics):
    import pysnmp.hlapi.v3arch.asyncio as h
    from pysnmp.proto import errind, rfc1905

    engine = h.SnmpEngine()
    try:
        async with asyncio.timeout(20):
            if access["version"] == "v3":
                user = h.UsmUserData(
                    access["username"],
                    access["auth"],
                    access["privacy"],
                    authProtocol=h.USM_AUTH_HMAC96_SHA
                    if access.get("auth_protocol") == "sha1"
                    else h.USM_AUTH_HMAC192_SHA256,
                    privProtocol=h.USM_PRIV_CFB128_AES,
                )
            else:
                user = h.CommunityData(access["community"], mpModel=1)
            transport = h.Udp6TransportTarget if ":" in ip else h.UdpTransportTarget
            target = await transport.create(
                (ip, access.get("port", 161)),
                timeout=access.get("timeout_s", 3),
                retries=access.get("retries", 1),
            )
            stopped = None

            async def read(cursor, kind):
                nonlocal stopped
                if stopped:
                    return stopped, (), None
                command = h.get_cmd if kind == "scalar" else h.next_cmd
                error, status, _, bindings = await command(
                    engine,
                    user,
                    target,
                    h.ContextData(),
                    h.ObjectType(h.ObjectIdentity(cursor)),
                    lookupMib=False,
                )
                if error:
                    if isinstance(
                        error,
                        (
                            errind.AuthenticationError,
                            errind.AuthenticationFailure,
                            errind.DecryptionError,
                            errind.UnknownUserName,
                            errind.WrongDigest,
                        ),
                    ):
                        stopped = "auth_error"
                    elif error == errind.requestTimedOut:
                        stopped = "timeout"
                    return stopped or "unavailable", (), None
                if status or not bindings:
                    return "unavailable", (), None
                name, value = bindings[0]
                if isinstance(
                    value,
                    (
                        rfc1905.NoSuchInstance,
                        rfc1905.NoSuchObject,
                        rfc1905.EndOfMibView,
                    ),
                ):
                    return "unsupported", (), None
                return "ok", tuple(name), value.prettyPrint()

            return await collect(metrics, read)
    finally:
        engine.close_dispatcher()
