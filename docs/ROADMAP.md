# Roadmap verifiee

Cette feuille ne reprend que les travaux non confirmes par le code ou explicitement proposes.

## Moteur no-code

**Etat : partiel.** Les services, schemas, relations, records, import/export et doublons existent. Restent des ameliorations proposees : index de recherche dedie, audit metier complet, extraction des credentials hors des valeurs JSON et decoupage additionnel du frontend. Voir [modules/no_code.md](modules/no_code.md).

## Collecteur universel

**Etat : projete.** Le prochain jalon envisage un moteur extensible avec SNMPv3 et profils generique/Synology. SSH, WinRM et REST ne sont pas inclus dans ce jalon. Voir [modules/collector_snmp.md](modules/collector_snmp.md).

## Automatisation des sauvegardes de configuration

**Etat : partiel.** Le runner de synchronisation automatique est operationnel avec des frequences persistantes. Le rapprochement avec un moteur d'automation generique reste une evolution a cadrer sans changer le contrat actuel.

## Cartographie 3D des equipements

**Etat : partiel, fonds locaux et legende.** Activation et GPS no-code, GeoJSON authentifie, viewer Cesium, Plan IGN et orthophotos locaux implementes. Legende partagee, selection des informations au survol et heritage des couleurs de listes implementes. Restent le relief, les batiments 3D et la carte generale entre modules. Recette utilisateur authentifiee encore requise. CTM et synchronisation OVH restent hors de cette phase. Voir [modules/cartographie_3d.md](modules/cartographie_3d.md).

## Marches et commandes

**Etat : specification.** Le besoin est archive comme cahier des charges et n'est pas presente comme module livre.
