# Plan de migration de l interface ITops

Statut : phases 0 a 6 realisees ; audit general, optimisations, nettoyage et consolidation technique des evolutions UI clotures le 2 decembre 2026. La recette authentifiee sur les comptes et donnees reels reste a effectuer ; voir les limites de phase 6 et les preuves de consolidation ci-dessous. Branche : `feature/refonte-interface-partagee`. Aucune mise en production.

Objectif : reprendre la charte et les principes ergonomiques de CTM en conservant l'architecture modulaire ITops. Chaque module fournit ses donnees, ses permissions et des callbacks minces aux composants partages. La reference temporaire est `Inter/interventions/public/` ; aucun chargement runtime ne doit dependre de ce dossier.

## Audit de consolidation du 2 decembre 2026

Perimetre : fondations, navigation/entites, dashboard, TreeView, formulaires/panneaux, Monitoring natif/autonome, administration, no-code, installation et outillage de recette. Les evolutions apres phase 6 sont incluses. L'etat de depart comporte 114 tests JavaScript passes et les recettes isolees existantes ; les changements metier deja presents sont conserves. Aucun commit ni deploiement automatique.

### Constats verifies avant correction

| Priorite | Constat et cause | Contrat concerne |
|---|---|---|
| Haute | Les fabriques de menu interpolent leurs libelles sans echappement ; les wrappers ne sont pas uniformes, et les menus de modules recoivent des noms configurables. | `shared_menu.js`, adaptateurs portail/app et contexte TreeView |
| Haute | Un chargement Monitoring termine apres `destroy` peut encore appeler `onSnapshot` et rendre dans l'ancien conteneur. Un instantane HTTP ancien peut remplacer un message WebSocket plus recent. Les erreurs du polling ne sont pas consommees. | `shared_monitoring_module.js` |
| Moyenne | Chaque changement d'instantane Monitoring detruit le TreeView et tous les controles du module ; le tri, les menus et le focus des actions sont fragiles, et le dimensionnement recommence integralement. | Cycle de vie Monitoring et `SharedTreeView` |
| Moyenne | Une erreur d'authentification tardive porte seulement le jeton capture, mais son callback peut deconnecter une session ouverte entre-temps. | Transport commun et adaptateurs de session |
| Moyenne | La recette compte les PNG deja presents au lieu des seules captures du passage courant ; les nouveaux stages ne refusent pas tous un debordement et les exceptions asynchrones ne sont pas toutes relevees. | `capture_interface_reference.cjs` |
| Moyenne | La barre d'etat reelle de Monitoring revele sur mobile la largeur minimale implicite des pistes de grille du panneau et de son hote inline. Les tableaux ne doivent pas elargir le document. | Grilles communes de `app.css` ; regression reproduite puis corrigee |
| Basse | Des wrappers et rendus UI historiques ne possedent plus de consommateur. Leur retrait doit etre limite aux symboles verifies, sans suppression globale du code metier ou des compatibilites de donnees. | `portal.js`, `app.js` |

Les TreeView heritent du moteur partage ; les differents protocoles binaires/SSE/WebSocket conservent leurs adaptateurs specialises. Aucun chargement runtime vers `Inter/` n'a ete trouve. Les preferences historiques restent necessaires pour la compatibilite et ne sont pas des donnees a purger.

### Plan sequentiel d'optimisation et nettoyage

1. **Securiser les frontieres** : echappement unique des menus, protection contre les refus d'une ancienne session et tests d'injection/reconnexion. Etat : realise, tests de contrats et scenario navigateur valides.
2. **Stabiliser les actualisations** : cycle de vie asynchrone Monitoring, priorite du temps reel, conservation du TreeView et de son etat, erreurs du rafraichissement. Etat : realise, cas nominal, erreur, concurrence, commande et destruction valides.
3. **Nettoyer et fiabiliser la recette** : retirer seulement les rendus UI sans usage ; rapport des captures du passage courant, detection des erreurs navigateur et debordements pour tous les stages. Etat : realise. Onze fonctions retirees (162 lignes), trois regles de styles associees et le rendu de secours du menu de profil retires ; le profil utilise la fabrique de menus commune. Les wrappers et branches de compatibilite metier sans rapport avec la migration restent conserves.
4. **Recette finale et cloture technique** : tests des contrats et autorisations, scenarios des derniers ajouts et parcours transversaux, syntaxe/diff, ressources servies, documentation des resultats et des limites. Etat : realise, bilan ci-dessous.

Les corrections passent par les contrats communs et leurs adaptateurs minces. La cloture technique ne vaut pas recette authentifiee des comptes, du SMTP, du SMB ou d'un parc reel. Les dossiers de reference avant migration et `Inter/` ne sont pas supprimes automatiquement.

La verification front reproductible est `node scripts/verify_interface_migration.cjs` (syntaxe, contrats JavaScript et douze suites navigateur executees sequentiellement). `--quick` limite les navigateurs au scenario de consolidation pour un controle de developpement. Le rapport est [consolidation/verification.json](interface-reference/consolidation/verification.json). Chaque capture publie ses fichiers reels dans `metadata.json`, un statut running/passed/failed et ses exceptions navigateur dans `report.json` ; un ancien PNG dans le dossier ne compte plus dans le resultat. Le scenario de consolidation monte les vrais composants avec des reponses retardees et une barre d'etat Monitoring, teste les echecs et le retour de session, sans appel de mutation au serveur reel.

### Bilan de cloture technique

- Verification front complete reexecutee apres les corrections finales : **24 scripts web** valides en syntaxe, **120 tests JavaScript passes**, **12 suites navigateur**, **199 vues** et **519 captures du passage courant**. Aucun debordement du document ni exception navigateur non geree releve. Les vues couvrent mobile/bureau, clair/sombre et les controles clavier/zoom des scenarios transversaux.
- **129 tests Python passes** avec le SDK PyCharm `venv312`, `ITOPS_TEST_MARIADB=1`, sur `test_theme_manager.py`, `test_dashboard_overview.py`, `test_navigation_entities.py`, `test_role_navigation.py`, `test_module_permissions.py`, `test_custom_service_owner_permissions.py` et `test_custom_service_relations.py`. Aucun changement backend necessaire a cette consolidation.
- Nominal/erreur verifies : libelles de menus injectes, refus tardif d'une ancienne session, recherche et tri pendant une actualisation, focus d'action, menu de contexte maintenu, modification de notification seule et d'etat global seul, chargements concurrents, priorite WebSocket, invalidation apres commande, erreur de reseau conservee inline, reprise apres erreur de schema et reponse terminee apres destruction.
- Relecture des contrats : nouveaux rendus/actions/feedback et restauration de focus portent leurs comportements dans `shared_ui.js`, `shared_menu.js`, `shared_api.js` et `shared_monitoring_module.js`. Portail et runtime restent des adaptateurs. Aucun nouveau TreeView, formulaire, menu, route ni appel HTTP local concurrent n'a ete cree. Les flux binaires/SSE/WebSocket et vues specialisees restent justifies dans la cartographie existante.
- Serveur de developpement : `/portal`, `/network-equipment` et le script Monitoring repondent HTTP 200 avec les ressources `20261202_20` ; `/navigation/entities` sans session repond 401. Syntaxe, diff et absence de dependance runtime a `Inter/` verifies.

La migration est techniquement finalisee et la recette est rejouable. Les preuves navigateur utilisent des donnees fictives et ne remplacent pas une validation des usages authentifies sur les comptes, schemas et volumes reels, ni celle des integrations SMTP/SMB/outils reseau. Les tests backend couvrent leurs autorisations existantes sans constituer cette recette d'exploitation. `Inter/` et les references historiques sont conserves ; aucun commit, push ni deploiement n'a ete effectue.

### Preparation de la version 1.1.0-pre-release, 3 decembre 2026

Le perimetre de version comprend tout l'etat actuel teste, y compris les evolutions metier devis/courriers/relances/documents, selon la decision utilisateur. Les metadonnees de version racine et package sont alignees. La suite complete `monitoring/tests` passe avec **536 tests Python**, et la recette front avec **121 tests JavaScript**, **24 scripts valides en syntaxe** et **12 suites navigateur** (199 vues, 519 captures sur ce poste avec la comparaison CTM disponible).

Les rapports et scripts de recette sont versionnes. Les PNG regenerables et le dossier temporaire `Inter/` restent locaux et ignores par Git ; aucune ressource runtime n'en depend. La capture ITops fonctionne aussi sans `Inter/`, la comparaison CTM etant facultative. Les ressources recentes utilisent `20261203_01/02` pour les ajustements visuels du 3 decembre. L'integration a `main` et le tag de version ne declenchent aucun deploiement du serveur.

## Regles communes

Sur ordinateur, à partir de 961 pixels avec un pointeur précis, les variables communes de `app.css` réduisent les espacements, la navigation et la taille des contrôles. Les boutons et les champs standards visent 34 pixels de haut et la barre latérale occupe 228 pixels. Les écrans tactiles conservent les dimensions de contrôle usuelles. La vue compacte des tableaux reste indépendante de la vue confortable et le zoom du navigateur reste libre.

- Etendre les contrats existants avant d'ajouter un composant. Une extraction nouvelle exige plusieurs usages identifies.
- Conserver les interfaces publiques et les valeurs par defaut pendant la migration. Les extensions restent compatibles avec les consommateurs non encore migres.
- Centraliser les styles dans `app.css`, les menus dans `shared_menu.js`, les controles et modalites dans `shared_ui.js`, les appels HTTP dans `shared_api.js` et les sessions dans `shared_auth.js`.
- Tout TreeView herite de `SharedTreeView`. Colonnes, filtres, tri, selection, actions et callbacks utilisent son contrat, notamment `rowActions` et `onTreeAction`.
- Utiliser l'heritage lorsqu'il est prevu ; utiliser les fabriques et la composition pour les autres elements. Aucun moteur local concurrent.
- Preserver les autorisations serveur, regles metier, routes, transactions, donnees et preferences utilisateur.
- Garder les actions compactes dans une modale enfant et les inventaires, arbres et editeurs complets dans leur espace de travail.
- Transposer la charte CTM sans copier son moteur JavaScript ni charger globalement sa feuille CSS.

## Phase 0 Cartographie et reference

Inventorier les points d'entree et les consommateurs des contrats : portail, Monitoring, Equipements reseau, administration, modules no-code et installation. Recenser aussi les interfaces specialisees effectivement presentes dans le code.

Pour chaque famille d'interface, relever le moteur actuel, ses consommateurs, les rendus locaux equivalents et les contraintes de cycle de vie. Completer la matrice de ce document sans creer de suivi concurrent.

Capturer les rendus avant migration avec des donnees fictives : connexion, navigation, inventaire, fiche, formulaire compact, editeur long, erreur et etat vide. Comparer CTM et ITops sur bureau et mobile. Largeurs de reference proposees : 390, 768 et 1440 pixels, avec verification du zoom a 200 %.

**Sortie :** chaque famille a un responsable commun identifie ou une extraction justifiee par des usages etablis ; les parcours pilotes et captures de reference sont disponibles.

## Phase 1 Fondations graphiques et themes

Adapter les variables de `app.css` : police Inter, surfaces claires, bleu principal, marine de navigation, accent orange, bordures, rayons, ombres et espacements. Conserver les etats semantiques des erreurs, avertissements et succes, ainsi que l'identite ITops dans les textes et logos.

Aligner les palettes de `monitoring/shared/theme_manager.py` et leur application par `shared_ui.js`. Une modification CSS seule ne suffit pas : la configuration appliquee au chargement peut remplacer les couleurs. Preserver les preferences et surcharges selon leur contrat existant. Decliner un theme sombre coherent, la reference CTM examinee etant claire.

Installer les actifs retenus dans les ressources permanentes ITops, avec leur licence, notamment pour la police Inter. Les URL doivent fonctionner depuis tous les points d'entree sans dependance a `Inter/`.

**Sortie :** controles communs lisibles en clair et sombre, avant et apres chargement de la configuration et rechargement de page. Verifier contrastes, focus, survol, selection et desactivation sur portail, Monitoring et installation.

## Phase 2 Navigation et structure de page

Etendre le contrat de `shared_menu.js` pour decrire la navigation commune : identifiant stable, libelle, icone, groupe, disponibilite, destination ou callback et etat actif. Reutiliser les decisions d'acces existantes ; l'affichage n'accorde aucun droit.

Construire les rendus bureau et mobile a partir de cette meme definition. Le regroupement mobile doit convenir au nombre variable de modules ITops, sans reprendre une liste fixe de pages CTM.

Apres analyse des usages, introduire ou etendre une fabrique commune pour la navigation, le profil, l'en-tete, le fil d'Ariane, les actions et l'espace de contenu. Portail et Monitoring raccordent leurs comportements par des adaptateurs minces.

Definir montage, mise a jour et destruction des ecouteurs ; conserver module actif et contexte. Verifier liens directs, retour navigateur et espaces integres existants. Aucune iframe supplementaire pour ouvrir un formulaire.

**Sortie :** portail et un second consommateur utilisent le meme contrat ; leurs changements de contexte et ouvertures d'espaces fonctionnent sur bureau, mobile et clavier, selon les permissions.

## Phase 3 Controles et interactions

Adapter les fabriques existantes de boutons, barres d'actions, champs, groupes, notifications, chargements, erreurs et etats vides. Une variante commune exprime un besoin semantique ou une densite, pas le nom d'un module.

Etendre les formulaires uniquement pour les capacites recurrentes manquantes : regroupement, aide, erreur de champ, lecture seule et actions. Les modules fournissent leurs contraintes et callbacks ; les validations serveur restent la reference.

Adapter les modales partagees en preservant contexte appelant, focus, clavier et modalites enfants. Une vue longue reste dans le contrat d'espace de travail.

**Sortie :** une action compacte et un editeur long de consommateurs distincts utilisent les fabriques communes. Verifier succes, refus serveur, double soumission, fermeture et retour au contexte appelant.

## Phase 4 Inventaires et TreeView

Adapter le rendu de `SharedTreeView` : en-tetes, lignes, densite, cellules, badges, selection, recherche et filtres. Maintenir hierarchie, tri, menus, actions de ligne et actions groupees dans le moteur.

Definir le comportement aux petites largeurs selon les colonnes et priorites declarees, en conservant l'acces aux informations et actions indispensables. Ajouter au moteur les capacites recurrentes manquantes, sans tableau mobile local.

Choisir au minimum un inventaire reseau et un inventaire no-code comme pilotes. Couvrir recherche, filtres, ajout, import/export, doublons et remise a zero lorsque ces fonctions sont applicables. Un statut systeme retire seulement les actions interdites.

**Sortie :** les deux pilotes utilisent le meme moteur avec leurs configurations propres. Selection et actions ciblent les bons enregistrements apres tri, filtrage et actualisation ; les actions interdites restent refusees cote serveur.

## Phase 5 Migration des consommateurs

Migrer par ensembles apres validation des contrats communs :

1. Connexion et portail, puis administration et preferences.
2. Monitoring et Equipements reseau, avec leurs contextes fonctionnels distincts.
3. Modules no-code, annuaires, relations et documents selon leurs contrats existants.
4. Autres espaces specialises identifies en phase 0 et installation.

Pour chaque ensemble, remplacer les rendus locaux equivalents par les fabriques partagees. Une action disponible dans une liste et une fiche appelle le meme traitement. Verifier formulaires conditionnels, etats systeme, lecture seule et roles representatifs.

**Sortie :** matrice des consommateurs completee ; chaque ecart restant mentionne son fichier, sa raison et le traitement prevu. Un module n'est termine qu'apres verification de ses parcours utiles et d'erreur.

## Phase 6 Recette et nettoyage

Relire les diffs et verifier explicitement chaque TreeView, menu, action, modale, formulaire, appel HTTP et rendu de donnees contre son contrat commun. Retirer les anciens styles et rendus seulement apres verification de leurs usages.

Executer les tests de comportement pertinents des moteurs modifies et de leurs consommateurs. `node --check` complete ces tests sans remplacer la recette visuelle. Si le moteur Python de theme change, executer les tests concernes avec l'interpreteur configure dans PyCharm.

Effectuer la recette bureau/mobile, clair/sombre, clavier et zoom sur les parcours de reference. Verifier noms accessibles, focus des modales, erreurs, chargements, longues valeurs, listes volumineuses et preferences apres reconnexion. Comparer aux captures de phase 0.

Mettre a jour l'architecture et les conventions pour les contrats effectivement livres. Verifier l'absence de dependance a `Inter/`. Ne pas supprimer automatiquement ce dossier temporaire ; son retrait reste une operation distincte a autoriser.

**Sortie :** recette des consommateurs realisee, ecarts explicites et documentation conforme au code. Aucun commit, push ou deploiement automatique.

## Sequencement et retour arriere

La phase 0 precede les changements. La phase 1 stabilise les fondations ; les phases 2 a 4 valident les contrats sur plusieurs consommateurs avant la generalisation en phase 5. La phase 6 cloture la migration. Chaque phase inclut ses controles avant la suivante.

Les modifications preexistantes restent hors du perimetre de cette refonte. Les futurs commits demandes devront isoler autant que possible les changements de chaque phase. Le retour arriere porte uniquement sur ces changements identifies, sans remise a zero globale ni perte des travaux utilisateur. Aucune migration de donnees metier n'est prevue.

## Cartographie des composants et de leurs consommateurs

Cartographie initiale de phase 0, conservee pour tracer la migration, y compris les modifications utilisateur presentes au depart. Les ecarts et references de lignes ci-dessous decrivent cet etat initial ; les sections de livraison et le bilan de phase 6 donnent l'etat final. Un contrat designe ici les options, donnees, callbacks et responsabilites d'un composant.

### Points d entree et espaces

| Entree | Code et raccordement verifies | Contrainte pour la migration |
|---|---|---|
| `/` et `/portal` | `portal.html`, `portal.js` ; routes dans `monitoring/api/app.py` vers 1740 | Connexion, tuiles, espaces de modules et administration |
| `/monitoring` | Redirection vers `/portal#module=monitoring` ; moteur `shared_monitoring_module.js` | Tester la vue native du portail, pas seulement l'ancien runtime `app.js` |
| `/network-equipment` | `index.html`, `app.js` ; meme runtime avec contexte equipements | Preserver droits et distinction inventaire/supervision |
| `/setup` | `setup.html`, `setup.js` ; accessible selon l'etat d'installation | Contexte avant session ; ne pas tenter de reinstaller l'instance pour une capture |
| Aide relations | `relation-parameters-help.html` | Page autonome avec CSS local, hors charte commune actuellement |

Le portail possede deja des dispositions `grid`, `sidebar-left`, `sidebar-right`, et un affichage lateral par boutons. `shared_ui.js:createDashboardEditor` gere les preferences ; `portal.js` vers 11187 le raccorde a `/dashboard-preferences/portal`. `app.css` vers 1543 porte les dispositions. Ces colonnes de tuiles ne sont pas encore une navigation CTM commune : les reutiliser et les faire evoluer sans perdre les preferences.

### Moteurs et interfaces d utilisation

| Famille | Interface partagee verifiee | Consommateurs verifies | Adaptation |
|---|---|---|---|
| Theme | `theme_manager.py` ; `shared_ui.js:3270 applyThemeConfig`, `theme.resolveLocalUiConfig` | `portal.js:827`, `app.js:3068`, `setup.js:83` | Aligner palettes serveur, variables CSS et preferences locales ; verifier le moment d'application |
| Menus | `shared_menu.js:topMenuLayout/applyTopMenuLayout`, fabriques de boutons et sous-menus ; `shell.createTopMenuController` | `portal.js:166,281`, `app.js:324,402` | Etendre la definition commune pour les rendus lateral et mobile |
| Profil | `shared_ui.js:3151 createProfileMenuController` expose par `profileMenu.createController` | `portal.js:994` | Reutiliser le controleur, verifier le raccordement du second runtime avant generalisation |
| Structure | HTML de `portal.html` et `index.html`, `dashboard.createEditor`, hote inline du portail | Portail et espaces de modules ; runtime equipements | Une fabrique globale de page n'est pas etablie ; extraction apres rapprochement des usages, pas copie du shell CTM |
| Modale principale | `SharedModalController`, `shell.createModalController` | `portal.js:1211 openModal`, `app.js:1978 openModal` | Preserver les hooks de fermeture, le focus, l'hote inline et le retour au contexte |
| Modale enfant | `shell.createChildModal({title,bodyMarkup,width,onClose,...})` | Outils du portail vers 2080, actions dans `app.js:2448`, import, editeur d'acces | Adapter la fabrique et ses styles ; conserver les dialogues enfants |
| Champs | `createFieldMarkup({key,label,value,wide,multiline,inputType,options,data,escapeHtml})` | Adaptateurs de `portal.js:2691` et `app.js:3743`, administration | Etendre le controle commun pour les besoins etablis ; ne pas porter toute la logique metier dans la fabrique |
| Actions et dialogues | `formControls.createActionButtonMarkup/createIconActionButtonMarkup/createModalActionsMarkup`, `dialogs`, `credentialDialogs` | Portail, app, administration, import, editeurs | Preserver presets, attributs data, echappement et traitement des secrets |
| Inventaires | `treeView.SharedTreeView` ; `getColumns/getRows/getRowKey`, recherche, tri, selection, preferences de colonnes, `rowActions/batchActions/onTreeAction` | Sous-classes et instances recensees ci-dessous | Adapter le moteur et normaliser ses consommateurs incomplets |
| Import et export | `shared_import.js`, `shared_download.js`, services specialises de fichiers de configuration | Portail, runtime equipements, stockage distant | Conserver les flux et validations ; adapter apercus, mapping, erreurs et modalites communes |
| Administration | `shared_admin_ui.js`, `shared_admin_store.js`, `shared_admin_controller.js` | Portail et `app.js` pour les parametres partages | Garder les adaptateurs de donnees ; raccorder les controles specialises aux primitives communes |
| Equipements | `shared_device_repository.js`, `shared_device_workflow.js`, `shared_device_editor.js`, `shared_device_editor_controller.js` | `portal.js:229`, `app.js:177` | Reutiliser la chaine existante ; son rendu specialise doit consommer les champs generiques |
| Chargement integre | `embeddedFrame.createLoader/createLoadingReporter` | Portail et equipements integres (`app.js:280`) | Conserver messages d'origine controlee et destruction des chargeurs |
| HTTP et session | `shared_api.js:requestJson`, `shared_auth.js` | Portail et app via wrappers ; setup a un helper local | Preserver distinction session ITops/erreur distante, expiration et erreurs ; traiter setup explicitement |

### Consommateurs des inventaires

Le code declare 21 sous-classes de `SharedTreeView` dans les fichiers suivants. Cela confirme l'heritage, pas la conformite de toutes leurs actions au contrat.

- `app.js` : `SupervisionDevicesTreeView`, `NetworkEquipmentTreeView`, `ConfigFilesTreeView`, `DeviceTypesModalTreeView`.
- `portal.js` : `ServiceRecordsTreeView`, `NoCodeRelationLinksTreeView`, `AdminRolesTreeView`, `AdminUsersTreeView`, `NoCodeServicesTreeView`, `SharedListsTreeView`, `SharedListItemsTreeView`, `NotificationTasksTreeView`, `NotificationTemplatesTreeView`, `SharedFeedbackNotesTreeView`, `ActiveDirectorySourcesTreeView`, `StorageRemoteTreeView`, `StorageLocalTreeView`, `DirectoryTreeView`, `PasswordInventoryTreeView`, `FollowupsTreeView`.
- `shared_device_editor_controller.js:44` : `AccessTreeView`.

Des instanciations directes du moteur existent aussi : `shared_monitoring_module.js:280` pour la supervision native ; `portal.js` vers 14226 et 23071 pour des tableaux de documents/configuration. A raccorder au modele d'heritage exige, sans reconstruire leurs fonctions communes. L'annuaire ouvre deja le meme inventaire que les services no-code (`portal.js` vers 9848) : conserver cette convergence, meme si une classe historique d'annuaire reste declaree.

### Ecarts verifies et traitement prevu

| Fichier et repere | Ecart observe | Traitement cible |
|---|---|---|
| `app.js:2822 buildDeviceTreeColumns` | Colonne Actions rendue par `renderCell` et boutons, au lieu de `rowActions/onTreeAction` ; menus contextuels geres par l'adaptateur reseau | Declarer les actions et raccorder les traitements existants au moteur, permissions incluses |
| `app.js:1331 NetworkEquipmentTreeView` et recherche vers 9718 | Bindings de recherche/tri communs desactives, gestion locale | Verifier contraintes de chargement, puis deleguer l'interaction commune ; le module conserve le chargement de ses donnees |
| `portal.js:3446 AdminRolesTreeView` | `renderRowCells` reconstruit les cellules et boutons d'action ; bindings communs desactives | Passer aux colonnes et actions declarees ; verifier egalement utilisateurs et autres sous-classes avant leur migration |
| `portal.js:2691`, `app.js:3743`, `shared_admin_ui.js:35` | Rendus de secours de champs/actions en parallele des fabriques communes | Verifier l'ordre de chargement, puis supprimer les duplications sans supprimer les besoins de secours justifies |
| `app.js:3743` et `shared_ui.js:1680` | L'adaptateur accepte `options` sans imposer `inputType: select`, tandis que la fabrique commune attend ce type pour rendre un select | Inventorier les appels concernes et normaliser l'interface ; comportement d'execution a confirmer avant correction |
| `shared_device_editor.js:10` | Fabrique specialisee de champs, select et checkbox, au sein d'un editeur deja partage | Etendre les controles generiques pour les types manquants puis deleguer ; garder schema et logique device dans l'editeur |
| `shared_admin_ui.js:208,248,260` | Certains controles de permissions et utilisateur sont construits directement | Garder les donnees metier, deleguer les primitives de champ et groupes |
| `portal.js:1211`, `app.js:1978` | Wrappers de modale avec logique locale de focus/contexte et rendu de secours | Distinguer les callbacks metier des comportements generiques ; etendre le controleur seulement apres examen du cycle de vie |
| `portal.js:685`, `app.js:507` | Helpers HTTP partages utilises avec implementation fetch de secours locale | Centraliser les garanties communes apres verification des consommateurs ; ne pas confondre telechargements et flux avec JSON |
| `setup.js:39`, `setup.html` | Helper HTTP et formulaire statique propres ; seul `shared_ui.js` est charge | Etudier le helper JSON commun sans session et conserver les contraintes d'installation |
| `shared_ui.js` | Fetch directs de preferences utilisateur, en dehors de `shared_api.js` | Raccorder au transport partage sans modifier les garanties de session |
| `relation-parameters-help.html:7` | Style inline et page sans `app.css` | Ajouter une variante documentaire commune et raccorder cette page |
| `shared_import.js:147` et apercus de mapping | Tableaux HTML specialises deja partages, sans `SharedTreeView` | Verifier l'utilite d'un TreeView pour ces apercus ; conserver un rendu partage si lecture simple sans fonctions d'inventaire |

Les flux binaires, SSE et WebSocket observes ne sont pas automatiquement des doublons de `requestJson`. Leur traitement reste specialise avec les garanties communes d'authentification. Les iframes de `portal.js:9864` hebergent des modules complets ; celle de l'apercu PDF vers 23334 affiche un document. Elles ne prouvent pas un chargement de module pour un formulaire compact ; ne pas les supprimer sur ce seul critere.

### Cycle de vie a preserver

Le portail possede un contexte de menu de module, des hotes inline et un retour au contexte de Monitoring. `openModal/closeModal` detruisent ou conservent le module natif selon l'action. `shared_monitoring_module.js` gere rafraichissement, WebSocket et destruction ; `embeddedFrame.createLoader` expose `destroy`. Les preferences de colonnes sont liees au contexte et a l'utilisateur. Une reconstruction de navigation ne doit pas multiplier les ecouteurs, perdre la selection ou relancer plusieurs rafraichissements. L'absence de methode publique `destroy` dans `SharedTreeView` est a examiner avant les changements de montage frequents.

### Pilotes retenus et references visuelles

| Pilote | Pourquoi | Parcours a verifier |
|---|---|---|
| Connexion du portail | Theme public et formulaire avant session | Chargement, erreur de connexion, clavier, mobile |
| Portail et preferences | Dispositions laterales existantes et navigation | Modules autorises, grille/gauche/droite, boutons, profil, rechargement |
| Supervision native | Vrai point d'entree de Monitoring | Rafraichissement, contexte, fermeture, absence de doublons de flux |
| Inventaire equipements | Actions encore partiellement hors contrat | Tri, recherche, selection, actions de ligne/groupees, import/export, acces refuse |
| Service no-code de demonstration | Configuration dynamique utilisant deja `rowActions` | Champs conditionnels, relations, lecture seule, systeme, doublons |
| Editeur device et edition d'un acces | Editeur long et modale enfant, consommateurs multiples | Validation, refus serveur, fermeture enfant et retour au parent |
| Installation et aide relations | Entrees autonomes moins mutualisees | Controle du rendu sans modifier l'etat d'installation |

L'instance `http://dev.itops.mvl:8080/` repond HTTP 200. Captures de connexion realisees avec Chrome headless, profils isoles, echelle 1, apres progression du temps virtuel de 5 secondes : [bureau 1440 x 1000](interface-reference/itops-login-1440.png), [intermediaire 768 x 1024](interface-reference/itops-login-768.png), [petite largeur 390 x 844](interface-reference/itops-login-390.png). Les images bureau et petite largeur ont ete inspectees ; la petite largeur montre un formulaire tronque sur la droite. Cette observation ne constitue pas une recette mobile complete ni une emulation tactile.

Les references internes sont desormais produites par `scripts/capture_interface_reference.cjs` : serveur temporaire sur loopback, requetes GET seulement, profils Chrome isoles et donnees fictives. Le script charge les vrais HTML, CSS et moteurs JavaScript ; il neutralise uniquement le demarrage qui consulterait l'API et injecte les donnees de demonstration en memoire. Il ne reproduit pas les moteurs de rendu et ne modifie pas les permissions serveur. L'installation est affichee sans executer son script de soumission.

Les references avant refonte sont dans `interface-reference/before/`, les rendus de phase 1 dans `interface-reference/after/`, avec un rapport JSON et les metadonnees de capture dans chaque dossier. Chaque jeu comporte 53 images : ITops en clair/sombre, a 390 et 1440 pixels ; connexion aussi a 768 pixels ; CTM en clair a ces largeurs pour connexion, vue d'ensemble, inventaire et panneau de formulaire. Deux captures de controles utilisent 720 pixels CSS avec une echelle 2, soit la disposition equivalente a un zoom 200 % dans une image de 1440 pixels. Il s'agit d'une simulation de disposition, pas d'une recette de tous les navigateurs ou d'une emulation tactile.

Les scenarios ITops couvrent connexion, portail, inventaires reseau et no-code, supervision native, editeur d'equipement, controles de formulaire et erreur de validation, modale enfant, etat vide et installation. Les moteurs reellement utilises par ces espaces sont preserves. Aucun compte, aucune session de production ni aucune donnee metier n'ont ete crees ou modifies. La phase 0 est cloturee pour la reference graphique et la cartographie ; la recette fonctionnelle authentifiee complete appartient aux phases de migration des consommateurs.

Pour regenerer : `node scripts/capture_interface_reference.cjs before`, puis `node scripts/capture_interface_reference.cjs after`. Chrome doit etre disponible au chemin Windows declare dans le script. Le mode `before` relit les trois fichiers de fondations depuis le commit de base fixe `fb355a2a43d80db9594dae4f04b1c9fe6b2b41dd`, remplacable explicitement par `ITOPS_REFERENCE_REV`. Les autres sources correspondent a l'arbre de travail, qui contient des evolutions utilisateur preexistantes. Ne pas ecraser les references avant apres un changement de commit de base sans les archiver volontairement.

Exemples : [CTM bureau](interface-reference/before/ctm-portal-light-1440.png), [inventaire CTM](interface-reference/before/ctm-inventory-light-1440.png), [inventaire ITops avant](interface-reference/before/itops-inventory-light-1440.png), [inventaire ITops apres](interface-reference/after/itops-inventory-light-1440.png), [connexion mobile](interface-reference/after/itops-login-light-390.png), [controles sombres](interface-reference/after/itops-controls-dark-1440.png).

### Verification de cette etape

Recherche des points d'entree, exports et usages partages, lecture des constructeurs et adaptateurs cites, inventaire des tests et capture des rendus. Les verifications executees de phase 1 sont detaillees ci-dessous.

## Phase 1 realisee

### Fondations livrees

- `app.css` : police Inter, couleurs de secours alignees aux palettes serveur, bleu institutionnel, surfaces claires, declinaison marine sombre, espacements communs, arrondis et ombres sobres. Les boutons primaires utilisent un texte blanc en clair et marine en sombre ; les textes semantiques d'erreur/succes sont distincts de leurs fonds pour rester lisibles.
- Champs, textarea, boutons et etats desactives sont styles par les selecteurs communs. La connexion utilise une grille a colonne retractable, des enfants `min-width: 0` et le defilement vertical, sans masquage global du contenu. Le logo transparent conserve une surface claire pour sa lisibilite en sombre. Aucune surcharge de module n'a ete ajoutee.
- `theme_manager.py` : palettes de reference mises a jour sans changer les cles publiques, les alias derives, le format des surcharges ni les preferences persistees.
- `shared_ui.js` : suppression des anciennes valeurs inline lorsqu'une nouvelle configuration ne les fournit plus ; reutilisation explicite des palettes actives au changement/restauration de preference locale. Les couleurs semantiques proviennent du theme CSS.
- `assets/fonts/` : cinq graisses Inter et licence copiees dans les ressources permanentes. Les pages n'ont aucune dependance runtime envers `Inter/`.
- `portal.html`, `index.html`, `setup.html` : versions des URL de feuille CSS et moteur UI actualisees. Les autres modifications utilisateur de ces fichiers sont conservees.

La phase 1 conserve la disposition generale des pages et menus. La navigation commune est livree par la phase 2 ci-dessous ; le rapprochement des renderers locaux et l'adaptation fonctionnelle des inventaires restent dans les phases 3 a 5.

### Resultats verifies

- 6 tests Python de `test_theme_manager.py` passes avec le SDK PyCharm `venv312` : palettes, alias, surcharges, valeurs invalides, coherence CSS/serveur et contrastes des paires de textes par defaut.
- 45 tests JavaScript passes dans `shared_treeview_export.test.cjs`, `shared_api_auth_failure.test.cjs`, `shared_auth_session.test.cjs`, `no_code_field_editor.test.cjs`, `device_remote_fields.test.cjs`, `admin_custom_module_rights.test.cjs`, `related_documents.test.cjs`, `record_relation_creation.test.cjs`.
- Syntaxe de `shared_ui.js` et du script de captures verifiee par `node --check` ; diff relu et controle des espaces par `git diff --check`.
- 53 captures avant et 53 apres generees ; aucune largeur de document superieure au viewport dans les scenarios mesures. Les tableaux peuvent conserver leur defilement horizontal interne, prevu par leur contrat ; leur adaptation mobile avancee reste en phase 4.
- Assertions navigateur : Inter chargee ; surcharge explicite conservee ; ancienne surcharge retiree ; theme sombre de secours disponible ; palette personnalisee conservee au changement de preference ; bouton desactive reconnaissable ; navigation Tab du champ au select ; Echap ferme la modale enfant et conserve le parent.
- Contrastes mesures des controles par defaut : bouton primaire 6,35:1 en clair et 7,90:1 en sombre ; champ 17,28:1 et 13,23:1 ; erreur 5,74:1 et 7,63:1. Les couleurs arbitraires saisies dans une surcharge utilisateur ne sont pas automatiquement corrigees.

Les images representative bureau/mobile, themes et zoom ont ete inspectees, ainsi que les inventaires reseau/no-code, la supervision, les modales et l'installation. Les controles sur fixtures valident les rendus des composants, pas les transactions ou toutes les configurations metier d'une base reelle. Les nouvelles palettes serveur prennent effet au rechargement du processus applicatif ; aucun redemarrage du serveur de developpement ni deploiement n'a ete effectue pour cette etape.

### Relecture des contrats

Les changements runtime concernent les fondations communes et leur application : aucun nouveau TreeView, menu, action, formulaire, modale ou appel HTTP de module. Les fixtures appellent les moteurs existants hors runtime applicatif. Les ecarts historiques listes dans la cartographie restent explicites et seront traites par les phases suivantes. Aucun nouveau contournement local ni copie du moteur CTM dans ITops.

## Phase 2 realisee

### Navigation commune et structure de page

`shared_menu.js` expose `navigationEntries`, `moduleNavigationEntries`, `navigationHref` et `createNavigationController`. Une entree declare `id`, `label`, `icon`, `group`, `available`, `disabled`, `href` et un callback `onSelect`. Les modules accordes, actifs et munis d'une route alimentent la liste ; aucun droit Monitoring n'est ajoute implicitement. Les destinations rendues comme liens restent internes a l'origine. Libelles et groupes sont inseres comme texte.

Le controleur rend la navigation bureau et les trois acces rapides mobiles depuis la meme definition. Tous les modules supplementaires restent accessibles par le tiroir Plus. Il gere selection, `aria-current`, clavier, actualisation des definitions et serialisation des actions asynchrones. Le callback optionnel `onBeforeNavigate` peut refuser un changement ; les erreurs remontent par `onError`. Une nouvelle selection du module actif ne le remonte pas ; l'accueil utilise `reselect` pour permettre de fermer aussi un espace administratif sans contexte de module.

L'option `history` conserve les liens `#module=...` et prend en charge retour/avance. Un index de navigation est stocke dans l'etat d'historique, en conservant ses autres proprietes. Un refus de quitter un brouillon revient a l'entree d'origine sans remplacer l'entree precedente. Les liens historiques `#service=...` et annuaires restent interpretes par l'adaptateur du portail, puis raccordes a la navigation canonique.

`shared_ui.js:shell.createPageShell` est la fabrique commune. Elle recoit la racine existante, la barre de menus, le bouton de profil, l'en-tete existant, les panneaux de menu, la definition de navigation, le titre et le callback de changement de disposition. Elle construit marque, barre laterale, fil d'Ariane, titre, tiroir et acces rapides. Elle deplace les controles existants avec leurs ecouteurs, sans reconstruire les formulaires ou les donnees des espaces de travail.

`update` actualise titre et navigation ; `setVisible` accompagne connexion/deconnexion ; `destroy` retire les abonnements, restaure les emplacements DOM et peut etre appele plusieurs fois. Monter deux fois la meme racine restitue le meme controleur. Le tiroir isole le contenu avec `inert`, gere Tab/Echap, restaure le focus et libere le contenu avant l'ouverture d'un dialogue depuis un menu. Les changements de largeur restaurent le focus sur un controle visible. Les menus et le profil utilisent un positionnement partage borne par le viewport.

### Consommateurs raccordes

- `portal.js` fournit les modules canoniques deja utilises par les tuiles, leur acces confirme par les donnees de session, le contexte actif et les callbacks existants d'ouverture. Il reutilise le controle d'abandon de l'editeur no-code et les dialogues d'erreur communs. Les liens directs passent par le meme controleur que les clics.
- `app.js` utilise la meme fabrique pour Equipements reseau et le runtime autonome de supervision. En mode `embed=portal`, il conserve uniquement son contenu : la navigation appartient au portail parent. Les destinations intermodules reviennent au portail, qui porte la navigation canonique.
- La supervision native conserve son moteur, ses rafraichissements et sa destruction. Le module actif n'est pas recree au clic repetitif, a l'ouverture du tiroir ou a une actualisation de la liste de modules.
- Les dispositions de dashboard grille, colonne gauche/droite et affichage boutons restent gerees par `dashboard.createEditor` et leurs preferences existantes. La barre de navigation commune entoure cet espace ; elle ne remplace ni ne reecrit ces preferences.
- Les chargeurs d'iframes existants sont detruits et retires du registre lors du remplacement ou de la fermeture de leur espace principal, pour liberer notamment leur etat de chargement. Aucune nouvelle iframe pour un formulaire.

Les URL de cache de `app.css`, `shared_menu.js`, `shared_ui.js` et des adaptateurs sont actualisees dans les points d'entree concernes. L'installation charge les nouvelles fondations communes sans recevoir de navigation de modules avant session.

### Verification de la phase 2

- 48 tests JavaScript passes, dont 3 nouveaux tests dans `shared_navigation.test.cjs` : filtrage/disponibilite, absence de droits implicites, destinations internes et delegation au module source. Les 45 regressions de la phase 1 ont ete reexecutees.
- Syntaxe verifiee pour `shared_menu.js`, `shared_ui.js`, `portal.js`, `app.js` et le script de captures ; diff relu et `git diff --check` execute.
- `node scripts/capture_interface_reference.cjs phase2` produit 73 captures dans `interface-reference/phase2/` et les rapports JSON. Le serveur de fixtures reste limite a loopback et aux GET ; aucun compte ni aucune donnee metier ne sont modifies.
- Assertions navigateur en clair/sombre : filtrage des modules interdits/inactifs ; instance unique ; navigation sans reconstruction de l'espace ; drawer mobile et retour de focus par Echap ; menu ouvrant un dialogue sans laisser le contenu inerte ; passage mobile/bureau/mobile sans perdre controleur ni focus.
- Retour/avance, lien direct, refus de navigation avec conservation du module et de l'historique, clic repetitif sans remontage, destruction des chargeurs d'iframes, montage/destruction repetables et serialisation des callbacks verifies dans le navigateur.
- Preferences gauche/droite/boutons verifiees sur 12 variantes ; absence de seconde coque de navigation sur 4 variantes integrees ; conservation des noeuds, de l'instance de TreeView, de la recherche et de la selection sur 4 variantes no-code.
- Les checks de phase 1 restent actifs : police, contrastes des controles, themes, champs et modales enfants. Aucun debordement horizontal du document dans les scenarios mesures ; les tableaux conservent leur defilement interne.

Exemples : [portail bureau](interface-reference/phase2/itops-portal-light-1440.png), [tiroir mobile](interface-reference/phase2/itops-navigation-drawer-light.png), [profil](interface-reference/phase2/itops-navigation-profile-light.png), [module no-code](interface-reference/phase2/itops-inventory-light-1440.png), [equipements mobiles](interface-reference/phase2/itops-network-dark-390.png).

### Relecture du perimetre

Toute nouvelle navigation, action de navigation, structure de page et rendu de module passe par les fabriques communes ; les adaptateurs fournissent uniquement configuration, contexte et callbacks. Aucun nouveau TreeView, formulaire metier, endpoint HTTP ou moteur de persistance. Les controles de menus, profil, modales et inventaires sont conserves avec leurs moteurs existants. Les ecarts historiques inventories en phase 0, dont les boutons de ligne rendus localement, restent affectes aux phases 3 a 5 et ne sont pas presentes comme corriges ici.

La phase 2 est terminee sur les sources et les consommateurs de demonstration. Ces verifications ne constituent pas une recette exhaustive de tous les workflows authentifies d'une base reelle. Aucun commit, redemarrage serveur ni deploiement n'a ete effectue.

## Phase 3 realisee

### Contrats et consommateurs livres

`shared_ui.js:formControls` porte les champs texte, listes, checkbox et textarea, leurs libelles accessibles, contraintes natives, aide, erreurs, lecture seule et desactivation. Les valeurs zero et faux sont conservees ; les options sont normalisees et echappees. Une liste ou checkbox en lecture seule conserve sa valeur soumise par un champ cache, tandis qu'un controle desactive reste exclu. `createFormSectionMarkup` regroupe les champs ; `createFeedbackMarkup` et `setFeedbackState` rendent les etats information, chargement, succes, erreur et vide.

`runSubmission` et `createController` gerent validation native, soumission unique, etat occupe, restauration des boutons et erreurs de champ, sans effacer le brouillon. `shared_api.js:requestJson` accepte `errorPresentation: inline` lorsque le formulaire gere son retour ; cette option cliente n'est pas transmise a fetch. Les erreurs de validation exposent uniquement les chemins de champ et messages, sans recopier les entrees ou contextes de validation. Les autres consommateurs conservent les dialogues d'erreur par defaut et les garanties d'authentification existantes.

Les modales principales, enfants, confirmations, choix, invites et dialogues d'identifiants partagent maintenant leur cycle de vie : Echap reserve au premier plan, confinement de Tab, retour du focus, isolation du parent et liberation du defilement. Les espaces inline restent non modaux. Une soumission en cours bloque la fermeture manuelle du formulaire et de son parent ; la fermeture apres succes reste possible. Les identifiants publics de la modale principale sont conserves.

- `portal.js`, `app.js` et `shared_admin_ui.js` deleguent les champs et boutons aux fabriques communes ; les rendus de secours equivalentes ont ete retires. Les wrappers de modale conservent les callbacks de contexte et deleguent focus et fermeture au moteur.
- `shared_device_editor.js` utilise les champs, groupes, actions et retours communs. L'editeur long reste dans son espace de travail ; l'edition compacte d'un acces utilise la modale enfant. Le controleur et le repository transmettent les erreurs au formulaire. La reprise apres echec du coffre conserve le device deja cree et ses brouillons, sans creation supplementaire.
- `shared_admin_ui.js` rend le formulaire utilisateur par les memes champs, groupes et actions. Creation et edition s'ouvrent dans un dialogue enfant au-dessus de l'inventaire. `shared_admin_controller.js` utilise la soumission commune pour utilisateurs et roles. Les confirmations asynchrones de suppression sont attendues avant toute requete ; une annulation n'effectue aucune suppression.
- `app.css` porte tous les styles de groupes, aide, erreurs et retours, avec les variables de theme existantes et respect de la preference de mouvement reduit. Les URL de cache des ressources modifiees sont actualisees dans les points d'entree.

### Verification de la phase 3

- 55 tests JavaScript passes : les 48 regressions precedentes et 7 tests supplementaires couvrant champs et echappement, lecture seule, double soumission, refus puis reprise, normalisation HTTP, formulaire utilisateur et confirmation asynchrone.
- Syntaxe des scripts modifies verifiee par `node --check`, diff relu et espaces controles par `git diff --check`.
- `node scripts/capture_interface_reference.cjs phase3` produit 105 captures et rapports dans `interface-reference/phase3/`, avec les vrais moteurs et des donnees fictives en memoire. Aucun debordement horizontal du document dans les scenarios mesures. Les assertions precedentes de themes, navigation, historique et preferences restent actives.
- Parcours navigateur de l'utilisateur compact et de l'editeur d'equipement : refus serveur, erreur de champ, brouillon conserve, nouvelle tentative, succes et absence de double mutation. Le parcours des acces verifie aussi la conservation de la notification et le retour au parent.
- Dialogues enfants imbriques, Echap au premier plan, confirmation annulee, blocage de fermeture pendant soumission, restauration du focus et du defilement verifies. Les valeurs en lecture seule sont verifiees par FormData.

Exemples : [editeur long](interface-reference/phase3/itops-device-form-light-1440.png), [erreur sur acces mobile](interface-reference/phase3/itops-device-form-dark-390-access-error.png), [formulaire utilisateur mobile](interface-reference/phase3/itops-admin-form-light-390-form-error.png), [etats communs sombres](interface-reference/phase3/itops-form-states-dark-1440.png).

### Relecture et limites

Les nouveaux champs, groupes, boutons, retours, soumissions et dialogues utilisent les contrats communs. Aucun nouveau TreeView ni endpoint. Aucun changement de donnees, de schema, de permission serveur ou de transaction n'est introduit par cette phase. Les fixtures utilisent un serveur loopback limite aux GET et des mutations simulees ; ces verifications ne constituent pas une recette authentifiee exhaustive d'une base reelle.

Les ecarts de cartographie concernant les fabriques de secours, les listes avec options, le rendu des champs device et le cycle de focus sont resolus par cette phase. La partie utilisateur de l'administration est migree ; les controles specialises de permissions de roles dans `shared_admin_ui.js` restent affectes a la phase 5. Les actions de ligne et interactions locales de TreeView dans `portal.js` et `app.js` relevent de la phase 4. Les formulaires riches no-code, l'installation et les transports historiques inventories restent a examiner en phase 5. Leur migration generale n'est pas annoncee comme achevee.

Aucun commit, push ni deploiement effectue. L'etape suivante est la phase 4, consacree au moteur d'inventaires et a ses pilotes reseau et no-code.

## Phase 4 realisee

### Inventaires et contrat commun

`SharedTreeView` conserve la table unique, ses colonnes et ses identifiants de lignes sur toutes les largeurs. Les deux pilotes declarent `responsive: true`, la priorite `primary` de leur colonne d'identification, et une colonne `actions: true` non masquable. Sur mobile, les colonnes secondaires sont repliees ; le bouton commun Toutes les colonnes les rend accessibles dans le defilement interne de la table. Le repli de presentation ne modifie ni les preferences de colonnes ni leur projection logique d'export. Le mode comfortable/compact se regle dans le meme moteur, sans rendu mobile concurrent.

Les outils communs exposent le selecteur de colonnes par un bouton, en complement du menu d'en-tete historique. Les menus sont bornes par le viewport et utilisables au clavier ; Entree et Espace trient une colonne focalisee. Les menus flottants d'un TreeView sont rattaches a leur dialogue pour le focus et Echap. Les groupes d'actions, filtres et pagination se replient dans les styles partages pour rester accessibles sur petite largeur. Les autres TreeView beneficient des styles communs ; leur activation responsive et leur migration d'adaptateur sont affectees a la phase 5.

Les filtres se declarent par `filters` ou `setFilters`, avec controle, evenement, callback metier et debounce facultatif pour la saisie. Le moteur gere leurs abonnements et annule les traitements temporises a la destruction. La normalisation metier, le chargement serveur, les champs lies et les validations restent dans leurs adaptateurs existants.

Les actions de ligne, de selection et de fond de table se declarent par `rowActions`, `batchActions`, `contextActions` et `backgroundActions` ; `onTreeAction` recoit les lignes. Le moteur relit les lignes par identifiant avant execution et recontrole disponibilite et desactivation. Une meme action sur les memes lignes ne peut pas s'executer deux fois simultanement. Une fiche retiree ne declenche plus son ancienne action. Le fond de table peut proposer Ajouter sans exiger une selection. Les actions interdites sont filtrees par les permissions connues ; ces controles UI ne remplacent pas le serveur.

### Pilotes raccordes

- `app.js:NetworkEquipmentTreeView` delegue recherche, tri, filtres Type/Deploiement, clic, double clic, boutons et menus de ligne au contrat partage. Le rendu de secours de l'inventaire et ses anciennes liaisons paralleles sont retires. Les callbacks reutilisent les operations existantes de modification, suppression, coffre, acces distant, configuration et actions groupees. Le HTML declare seulement l'hote de la barre d'actions groupees ; son rendu appartient au moteur.
- `portal.js:ServiceRecordsTreeView` utilise les actions communes pour consultation/modification, revelation d'identifiants, suppression et annulation de devis. Les cellules de donnees restent des projections du schema, avec les controles inline, documents et relations existants. Les filtres rapides et le double clic utilisent les abonnements du moteur. Les droits distinguent consultation, modification, suppression et acces aux identifiants ; le statut systeme ne retire pas toute interaction. Les devis proteges conservent leurs restrictions de suppression.
- `shared_import.js` exclut les colonnes `actions: true` de l'export commun. L'export no-code reste ainsi limite aux donnees apres la migration de sa colonne Actions, tout en conservant filtre, ordre et autorisation d'export. Les services d'import, d'analyse des doublons et de remise a zero ne sont pas recopies.

### Cycle de vie et preferences

`destroy` est idempotent : il retire les abonnements du moteur, les outils de vue, les menus et apercus, et annule les debounces des filtres. Un remontage sur le meme corps de table detruit son precedent controleur. Les modales principales et enfants detruisent leurs TreeView lors du remplacement ou de la fermeture du contenu. Une preference deja modifiee est transmise avant destruction si son envoi etait en attente.

Les preferences de colonnes utilisent les memes cles et endpoints qu'avant cette phase. Le chargement ignore une reponse devenue obsolete apres destruction ou changement de contexte, et ne reecrit pas automatiquement une preference simplement lue. Le changement de contexte utilise maintenant l'option du controleur, en corrigeant une reference hors portee a `options`. Aucun changement de schema ou de donnees metier.

### Verification de la phase 4

- 64 tests JavaScript passes : les 55 regressions precedentes et 9 tests de contrat couvrant identifiants apres filtrage/tri, ligne actualisee, indisponibilite, double execution, reprise, ajout sans selection, preferences/contexte, annuaire systeme et devis proteges. Le test d'export verifie maintenant l'exclusion commune de la colonne Actions.
- `node scripts/capture_interface_reference.cjs phase4` genere 125 captures, rapports et metadonnees dans `interface-reference/phase4/`. Les parcours precedents de themes, navigation, historique, formulaires et dialogues restent actifs.
- Les vrais pilotes avec 12 lignes fictives sont verifies en clair/sombre a 390 et 1440 pixels : tri souris/clavier, recherche, cible de modification apres filtrage, conservation des identifiants selectionnes, filtres de domaine et retour a toutes les lignes, selection globale et barre groupee, colonnes masquees/reordonnees et alignement de leurs cellules, export de la vue filtree, densite et remontage sur les memes noeuds.
- Verifications mobile : acces aux actions essentielles, revelation des colonnes secondaires, boutons d'inventaire dans le viewport et absence de debordement horizontal du document. Verification du focus et d'Echap pour un selecteur de colonnes dans une vraie modalite, sans fermeture du parent.
- Syntaxe des scripts modifies et espaces du diff controles ; captures representative bureau/mobile et clair/sombre inspectees. Les mutations metier des fixtures restent simulees et l'export est intercepte en memoire. Aucun compte ou enregistrement reel n'est ajoute, modifie ou supprime par cette recette.

Exemples : [reseau mobile](interface-reference/phase4/itops-network-light-390.png), [selection no-code sombre](interface-reference/phase4/itops-inventory-dark-1440-selection.png), [colonnes reseau](interface-reference/phase4/itops-network-dark-1440-columns.png), [colonnes mobiles depliees](interface-reference/phase4/itops-inventory-light-390-all-columns.png).

### Relecture et suite

Les deux pilotes heritent de `SharedTreeView` et declarent leurs nouvelles interactions par son contrat. Les boutons passent par les fabriques communes ; les styles restent dans `app.css`. Les actions de fond et menus de selection n'introduisent aucun moteur local. Aucun nouveau endpoint, formulaire ou traitement de persistance metier. Les imports, doublons et reinitialisations conservent leurs services existants ; leur recette exhaustive sur une base authentifiee reste a faire en phase 6.

Les ecarts reseau de cartographie concernant la recherche, le tri et les boutons de ligne sont resolus pour `NetworkEquipmentTreeView`. `SupervisionDevicesTreeView` et la branche de rendu qui lui est reservee dans `buildDeviceTreeColumns`, les actions administratives de `portal.js` et les inventaires specialises restent a migrer en phase 5. Les cellules riches no-code conservent leurs callbacks de schema et ne constituent pas une copie de la recherche, de la selection ou des menus. La generalisation a tous les consommateurs n'est pas annoncee comme terminee.

Le transport historique des preferences dans `shared_ui.js` utilise encore fetch directement ; la phase 4 preserve ses endpoints, sa session et ses cles tout en corrigeant son cycle de vie. Son raccordement a `shared_api.js`, deja inventorie en phase 0, reste affecte a la phase 5 avec les autres transports historiques, sans presenter ce point comme mutualise.

Aucun commit, push ni deploiement effectue. L'etape suivante est la phase 5 : migration des autres consommateurs sur les contrats valides.

## Phase 5 realisee

### Generalisation des contrats

`SharedTreeView` active maintenant la presentation responsive par defaut. Les consommateurs declarent leurs colonnes d'identification et leurs actions ; les espaces specialises conservent leurs projections de donnees et leurs callbacks. Les instanciations directes restantes de la cartographie deviennent des sous-classes nommees, notamment pour Monitoring natif, les definitions documentaires, les documents de fiche et les resumes de relations.

Le contrat d'action accepte un identifiant explicite ou une `action` historique, ses metadonnees `data` et la presentation texte pour les liens de cellules. Le moteur rend le controle, retrouve la fiche courante et actualise les metadonnees avant de fournir le controle appelant au dispatcher metier existant. Les tokens de version restent ainsi ceux de la ligne cible, sans reconstruire des boutons par module. La recherche d'une cible conserve aussi les anciens contrats de cle par index pour les definitions documentaires.

Les menus flottants de portail et d'equipements utilisent le meme montage, positionnement borne, clavier et nettoyage que les menus de TreeView, via `shell.openContextMenu/closeContextMenu`. Le chargement de schema avant un menu Monitoring passe par `prepareContext` ; la vue abandonnee ne rouvre pas son ancien menu apres la reponse. Les callbacks historiques compatibles restent adaptes par le moteur, sans liaison locale de ligne dans les consommateurs migres.

Pour les formulaires declaratifs historiques, `formControls.enhanceFormControls` adapte les champs natifs simples aux fabriques communes avant leurs liaisons metier. Il conserve le noeud de controle original, son nom, ses valeurs, ses attributs, ses identifiants publics et l'autocompletion du navigateur. Les aides ARIA deja referencees restent associees au controle, avec la zone d'erreur commune. Les controles deja construits par le contrat commun sont conserves. Les groupes composites de relations, documents et schemas gardent leur structure specialisee ; ils ne sont pas remplaces par une copie locale d'un controle generique.

`shell.replaceContent` et `SharedModalController.replaceContent` unifient les rafraichissements internes : destruction des anciens TreeView et menus, application des controles communs, restauration du focus et de la selection de texte. Les editeurs no-code et annuaires ne contournent plus ces fondations lors d'un rafraichissement conditionnel ou du chargement d'une relation. La lecture seule se declare sur les controles du formulaire ; un lecteur peut continuer de consulter les liens et documents autorises. La regle de permission reste imposee par le serveur.

### Matrice des consommateurs

| Ensemble | Raccordement livre | Verification de cette phase |
|---|---|---|
| Connexion du portail | Champs natifs adaptes au moteur commun, soumission unique, retour d'erreur inline ; politique de session existante conservee | Refus simule, absence de double requete et d'alerte concurrente, champ accessible, clair/sombre et mobile |
| Roles et utilisateurs | `AdminRolesTreeView` et `AdminUsersTreeView` : recherche, tri, actions et version par le moteur ; profils et checkbox de permissions par les fabriques | Ouverture de la bonne fiche utilisateur, identifiant non modifiable, permissions Lecture et Technique, trois droits du constructeur de modules conserves |
| Definitions de modules, listes et valeurs | `NoCodeServicesTreeView`, `SharedListsTreeView`, `SharedListItemsTreeView` : actions declarees, metadonnees et protections systeme conservees | Rendu des vrais adaptateurs et identifiants distincts ; les etats systeme retirent ou desactivent seulement leurs actions interdites |
| Notifications, notes et suivis | `NotificationTasksTreeView`, `NotificationTemplatesTreeView`, `SharedFeedbackNotesTreeView`, `FollowupsTreeView` : actions communes ; edition de note et de modele sortie des cellules locales | Rendu des consommateurs avec donnees fictives, actions partagees et aucune action locale equivalente dans leur cellule Actions |
| Active Directory, annuaires et stockage | `ActiveDirectorySourcesTreeView`, `DirectoryTreeView`, `StorageRemoteTreeView`, `StorageLocalTreeView` : controles communs ; donnees, mappages et traitements specialises conserves | Rendus desktop/mobile ; annuaire primaire et stockage gere conservent leurs conditions d'action ; consultation systeme et droits verifies par tests de contrat |
| Supervision autonome | `SupervisionDevicesTreeView` : recherche, tri, filtres, double clic, ligne, selection et fond de tableau par le contrat ; rendu de secours retire | Regressions du runtime, schema et actions distantes ; les operations continuent d'appeler les services existants |
| Monitoring natif du portail | Sous-classe du TreeView, recherche et filtres communs, actions et menus declares ; preferences conservees entre rafraichissements, destruction explicite de la vue precedente | Action apres recherche cible le bon device ; menu partage, chargement de schema et destruction verifies dans le navigateur |
| Types et fichiers de configuration | `DeviceTypesModalTreeView` et `ConfigFilesTreeView` : actions et callbacks communs ; types systeme, flags et suppressions en cascade gardent leurs traitements | Rendus des deux adaptateurs, selection et identifiants ; moteur unique de tri/recherche, sans liaisons paralleles |
| Fiches no-code et annuaires | Champs natifs adaptes et rafraichissements via `replaceContent` ; schema, relations, regles conditionnelles et commandes metier conserves | Changement de categorie affiche le champ conditionnel, conserve le brouillon et les controles communs ; role lecteur verrouille les champs |
| Relations et documents | `NoCodeRelationLinksTreeView`, sous-classes documentaires et resume de relation : actions declarees, y compris les liens de cellules | Le telechargement conserve racine et chemin source ; un document herite ne propose pas sa suppression ; tests de provenance et de lecture des documents reexecutes |
| Coffre et acces | Inventaire de mots de passe et `AccessTreeView` heritent de la presentation commune ; controles de revelation et gestion conserves | Tests de coffre, reprise apres erreur et droits ; parcours de modale enfant des phases precedentes reexecute |
| Preferences et transports JSON | Preferences de colonnes et theme par `shared_api.requestJson` ; copies JSON de secours retirees dans portail/app ; magasin administratif partage obligatoire | Lecture des preferences sans reecriture automatique ; tests de session et d'erreurs HTTP ; nouvelles URL de ressources |
| Installation et aide relations | Installation utilise champs, erreurs, validation et soumission communes sans session ; aide charge `app.css`, Inter et le theme partage via `shared_help.js` | Refus serveur simule sur installation, erreur de champ et double soumission ; aide en clair/sombre et a petite largeur |

Le formulaire de role conserve son espace de travail long ; le formulaire utilisateur et les acces restent des dialogues enfants. Aucun formulaire compact ne charge un autre module ou une iframe. Les transports JSON conservent les routes et leurs autorisations ; les endpoints binaires et flux ne sont pas convertis artificiellement en JSON.

Les rendus de secours equivalentes des tableaux Roles/Utilisateurs, Supervision et Types, de la structure d'inventaire, des parametres serveur web et du magasin administratif local ont ete retires apres verification de leur consommation normale des moteurs partages. Les scripts restent charges avant leurs adaptateurs. Les autres travaux utilisateur presents dans l'arbre de travail sont conserves.

### Resultats verifies

- 70 tests JavaScript passes : les 64 regressions precedentes et six tests couvrant les valeurs nommees des permissions, la validation metier annulee sans effacement de son erreur, la lecture seule et sa restauration, le transport des preferences, les cles historiques par index et les metadonnees de version d'une action.
- `node scripts/capture_interface_reference.cjs phase5` produit 235 captures et les rapports dans `interface-reference/phase5/`. Les scenarios precedents de themes, navigation, historique, formulaires, inventaires et cycles de vie restent actifs. Quinze adaptateurs supplementaires sont montes avec leurs vrais renderers et des donnees en memoire.
- Connexion et installation : double soumission, refus et retour inline verifies avec reponses fetch simulees. Le serveur de fixtures reste limite a loopback et aux GET ; aucun POST d'installation ou d'authentification n'atteint un serveur reel. Les donnees de formulaire utilisees sont fictives et ne constituent pas des comptes crees.
- Champs conditionnels et lecture seule verifies dans le navigateur sur le vrai editeur no-code, sans sauvegarde ; permissions des roles parsees avec leur vrai parseur. Telechargements documentaires interceptes en memoire, sans suppression ni fichier utilisateur ecrit.
- Aucun debordement horizontal du document dans les scenarios mesures. Les tableaux conservent leur defilement interne lorsqu'il est utile. Captures bureau/mobile, clair/sombre, formulaire conditionnel, permissions et refus inspectees.
- Syntaxe des scripts modifies verifiee par `node --check` ; diff relu et espaces controles par `git diff --check`. Aucun test Python necessaire a ces modifications front ; aucun fichier backend n'est modifie par cette phase.

Exemples : [permissions de role](interface-reference/phase5/itops-role-permissions-dark-390.png), [champ conditionnel](interface-reference/phase5/itops-conditional-record-light-390-conditional-visible.png), [lecture seule](interface-reference/phase5/itops-conditional-record-dark-390-readonly.png), [refus installation](interface-reference/phase5/itops-setup-light-390-failure.png), [documents](interface-reference/phase5/itops-document-consumers-light-1440.png).

### Particularites conservees et limites de recette

- `portal.js:renderLinkedColumnCell`, les graphes de relations, les selecteurs doubles et les groupes documentaires restent des projections du moteur no-code existant, partagees entre modules et annuaires par leurs callbacks. Leur structure porte relations, provenance ou selection multiple ; la remplacer par un champ simple supprimerait ces fonctions. Les controles natifs eligibles et leurs rafraichissements heritent cependant du contrat commun.
- `shared_import.js` conserve ses apercus et grilles de mappage communs. Ces projections d'import ne deviennent pas des inventaires avec selection d'enregistrements ; aucun moteur local de TreeView n'est introduit.
- Les journaux, sorties d'outils, graphes et apercus PDF conservent leur rendu specialise. Les iframes existantes restent reservees aux espaces complets ou documents ; aucune iframe de formulaire n'est ajoutee.
- Les telechargements et flux dans `portal.js` et `app.js` gardent leur protocole binaire, SSE ou WebSocket et leurs controles d'authentification. Les branches historiques de compatibilite non sollicitees et les styles anciens restants relevent de la relecture/nettoyage de phase 6, sans etre presentes comme de nouveaux moteurs ou des parcours nouvellement verifies.

La phase 5 clot le raccordement des consommateurs aux fondations communes sur les sources et les fixtures. Elle ne constitue pas une recette exhaustive des mutations authentifiees, de tous les schemas utilisateurs, des acces SMB ou de toutes les permissions d'une base reelle. La phase 6 doit effectuer cette recette et le nettoyage final. Les references avant refonte deja conservees restent la reference de comparaison ; ne pas les regenerer depuis les adaptateurs migres avec un ancien moteur de fondations.

Aucun commit, push ni deploiement effectue. L'instance de developpement sert les nouvelles ressources statiques avec leurs URL de cache actualisees ; une actualisation complete du navigateur charge la phase 5.

## Ajustement apres phase 5 : sous-menus et fiches laterales

La demande d'alignement avec Inter remplace la presentation centree des fiches decrite dans les phases precedentes. `shared_ui.js` et `app.css` portent desormais le contrat commun de surface : panneau droit de 560 px pour les fiches et actions enfants, pleine largeur sur mobile ; espace conserve pour les inventaires et concepteurs complets ; dialogue court pour les confirmations. Les formulaires racines heritent du panneau sans reglage par module. Les consultations sans formulaire declarent `data-shared-surface="sheet"`, les concepteurs no-code et schemas de types declarent `workspace`. La fiche de role herite egalement du panneau lateral.

Le controleur suspend les noeuds de l'inventaire sous le panneau sans cloner leurs identifiants ni detruire leurs TreeView. Un retour direct restaure recherche, selection, defilement et focus ; une actualisation explicite apres mutation remplace l'ancien inventaire et libere ses composants. Les adaptateurs portail/app conservent leurs validations, retours metier et soumissions. Le module Monitoring reste monte pendant l'ouverture d'une fiche. Les erreurs de sauvegarde et le blocage des fermetures pendant une soumission restent geres par les controles communs.

Les menus ancres a la barre laterale s'ouvrent dans sa largeur, au-dessus du bouton de compte lorsqu'il est en bas. Les sous-menus imbriques se deplient dans le menu, au clic et au clavier, avec `aria-expanded` et `aria-controls`. Les actions Theme, dashboard et deconnexion sont conservees. L'entree Mon compte ouvre un panneau enfant commun affichant le nom et l'identifiant de session en lecture seule ; aucune route de modification du compte n'est ajoutee.

Verification : 70 tests JavaScript passes et `node scripts/capture_interface_reference.cjs sheets` termine avec 259 captures, sans debordement horizontal du document. Le rapport [sheets/report.json](interface-reference/sheets/report.json) conserve les regressions precedentes et les nouveaux controles : position/largeur du panneau, formulaire configure sur une colonne, inventaire sous-jacent sans identifiants dupliques, retour par Echap, recherche/selection conservees, fermeture refusee pendant une soumission, enfant ferme avant son parent, destruction apres remplacement, monitoring non remonte, menu de compte dans la barre laterale et depliants au clavier. Captures relues sur bureau et mobile, en clair et sombre. Les fixtures utilisent des donnees fictives et un serveur loopback limite aux GET ; elles ne constituent pas une recette de mutations sur une base reelle.

Exemples : [fiche et inventaire](interface-reference/sheets/itops-sheet-context-light-1440.png), [menu du compte](interface-reference/sheets/itops-profile-menu-light-1440.png), [sous-menu](interface-reference/sheets/itops-sidebar-submenu-light-1440.png). Les ressources statiques portent la version `20261201_06`, servie par l'instance de developpement (GET `/portal` verifie, HTTP 200). Aucun commit, push ni deploiement effectue.

## Phase 6 : audit, nettoyage et recette finale isolee

### Corrections et nettoyage livres

| Famille auditee | Etat confirme dans le code et corrections de phase 6 |
|---|---|
| Structure et menus | Portail et runtime equipements consomment les controleurs communs. Retrait des rendus de secours locaux de menus et de disposition du portail. `SharedTopMenuController.refresh` reconstruit un menu asynchrone sans rejouer son ouverture, conserve les depliants, le focus et le defilement, puis recalcule sa position. Un rafraichissement tardif ne rouvre pas un menu ferme. Le chargement du stockage dans `app.js` utilise ce contrat. |
| Inventaires | 25 sous-classes de `SharedTreeView` recensees dans les sources web. Les actions passent par `rowActions/onTreeAction`, les menus de ligne/fond et actions groupees par le moteur. Retrait du groupe de constructeurs et ouvreurs historiques de menus d'equipements/types dans `app.js`, dont les points d'entree n'avaient plus de consommateur. Les traitements de `runDeviceContextAction` restent reutilises par les callbacks du moteur. `NoCodeRelationLinksTreeView.renderActionCell` delegue a `renderRowActions`, sans fabriquer de boutons locaux. |
| Fiches, formulaires et dialogues | Les fiches principales et enfants heritent des surfaces communes ; les confirmations gardent leur dialogue court. La saisie de date de rappel de `portal.js:requestNotificationReminderDate` utilise maintenant `createChildModal`, les champs/actions et le controleur de soumission partages. Suppression de son overlay/CSS local devenu inutilise et du rendu de secours local du mot de passe revele. Le resultat de date reste une chaine ISO, ou une chaine vide a l'annulation. |
| Transports | Import JSON et autorisation d'export de `shared_import.js` passent par `shared_api.requestJson`. Les replis de routes restent limites aux 404/405 ; les refus de droits, erreurs de validation et erreurs serveur ne rejouent pas l'import. Statut et erreurs de champ sont conserves. Deux telechargements de `app.js` appelaient le nom inexistant `downloadFile` et utilisaient donc un secours local : configuration et explorateur de stockage appellent maintenant `shared_download.downloadBinary`, avec leurs en-tetes d'autorisation. |
| Preferences et cycle de session | Le moteur refuse d'appliquer une ancienne reponse de colonnes/theme apres changement de jeton. Une ecriture differee de colonnes n'utilise plus la session d'un compte reconnecte. Un compteur de chargement ecarte les reponses de colonnes depassees, y compris quand une modification utilisateur a pris le relais. |
| Actifs et documentation | Aucun lien runtime vers `Inter/` trouve dans `monitoring/web` ni dans le moteur Python de theme. Les fontes et leurs licences restent dans les actifs ITops. Les points d'entree chargent les ressources actualisees en version `20261201_07`. Le dossier temporaire Inter et les travaux utilisateur sont conserves. |

### Verifications executees

- 90 tests JavaScript passes avec tous les fichiers `monitoring/tests/*.test.cjs`. Les nouveaux tests couvrent les refus d'import 403/413/422/500, les seules reprises 404/405, la transmission du payload, le blocage de l'export avant lecture des donnees et les courses de preferences entre sessions/reponses. Deux fixtures historiques de permissions ont ete raccordees aux vrais moteurs charges plutot qu'a une fonction extraite sans ses dependances ; leurs assertions de droits et d'echappement sont conservees.
- 39 tests Python passes avec l'interpreteur PyCharm `venv312` : themes, sessions, permissions de modules et de proprietaires, permissions des liens de fiches, politique d'import des credentials, import tabulaire d'equipements et champs de services. Les tests de routes utilisent FastAPI/TestClient et des dependances en memoire ; ils ne changent pas les comptes de l'instance.
- `node scripts/capture_interface_reference.cjs phase6` produit 299 captures et le [rapport navigateur](interface-reference/phase6/report.json), sans debordement horizontal du document. La recette reprend les consommateurs des phases precedentes et ajoute menu actualise avec focus conserve, date obligatoire/annulation/validation en panneau enfant, 2000 lignes avec action sur la bonne fiche apres recherche, huit ouvertures/retours successifs, fiche de 40 champs et zoom a 200 %, preference de colonnes/theme apres vrai rechargement de page, puis separation de deux comptes fictifs. La persistance de cette derniere fixture est interceptee dans son `sessionStorage` ; aucun PUT ne parvient au serveur reel.
- Captures bureau/mobile et clair/sombre inspectees, notamment date, fiche device, menu actualise, fiche longue au zoom et preferences rechargees. Comparaison structurelle avec les references de phase 0, conservees sans regeneration ; leurs jeux de donnees ne sont pas tous identiques et ne permettent pas une comparaison pixel a pixel.
- Syntaxe des scripts web et de recette controlee par `node --check`, diff relu et espaces controles par `git diff --check`. Verification finale explicite : aucun nouveau TreeView de production ; menu, actions, formulaire de date, panneau enfant, soumission, transport JSON et telechargements de cette phase utilisent leurs contrats partages.
- Instance de developpement : GET `/portal` verifie HTTP 200 avec les nouvelles URL de ressources ; GET `/auth/me` et `/admin/custom-services` avec un jeton fictif invalide refuses HTTP 401. Ces GET confirment la disponibilite et la protection anonyme, pas les parcours authentifies de sauvegarde.

Exemples : [menu actualise](interface-reference/phase6/itops-acceptance-menu-light-1440-refreshed.png), [date de rappel](interface-reference/phase6/itops-acceptance-date-light-390-valid.png), [fiche longue a 200 %](interface-reference/phase6/itops-acceptance-volume-dark-1440-zoom200.png), [preferences apres rechargement](interface-reference/phase6/itops-acceptance-preferences-dark-1440-after-reload.png).

### Rendus specialises conserves et limites

- `portal.js` : projections de cellules de relations (`renderLinkedColumnCell`), groupes de documents, graphes de relations et concepteurs de schemas conservent leurs donnees et rendus de domaine. Ils consomment les controles et TreeView partages lorsqu'ils en ont les fonctions. Leur transformation en champ ou tableau generique ferait perdre provenance, relations ou configuration ; aucune copie de moteur de navigation ou de soumission n'est ajoutee.
- `shared_import.js` : apercus/mappages conservent leurs tables specialisees partagees. `downloadExport` reste binaire ; il n'est pas converti en JSON. `portal.js`, `app.js`, `shared_network_scan.js` et `shared_download.js` conservent les fetch de fichiers, flux SSE/NDJSON et mecanismes WebSocket. Les iframes de modules complets ou d'apercus de documents restent dans leurs usages existants.
- Les preferences de disposition de tuiles dans `app.css` et `createDashboardEditor` restent utiles aux variantes grille/gauche/droite/boutons ; leurs styles ne sont pas declares morts sur la seule presence d'une nouvelle barre de navigation.
- Aucune session authentifiee utilisable n'a ete fournie pour la recette de l'instance. Les creations/modifications reelles, tous les schemas utilisateurs, tous les roles de la base, les connexions AD/SMB, l'envoi de mails et les sauvegardes distantes reelles restent non verifies. Le fonctionnement sur les fixtures et les services en memoire ne vaut pas validation de ces integrations.

La phase 6 technique est livree sur cette branche avec ces limites explicites. La validation metier authentifiee reste necessaire avant une mise en production. Aucun compte de demonstration cree dans l'instance, aucun fichier metier supprime, aucun commit, push ni deploiement effectue.

## Evolution UX validee apres la migration

La premiere etape ergonomique validee se concentre sur trois priorites : reserver les tuiles a l'accueil, fiabiliser les retours liste/fiche et rendre l'accueil utile avec les donnees deja disponibles. Elle est livree sur la meme branche.

- **Accueil operationnel partage** : `dashboard.createCardMarkup` rend les definitions de carte transmises par le portail. Les compteurs de modules proviennent de `/auth/me/modules`, et les hors-ligne/total du snapshot Monitoring existant. Une valeur absente reste Indisponible, une donnee non encore chargee affiche Chargement ; aucun zero n'est invente pour ces etats. Le bouton hors ligne ouvre le vrai moteur Monitoring filtre par statut. `setContext` expose cette destination dans le moteur partage, sans seconde liste.
- **Favoris et catalogue** : ordre, masquage et epinglage reutilisent `/dashboard-preferences/portal`. L'epinglage signifie desormais Favori et remonte les cartes concernees. Tous les modules revele temporairement les cartes masquees de l'utilisateur, sans reecrire sa preference. Personnaliser reste accessible depuis l'accueil ; l'entree du profil y revient d'abord par la navigation commune. Les anciennes dispositions gauche/droite/boutons restent stockees pour compatibilite ; cet accueil utilise une grille pleine largeur. Aucun effacement de preferences n'est effectue.
- **Espaces distincts** : `createEditor({overviewOnly:true})` et `setWorkspaceActive` retirent tuiles et en-tete d'accueil dans les inventaires et concepteurs. Gestion, Configuration et Aide gardent leur place dans la navigation globale. Les commandes Changer de module et Donnees du module sont rendues par `SharedModalController.setWorkspaceActions` dans l'en-tete de travail et se masquent dans les fiches. Le positionnement commun rattache un menu a son ancre ; un menu d'espace de travail ne reste pas dans la barre laterale mobile masquee. `SharedTopMenuController.contains` distingue le declencheur d'un clic exterieur.
- **Retours et sauvegardes** : focus et defilements passent par `captureViewState/restoreViewState`. Les valeurs no-code sont synchronisees avant une fiche liee pour conserver les saisies qui n'ont pas encore declenche change. Un retour retrouve le contexte objet de l'inventaire suspendu et ses callbacks. Le rechargement apres sauvegarde conserve recherche, filtres, tri serveur et selection des lignes presentes, tout en relisant les versions serveur. Le retour a l'accueil recharge les compteurs si des donnees de modules ont ete modifiees. Les instantanes de brouillon restent en memoire et excluent mots de passe, fichiers et champs caches ; une fin de session detruit aussi les espaces suspendus.

Verification : 91 tests JavaScript passes, dont le contrat d'indicateurs absent/zero/chargement et l'echappement des cartes. `node scripts/capture_interface_reference.cjs ux` produit 327 captures et le [rapport UX](interface-reference/ux/report.json) : les regressions precedentes restent actives ; les nouveaux parcours verifient favoris, catalogue, conservation de l'ancienne preference de disposition, destination Monitoring hors ligne, retrait/retour des tuiles, commandes globales stables, menus de module visibles sur mobile, brouillon d'une fiche liee avant change, recherche/tri/selection apres rafraichissement et disparition de l'espace a la fin d'une session. Aucun debordement horizontal du document detecte. Les captures d'accueil, de module, de fiche et de menu ont ete inspectees en bureau/mobile et clair/sombre. Les actions serveur sont interceptees dans les fixtures ; aucune sauvegarde de fiche reelle n'a ete effectuee.

Sources principales : `shared_ui.js`, `portal.js`, `shared_monitoring_module.js` et `app.css` ; le runtime `app.js` utilise aussi la detection commune de clic exterieur des menus. Echap ferme d'abord le menu contextuel sans fermer son espace, puis rend le focus au declencheur ; le controleur retire son ecouteur a la fermeture. Les commandes de travail ont des libelles compacts sur mobile, avec leur nom accessible complet. Les ressources statiques portent la version `20261201_08`. Aucun nouveau TreeView de production, moteur de menu, formulaire local ou transport HTTP n'est ajoute. Les limites de recette authentifiee de phase 6 restent applicables. Les vues enregistrees et les indicateurs metier supplementaires restent une evolution suivante ; les cartes exposees ici utilisent les contrats et sources actuellement disponibles.

Exemples : [accueil](interface-reference/ux/itops-ux-overview-light-1440.png), [favoris sur mobile](interface-reference/ux/itops-ux-overview-light-390-favorites.png), [espace de module](interface-reference/ux/itops-ux-overview-light-1440-workspace.png), [brouillon retrouve](interface-reference/ux/itops-ux-records-light-1440-parent-draft.png).

## Icones et couleurs partagees

Le catalogue permanent `shared_icons.js` reprend les 37 pictogrammes du catalogue SVG integre a Inter, avec 14 complements techniques ITops. Les menus, tuiles, galerie de configuration et cartouches de relations consomment les memes definitions et la meme resolution d'identite. Il ne depend pas du dossier temporaire `Inter/`. Les anciens noms (`copier`, `school-building`, etc.) sont des alias ; une configuration existante conserve son nom tant que l'utilisateur ne choisit pas une nouvelle icone.

La galerie passe par `formControls.createIconPickerMarkup`, les actions et le champ couleur partages. Les champs persistants `icon` et `color` restent inchanges. La couleur configuree se propage aux marques, bordures et cartouches, y compris pour les personnes ; le texte suit le theme et le contraste des pictogrammes est calcule. Un rafraichissement de couleur actualise la navigation sans perdre le focus. Le bouton de demarrage Monitoring conserve son action existante.

Verification : 95 tests JavaScript passes. `node scripts/capture_interface_reference.cjs icons` reprend les regressions precedentes et ajoute les parcours d'identite dans les deux themes, sur mobile et bureau. Le [rapport icones](interface-reference/icons/report.json) et les captures sont archives separement des references precedentes. Les actions de configuration sont exercees avec des donnees en memoire : aucune definition reelle n'est enregistree sur le serveur. Le serveur de developpement sert le nouveau catalogue et les points d'entree avec la version de ressources `20261201_09`.

## Ajustement des actions et des fiches adaptatives

La colonne Actions de Monitoring affichait le libelle des commandes dans des boutons iconiques de 30 px. `SharedTreeView.renderRowActions` conserve maintenant ce libelle dans le titre et le nom accessible, et rend les boutons dans un groupe espace et repliable. Les actions explicitement textuelles conservent leur texte. Tous les consommateurs du moteur beneficient de cette correction, sans surcharge Monitoring.

Le bouton Changer de module est retire des commandes de l'espace de travail ; la navigation commune bureau/mobile assure cet acces. Donnees du module reste accessible dans l'en-tete. Le parcours de retour a l'accueil utilise maintenant directement la navigation commune.

Les fiches principales et enfants heritent d'une largeur adaptee par `app.css` : 560 px pour une fiche simple ; une grille d'au moins cinq elements declenche une largeur fluide plafonnee a 920 px ; un TreeView visible declenche une largeur fluide plafonnee a 1440 px. La largeur reste bornee au viewport et les petits ecrans utilisent toute sa largeur. Les blocs caches et les details fermes ne l'elargissent pas. L'ajout, le retrait ou l'ouverture d'une section ajuste la largeur sans recreer les controles ou TreeView.

Verification : 96 tests JavaScript passes, dont le rendu iconique accessible et la conservation des actions textuelles. `node scripts/capture_interface_reference.cjs layout` reprend les parcours precedents et ajoute les verifications de largeur compacte/formulaire/TreeView, modification du contenu, sections repliees et masquees, fiches enfants, conservation des saisies, actions desactivees et absence de chevauchement dans Monitoring. Le [rapport de mise en page](interface-reference/layout/report.json) et les captures utilisent des donnees fictives sans modification de donnees serveur. Les points d'entree servent la version de ressources `20261201_10`.

## Audit des formulaires et du catalogue partagé — 3 décembre 2026

La lecture du code a identifié deux causes distinctes : le parcours direct vers les paramètres d'un module ne chargeait pas le catalogue des listes partagées, et le sélecteur de liste était déclaré `wide`. Une erreur du catalogue était en outre transformée en liste vide marquée comme chargée, empêchant une reprise normale. Ces constats portent sur le code ; le processus et la version réellement chargés en production n'ont pas été inspectés.

`openNoCodeServiceEditor` demande désormais une actualisation explicite des seules listes avant d'ouvrir l'éditeur. Le magasin d'administration, le transport JSON et leurs permissions restent utilisés. Un échec du catalogue conserve son erreur réelle, invalide sa partie du cache et permet de réessayer ; les erreurs des autres données d'administration sont propagées séparément. La source Entités lit la configuration existante, quelle que soit sa date de création : aucune recréation ou migration d'entité n'est nécessaire.

Les URL de ressources sont incrémentées dans les quatre pages d'entrée : `app.css` passe à `20261203_03`, `shared_ui.js` et `portal.js` à `20261203_02`. Les ressources versionnées peuvent rester en cache une semaine ; ces nouvelles URL évitent de conserver le code précédant la source dynamique après une mise à jour. Elles ne remplacent pas le redémarrage du processus serveur lors d'un déploiement Python.

Le transport `shared_api.js` présente les erreurs de jeton absent/vide et de session invalide/expirée avec le message « Session expirée. Veuillez vous reconnecter. ». Les adaptateurs du portail et de Monitoring délèguent la formulation au même normaliseur. Les règles de déconnexion et de protection contre les réponses d'une ancienne session sont conservées ; les identifiants invalides, refus de droits et erreurs d'authentification d'autres ressources restent distincts. `shared_api.js` et `app.js` passent à `20261203_01` pour renouveler leur cache. Les 129 tests JavaScript, dont les régressions d'authentification et de session, passent.

La mise en page est corrigée dans `app.css` pour les quatre grilles partagées `modal-grid`, `modal-settings-grid`, `inventory-form-grid` et `type-schema-field-grid`. Elles calculent leurs colonnes selon leur largeur disponible, avec une largeur minimale de 20 rem bornée par leur conteneur. Les replis concurrents fondés uniquement sur la largeur de fenêtre sont retirés. Les sélecteurs ordinaires utilisent le dimensionnement intrinsèque du navigateur lorsqu'il est disponible ; le repli existant reste borné à 24 rem et au conteneur. Les champs `wide/full`, zones de texte et chemins longs conservent leur étendue explicite. Les titres, actions et grilles empilées peuvent se replier sans imposer leur largeur minimale au formulaire. Le sélecteur de liste partagée reprend la largeur ordinaire d'un champ.

La recette `node scripts/capture_interface_reference.cjs forms` couvre cinq résolutions (390, 768, 1024, 1440 et 1920 px), les deux thèmes, les contrôles partagés, les formulaires utilisateurs/équipements, les panneaux enfants et l'éditeur réel des champs. Le scénario dédié vérifie l'ouverture directe avec un cache vide, le choix de la source Entités, un libellé long, la conservation du brouillon, une erreur puis une reprise du catalogue, et chacune des quatre grilles dans un conteneur de 310 px. La recette des panneaux adaptatifs conserve ses contrôles mobile/bureau et vérifie l'élargissement/repli selon les sections, les TreeView et les fiches enfants. Les [résultats et captures](interface-reference/forms/report.json) utilisent des réponses API en mémoire, sans session ni modification de données de production.

Limites de l'audit : les tableaux détaillés et le graphe des relations conservent leur défilement interne intentionnel ; ils ne sont pas assimilés à des champs de formulaire. Aucun nouveau TreeView, menu, formulaire métier ou transport HTTP n'est créé. Les contrôles natifs de l'éditeur restent adaptés par `enhanceFormControls`, les panneaux par le moteur modal, les appels par le transport partagé et le catalogue par le magasin d'administration. Les schémas personnalisés et les données de l'installation de production restent à vérifier sur cette installation.

## Definition de fin

Un module existant ou nouveau obtient la charte, la navigation et les interactions communes par configuration, composition ou heritage des composants partages. Il ne reconstruit pas localement les controles disponibles. Les parcours metier et permissions sont preserves, et les consommateurs des contrats modifies ont ete verifies.
