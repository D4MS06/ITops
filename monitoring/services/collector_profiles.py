"""Inactive templates, copied into the normal profile editor before use."""

from monitoring.services.collector_protocols import NODE_FIELDS, IDENTITY, PVE_FIELDS
from monitoring.services.collector_models import Conversion, Metric, Profile


def table(key, label, oid, kind="integer"):
    return Metric(key=key, label=label, oid=oid, kind="table", type=kind)


def templates():
    return [
        Profile(
            code="generic_snmp",
            label="Système et interfaces",
            metrics=[
                Metric(
                    key="name",
                    label="Nom système",
                    oid="1.3.6.1.2.1.1.5.0",
                    interval_s=86400,
                ),
                Metric(
                    key="uptime",
                    label="Durée de fonctionnement",
                    oid="1.3.6.1.2.1.1.3.0",
                    type="integer",
                    unit="cs",
                ),
                table("interface", "Interface", "1.3.6.1.2.1.2.2.1.2", "text"),
                table("state", "État opérationnel", "1.3.6.1.2.1.2.2.1.8"),
            ],
        ),
        synology(),
        _host(),
        _host(proxmox=True),
        Profile(
            code="proxmox_api",
            label="Proxmox VE",
            protocol="proxmox",
            port=8006,
            history=True,
            device_type="Hyperviseur",
            manufacturer="Proxmox",
            description="Supervision des hyperviseurs Proxmox VE",
            metrics=[
                Metric(
                    key=k,
                    label=label,
                    unit=unit,
                    kind="table",
                    type="integer" if unit else "text",
                    category=PVE_FIELDS[k][0] if k in PVE_FIELDS else "Nœuds",
                    policy="inventory"
                    if k
                    in {
                        "processor",
                        "threads",
                        "version",
                        "total_ram",
                        "kernel",
                        "drive_model",
                        "drive_size",
                    }
                    else "performance"
                    if unit in ("%", "Mio", "Gio") or k == "uptime"
                    else "monitoring",
                )
                for k, (label, unit) in NODE_FIELDS.items()
            ],
        ),
        Profile(
            code="switch_auto",
            label="Switch · Détection automatique",
            device_type="Switch",
            detect_switch=True,
            history=True,
            description="Détection par sysObjectID et sysDescr. Profil générique en cas de doute.",
            metrics=[
                Metric(
                    key="sys_descr",
                    label="Système",
                    oid=IDENTITY["sys_descr"],
                    highlight=True,
                    policy="inventory",
                ),
                Metric(
                    key="sys_object_id",
                    label="Identifiant matériel",
                    oid=IDENTITY["sys_object_id"],
                    policy="inventory",
                ),
                Metric(
                    key="name",
                    label="Nom",
                    oid="1.3.6.1.2.1.1.5.0",
                    policy="inventory",
                    highlight=True,
                ),
                Metric(
                    key="port_count",
                    label="Interfaces",
                    oid="1.3.6.1.2.1.2.1.0",
                    type="integer",
                    highlight=True,
                ),
                table("interface", "Interface", "1.3.6.1.2.1.2.2.1.2", "text"),
                table(
                    "link",
                    "État opérationnel (1 actif, 2 inactif)",
                    "1.3.6.1.2.1.2.2.1.8",
                ),
            ],
        ),
        Profile(
            code="generic_printer",
            label="Impression",
            metrics=[
                table("counter", "Compteur", "1.3.6.1.2.1.43.10.2.1.4", "counter64"),
                table("supply", "Consommable", "1.3.6.1.2.1.43.11.1.1.6", "text"),
                table("capacity", "Capacité", "1.3.6.1.2.1.43.11.1.1.8"),
                Metric(
                    key="level",
                    label="Niveau",
                    oid="1.3.6.1.2.1.43.11.1.1.9",
                    kind="table",
                    type="integer",
                    unit="%",
                    conversion={"kind": "ratio", "capacity": "capacity"},
                ),
            ],
        ),
    ]


def _resources():
    return [
        Metric(
            key="cpu",
            label="Utilisation CPU",
            oid="1.3.6.1.4.1.2021.11.11.0",
            type="integer",
            unit="%",
            highlight=True,
            conversion=Conversion(kind="complement"),
        ),
        Metric(
            key="memory",
            label="RAM utilisée hors cache et tampons",
            oid="1.3.6.1.4.1.2021.4.6.0",
            type="integer",
            unit="%",
            highlight=True,
            conversion=Conversion(
                kind="used_percent", capacity="ram_total,ram_buffers,ram_cached"
            ),
        ),
        Metric(
            key="cores",
            label="Charge CPU",
            oid="1.3.6.1.2.1.25.3.3.1.2",
            kind="table",
            type="integer",
            unit="%",
            category="Processeurs",
        ),
        *[
            Metric(
                key=key,
                label=label,
                oid=f"1.3.6.1.4.1.2021.4.{suffix}.0",
                type="integer",
                unit="Kio",
                category="Mémoire",
            )
            for key, label, suffix in [
                ("ram_total", "Mémoire physique", 5),
                ("ram_buffers", "Tampons", 14),
                ("ram_cached", "Cache", 15),
            ]
        ],
    ]


def _host(*, proxmox=False):
    storage = "1.3.6.1.2.1.25.2.3.1."
    metrics = [
        Metric(
            key="name", label="Nom système", oid="1.3.6.1.2.1.1.5.0", highlight=True
        ),
        Metric(key="kernel", label="Description du système", oid="1.3.6.1.2.1.1.1.0"),
        Metric(
            key="host_uptime",
            label="Depuis le démarrage de l’hôte",
            oid="1.3.6.1.2.1.25.1.1.0",
            type="integer",
            unit="cs",
        ),
        *_resources(),
        Metric(
            key="processes",
            label="Processus",
            oid="1.3.6.1.2.1.25.1.6.0",
            type="integer",
            highlight=True,
        ),
        table("pool", "Ressource", storage + "3", "text"),
        table("blocks", "Capacité en unités d’allocation", storage + "5"),
        Metric(
            key="occupation",
            label="Occupation",
            oid=storage + "6",
            kind="table",
            type="integer",
            unit="%",
            conversion=Conversion(kind="ratio", capacity="blocks"),
        ),
        table("interface", "Interface", "1.3.6.1.2.1.2.2.1.2", "text"),
        table("link", "État opérationnel (1 actif, 2 inactif)", "1.3.6.1.2.1.2.2.1.8"),
    ]
    for metric in metrics:
        if metric.key in {"pool", "blocks", "occupation"}:
            metric.category = "Stockage"
        elif metric.key in {"interface", "link"}:
            metric.category = "Réseau"
        if metric.key in {"name", "kernel"}:
            metric.policy = "inventory"
            metric.interval_s = 86400
        elif metric.key in {"cpu", "memory", "cores", "processes", "occupation"}:
            metric.policy = "performance"
        else:
            metric.policy = "monitoring"
    return Profile(
        code="proxmox_ve" if proxmox else "linux",
        label="Proxmox VE · SNMP" if proxmox else "Linux",
        device_type="Hyperviseur" if proxmox else "Serveur",
        description="Hôte Net-SNMP, CPU, mémoire, processus, stockage et interfaces."
        + (" Hors VM, conteneurs et cluster." if proxmox else ""),
        history=True,
        metrics=metrics,
    )


def synology():
    def system(key, label, suffix, unit="", text=False):
        return Metric(
            key=key,
            label=label,
            oid="1.3.6.1.4.1.6574.1." + suffix + ".0",
            unit=unit,
            type="text" if text else "integer",
            interval_s=86400 if text else None,
        )

    disk = "1.3.6.1.4.1.6574.2.1.1."
    raid = "1.3.6.1.4.1.6574.3.1.1."
    profile = Profile(
        history=True,
        code="synology_dsm",
        label="Synology DSM",
        manufacturer="Synology",
        device_type="NAS",
        description="État du NAS, utilisation des ressources, disques et stockage RAID. Disponibilité selon DSM et le matériel.",
        metrics=[
            system("system", "État système", "1"),
            system("temperature", "Température", "2", "°C"),
            system("power", "Alimentation", "3"),
            system("fan", "Ventilateur système", "4.1"),
            system("model", "Modèle", "5.1", text=True),
            system("serial", "Numéro de série", "5.2", text=True),
            system("dsm", "Version DSM", "5.3", text=True),
            *_resources(),
            table("disk", "Disque", disk + "2", "text"),
            table("disk_model", "Modèle du disque", disk + "3", "text"),
            table("state", "État du disque", disk + "5"),
            Metric(
                key="disk_temp",
                label="Température du disque",
                oid=disk + "6",
                kind="table",
                type="integer",
                unit="°C",
            ),
            table("raid", "Nom du stockage", raid + "2", "text"),
            table("raid_status", "État RAID", raid + "3"),
            table("raid_free", "Capacité disponible", raid + "4", "counter64"),
            table("raid_total", "Capacité totale", raid + "5", "counter64"),
        ],
    )

    for m in profile.metrics:
        if m.key in {
            "model",
            "serial",
            "dsm",
            "disk",
            "disk_model",
            "raid",
            "ram_total",
        }:
            m.policy = "inventory"
        elif m.key in {
            "temperature",
            "cpu",
            "memory",
            "cores",
            "disk_temp",
            "raid_free",
            "raid_total",
        }:
            m.policy = "performance"
        else:
            m.policy = "monitoring"
        if m.key == "state":
            m.interval_s = 900
        if m.key in {"raid_free", "raid_total"}:
            m.interval_s = 3600
    return profile
