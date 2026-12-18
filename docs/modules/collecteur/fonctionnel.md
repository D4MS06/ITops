# Cahier des charges et parcours

Annexe du [dossier principal](../collector_snmp.md). Spécification future.
Le premier parcours complet lit une fiche réseau et une fiche personnalisée
avec le même profil. Le second démontre les règles constructeur sur Copieurs,
sans aucune branche de code liée au nom de ce module.

## Menu Synchronisation > SNMP

Dans `monitoring/web/portal.js`, ajouter l'action `menu:sync:snmp` au même
niveau que `menu:sync:active-directory` dans le menu Synchronisation existant.
Ouvrir directement l'espace SNMP. Le menu parent est actuellement désactivé
par `!canManageRoles`. Le rendre accessible dès qu'une entrée est autorisée,
en conservant les restrictions existantes sur Active Directory. Contrôler
chaque action séparément côté serveur.

1. Déclarer les destinations permises et créer une référence d'accès dans
   Synchronisation > SNMP. Afficher libellé, version, état et usages.
   La rotation remplace les secrets sans les réafficher. Bloquer la suppression
   tant qu'une affectation existe, même inactive.
2. Dans Profils, proposer recherche, filtres, ajout, duplication, import,
   export, contrôle des doublons et remise à zéro des filtres. Un doublon
   reçoit un nouveau code. Importer en prévisualisation, puis créer en état
   inactif. Toute collision impose un autre code ou une édition explicite
   avec contrôle de révision. Aucun écrasement implicite.
3. Éditer les métriques dans un espace de travail. Choisir scalaire ou table,
   type, unité, cadence et conversion déclarative. Montrer les usages et les
   incompatibilités avant publication. Le diagnostic utilise une fiche
   autorisée, affiche valeur convertie, durée et qualité par métrique.
   Aucun effet sur les fiches, mesures, alertes ou planifications.
4. Le tableau de bord présente dernière réussite, erreurs par catégorie,
   retard, file, durée et taux de succès sur 24 h. Séparer résultats partiels,
   échecs et désactivations. Permettre pause, reprise et consultation paginée
   des exécutions selon les droits.

## Configuration depuis un module

Ajouter Synchronisations après Automatisations dans l'éditeur personnalisé.
Dans Équipements réseau, ouvrir le même éditeur depuis les paramètres du
type. En création, obtenir d'abord l'identifiant stable du module. Annuler
le brouillon ne crée aucune affectation active.

- Sélectionner champ IP, référence autorisée, profil, condition facultative,
  priorité, champs destinataires, modes et historique par métrique.
- Grouper les profils alternatifs par usage. Dans un groupe, comparer
  uniquement des champs scalaires stables par égalité typée ou appartenance.
  Comparer les codes des listes, normaliser les textes par retrait des espaces
  externes et casse uniforme. Valeur absente ou nulle ne correspond jamais.
  La plus petite priorité entière gagne. Refuser les priorités égales et
  plusieurs profils de repli. Sans correspondance ni repli, ignorer la fiche.
- Plusieurs groupes peuvent s'appliquer ensemble. Refuser deux producteurs
  simultanés d'un champ, ainsi que l'écriture sur l'adresse, les conditions,
  une clé, un secret, une relation ou un champ calculé. Vérifier aussi lors
  des changements de schéma, imports et suppressions de champs.
- Prévisualiser le profil retenu et les changements proposés. Sauvegarder
  inactif puis activer explicitement. Afficher les causes d'exclusion.

| Mode | Comportement attendu |
| --- | --- |
| Dynamique, défaut | Projection de la dernière mesure dans la vue, sans modifier la fiche ni son jeton |
| Compléter | Écrire seulement si absent, nul ou texte vide après nettoyage. Zéro et faux sont renseignés |
| Synchroniser | Remplacer uniquement si la valeur normalisée change |
| Lecture seule gérée | Synchroniser et interdire les autres écritures côté serveur, imports compris. Libérer le champ à la désactivation |
| Validation | Conserver une proposition par fiche et champ. Accepter avec contrôle de version ou refuser. Invalider si mesure ou fiche obsolète |

L'historique est indépendant du mode. Une erreur ou une valeur inconnue
n'efface jamais un champ. Réserver les projections à des colonnes virtuelles
distinctes des saisies. Une table est consultable en détail. Pour alimenter
un champ scalaire, exiger un sélecteur d'instance unique et stable.

## Consultation et temps réel

Charger les dernières valeurs en lot pour la page visible. Afficher unité,
date de réussite et état (jamais lu, frais, périmé, partiel, erreur, suspendu).
Par défaut une valeur devient périmée après deux intervalles. Signaler
immédiatement un échec même si la dernière réussite est récente. La qualité
SNMP et la disponibilité Ping restent indépendantes.

Ouvrir une fiche affiche le cache immédiatement. Une mesure périmée peut
déclencher une demande si autorisée. Actualiser maintenant depuis la fiche,
une ligne ou une sélection rejoint la collecte en cours. Afficher le bilan
par fiche. Une reconnexion recharge la page courante. Préserver brouillon,
sélection, filtres, tri et défilement. Ignorer les réponses tardives après
changement de contexte. Les graphiques distinguent lacunes et zéros.

## Contrats web à vérifier dans les deux consommateurs

Étendre les fabriques de `monitoring/web/shared_*.js` et `app.css`.
`app.js` et `portal.js` fournissent contexte, schéma et callbacks.
Utiliser `shared_menu.js`, `shell.resolvePresentation`, `SharedTreeView`
avec `rowActions`, `onTreeAction` et actions groupées, `formControls` et
`runSubmission`. Un test ou une confirmation utilise une modale enfant
partagée. Profils, tables et historique utilisent un espace de travail.
Passer par `shared_api.js` pour HTTP, import et export. Échapper les textes
des équipements. Utiliser `NMPSharedUi.notifications` avec une même clé
de progression et de résultat. Laisser les erreurs de saisie près du champ.
Désabonner les vues détruites. Vérifier clavier, thèmes et petits écrans.
