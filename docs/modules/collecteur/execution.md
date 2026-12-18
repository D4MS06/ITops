# Exécution, sécurité et exploitation

Annexe du [dossier principal](../collector_snmp.md). Choix de conception
proposés pour le développement. Les seuils sont des hypothèses à mesurer.

## Autorisations

Appliquer les dépendances de session et `monitoring/services/module_permissions.py`,
y compris la résolution des codes personnalisés et les restrictions de fiche.
Distinguer les capacités suivantes dans le mécanisme de rôles existant.

| Opération | Conditions cumulatives |
| --- | --- |
| Voir cache, historique, suivi et événements | Lecture du module, de la fiche et des champs concernés |
| Actualiser | Lecture et droit explicite de collecte dans le module |
| Gérer une affectation | Administration du module, usage autorisé du profil et de l'accès, droit sur les champs écrits |
| Accepter une proposition | Modification effective de la fiche et du champ |
| Profils, import/export, diagnostic | Administration des collecteurs et droits sur chaque ressource utilisée |
| Accès, périmètres, pause globale SNMP | Administration technique habilitée, audit obligatoire |

Refus par défaut. Les tâches planifiées utilisent une délégation persistante
restreinte à l'affectation approuvée. Revalider son périmètre et les droits
du délégant avant lecture puis écriture. Suspendre si révoqués. Ne conserver
aucune session utilisateur. Vérifier de nouveau les abonnements WebSocket
à chaque émission et fermer à expiration. Filtrer aussi les agrégats.

- Résoudre l'IP depuis une fiche autorisée côté serveur. Exiger une adresse
  littérale unicast canonique dans une liste de réseaux explicitement admis
  pour cet accès, port UDP 161 par défaut. Refuser toute destination si la
  liste est vide, ainsi que bouclage, lien local, multicast, diffusion et
  adresses non spécifiées. Normaliser IPv4 encapsulée avant contrôle.
  Réserver la modification des champs cibles aux personnes habilitées ou
  exiger une nouvelle approbation après changement d'IP. Aucun balayage.
- Utiliser `ApplicationSecretsVault` dans `monitoring/config/secrets_vault.py`.
  Sérialiser les mutations du coffre. Rotation par nouvelle référence,
  test isolé, bascule transactionnelle des métadonnées et invalidation des
  lectures en vol. En cas d'échec garder l'ancienne référence, réconcilier
  les références inutilisées. Aucun secret en base, URL, processus, trace,
  réponse, export de profil ou stockage navigateur. Coffre inaccessible,
  suspendre l'accès sans dégrader le niveau de sécurité.
- Audit par identifiant de corrélation, auteur, ressource, révision, durée,
  résultat et compteurs. Exclure les paquets bruts et les messages libres
  du pilote. Limiter les lectures manuelles par utilisateur et par cible.

## Planification en service

Le moteur conserve les échéances en mémoire par affectation et révision. Il les reconstitue à partir des dernières tentatives enregistrées. Les erreurs retardent les reprises par mesure et une erreur d’authentification suspend la reprise automatique. Les lots comportent au plus 32 affectations. Le plafond commun de lectures concurrentes s’applique aux cycles, aux aperçus et aux tests. Les contrôles de révision et de plage sont renouvelés avant la lecture automatique. Les horaires et les commandes disponibles sont décrits dans [Piloter la collecte automatique](../collector_snmp.md#piloter-la-collecte-automatique).

## Algorithme cible du planificateur

1. Vérifier activation globale et affectations. Charger les échéances par
   pages indexées. Étaler la première exécution par décalage déterministe
   dérivé de la cible. Après interruption, fusionner les échéances manquées.
2. Réserver atomiquement la cible en base avec propriétaire, expiration
   et séquence croissante. Une demande simultanée rejoint le travail compatible.
   En cas de nouvelles métriques, programmer seulement le complément.
   Aucun verrou SQL conservé pendant les échanges réseau.
3. Regrouper uniquement dans le même périmètre, cible, protocole, contexte,
   accès et révision. Dédupliquer les lectures brutes identiques exigibles.
   Appliquer les conversions et permissions séparément pour chaque abonnement.
4. Contrôler les bornes, annuler à échéance et libérer les ressources. À la
   reprise d'un bail expiré, refuser tout résultat de l'ancien propriétaire.
   Vérifier génération, révisions et séquence au moment de publier.
5. Pour chaque fiche, enregistrer mesures valides, qualités et événements
   durables en transaction. Un rejeu ne crée aucun doublon. Appliquer le
   patch métier via le service d'écriture partagé avec version attendue,
   validation et audit. Utiliser `record_write_transaction(..., force=True)`
   pour les fiches personnalisées. Si les magasins ne partagent pas la
   transaction, enregistrer une commande durable idempotente et appliquer
   séparément. Sur conflit conserver la mesure, signaler le conflit et
   recalculer au prochain cycle. Ne jamais écraser une saisie concurrente.
6. Émettre après commit. Programmer la prochaine échéance par métrique.
   Sur échec réseau espacer progressivement les essais, revenir à la cadence
   normale au succès. Suspendre les erreurs d'accès jusqu'à correction ou
   test explicite. Une métrique absente ne bloque pas les autres.
7. À l'arrêt refuser les nouvelles tâches, attendre ou annuler les lectures,
   relâcher les baux et fermer les transports. Vérifier l'absence de tâche
   résiduelle et de double publication au redémarrage.

| Paramètre | Valeur initiale de laboratoire |
| --- | --- |
| Activation | Désactivée, aucune cible autorisée |
| Cadence | 60 s état, 900 s consommables, 3 600 s compteurs, 86 400 s inventaire, minimum 30 s |
| Limites | 8 cibles simultanées, 1 travail par cible, 500 travaux en attente, 30 demandes manuelles par minute et utilisateur |
| Délais | 2 s par échange, 1 nouvel essai réseau, 20 s par travail, bail 45 s, recul doublé plafonné à 16 fois la cadence |
| Tables | 256 instances et 1 Mio par travail, résultat tronqué explicite |
| Conservation | Historique désactivé par défaut, 30 jours si activé, journaux de collecte 14 jours |

File pleine, reporter les échéances sans perte, limiter les demandes
manuelles et réserver une part du traitement aux tâches planifiées.
Calculer le volume journalier par somme des instances × 86 400 / intervalle.
Mesurer octets réels et index avant activation de l'historique. Prévoir des
agrégats horaires min/max/moyenne pour jauges et deltas pour compteurs,
en distinguant remise à zéro et rupture de série. Rétention par petits lots
sur les seules tables dédiées après activation explicite de la politique.

## Automatisations

Étendre `monitoring/services/automation_engine.py`. Réutiliser
`synchronization_completed` pour les synchronisations écrites et étendre
`threshold` aux mesures dynamiques via une projection typée. Une mesure
inchangée ne crée aucune modification de fiche. Conserver par règle et
instance l'état normal/alerte, compteurs consécutifs et dernier envoi.
Exemple de recette, alerter après deux valeurs sous 15 %, réarmer à 20 %.
Ignorer les erreurs pour ce seuil, traiter séparément trois échecs de suite.
Un seul événement par transition. Propager origine et corrélation pour
éviter qu'une action relance la collecte. Dédupliquer aussi à la consommation.
Une livraison externe dont l'issue est incertaine exige réconciliation avant
réémission. Simuler les destinataires en recette.

## Déploiement et retour arrière

1. Sur environnement isolé vérifier restauration MariaDB et coffre, migration,
   dépendances de l’environnement Python Linux et démarrage du service avec collecte désactivée. Inventorier les versions, profils et révisions.
2. Après autorisation d'exploitation, activer un seul équipement pilote par
   famille, en dynamique seul. Comparer aux valeurs locales à plusieurs dates.
   Observer 24 h, puis élargir par lots si la file se résorbe, sans régression
   Ping ni divergence. Activer ensuite écritures, alertes et historique séparément.
3. En cas de fuite, écriture inattendue, retard croissant ou doublon, suspendre
   immédiatement, invalider les baux, arrêter les livraisons et contrôler les
   tâches en vol. Conserver les preuves expurgées. Révoquer les accès compromis.
4. Revenir à la révision Git précédente avec collecte désactivée, rétablir les dépendances correspondantes et redémarrer le service Linux. Conserver les tables
   additives. Le retour logiciel ne restaure pas les champs modifiés. Produire
   le différentiel depuis l'audit et soumettre les corrections à validation
   avec contrôle de version. Vérifier fiches, Ping et diagnostic historique
   avant reprise progressive.
