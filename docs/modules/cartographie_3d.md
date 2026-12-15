# ITops — Cartographie autonome

> État : socle GPS, projection GeoJSON, viewer par module, fonds IGN locaux, légende et configuration de l'aperçu/couleur réalisés sur `feature/cartographie-3d-cesium`. Relief, bâtiments 3D et carte générale restent à réaliser. Le contrat d'activation et de saisie est décrit dans [no_code.md](no_code.md#socle-de-géolocalisation-des-modules).

## État implémenté : viewer par module

Le cadrage initial conserve la vue aérienne verticale sur le contour communal complet (`view_bounds` du paquet local). Le bouton Vue verticale rétablit ce même cadrage après un zoom ou un déplacement, plutôt que de cadrer uniquement les points GPS. Cadrer les équipements conserve son action sur les marqueurs. Le calcul et le rétablissement du cadrage passent par le viewer partagé ; les actualisations de données conservent la caméra courante.

Le composant partagé trie les équipements une fois par chargement et indexe les fiches visibles par identifiant. La recherche filtre aussi les équipements sans coordonnées. Le survol et l’ouverture utilisent ce même index, reconstruit après une actualisation. Plusieurs notifications reçues pendant un chargement déclenchent une seule relecture à sa fin.

Dans Identité > Paramètres avancés > Cartographie, quatre listes permettent de choisir directement les informations de l'aperçu dans l'ordre souhaité ; Aucune omet l'information. Il n'y a pas de case d'activation supplémentaire. `cartography.preview_field_keys` contient cette sélection ; une liste vide conserve seulement le titre. Une ancienne configuration sans cette option garde le comportement automatique jusqu'à sa prochaine sauvegarde, où les choix affichés sont explicitement enregistrés. La sauvegarde refuse d'annoncer un succès si la réponse serveur ne conserve pas ces choix. Seuls les champs visibles texte, liste, date et décimal non sensibles sont autorisés et validés côté serveur. Les libellés des valeurs de listes partagées sont repris ; les nombres nuls sont conservés.

Le paquet IGN local décale son cadrage initial vers l'ouest (0,034 degré de longitude), pour sortir la zone blanche maritime de la vue bureau. La couverture des tuiles est étendue de 0,03 degré à l'ouest pour éviter une bande vide de l'autre côté. Le zoom, l'orientation et l'emprise nord/sud sont conservés. Le paquet du 7 décembre comprend 2 314 images, pour 73 138 789 octets ; l'ancien paquet est conservé.

Le choix « Hériter des couleurs de la liste » stocke `cartography.color_field_key` et référence la correspondance existante `tile_config.row_formatting`, sans copier ses couleurs. Le contrat actuel ne configure qu'une liste de référence par module : cette liste est proposée lorsqu'elle existe. Les changements de sa palette se répercutent au prochain chargement cartographique, même si la coloration du tableau est désactivée. Une valeur sans couleur, une référence remplacée ou le choix Couleur neutre donnent un marqueur gris. Les anciennes correspondances `thematic` restent utilisées tant que le nouveau choix n'est pas renseigné. La légende reprend les libellés de la liste. La configuration masquée par désactivation reste conservée.

Verification de l'audit : 570 tests Python et 154 tests JavaScript reussis ; 48 tests Python conditionnels ignores (dont les integrations MariaDB non activees). Les recettes navigateur couvrent les parametres, la palette et Cesium/WebGL reel. Les donnees de recette sont en memoire ; la sauvegarde en production n'est pas validee par ces recettes.

L'espace cartographique est centré et limité à 1 180 px de large. La présentation suit Interventions : aucun cadre extérieur ni bandeau au-dessus de l'image ; seuls les coins supérieurs du conteneur cartographique sont arrondis avec le rayon partagé. Les boutons +/− sont superposés en haut à gauche, construits par la fabrique d'actions commune ; ils utilisent la caméra Cesium et respectent ses distances minimale/maximale. Légende, compteurs, disponibilité des couches et crédits sont regroupés dessous. Les thèmes clair/sombre et la largeur mobile sont vérifiés dans la recette Chrome. La même coque présente Plan IGN et Vue aérienne IGN dans Cesium, sans intégrer le runtime Leaflet d'Interventions ni ses règles métier.

Le viewer utilise uniquement CesiumJS auto-hébergé et les données locales, aucun service ou contenu Cesium ion. Le crédit logiciel est donc affiché en texte « CesiumJS » via l'API publique `CreditDisplay.cesiumCredit`, sans logo ion et sans suppression CSS des crédits. Le `creditContainer` public est placé dans le pied de carte ; son positionnement est adapté dans `app.css` pour neutraliser l'ancrage absolu par défaut du widget dans cette cible externe. L'attribution IGN reste visible et les licences distribuées avec Cesium sont conservées. Les [conditions d'attribution ion](https://cesium.com/learn/ion/content-usage-and-attribution-guide/) s'appliqueraient si cette application utilisait ultérieurement ces services ou contenus.

Le survol d'un marqueur affiche une fiche réduite près du pointeur, via `shared_ui.js:shell.createRecordPreview`. Le serveur enrichit la collection `items` d'une synthèse d'au maximum quatre champs visibles de type texte, liste, date ou décimal, hors libellé déjà affiché et champs sensibles ; les valeurs sont limitées à 200 caractères et échappées par le rendu partagé. Les JEI présentent ainsi matricule, date d'acquisition, ordre de tournée et statut. La même synthèse est disponible dans la sélection au clavier par la liste. Un clic sur le marqueur ouvre directement la fiche de consultation existante, avec protection contre les ouvertures simultanées. L'aperçu disparaît en quittant la carte, pendant les déplacements de caméra, au filtrage et à la destruction du viewer. Les tests couvrent le survol, le clic, l'échappement HTML et l'exclusion des secrets ; une recette Chrome vérifie aussi le rendu de l'aperçu et le bouton primaire.

Le bouton Cartographie déclare `primary: true` dans les actions d'espace de travail ; le moteur partagé lui applique `toolbar-btn primary-btn`, comme Ajouter, sans couleur locale spécifique au module. Le titre de l'espace et l'option du module utilisent également Cartographie. Le nom historique de ce fichier reste conservé pour ses liens et sa spécification cible.

La liste déroulante précède le champ de recherche dans une colonne de 320 px sur bureau, adaptée à la largeur mobile. Elle présente tous les équipements du périmètre autorisé, triés par nom et filtrés par la recherche. Choisir un équipement géolocalisé centre la carte ; un clic sur un marqueur synchronise la liste. Seul le libellé sélectionné est affiché sur la carte pour éviter les superpositions. La fiche sélectionnée et son bouton de consultation se trouvent au-dessus de la carte. Les fiches sans GPS ou avec GPS invalide restent dans la liste avec une mention explicite et sont consultables sans déplacer la caméra. Le contrat GeoJSON fournit une collection complémentaire `items` limitée aux identifiants, libellé, catégorie, disponibilité de position et synthèse, sous les mêmes droits et filtres que les marqueurs.

La stabilité du survol repose sur une détection de marqueur élargie à 22 pixels et une zone géométrique continue entre le point d'entrée et la fiche réduite. L'aperçu reste fixe pour un même contenu, y compris si le pointeur perd momentanément le marqueur mais reste dans cette zone. Il ne capture pas les clics de la carte. Le contrôleur partagé utilise les états CSS pour un fondu et un léger déplacement de 140 ms, sans temporisation JavaScript ; `prefers-reduced-motion` désactive ces animations. Sortir du conteneur de carte, filtrer, déplacer la caméra ou consulter une fiche ferme l'aperçu. La recette Chrome vérifie l'ordre des champs, l'ancrage fixe, la persistance dans la zone de lecture et la réduction des animations.

Depuis un module activé, le bouton Cartographie ouvre un espace partagé. Les filtres courants du module sont transmis au serveur ; la recherche cartographique filtre les libellés déjà chargés. Le viewer propose cadrage des équipements, vues oblique/verticale, sélection d'un marqueur, consultation de la fiche existante et retour à l'inventaire. Les fiches s'ouvrent dans le panneau partagé en conservant le viewer. L'actualisation réconcilie les identifiants sans réinitialiser la caméra ni la recherche ; une erreur conserve le dernier instantané daté. Les positions absentes ou invalides sont comptées.

`GET /admin/custom-services/{service_code}/cartography` exige la session et la lecture du module, ainsi que l'activation de sa cartographie. La route délègue à `services/cartography.py`, qui réutilise l'index et les filtres d'inventaire. Le plafond de 10 000 fiches refuse un périmètre trop large sans publier de résultat tronqué. Seuls identifiant, libellé, catégorie (module), date de modification et coordonnées sont projetés ; les valeurs brutes et les identifiants de connexion ne sont pas transmis. La première valeur textuelle visible non sensible sert de libellé, à défaut l'identifiant. Aucun statut métier n'est deviné : les marqueurs sont gris sans source de couleur configuree.

`shared_cartography.js` porte le viewer et reçoit ses fonctions de chargement, d'ouverture de fiche et de retour. L'adaptateur portail utilise le transport et la navigation existants. `shared_ui.js:shell.registerViewDisposer` rattache la destruction des ressources au cycle de vie commun des espaces et panneaux ; la suspension d'un espace conserve ses ressources. Les contrôles et retours passent par les fabriques partagées, les styles par `app.css`.

### Module pilote JEI en développement

Le 4 décembre 2026, le module personnalisé `journaux_electroniques`, « Journaux électroniques d’information (JEI) », a été créé dans la base locale de développement `network_monitoring` à partir de `Inventaire_JEI_nov2026.xlsx`. Les 22 fiches ont des coordonnées valides ; les statuts du fichier sont conservés : 16 Actif, 2 Dysfonctionnement, 1 Fonctionnement dégradé et 3 Enlevé. Le filtre Statut permet de choisir le périmètre, sans suppression des équipements enlevés. Les autres champs sont Nom, Matricule unique, Date d’acquisition, Ordre de tournée et Commentaire. La cartographie est activée, le propriétaire est `sa` comme pour les modules existants ; aucune permission de rôle n'est ajoutée par le script.

`scripts/configure_jei_cartography.py` est un adaptateur de données qui utilise le lecteur tabulaire, le mapping d'import, la validation et le stockage communs. Il exige explicitement l'environnement de développement local. Sans `--apply`, il prévisualise ; avec `--apply`, il sauvegarde l'état précédent dans `exports/jei_avant_*.json`, crée le module absent et importe uniquement les fiches manquantes. Les identifiants dérivés des matricules rendent la relance idempotente. Des coordonnées invalides, matricules dupliqués ou fiches existantes différentes bloquent l'import sans écrasement. Aucun fichier source ni export métier n'est ajouté à Git.

Le module pilote comporte 22 positions projetables. Les couleurs de Statut sont configurees par le contrat commun ; leur heritage cartographique est active dans la base locale. Cette configuration de donnees ne remplace pas le script d'import et n'est pas embarquee dans Git.

### Installation locale de Cesium

La primo-installation Linux et `scripts/linux/upgrade_itops.sh` installent et verifient automatiquement Cesium via le helper commun `runtime_dependencies.sh`, avant le demarrage ou redemarrage du service. Le manifeste `deployment/runtime-assets.json` epingle `cesium@1.147.0`, son URL et son empreinte SHA-512. L'installateur Python partage `scripts/install_runtime_assets.py` extrait la distribution navigateur et sa licence dans `monitoring/web/assets/cesium/1.147.0`, sans npm, Node ou tar systeme. Le wrapper PowerShell `scripts/install_cesium.ps1` consomme le meme installateur ; `-Python` peut preciser l'interpreteur. Le fichier d'integrite local permet de detecter les fichiers absents ou alteres, notamment les Workers, Assets, ThirdParty et Widgets. Une installation conforme est conservee ; sinon, l'archive verifiee est extraite et validee avant remplacement. Les anciennes versions restent disponibles.

Le repertoire Cesium et `.cache/cesium` restent ignores par Git ; le script Python et les manifestes font partie de l'extraction de production. `python scripts/install_runtime_assets.py --check` verifie les ressources sans ecrire ni telecharger ; sans cette option, il les installe ou les repare. Un premier telechargement exige l'acces HTTPS au registre npm ; une archive conforme en cache est reutilisee. Les fonds IGN et contours restent des donnees locales distinctes, non fournies par le paquet logiciel Cesium. Aucun telechargement de dependance n'est effectue par l'application a l'execution. Le chargement du script et de sa feuille de style reste differe jusqu'a l'ouverture d'une carte. Un echec de chargement des ressources demande de relancer la mise a jour des dependances, sans l'attribuer a WebGL ; le poste utilisateur doit toujours prendre en charge WebGL pour le rendu.

Le viewer désactive imagerie et services ion par défaut, géocodeur, choix de fournisseurs externes et infobulles HTML. Les fonds locaux sont activés depuis le manifeste décrit ci-dessous ; en son absence, le viewer reste utilisable sans fond avec un message explicite. Le terrain est toujours ellipsoïdal : les orthophotos réelles ne constituent pas une maquette de bâtiments 3D.

### Fonds IGN entièrement locaux

`scripts/prepare_local_maps.py` prépare Plan IGN et les orthophotos via le [WMTS officiel](https://cartes.gouv.fr/aide/fr/guides-utilisateur/utiliser-les-services-de-la-geoplateforme/diffusion/wmts/). Sans argument, il prévisualise l'emprise et le nombre de tuiles ; `--apply` télécharge le paquet. Le contour officiel de la commune 06161 fournit le cadrage initial, augmenté de 0,003 degré. La couverture des images est élargie horizontalement à un rapport géographique de 2,6 pour remplir un écran paysage sans modifier le cadrage communal. Le paquet actif de developpement couvre les zooms 10 a 16 : 2 314 images, 73 138 789 octets au 7 decembre 2026. La préparation est bornée à 2 500 fichiers, 100 Mo, quatre téléchargements concurrents et vérifie l'espace libre ; elle reprend les fichiers déjà présents. Le manifeste n'est publié qu'après réussite complète, par remplacement atomique. Aucune fiche ITops n'est transmise pour préparer ces fonds.

La vue initiale utilise la photographie aérienne, orientée verticalement et au nord, sur `view_bounds` (commune) plutôt que `bounds` (couverture des images). Le contour GeoJSON local est affiché en pointillés et identifié dans la légende ; il ne peut pas intercepter une action sur un équipement. La vue oblique reste disponible. Les fonds limités sont superposés à une base mondiale neutre : ils ne deviennent jamais la première couche d'imagerie. C'est nécessaire car [Cesium étire les texels de bord de sa couche de base sur le globe](https://cesium.com/learn/cesiumjs/ref-doc/ImageryLayer.html#isBaseLayer). La recette vérifie cette composition et capture Plan / Vue aérienne à l'emprise communale complète, afin de couvrir le défaut qui échappait aux premières captures rapprochées.

Le répertoire est `.map-data` à la racine du projet, ou `NMP_CARTOGRAPHY_DIR` si défini, hors Git. Il contient les tuiles XYZ Web Mercator, le contour communal et un manifeste versionné (sources, date de préparation, emprise, attribution et licence). `cartography_backgrounds.py` valide ce manifeste et ne retourne que des URL locales. Le serveur monte ce répertoire en lecture seule sous `/web/cartography-data`, avant le montage web générique. Il ne contient que des fonds géographiques publics, jamais les fiches ou leurs coordonnées d'inventaire. Le composant propose Plan IGN / Vue aérienne IGN avec un contrôle partagé et conserve caméra, recherche et sélection lors du changement de fond. Il n'existe aucun secours externe vers IGN ou OpenStreetMap pendant l'utilisation ; des tuiles manquantes produisent une erreur explicite. Le plafond de détail est 16 : un zoom plus rapproché agrandit les images disponibles et n'ajoute pas de détail. L’installation Debian et la mise à jour lancent automatiquement `python -m scripts.prepare_local_maps --ensure` avant le démarrage du service. Le contrôle vérifie le manifeste, le contour et les fichiers des deux fonds. Un paquet complet reste utilisable sans connexion à IGN. En primo-installation ou si les fonds sont incomplets, le script utilise `deployment/itops-fonds-ign-06161.tar.gz`, livré dans le dépôt. Il vérifie l’empreinte SHA-256 de `deployment/runtime-assets.json`, extrait le paquet dans un répertoire temporaire, contrôle les deux couches, le contour et les 2 314 tuiles puis publie le manifeste en dernier. Les données publiques proviennent de la Géoplateforme IGN et de l’API Découpage administratif, paquet du 7 décembre 2026, Licence Ouverte 2.0. Le téléchargement direct nécessite un accès HTTPS à `geo.api.gouv.fr` et `data.geopf.fr` uniquement en l’absence de l’archive ou pour la préparation manuelle avec `--apply`. En cas d’échec, la procédure s’arrête avant le redémarrage. Pour relancer uniquement cette étape en production, utiliser `sudo bash -c '. /opt/itops/scripts/linux/runtime_dependencies.sh && ensure_itops_map_dependencies /opt/itops'`. Le cache automatique reste réutilisable après une interruption, même le lendemain. Si IGN répond HTTP 404, le téléchargement réessaie la même tuile avec le séparateur MIME non encodé. Un échec persistant indique la couche, le zoom, les coordonnées de tuile et l’URL. Les fichiers valides restent disponibles pour la reprise. Un transfert hors ligne peut également fournir le répertoire versionné complet et son manifeste, à publier en dernier. Les coordonnées des équipements restent indépendantes du paquet.

### Légende et futur champ liste de couleurs

`tile_config.cartography.thematic` prépare le contrat déclaratif `{ "field_key": "statut", "colors": { "Valeur de liste": "#rrggbb" } }`. La validation partagée exige un champ de type liste du même module et des couleurs hexadécimales ; pour une liste locale, les valeurs doivent appartenir aux options du champ. Ce réglage est conservé par l'activation/désactivation dans les paramètres. Aucun nom de module ou statut JEI n'est codé dans le moteur. L'éditeur graphique de cette correspondance sera une étape ultérieure ; le module pilote conserve actuellement ses marqueurs neutres.

La projection fournit la couleur de chaque marqueur et une légende des valeurs configurées. Les valeurs vides ou sans correspondance restent neutres avec une entrée distincte. Sans configuration, la légende indique simplement Équipements. `shared_ui.js:shell.createLegendMarkup` porte le rendu commun, les libellés échappés et les pastilles de couleur validées ; `shared_cartography.js` l'affiche sous la carte. Les compteurs de légende portent sur le périmètre chargé côté serveur, indépendamment de la recherche visuelle temporaire.

### Vérifications et suite

`node scripts/verify_cartography.cjs` exécute une recette isolée avec Chrome et le vrai Cesium : WebGL, marqueurs fictifs identifiés comme démonstration, actualisation, erreur conservant les données et destruction, sans requête HTTP vers un tiers. Si le paquet local est présent, la recette sert aussi ses vraies tuiles, vérifie Plan / Vue aérienne et attend leur chargement avant les captures clair/sombre et bureau/mobile. Les tests de contrôleur vérifient réconciliation, caméra conservée, changement de fond local et invalidation après destruction. Les tests Python couvrent projection, droits, activation, filtres, manifeste local et correspondance liste/couleurs. La lecture réelle de la base de développement confirme 22 JEI, deux fonds et une légende neutre ; les routes statiques servent PNG/JPEG en HTTP 200 et l'inventaire sans session retourne 401. La consultation du parcours complet dans une session utilisateur réelle reste à vérifier.

Restent : relief et bâtiments locaux ; éditeur de correspondance des couleurs avec une liste du module, icônes et champs de présentation ; carte générale entre modules. CTM et synchronisation OVH restent hors de ce jalon. Les sections suivantes décrivent la cible initiale, au-delà de l'état implémenté ci-dessus.

## 1. Mission confiée à Codex

Développer une fonctionnalité de cartographie 3D dans ITops, limitée à Villeneuve-Loubet, permettant de visualiser les équipements municipaux géolocalisés. Utiliser CesiumJS en auto-hébergement, sans dépendance obligatoire à Cesium ion, Google Maps ou une API cartographique commerciale.

Cette première phase concerne uniquement ITops. Concevoir le module pour qu’il puisse être réutilisé ultérieurement dans le portail de gestion des interventions CTM hébergé chez OVH (`ctm.extraloubet.fr`). Ne pas modifier le portail CTM ni mettre en place de transfert de données vers OVH dans cette phase.

## 2. Consignes Git impératives

- Lire les instructions du dépôt (`AGENTS.md`, README, documentation), identifier l’architecture, les conventions et la branche de développement de référence.
- Exécuter `git status --short --branch` et vérifier la branche courante avant toute modification.
- Créer une branche dédiée proposée : `feature/cartographie-3d-cesium` depuis la branche de développement de référence identifiée. Ne pas supposer que `main` est la branche de développement.
- Si cette branche existe déjà, vérifier son origine et son contenu avant de la réutiliser. Si des modifications locales préexistantes risquent d’être mélangées au travail, ne pas les écraser, les remiser ou les déplacer sans accord ; utiliser un worktree isolé si approprié, sinon signaler le blocage.
- Ne pas modifier directement `main`, fusionner, pousser vers un dépôt distant ou déployer en production sans instruction explicite.
- Préserver les fonctionnalités existantes et respecter les conventions de commits du dépôt. Ne jamais versionner des secrets ni de volumineux jeux de données géographiques.

Exemple, uniquement après identification de la bonne branche de départ et vérification de l’état du dépôt :

```bash
git status --short --branch
git switch -c feature/cartographie-3d-cesium
```

## 3. Prise en compte du contexte existant

ITops est un projet existant développé avec Codex et disposant déjà de sa documentation technique. Aucun audit exhaustif, rapport d’audit ni refonte de l’application ne sont demandés.

S’appuyer en priorité sur `AGENTS.md` (si présent), le README et les fichiers Markdown pertinents du dépôt. Consulter uniquement les portions du code et des configurations nécessaires à la fonctionnalité. Respecter l’architecture, les conventions et la pile technique existantes.

Réutiliser les composants de navigation, les permissions, les modèles d’équipements, les API et les mécanismes de tests existants, notamment ceux des journaux électroniques d’information municipale (JEI). Ne pas créer d’inventaire parallèle. Vérifier uniquement les prérequis nécessaires à l’intégration.

Poursuivre directement le développement sur la branche dédiée. Limiter les modifications au périmètre demandé ; signaler les éventuels blocages concrets sans inventer d’informations ni entreprendre de refonte non demandée.

## 4. Périmètre fonctionnel de la première version

### Interface

- Ajouter une entrée « Cartographie 3D » dans la navigation existante, soumise aux permissions ITops.
- Afficher une carte occupant l’espace disponible, adaptée aux écrans de bureau, cohérente avec l’interface actuelle.
- Initialiser la caméra au-dessus de Villeneuve-Loubet (centre et emprise configurables ; coordonnées à vérifier), avec vue oblique, zoom, rotation, inclinaison et retour à la vue initiale.
- Prévoir une vue verticale 2D ou quasi 2D, une légende, des filtres par catégorie et état, une recherche d’équipement et un bouton « Actualiser ».
- Afficher un message explicite si un fond de carte, le relief ou les bâtiments ne sont pas disponibles ; ne pas prétendre afficher des données réelles si elles sont absentes.

### Équipements

Commencer par les JEI si leurs données sont disponibles, puis rendre l’architecture extensible aux bornes, caméras, armoires et autres catégories autorisées. Ne pas élargir automatiquement les droits de consultation.

- Afficher les équipements géolocalisés avec des icônes adaptées et des couleurs associées aux états existants : vert opérationnel, orange dégradé, rouge en panne, gris inconnu ou hors service selon la nomenclature réelle.
- Prévoir le traitement des équipements déposés selon le modèle existant : masqués par défaut si pertinent, éventuellement visibles via un filtre historique. Distinguer une suppression d’une dépose.
- Au clic, afficher une fiche avec nom, catégorie, référence, état, adresse si disponible, dernière mise à jour et lien vers la fiche ITops existante selon les droits.
- Ne pas inventer de positions GPS. Signaler les équipements non géolocalisés dans un compteur ou une liste adaptée.
- Le bouton « Actualiser » recharge uniquement les équipements et leurs états depuis l’API ; conserver la position de la caméra et les filtres. Réconcilier les identifiants pour ajouter, modifier ou retirer les marqueurs. En cas d’échec, conserver les dernières données valides et afficher une erreur ainsi que leur date de chargement.
- La première version cartographique est en consultation. Réutiliser les écrans d’édition ITops existants. Si aucun mécanisme de saisie GPS n’existe, proposer une extension minimale conforme au modèle existant, sans créer de doublons ni modifier les données réelles sans validation.

## 5. Socle technique CesiumJS

- Utiliser une version stable de CesiumJS épinglée, compatible avec le projet, et héberger localement les scripts, styles, Workers, Assets, ThirdParty et Widgets nécessaires.
- Configurer le chemin des ressources Cesium selon le mécanisme de build et le préfixe de déploiement réels. Vérifier le chargement des workers et les types MIME.
- Désactiver explicitement les fournisseurs et services Cesium ion par défaut, les géocodeurs externes et toute imagerie par défaut nécessitant un token. Utiliser une couche locale configurée et un terrain local lorsque disponibles ; sinon prévoir un mode de développement explicite sans imagerie ou sur ellipsoïde.
- Aucune dépendance CDN ni requête réseau vers des tiers à l’exécution. Le téléchargement initial des dépendances et des données ouvertes peut nécessiter Internet.
- Conserver les attributions et licences requises par CesiumJS et les fournisseurs de données.
- Détruire proprement le viewer et ses écouteurs lorsque la page est quittée ; éviter les chargements multiples et les fuites mémoire.

### Données géographiques locales

| Couche | Source envisagée | Format de diffusion envisagé |
|---|---|---|
| Imagerie aérienne | IGN BD ORTHO | Tuiles raster locales XYZ/TMS selon configuration |
| Relief | IGN RGE ALTI ou MNT LiDAR HD | Terrain compatible Cesium, par exemple quantized-mesh |
| Bâtiments | IGN BD TOPO | GeoJSON extrudé ou 3D Tiles |
| Modèles détaillés (option ultérieure) | LiDAR HD / données ouvertes disponibles | 3D Tiles après préparation |
| Limites communales | Données administratives ouvertes | GeoJSON WGS84 |

Vérifier disponibilité, licences, couverture et formats réels sur les sources officielles : https://geoservices.ign.fr/ et https://cartes.gouv.fr/.

Le relief, les orthophotos et les bâtiments sont des données distinctes du moteur CesiumJS. Les bâtiments extrudés ne constituent pas une maquette photoréaliste de type Google Earth. Ne pas promettre un modèle photoréaliste préexistant ni utiliser des tuiles Google non autorisées.

Prévoir une configuration des URL locales et une documentation de préparation via QGIS/GDAL et des outils adaptés à chaque format. Les sources IGN peuvent être en Lambert-93 ; vérifier les projections, la convention XYZ/TMS et les références altimétriques avant conversion. Ne pas réaliser de téléchargement massif ni de conversion lourde sans vérifier espace disque, emprise et outils disponibles.

Stocker les jeux de données en dehors de Git, dans un répertoire configurable servi en lecture seule par Caddy ou le mécanisme statique existant. Prévoir un manifeste de version, sources, licences, date, emprise et formats. Limiter les données à la commune et à une marge configurable autour de ses limites.

## 6. API et contrat de données réutilisable

Créer ou adapter une API locale authentifiée de consultation des équipements, en respectant les conventions d’ITops. Une route proposée, non imposée : `GET /api/cartographie/equipements`.

Utiliser un contrat GeoJSON standard et stable. Les coordonnées sont `[longitude, latitude]` en degrés WGS84. Les identifiants doivent être stables et uniques ; les catégories et états doivent être normalisés à partir du modèle réel. Exemple fictif :

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "id": "JEI-EXEMPLE",
      "geometry": {
        "type": "Point",
        "coordinates": [7.13, 43.63]
      },
      "properties": {
        "nom": "Panneau exemple",
        "categorie": "JEI",
        "etat": "degrade",
        "reference": "EXEMPLE",
        "updated_at": "2026-12-03T10:00:00Z"
      }
    }
  ]
}
```

Cet exemple n’est pas une donnée réelle à importer. Valider les coordonnées, échapper les textes, ne pas exposer les attributs techniques sensibles. Prévoir une liste blanche des champs renvoyés et appliquer les autorisations côté serveur. Les identifiants stables doivent permettre à terme de conserver le lien entre un équipement et ses interventions, y compris après sa dépose.

Si la base ne dispose pas des coordonnées nécessaires, privilégier une migration additive, réversible selon les pratiques du projet, et testée sur une base de développement. Ne jamais lancer une migration destructive sur la production.

## 7. Architecture réutilisable pour CTM (préparation uniquement)

Séparer les responsabilités :

- Moteur cartographique : initialisation CesiumJS, couches locales, caméra et rendu des marqueurs.
- Composant d’interface : filtres, légende, recherche, sélection et fiche synthétique.
- Adaptateur de données : chargement GeoJSON via une URL ou une fonction injectable.
- Adaptateur ITops : authentification, droits, liens vers les fiches et intégration à la navigation.

Éviter de coupler le moteur au framework backend, à MariaDB, à une URL ITops codée en dur ou à un jeton spécifique. Documenter les interfaces publiques du module afin qu’il puisse être repris dans le portail Node.js CTM.

À terme, CTM utilisera une copie locale du fond 3D et une copie filtrée des équipements publiée par ITops via un flux HTTPS authentifié sortant. Le bouton « Actualiser » de CTM consultera cette copie ; une synchronisation réussie sera datée et les suppressions réconciliées. Le fond de carte ne sera pas retransféré à chaque changement d’état. Les données réseau sensibles et catégories non autorisées ne devront pas être publiées.

Ne pas implémenter la synchronisation OVH, ouvrir un accès entrant vers ITops, modifier les pare-feu, ni coder les interventions CTM dans cette première branche.

## 8. Sécurité et performances

- Respecter les sessions, rôles, protections CSRF le cas échéant et contrôles d’accès existants ; aucune route d’inventaire publique.
- Ne pas désactiver globalement CSP, authentification ou protections TLS pour faire fonctionner Cesium. Adapter au strict nécessaire selon les ressources locales.
- Ne pas afficher du HTML non assaini dans les infobulles ou fiches.
- Charger les tuiles à la demande ; adapter les niveaux de détail et le nombre de marqueurs ; éviter de charger une commune entière en un fichier non optimisé.
- Prévoir un message si WebGL est indisponible. Mesurer les temps de chargement et l’utilisation mémoire sur un poste représentatif lorsque possible.
- Distinguer le cache des fonds statiques (versionnés) de celui des états des équipements (réactualisables).

## 9. Étapes de réalisation

1. Prendre connaissance de la documentation pertinente, vérifier l’état Git et créer la branche dédiée.
2. Installer CesiumJS localement et obtenir une page de développement fonctionnelle sans appel externe obligatoire.
3. Ajouter le chargement des couches cartographiques locales configurables, et documenter la préparation des données IGN. Si les fichiers réels sont absents, tester le moteur sans fond ou avec des fixtures clairement identifiées ; ne pas masquer ce blocage.
4. Connecter les équipements réels disponibles à l’API de consultation, en priorité les JEI.
5. Développer les marqueurs, filtres, fiche, recherche et actualisation sans réinitialisation de la caméra.
6. Isoler les composants réutilisables et documenter leurs interfaces.
7. Exécuter les tests et livrer un bilan avec les éléments restant à faire.

## 10. Tests et critères d’acceptation

- [ ] Branche dédiée utilisée ; aucune modification des branches de référence ni déploiement en production.
- [ ] Page accessible uniquement aux utilisateurs habilités ; tests des accès non autorisés.
- [ ] CesiumJS et ressources chargés depuis le serveur local ; vérifier dans les outils réseau du navigateur l’absence de requêtes cartographiques tierces.
- [ ] Navigation 3D, retour à la vue de Villeneuve-Loubet et interface responsive fonctionnels.
- [ ] Fond, relief et bâtiments réels validés lorsqu’ils sont disponibles ; sinon distinguer explicitement le prototype de la livraison cartographique complète.
- [ ] Marqueurs correspondant aux équipements autorisés avec coordonnées valides et statuts réels.
- [ ] Actualisation testée avec ajout, changement d’état, modification de position et suppression ; pas de doublon ; conservation de la caméra et des filtres.
- [ ] Gestion des coordonnées absentes, données vides, réponses invalides et erreurs réseau ; conservation des dernières données valides.
- [ ] Aucun secret ni donnée géographique volumineuse ajouté à Git.
- [ ] Tests existants exécutés et nouveaux tests adaptés au projet ajoutés ; vérifier les régressions.
- [ ] Documentation suffisante pour installer la carte réelle et réutiliser le module dans CTM.

## 11. Livrables attendus de Codex

- Code fonctionnel sur la branche dédiée, conforme à l’architecture existante.
- Documentation d’installation et de configuration locale (chemins, ressources Cesium, Caddy, configuration, données IGN, licences et procédure de mise à jour).
- Documentation du contrat GeoJSON et du module partagé.
- Tests automatisés lorsque réalisables et procédure de validation manuelle.
- Rapport final : branche utilisée, fichiers modifiés, migrations éventuelles, commandes de lancement, tests et résultats réellement obtenus, limites, risques et prérequis restant à fournir.

Ne pas considérer la cartographie 3D réelle comme terminée si seuls le moteur ou des données de démonstration sont disponibles. Ne pas prétendre avoir exécuté un test qui n’a pas été réalisé. Ne pas fusionner, pousser ni déployer sans demande explicite.
