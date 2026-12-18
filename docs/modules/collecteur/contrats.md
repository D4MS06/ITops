# Contrats techniques proposés

Annexe du [dossier principal](../collector_snmp.md). Les contrats cibles
figurent après le relevé de l'implémentation actuelle.

## Interface effectivement disponible dans la branche

Les routes sont dans `monitoring/api/collectors.py`. Toutes utilisent la
session ITops. Les actions techniques requièrent le rôle administrateur ou
la permission `configure` de `snmp`. Les mutations de configuration et les
décisions sont réservées aux administrateurs. Les fiches restent soumises
aux permissions du module et les changements aux droits de mise à jour.

| Route | Fonctionnement actuel |
| --- | --- |
| GET /collectors/status | Révision globale, pause, modèles, profils et affectations accessibles. Références d'accès par code pour les administrateurs |
| GET /collectors/targets | Triplets source, module et fiche activés pour les actions des inventaires |
| GET /collectors/runs | Agrégats sur 24 h et 100 dernières exécutions accessibles |
| GET /collectors/record | Projection pour une fiche identifiée par source, module, record_id. Lecture du module requise |
| WS /collectors/ws | Session et triplet transmis dans le premier message. Séquences par affectation, accusé de réception, relecture après changement |
| POST /collectors/profiles, /collectors/credentials, /collectors/bindings | Corps avec revision et value. Pour retirer une définition, transmettre son code dans value et remove à vrai |
| POST /collectors/paused | Révision et valeur booléenne. Le test reste accessible pendant la pause |
| POST /collectors/import | Validation stricte du contenu JSON dans content. L'utilisateur enregistre ensuite le profil prévisualisé. L'export est local via shared_download.js |
| POST /collectors/preview, /collectors/refresh, /collectors/due | Code d'affectation dans code. Respectivement test sans écriture métier, demande manuelle et vérification des échéances |
| POST /collectors/batch | Liste targets de 1 à 100 objets source, module, record_id. Validation avant exécution puis réponse synchrone avec résultat par affectation |
| POST /collectors/latest, /collectors/history, /collectors/events | Code dans code. Dernière mesure, 100 derniers échantillons ou 100 dernières transitions |
| POST /collectors/decision | code, sequence, metric et booléen accept. Une proposition périmée ou déjà traitée renvoie un conflit |

Une affectation comporte un code, une source `device` ou `custom`, le module,
record_id, address_field, approved_ip, profile_id et credential_id. Les deux
dernières références sont les codes des définitions. Les dictionnaires
mappings et modes sont indexés par clé de métrique. Les champs owner et
generation sont fixés côté serveur. Les définitions sont regroupées dans
collector_state avec contrôle de révision. Les autres tables du bootstrap
sont collector_managed, collector_samples, collector_runs et collector_events.
Les cinq tables sont additives. La configuration reste indépendante d'AD.

## Cible de conception

## Architecture et points d'intégration

- Composer dans `monitoring/api/app.py` via `ApiServices` et `_build_lifespan`.
  Un seul service orchestre test, demande manuelle et échéance. Réutiliser le
  cycle de vie des tâches existantes, annuler puis attendre à l'arrêt.
- Placer le domaine dans `monitoring/services`. Un adaptateur de module
  expose schéma autorisé, lecture paginée, identité stable, version et
  application conditionnelle d'un patch. Identités natives (device_type,
  device_id) ou personnalisées (service_code, record_id), toujours qualifiées
  par le type de source. Extraire les contrôles communs de `update_device`
  et des écritures de fiches avant toute seconde utilisation.
- Un pilote reçoit une cible validée, une référence d'accès résolue juste
  avant lecture, un plan de lectures et une échéance. Il renvoie des
  observations par clé technique et instance. Il ignore les modules, SQL et
  HTTP. Premier pilote asynchrone SNMPv3 authPriv en lecture seule. Évaluer
  PySNMP dans un environnement isolé, vérifier compatibilité Python, chiffrement,
  annulation et chargement dans l’environnement Python Linux avant de fixer la dépendance. SNMPv2c
  facultatif ensuite, activation explicite par cible sans repli automatique.
  Préserver le diagnostic historique et son contrat. Aucune commande externe
  contenant un secret pour le nouveau moteur.
- `monitoring/storage/mariadb_manager.py:save_sync_source_profile` requiert
  notamment une base de recherche et des attributs d'annuaire. Conserver ce
  contrat AD. Réutiliser bootstrap, transactions et accès MariaDB, isoler
  les définitions de mesures qui ont un cycle de vie indépendant.

## Formats versionnés

Exemple de fichier de profil pour tests simulés. Les OID de cette fixture
sont fictifs. Ne pas l'utiliser comme profil livré.

```json
{
  "schema_version": 1,
  "code": "fixture",
  "label": "Collecteur simulé",
  "protocol": "snmp",
  "metrics": [
    {"key":"level","label":"Niveau","kind":"scalar","oid":"1.0.0.1.0","type":"integer","unit":"%","interval_s":900,"conversion":{"kind":"identity"}}
  ]
}
```

Exemple d'affectation. Les références sont des identifiants fictifs.

```json
{
  "source":"custom","module":"copieurs","group":"consommables",
  "priority":10,"condition":{"field":"marque","op":"eq","value":"canon"},
  "profile_id":"p1","credential_id":"c1","address_field":"ip",
  "enabled":false,
  "mappings":[{"metric":"level","field":"niveau","mode":"dynamic","history":false}]
}
```

- Schémas stricts dans `monitoring/api/schemas.py`. Rejeter attributs inconnus,
  versions inconnues, clés dupliquées, OID non numériques ou invalides,
  contenu exécutable et types incompatibles. Clés stables en minuscules ASCII,
  chiffres et souligné, longueur 1 à 64. Import limité à 1 Mio et 128 métriques.
  Export limité au format profil, sans identifiant interne ni affectation.
- Types `text/integer/decimal/boolean/enum/counter64`. Encodage décimal en
  chaîne pour compteurs 64 bits côté web. Conversion par identité, facteur
  décimal, dictionnaire fermé ou ratio niveau/capacité de même instance.
  Diviseur nul, sentinelle inconnue, dépassement et unité incompatible donnent
  une qualité invalide. Interdire arrondis implicites et expressions libres.
  Modes `dynamic/fill/sync/managed/review` dans l'ordre du cahier des charges.
- Pour `table`, déclarer racine, colonnes et clé d'instance. Lecture bornée
  au sous-arbre, arrêt sur index stagnant, limite ou fin. Joindre par index,
  jamais par position. Signaler une table tronquée, conserver les anciennes
  instances comme périmées, ne déduire aucune suppression d'un résultat partiel.
- Observation normalisée = metric, instance (chaîne vide pour scalaire),
  value, unit, quality, observed_at UTC, run_id, generation, sequence.
  Qualités `ok/unsupported/invalid/timeout/auth_error/unavailable/truncated`.
  Pas de valeur exploitable hors `ok`. Conserver séparément dernier essai et
  dernière réussite. Un résultat mixte est partiel.

## Persistance MariaDB

Étendre `monitoring/storage/mariadb_bootstrap.py` et les migrations
idempotentes existantes. Modèle logique, préfixe proposé `collector_`.
Identifiants opaques, révision entière pour mutations concurrentes, UTC
avec précision suffisante pour ordonner les observations.

| Ensemble | Clés, contenu et contraintes |
| --- | --- |
| profiles | id, code unique, révision, définition JSON validée, état, auteur |
| credentials | id, libellé, version SNMP, révision, référence coffre, état et périmètre |
| bindings | id, source, module, groupe, priorité, condition, profil et accès en références protégées, mappings JSON, actif, révision. Unicité par source/module/groupe/priorité |
| targets | id, périmètre, IP canonique, port, contexte et accès. Unicité sur cette combinaison |
| subscriptions | affectation, identité fiche, cible, génération, échéance. Unicité affectation/fiche, index échéance et cible |
| runs | id, cible, état, séquence, début/fin, bail, bilan expurgé, index état/échéance. Lier chaque demande aux abonnements concernés |
| latest | abonnement, métrique, instance uniques, génération, séquence, dernier essai et dernière valeur valide datée |
| history | même clé plus séquence unique, valeur et date. Index par série/date et par date pour rétention |
| proposals | fiche qualifiée, champ, version, abonnement et séquence, valeur proposée, statut |
| events | clé idempotente abonnement/génération/séquence/règle/instance, état de livraison, tentatives et prochaine échéance |

Recalculer les abonnements après modification de fiche, règle, profil,
accès ou schéma et au démarrage par pages. Incrémenter la génération si
l'origine change. Masquer immédiatement les anciennes valeurs. Une suppression
de fiche ou module désactive les abonnements et retire les affectations
devenues sans module. Conserver les profils et appliquer la rétention aux
mesures orphelines sans les rendre accessibles via un identifiant réutilisé.
Créer les tables sans activer de cible. Tester base vide et mise à niveau
deux fois. Aucun DDL destructif au retour arrière.

## API proposée sous /collectors

| Méthode et chemin relatif | Contrat |
| --- | --- |
| GET, POST /profiles, /credentials, /bindings | Listes paginées filtrées ou création inactive, métadonnées publiques uniquement |
| GET, PUT, DELETE /{collection}/{id} | Détail, remplacement ou retrait avec révision attendue pour mutations |
| POST /profiles/import/preview et /profiles/import/apply | Même validation, empreinte du contenu et contrôle des collisions à l'application |
| GET /profiles/{id}/export | Profil portable après autorisation |
| POST /preview | Profil ou brouillon, référence d'accès et fiche autorisée, retour borné sans persistance métier |
| POST /refresh | Source, module, identifiants de fiches, clé de requête. 202 avec identifiant de suivi |
| POST /latest | Lecture en lot par source, module et fiches, séquence et qualité par mesure |
| GET /history, /runs, /status | Série bornée avec curseur, suivi filtré ou agrégats autorisés |
| POST /proposals/{id}/decision | Accepter ou refuser avec version attendue |
| POST /pause et /resume | Suspension ou reprise globale SNMP auditée |

Session et permissions existantes pour chaque route. Réponses usuelles
401/403, 404 hors périmètre, 409 conflit ou dépendance, 422 validation,
429 quota et 503 service suspendu. Erreurs structurées avec code stable,
champ et message filtré. Ne jamais renvoyer les entrées sensibles dans une
erreur de validation. Contrôler chaque fiche avant mise en file, refuser le
lot entier si une fiche est interdite. Limite initiale de 100 fiches par lot.

Réutiliser l'infrastructure de `/monitoring/ws` en séparant les abonnements
par droits. Si elle impose l'accès Monitoring, extraire le transport commun
et exposer un canal Collecteurs autorisé indépendamment. Publier après commit
une invalidation minimale (source, module, fiche, séquence). Relire en lot,
ignorer les séquences dépassées et réconcilier à la reconnexion.
