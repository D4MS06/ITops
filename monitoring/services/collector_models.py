"""Shared profile, measurement and approved address contracts."""

import ipaddress
import re
from typing import Literal
from pydantic import PrivateAttr, BaseModel, ConfigDict, Field, model_validator
from monitoring.services.collector_protocols import IDENTITY, NODE_FIELDS, SWITCH_MODELS


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Conversion(Contract):
    kind: Literal[
        "identity", "ratio", "enum", "scale", "complement", "used_percent"
    ] = "identity"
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
    _family: str = PrivateAttr(default="")
    oid: str = Field(default="", pattern=r"^(?:[0-2](\.[0-9]+)+)?$", max_length=512)
    kind: Literal["scalar", "table"] = "scalar"
    type: Literal["text", "integer", "counter64", "boolean"] = "text"
    enabled: bool = True
    policy: Literal["inherit", "inventory", "monitoring", "performance"] = "inherit"
    interval_s: int | None = Field(default=None, ge=30, le=86400)
    unit: str = Field(default="", max_length=32)
    conversion: Conversion = Field(default_factory=Conversion)
    threshold: Threshold | None = None
    category: str = Field(default="", max_length=48)
    display_order: int = Field(default=0, ge=0, le=999)
    highlight: bool | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.threshold and (
            self.type != "integer" or self.threshold.recovery <= self.threshold.below
        ):
            raise ValueError("Seuil ou rétablissement invalide")
        if not self.oid:
            return self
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
    protocol: Literal["snmp", "proxmox"] = "snmp"
    parent_code: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,63}$")
    switch_family: str | None = None
    detect_switch: bool = False
    metrics: list[Metric] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def unique(self):
        if not any(m.enabled for m in self.metrics) or len(
            {m.key for m in self.metrics}
        ) != len(self.metrics):
            raise ValueError("Clé de métrique dupliquée")
        if self.parent_code == self.code or (
            self.switch_family is not None
            and (
                self.switch_family not in SWITCH_MODELS
                or not self.parent_code
                or self.detect_switch
            )
        ):
            raise ValueError("Héritage invalide")
        if self.protocol == "proxmox":
            if self.detect_switch or self.switch_family or self.port != 8006:
                raise ValueError("Configuration Proxmox invalide")
            for m in self.metrics:
                if (
                    m.oid
                    or m.key not in NODE_FIELDS
                    or m.kind != "table"
                    or m.type != ("integer" if NODE_FIELDS[m.key][1] else "text")
                    or m.conversion.kind != "identity"
                    or m.unit != NODE_FIELDS[m.key][1]
                ):
                    raise ValueError("Mesure Proxmox invalide")
        elif any(not m.oid for m in self.metrics):
            raise ValueError("OID requis")
        if (
            self.detect_switch
            and not IDENTITY.items()
            <= {
                m.key: m.oid
                for m in self.metrics
                if m.enabled
                and m.kind == "scalar"
                and m.type == "text"
                and m.conversion.kind == "identity"
            }.items()
        ):
            raise ValueError("Identité du switch requise")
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
            ip.version == 6
            or net.prefixlen >= 31
            or ip not in (net.network_address, net.broadcast_address)
        ):
            return str(ip)
    raise ValueError("Destination hors périmètre")
