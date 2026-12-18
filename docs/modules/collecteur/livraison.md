# Plan de développement et de recette

Annexe du [dossier principal](../collector_snmp.md). Ce fichier est le point
de reprise unique du chantier.

## Cible de livraison

ITops est un portail web hébergé sous Linux. Suivre le [README](../../../README.md) pour l’installation Debian et les mises à jour. Vérifier les dépendances Python de `requirements.txt`, le service systemd, l’accès depuis le navigateur et la collecte sur une cible de test autorisée. Les essais locaux historiques ne valident pas la production Linux.

## Compatibilité Debian 12

Avec Python 3.11.2 de Debian 12, les deux manifestes sélectionnent PySNMP 7.1.32. À partir de Python 3.11.5, ils conservent la version 7.1.37. La sélection est automatique dans le venv du service. Une interruption à l’étape 3 de la mise à jour peut laisser Git sur la nouvelle branche avant le redémarrage du service. Après publication du correctif, relancer le script de mise à jour en indiquant explicitement la branche voulue.

## Audit du 18 décembre 2026

Branche locale `feature/collecteur-snmp`. Comptes techniques AD réservés au type Standard, identifiants SNMP locaux mutualisables. Le transfert effectué avant cet audit sur Syno-Info a conservé la référence du coffre et produit 30 valeurs valides. Aucun autre équipement réel testé. L’historisation du NAS est désactivée.

Les tests isolés couvrent le refus de modification des attributs AD, la migration d’un rattachement, le renommage sans rotation de secrets, la désactivation de la règle OS et la conservation de la série lors d’une approbation identique. Dans Chrome, le volet partagé lance une seule lecture à l’ouverture pour un utilisateur autorisé, conserve les valeurs lors d’un échec et se déploie sur toute la largeur. La lecture seule reste disponible sans interrogation. Le graphique sépare les séries par métrique et instance et interrompt le tracé en cas de mesure invalide.

Recette finale sur instance MariaDB jetable avec les options d’intégration et de charge activées. 814 tests Python réussis en 92,23 secondes, aucun ignoré, aucun avertissement. 196 tests JavaScript réussis, aucun ignoré. Charge simulée sur 500 cibles et 31 cycles. PySNMP 7.1.37, cryptography 50.0.2 et FastAPI 0.128.8. Contrôles de syntaxe JavaScript, Ruff sur les nouveaux fichiers Python, pip check et git diff --check réussis. Les 22 signalements Ruff des fichiers suivis se trouvent hors des lignes modifiées.

L’audit ne qualifie ni la mise à niveau d’une ancienne base ni le déploiement Linux. Les limites de la matrice T01 à T17 ci-dessous restent applicables, avec l’essai ponctuel sur Syno-Info en complément de T16.

## Mise à jour du 17 décembre 2026

L'entrée SNMP ouvre les profils. Les options du moteur, du profil et de la
fiche sont héritées. L'éditeur utilise le TreeView partagé et une modale enfant
par métrique. Le modèle DSM comprend désormais 18 métriques. Les essais ciblés
ont donné 24 tests Python et 194 tests JavaScript réussis, avec Chrome, MariaDB
temporaire, charge simulée et agent local. La recette matérielle reste reportée.

### Affectations par OS

Test de l’éditeur partagé et de la priorité fiche / OS, avec rejet après
changement d’adresse ou d’OS. 25 tests Python ciblés et 194 JavaScript
réussis. Sur le seul NAS pilote autorisé, la découverte SNMPv3 sur UDP 161
a reçu une réponse. Aucune mesure authentifiée validée à cette étape.
Le pilote général et les autres équipements restent hors périmètre.

## Journal de réalisation du 16 décembre 2026

Branche locale `feature/collecteur-snmp`. Aucun essai sur le parc. Les
preuves ci-dessous sont partielles jusqu'à la recette matérielle.

| Lot | Réalisation et limites |
| --- | --- |
| L0 | Python 3.12.10 et PySNMP 7.1.37 testés en environnement local |
| L1 | Tables additives collector_state, collector_managed, collector_samples, collector_runs et collector_events. Configuration versionnée, références vers ApplicationSecretsVault. Double bootstrap sur MariaDB 12.2 jetable |
| L2 | GET et NEXT asynchrones v3 SHA-256/AES, v2c explicite, bornes et conversions. Tests sur agent éphémère en boucle locale en Python. L'essai chiffré a nécessité de remplacer cryptography 44.0.3 par 50.0.2 |
| L3 | Synchronisation > SNMP, formulaires partagés, import/export JSON, diagnostic et planification. Administration globale pour les mutations, permission configure du module snmp pour la consultation technique et la collecte |
| L4 | Deux sources, affectation par fiche depuis le menu ou la modale enfant. Groupes conditionnels par fiche. Contrôle du schéma et détachement à la suppression. Actions individuelles et groupées des inventaires via SharedTreeView |
| L5 | Planificateur du lifespan, contrôle d'adresse et de révision, bail MariaDB, mutualisation par profil, cache et invalidation WebSocket des fiches. Recette distribuée et charge à compléter |
| L6 | Projection dynamique, remplissage, synchronisation, validation et gestion exclusive sur champs scalaires. La gestion exclusive est réservée aux affectations sans groupe ni condition. Historique par affectation. Événement de synchronisation des écritures personnalisées |
| L7 | Trois modèles de départ, à qualifier. Références [Printer MIB](https://www.rfc-editor.org/rfc/rfc3805.html) et [guide Synology](https://global.download.synology.com/download/Document/Software/DeveloperGuide/Firmware/DSM/All/enu/Synology_DiskStation_MIB_Guide.pdf) |
| L8 | Transport simulé, MariaDB et Chrome isolés. Test accéléré sur 500 cibles × 20 métriques, 30 cycles et un rétablissement forcé, 14 200 publications sans doublon. Le stockage de ce scénario est en mémoire. Déploiement et retour arrière réels reportés |

### Audit et reprise

- Les tests du coffre, les migrations répétées, la lecture v3 chiffrée, les
  protections d'écriture et les décisions périmées disposent de contrôles
  isolés. Les tests de terrain T16 et T17 sont reportés à la demande du
  responsable du projet. Aucun réseau de production n'est à autoriser par défaut.
- Le contrôle automatique d'approbation a refusé une modification intermédiaire
  de la dépendance de session. La version retenue vérifie les permissions
  serveur par opération. Les modifications de configuration restent réservées
  à l'administration et les droits des fiches sont revérifiés lors de la collecte.
- Contrôle web du diff effectué. Les adaptateurs app.js, portal.js et
  shared_device_editor_controller.js consomment shared_collectors.js. Ce
  dernier réutilise requestJson, formControls, les modales enfants, les
  notifications, les actions de ligne et groupées et SharedTreeView pour
  les résultats. Les graphiques SVG sont produits dans cette bibliothèque
  commune. Le WebSocket d'invalidation est spécifique au contrat SNMP.
- Écarts vis-à-vis de la cible. Les affectations sont explicites par fiche
  et les sélections conditionnelles s'appliquent à ces affectations. Pas de
  déploiement implicite à toutes les fiches d'un module. La projection temps
  réel est dans les fiches. Les inventaires proposent l'actualisation. Les
  résultats de lot sont synchrones et bornés à 100. La rétention porte sur
  les instantanés, sans agrégation horaire persistée. Les seuils dynamiques
  alimentent le journal et l'état de la fiche. Les règles métier reçoivent
  les écritures personnalisées via synchronization_completed.
- La mesure et la fiche ont des transactions distinctes. La mesure contient
  une intention d'écriture jusqu'à confirmation. À la prochaine exécution
  autorisée, la reprise vérifie la séquence, la révision, l'empreinte de la
  fiche et la fraîcheur (deux intervalles au maximum). Les tests MariaDB
  simulent une panne, vérifient la reprise sans nouvelle lecture SNMP et
  l'abandon après édition manuelle. La livraison externe exactement une
  fois et le fonctionnement distribué restent à qualifier.

### Résultat de la recette isolée du 16 décembre

799 tests Python réussis en 88,18 s, aucun ignoré, cinq avertissements
de dépréciation HTTP 422 dans les tests des modules personnalisés.
194 tests JavaScript réussis, aucun ignoré. Ruff sur les nouveaux fichiers
Python, pip check, contrôles de syntaxe JavaScript et git diff --check
réussis. Les essais locaux utilisaient une base et un coffre de test.

| Scénarios | Couverture obtenue et reste à vérifier |
| --- | --- |
| T01 à T03 | Agent local et double initialisation MariaDB. Reste la comparaison sur copie d'une ancienne version |
| T04 à T05 | Contrôles de configuration, droits, session du socket et confidentialité. Reste notamment la rotation interrompue du coffre |
| T06 à T09 | Conversions, tables, profils, protections de schéma et mutualisation simulés. Reste la matrice exhaustive des variantes constructeur et des affectations |
| T10 à T11 | Reprise d'écriture vérifiée. Reste le scénario de panne entre deux processus et de reconnexion en cours de saisie |
| T12 à T13 | Modes d'écriture et décisions sur base jetable, rendu sous Chrome avec réponses simulées. Reste le parcours clavier complet avec comptes distincts |
| T14 à T15 | Hystérésis, événements et lacunes graphiques testés. Agrégation horaire persistée à développer |
| T16 | Reporté sur le parc. Seuls les transports sur agent de test local sont qualifiés |
| T17 | Charge logique accélérée testée. Restent la charge en temps réel avec MariaDB, le pilote et le retour à la révision précédente sous Linux |

### Reproduire les tests du collecteur

Utiliser le venv Python 3.12 avec requirements-build, pytest, Playwright et
Chrome. La variable ci-dessous pointe vers les exécutables, jamais vers la
base du parc. Le test démarre et arrête sa propre instance locale.

```powershell
$env:ITOPS_TEST_MARIADB_BIN = "C:/Program Files/MariaDB 12.2/bin"
$env:ITOPS_TEST_COLLECTOR_LOAD = "1"
./venv312/Scripts/python -m pytest monitoring/tests/test_snmp_collector.py monitoring/tests/test_collector_mariadb.py monitoring/tests/test_collector_browser.py monitoring/tests/test_collector_load.py monitoring/tests/test_collector_protocol.py -q
```

## Mode de reprise

Lire les instructions du dépôt, le dossier principal puis les annexes du
lot. Vérifier branche, état Git et diff, conserver les travaux en cours.
Commencer par le premier lot sans preuve de réussite. Pour chaque lot,
écrire les tests de comportement, implémenter une tranche utilisable,
exécuter la recette pertinente et consigner ici résultat, date, commande,
limites et prochaine action. Réexaminer les consommateurs partagés.
En cas de blocage matériel, poursuivre les lots indépendants avec simulateur.
Ne jamais valider une recette physique sur la seule base d'une simulation.

## Ordre et critères de sortie

| Lot | Livraison attendue | Preuves nécessaires |
| --- | --- | --- |
| L0 | Cartographie des services, choix de bibliothèque et prototype isolé sur Python 3.12. Vérifier le chargement de PySNMP dans le venv Linux. Définir horloge, coffre et transport simulés | T01, T02 |
| L1 | Schémas, profils portables, stockage, droits, coffre et activation désactivée | T03 à T05 |
| L2 | Pilote v3, conversions, tables, diagnostic et premier profil générique sans écriture | T02, T06, T07 |
| L3 | Administration des profils, accès, import/export et prévisualisation | T03 à T05, T13 |
| L4 | Affectations, adaptateurs réseau et no-code, projection dynamique manuelle commune | T08, T09 |
| L5 | Planificateur, mutualisation, journal, reprise et invalidation temps réel | T09 à T11 |
| L6 | Modes persistants, propositions, historique et automatisations | T12, T14, T15 |
| L7 | Profils Synology et impression, validation des règles constructeur, compatibilité v2c optionnelle isolée | T06, T07, T16 |
| L8 | Charge, régressions, déploiement web pilote sous Linux et retour arrière | T01 à T17, résultats matériels séparés |

L0 à L5 constituent la première démonstration de bout en bout. L6 à L8
complètent la cible. Aucun développement SSH, WinRM, REST, écriture SNMP,
découverte de parc ou réception de traps dans cette séquence.

## Jeux d'essai et assertions

Créer des fixtures synthétiques sous `monitoring/tests`. Utiliser une base
MariaDB jetable et un coffre temporaire. Deux utilisateurs aux droits
disjoints, un administrateur, deux fiches de modules différents représentant
le même appareil et une troisième cible indisponible. Horloge injectée,
transport déterministe, compteur d'appels et événements observables.
Aucun équipement réel ni envoi externe dans les tests automatisés.

| ID | Action et résultat vérifiable |
| --- | --- |
| T01 | Démarrer sans configuration, arrêter et redémarrer. Zéro lecture, aucun orphelin, diagnostic existant et supervision inchangés |
| T02 | Charger le pilote dans l’environnement Python du service Linux, simuler réussite, annulation et délai dépassé. Transport fermé et durée bornée |
| T03 | Installation vierge puis migration répétée sur copie synthétique ancienne. Schéma stable, fiches et configurations existantes identiques |
| T04 | Export puis import sur base vide. Même définition. Rejeter collision, attribut sensible, version inconnue, doublon de clé et suppression utilisée sans mutation partielle |
| T05 | Refuser accès croisé HTTP et WS, révocation en file, cible hors périmètre et coffre verrouillé. Vérifier absence d'une sentinelle secrète dans erreurs, logs et exports. Tester rotation interrompue |
| T06 | Simuler scalaire, compteur supérieur à 2^53, texte non fiable, enum inconnue, ratio 30/60, capacité nulle. Attendre précision exacte, texte échappé, 50 % et erreurs isolées |
| T07 | Inverser les lignes de consommables, omettre une colonne, répéter un index puis dépasser la limite. Aucun mélange, boucle ou effacement |
| T08 | Tester correspondance constructeur, repli, absence de règle, égalité de priorité, double destination et retrait d'un champ utilisé. Bloquer les ambiguïtés et préserver les profils après suppression du module |
| T09 | Déclencher lecture des deux fiches simultanément. Une seule lecture brute commune, deux projections autorisées. Changer les accès et constater deux lectures distinctes |
| T10 | Deux processus, même échéance, arrêt du premier, expiration du bail et résultat tardif. Une seule publication. Modifier IP ou profil pendant lecture et rejeter le résultat périmé |
| T11 | Perte de socket, cache périmé, réponse HTTP tardive et destruction de vue. Aucune régression de séquence ni perte de saisie, sélection ou filtre. Un timeout SNMP laisse le Ping intact |
| T12 | Vérifier les cinq modes avec zéro, faux, null, valeur inchangée et mise à jour concurrente. Jeton inchangé en dynamique. Refuser édition gérée par import et validation d'une proposition dépassée |
| T13 | Avec les seuls droits SNMP et sans annuaire configuré, ouvrir Synchronisation > SNMP et réussir une collecte simulée. Vérifier les droits inverses et les suspensions indépendantes. Parcourir les deux éditeurs au clavier, tester annulation, double soumission et notification de lot. Relire le diff web contre les contrats partagés |
| T14 | Rejouer 25, 14, 12, 12, 18, 20 %. Une alerte puis un rétablissement. Rejouer la séquence avec les mêmes identifiants sans nouvel effet. Trois erreurs distinctes ne déclenchent pas une alerte toner |
| T15 | Historique désactivé puis activé, doublon, changement de compteur et expiration simulée. Vérifier agrégats, lacunes et limites de rétention sans toucher aux fiches |
| T16 | Comparer chaque métrique pilote à une référence locale datée. En v2c désactivé, aucune tentative. Échec v3 sans changement automatique de version |
| T17 | Répéter migration, activation, suspension et retour à la révision Git précédente sous Linux sur environnement isolé. Vérifier intégrité et comportement sous charge |

## Profils et qualification matérielle

Tenir la preuve de chaque métrique dans les fixtures et métadonnées du
profil. Relever modèle, firmware, référence de MIB constructeur ou standard,
version, unité, index, valeurs spéciales et observation anonymisée.
Vérifier la documentation officielle au moment de sélectionner les OID.
Ne pas inventer les informations manquantes. Garder les profils incomplets
en brouillon. Ne pas redistribuer de MIB sans droits.

| Pilote | Minimum à comparer |
| --- | --- |
| `generic_snmp` sur équipement réseau | Nom système, durée de fonctionnement, interfaces par index et état |
| `synology_dsm` sur NAS | État système et disques par instance, cas d'un capteur absent |
| `generic_printer` sur Copieurs | Compteur et niveau/capacité par consommable, absence de couleur, repli générique |

Ajouter un quatrième modèle compatible via l'interface seule. Si une capacité
manque, étendre le contrat partagé et repasser les trois pilotes.

## Vérifications et clôture

Commandes depuis la racine, dans l'environnement de test isolé. Exécuter également les tests de chaque
consommateur modifié et le contrôle syntaxique de chaque JavaScript touché.

```powershell
python -m pytest monitoring/tests/test_secrets_vault.py monitoring/tests/test_module_permissions.py monitoring/tests/test_automation_engine.py monitoring/tests/test_custom_service_relations.py monitoring/tests/test_device_type_deletion.py -q
node --test monitoring/tests/shared_treeview_contract.test.cjs monitoring/tests/shared_interface_migration.test.cjs
python -m pytest monitoring/tests -q
$tests = Get-ChildItem monitoring/tests -Filter '*.test.cjs' -File
node --test $tests.FullName
git diff --check
```

Pour T17 simuler 500 cibles × 20 métriques par minute pendant 30 minutes
dont 10 % indisponibles, puis rétablissement. Relever p95 du retard, durée,
mémoire, écritures SQL, file et impact sur Ping par rapport au témoin sans
collecteur. Objectifs provisoires pour cibles joignables, p95 du retard
inférieur à une cadence, aucune file en croissance continue, aucune perte
silencieuse ou publication double. Ajuster concurrence et cadences selon les
mesures, répéter avec la volumétrie réelle avant généralisation.

Clôturer en indiquant versions réellement testées, résultats T01 à T17,
limites, écarts web éventuels et procédure de support. Actualiser le dossier
principal et l'état du projet uniquement pour les capacités démontrées.
Le développement local ne vaut pas autorisation de tester le parc,
déployer, publier ou fusionner la branche.
