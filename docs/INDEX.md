# Documentation ITops

Lire ce fichier pour orienter une intervention, puis consulter uniquement les documents lies au besoin.

- [ARCHITECTURE.md](ARCHITECTURE.md) - couches, frontieres et composants structurants. A lire avant un changement transversal.
- [INTERFACE_MIGRATION.md](INTERFACE_MIGRATION.md) - migration graphique par composants partages ; phases 0 a 6, evolutions ergonomiques et audit de consolidation du 2 decembre ; plan sequentiel, nettoyage, recette reproductible et limites de validation authentifiee.
- [CONVENTIONS.md](CONVENTIONS.md) - contrats techniques et pratiques appliquees. A lire avant de creer une route, un service ou un composant partage.
- [CURRENT_STATE.md](CURRENT_STATE.md) - fonctions confirmees, limites et renvois. A lire pour estimer le perimetre reel.
- [ROADMAP.md](ROADMAP.md) - travaux explicitement restants ou proposes. A lire pour une evolution non encore implementee.
- [modules/monitoring.md](modules/monitoring.md) - inventaire reseau, supervision et configurations. A lire pour Monitoring ou Equipements reseau.
- [modules/no_code.md](modules/no_code.md) - services dynamiques, relations et import/export. A lire pour les modules no-code et annuaires.
- [modules/attachments.md](modules/attachments.md) - contrat actuel des documents lies et extension projetee des pieces jointes no-code.
- [modules/collector_snmp.md](modules/collector_snmp.md) - collecte multiprotocole SNMP et Proxmox VE, état de recette et limites.
- [modules/cartographie_3d.md](modules/cartographie_3d.md) - Cesium, GPS, GeoJSON, fonds IGN locaux et legende partages ; apercu et heritage des couleurs configurables ; relief, batiments 3D et carte generale restant a implementer. Reutilisation CTM ulterieure.
- [caddy_reverse_proxy.md](caddy_reverse_proxy.md) - exploitation du reverse proxy Caddy. A lire pour un deploiement HTTPS.

`archive/` contient les analyses, audits et specifications remplacees ou historiques. Elles ne sont pas des references d'implementation sans verification du code.

- [Maintenance multi-OS des serveurs, projet futur](modules/maintenance_multi_os.md)
