"""Read-only SNMP collection. No inventory or HTTP dependencies."""

import asyncio
import ipaddress
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Conversion(Contract):
    kind: Literal["identity", "ratio", "enum", "scale", "complement", "used_percent"] = "identity"
    capacity: str = ""
    choices: dict[str, str] = Field(default_factory=dict, max_length=256)
    factor: float = Field(default=1, allow_inf_nan=False)

    def dependencies(self):
        if self.kind == "used_percent":
            return [key.strip() for key in self.capacity.split(",")]
        return [self.capacity] if self.kind == "ratio" else []


class Threshold(Contract):
    below: float = Field(allow_inf_nan=False)
    recovery: float = Field(allow_inf_nan=False)
    consecutive: int = Field(default=2, ge=1, le=100)


class Metric(Contract):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=128)
    oid: str = Field(pattern=r"^[0-2](\.[0-9]+)+$", max_length=512)
    kind: Literal["scalar", "table"] = "scalar"
    type: Literal["text", "integer", "counter64", "boolean"] = "text"
    enabled: bool = True
    policy: Literal["inherit","inventory","monitoring","performance"] = "inherit"
    interval_s: int | None = Field(default=None, ge=30, le=86400)
    unit: str = Field(default="", max_length=32)
    conversion: Conversion = Field(default_factory=Conversion)
    threshold: Threshold | None = None
    category: str = Field(default="", max_length=48)
    display_order: int = Field(default=0, ge=0, le=999)
    highlight: bool | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.threshold and (self.type != "integer" or self.threshold.recovery <= self.threshold.below):
            raise ValueError("Seuil ou rétablissement invalide")
        parts = tuple(map(int, self.oid.split(".")))
        if (
            len(parts) > 128
            or max(parts) >= 2**32
            or (parts[0] < 2 and parts[1] > 39)
            or self.oid != ".".join(map(str, parts))
        ):
            raise ValueError("OID invalide")
        return self

    def convert(self, raw):
        if self.conversion.kind == "enum":
            if str(raw) not in self.conversion.choices:
                raise ValueError
            return self.conversion.choices[str(raw)]
        if self.type == "text":
            return str(raw)[:4096]
        if not re.fullmatch(r"-?\d{1,20}", str(raw)):
            raise ValueError
        number = int(raw)
        if self.type == "counter64":
            if not 0 <= number < 2**64:
                raise ValueError
            return str(number)
        if self.type == "boolean":
            if number not in (0, 1):
                raise ValueError
            return bool(number)
        if self.conversion.kind == "complement":
            if not 0 <= number <= 100:
                raise ValueError
            number = 100 - number
        if self.conversion.kind == "scale":
            number *= self.conversion.factor
        if abs(number) >= 2**53 or (
            self.unit == "%"
            and self.conversion.kind not in ("ratio", "used_percent")
            and not 0 <= number <= 100
        ):
            raise ValueError
        return number


class Overrides(Contract):
    credential_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    interval_s: int | None = Field(default=None, ge=30, le=86400)
    port: int | None = Field(default=None, ge=1, le=65535)
    timeout_s: int | None = Field(default=None, ge=1, le=10)
    retries: int | None = Field(default=None, ge=0, le=3)
    history: bool | None = None


class Profile(Overrides):
    manufacturer: str = Field(default="", max_length=100)
    device_type: str = Field(default="", max_length=100)
    description: str = Field(default="", max_length=500)
    schema_version: Literal[1] = 1
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=128)
    protocol: Literal["snmp"] = "snmp"
    metrics: list[Metric] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def unique(self):
        if not any(m.enabled for m in self.metrics) or len({m.key for m in self.metrics}) != len(
            self.metrics
        ):
            raise ValueError("Clé de métrique dupliquée")
        for m in self.metrics:
            refs = m.conversion.dependencies()
            if len(set(refs)) != len(refs):
                raise ValueError("Référence dupliquée")
            for ref in refs:
                if m.type != "integer" or not any(
                    c.key == ref
                    and (not m.enabled or c.enabled)
                    and c.kind == m.kind
                    and c.type == "integer"
                    and c.conversion.kind == "identity"
                    and c.interval_s == m.interval_s
                    for c in self.metrics
                ):
                    raise ValueError("Capacité incompatible")
            if m.conversion.kind in ("scale", "complement") and m.type != "integer":
                raise ValueError
            if m.conversion.kind == "enum" and m.type != "text":
                raise ValueError
        return self


def destination(address, networks):
    ip = ipaddress.ip_address(address)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if (
        ip.is_loopback
        or ip.is_multicast
        or ip.is_link_local
        or ip.is_unspecified
        or ip.is_reserved
        or "%" in str(ip)
    ):
        raise ValueError("Destination interdite")
    for item in networks:
        net = ipaddress.ip_network(item)
        if ip in net and (
            ip.version == 6 or net.prefixlen >= 31 or ip not in (net.network_address, net.broadcast_address)
        ):
            return str(ip)
    raise ValueError("Destination hors périmètre")


async def collect(metrics, read):
    values = []
    remaining = 1024 * 1024
    for m in metrics:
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
            remaining -= len(str(value).encode()) + len(instance) + 128
            if remaining < 0:
                return normalize(metrics, values + [dict(metric=m.key, quality="truncated")])
            values.append(dict(metric=m.key, instance=instance, quality=quality, value=value, unit=m.unit))
            if (quality != "ok" and not instance) or m.kind == "scalar":
                break
            cursor = oid
        else:
            values.append(dict(metric=m.key, quality="truncated"))
    return normalize(metrics, values)


def normalize(metrics, values):
    seen = {v["metric"] for v in values}
    values.extend(dict(metric=m.key, quality="truncated") for m in metrics if m.key not in seen)
    ratios = {m.key: m.conversion for m in metrics if m.conversion.dependencies()}
    index = {(r["metric"], r["instance"]): r["value"] for r in values if r["quality"] == "ok"}
    for row in values:
        conversion = ratios.get(row["metric"])
        if not conversion or row["quality"] != "ok":
            continue
        total, *parts = [index.get((key, row["instance"])) for key in conversion.dependencies()]
        if not total or total < 0 or any(v is None or v < 0 for v in parts) or row["value"] < 0:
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
                if isinstance(value, (rfc1905.NoSuchInstance, rfc1905.NoSuchObject, rfc1905.EndOfMibView)):
                    return "unsupported", (), None
                return "ok", tuple(name), value.prettyPrint()

            return await collect(metrics, read)
    finally:
        engine.close_dispatcher()
