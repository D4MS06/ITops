# Monitoring et equipements reseau

## Role

Ce domaine gere l'inventaire reseau, les types de devices configurables, la supervision, les outils reseau et les fichiers de configuration. `monitoring/web/app.js` porte le contexte specialise ; `shared_monitoring_module.js` fournit la vue Monitoring native du portail.

La colonne Actions de Monitoring consomme `SharedTreeView.renderRowActions` : la prise en main par defaut, lorsqu'elle est disponible, precede Modifier et Journaux. Ces actions sont iconiques, avec titres et noms accessibles. L'espacement, la taille et le repli du groupe sont portes par le moteur et `app.css`, sans rendu local. Les fiches ouvertes depuis la supervision heritent du panneau droit dont la largeur s'adapte aux formulaires et TreeView visibles ; l'inventaire reste monte sous la fiche.

## Contrats partages

Monitoring natif et autonome restent des vues individuelles : aucune case de selection multiple, ni commande de lot dans leur menu contextuel. Les actions reseau (Ping, DNS, traceroute, etc.) declarent le groupe Outils reseau, ouvert lateralement au survol par le menu partage, egalement accessible au clic et au clavier. Configuration, Copier et Prise en main regroupent les autres actions ; les types sans capacite de configuration ne proposent pas ce groupe. Les callbacks et droits existants sont conserves. L'inventaire Equipements reseau conserve ses cases et ses actions de lot. Les TreeView sont compacts par defaut et heritent de l'ajustement des colonnes au contenu visible et a leur conteneur ; un choix explicite de densite confortable reste possible et se conserve lors du rafraichissement du Monitoring natif.

Le Monitoring natif conserve ses controles et son TreeView quand un instantane ne change pas la structure de la vue. Les changements de notification, acces et configuration font partie de l'empreinte des lignes ; seuls les changements de contexte/type/schema reconstruisent l'espace. Les chargements simultanes de snapshot sont reunis, une mise a jour WebSocket prime sur une lecture HTTP anterieure et une commande invalide les lectures commencees avant sa mutation. Les erreurs du polling sont consommees et affichees avec le feedback partage en conservant les dernieres donnees. `destroy` interdit toute nouvelle publication, clot le chargement, le socket et le timer ; les schemas et actions termines ensuite ne remontent pas l'ancienne vue. Les menus ouverts ciblent toujours les lignes revalidees par le moteur commun.

La tuile Equipements reseau consomme le service partage `dashboard_overview` : total de tout l'inventaire et uniquement les raccourcis Switch (`switch`) et Serveur (`server`), y compris zero. Les autres types restent inclus dans le total et consultables dans l'inventaire. La tuile ne depend pas des seuls types supervises par Monitoring. Les filtres d'affectation `device_type` sont appliques avant le comptage ; un type supprime rend la vue indisponible. Le clic reutilise la navigation commune et le runtime d'inventaire avec le parametre `device_type`, puis `viewDeviceTypeInventory`. Un lien de type seul n'ouvre pas une ancienne fiche conservee en session. Les permissions existantes restent appliquees.

La recette isolee `node scripts/capture_interface_reference.cjs native-tiles native-tiles` verifie les totaux natifs, compteurs de types, zero, raccourci vers le runtime, et absence de total global de secours lors d'un echec. Les [captures](../interface-reference/native-tiles/report.json) couvrent mobile/bureau et clair/sombre sans donnees serveur reelles.

Les devices et leurs types sont exposes par les routes de `monitoring/api/app.py`. Les menus de configuration sont fabriques par `shared_menu.js`. L'import de configuration est commun via `shared_device_config_files.js`. Le stockage distant et la planification utilisent `shared_config_storage.js`; Monitoring ouvre des modales enfants sans charger le module Equipements reseau.

Le flag de type `config_backups_enabled` conditionne les actions de configuration. Les versions de fichiers sont liees au device et conservees dans le stockage dedie ; l'existence d'une version est exposee au client pour activer les actions pertinentes.

Le texte des alertes e-mail Monitoring est configure dans `Configuration > Notifications et e-mails > Modeles de messages`, usage `Monitoring - changement d'etat`. Au premier demarrage suivant la mise a jour, le sujet et le corps precedemment enregistres dans les parametres Monitoring sont copies dans ce catalogue, sauf si un modele Monitoring y existe deja. Les reglages Monitoring conservent le delai entre notifications et les interrupteurs panne/retablissement. Les variables du modele sont `{{device_type}}`, `{{device_name}}`, `{{device_ip}}`, `{{old_status}}` et `{{new_status}}` ; les anciennes formes a une accolade restent compatibles. Un modele Monitoring desactive bloque l'envoi de ces alertes.

Les parametres `Notifications et e-mails > Parametres d'envoi` distinguent le nom et l'adresse d'expedition des notifications ITops de ceux des demandes au prestataire. Les adresses vides utilisent le compte SMTP configure ; une adresse distincte doit etre autorisee par le serveur SMTP. Les taches deja envoyees restent envoyees lors du passage suivant du planificateur, afin d'eviter des envois repetes.

La gestion des identifiants est definie par le schema du type. Les acces Web, SSH et Remote Desktop peuvent avoir chacun un couple chiffre dans le coffre ; TeamViewer utilise son ID et Easy Access. Au chargement des switches, le couple historique est migre une seule fois vers Web si celui-ci ne possede aucun identifiant ; les identifiants Web deja presents sont conserves et l'ancien couple est retire apres verification. Les imports de switches alimentent directement Web ; les autres types conservent leur contrat historique. La consultation requiert `credentials_view`, la modification `credentials_manage` et la revelation d'un mot de passe demande le mot de passe de session. Les identifiants par acces sont consultables dans la fiche et ne sont pas injectes automatiquement dans les clients distants ; l'utilisateur SSH historique reste utilise pour lancer SSH.

Dans les fiches d'equipement, les champs TeamViewer, URL web et utilisateur SSH dependent des actions de prise en main a distance actives pour le systeme choisi, y compris apres un changement de systeme dans le formulaire. Le plugin Remote Desktop utilise l'adresse IP du champ commun et ne requiert pas de champ supplementaire. Les valeurs masquees restent conservees ; l'option distincte de gestion des identifiants pilote les champs login et mot de passe.

La fiche affiche les plugins de prise en main actifs pour l'OS du device sous forme de cartouches. Un clic reutilise l'action distante configuree : TeamViewer et Web ouvrent leur URL, Remote Desktop ouvre le choix de lancement du raccourci RDP, et SSH propose le client local via `ssh://` avec la commande en secours. Un cartouche dont les donnees de connexion manquent est desactive.

Dans la fiche, l'icone œil du champ mot de passe ouvre la revelation protegee par le mot de passe de session lorsque l'equipement possede un mot de passe stocke. La liste des equipements propose une icone de prise en main pour l'action distante par defaut du device ou de son OS, seulement si ce plugin dispose des donnees necessaires. Cette icone lance l'action configuree sans basculer vers un autre plugin.

## Fonctions confirmees

L'inventaire Equipements reseau utilise `NetworkEquipmentTreeView`, heritier de `SharedTreeView`. Recherche, tri clavier/souris, filtres Type/Deploiement, actions de ligne et de selection passent par le moteur commun. Les callbacks reutilisent les operations existantes de fiche, coffre, acces distant et configuration. Sur mobile, la colonne Nom et les actions restent accessibles ; Toutes les colonnes revele les autres dans le defilement interne. Les colonnes et leur ordre logique d'export conservent leurs preferences.

La supervision autonome, Monitoring natif du portail, les types et les fichiers de configuration consomment egalement les interactions de TreeView. Monitoring natif conserve son controleur et ses preferences pendant les actualisations de donnees ; un changement structurel detruit le controleur remplace. La recherche ne repose plus sur un index de ligne pour executer une action. Les callbacks conservent les contextes Monitoring/Equipements reseau, les droits du coffre et les operations de sauvegarde existantes. Voir `INTERFACE_MIGRATION.md` pour la recette sur fixtures et les limites de recette authentifiee.

L'edition depuis Monitoring et depuis Equipements reseau reutilise `NMPDeviceEditorController`, `NMPDeviceWorkflow` et `NMPDeviceRepository`. Apres une sauvegarde reussie, l'adaptateur Monitoring actualise son inventaire et appelle le retour existant du portail `showAppSaveFeedback`, puis le controleur ferme la fiche. Les autres actions du portail utilisent ce meme retour ; elles ne dependent pas d'une fonction globale `showToast`. Une erreur serveur conserve la fiche et son brouillon, sans publier de mutation reussie.

La colonne Actions de Monitoring expose aussi la prise en main par defaut lorsque le plugin configure pour le type, l'OS et l'equipement est executable. `shared_remote_actions.runnableDefaultActionForDevice/canRunActionForDevice` porte la meme disponibilite pour Monitoring et Equipements reseau, y compris le lancement SSH local. L'adaptateur natif indique `rowAction` sur l'action distante choisie, puis le TreeView appelle le traitement distant existant. Les schemas des types presents sont charges aussi dans la vue globale, sans devoir ouvrir le menu contextuel. Les anciens consommateurs qui ne declarent pas `rowAction` conservent leurs actions Modifier/Journaux. Le catalogue distingue `screen`, ecran simple de prise en main, et `monitor`, supervision avec trace.

- inventaire, types, import/export, filtres et actions de device ;
- l'export de l'inventaire peut porter sur le fichier standard ou sur la vue du Treeview, avec ses colonnes visibles dans leur ordre ; le filtre d'affichage « Tout » permet d'inclure toutes les lignes ; le nom du fichier est modifiable et le dossier est choisi via le navigateur lorsqu'il le permet ;
- supervision, snapshot, journaux et demarrage/arret selon les permissions ;
- outils Ping, ports, traceroute, DNS, HTTP(S), SNMP et scan reseau ;
- le scan identifie l'adresse IPv4 du proxy ITops a partir de l'URL publique configuree (Caddy ou Nginx), l'affiche comme « Proxy ITops » et n'offre pas d'ajout de device pour cette ligne ;
- import, consultation et telechargement des configurations de devices eligibles ;
- stockage local, redondance SMB3, test, sauvegarde manuelle et planification automatique.

## Limites

La colonne « Identifiant par défaut » affiche le compte de l’accès configuré pour chaque équipement avec le droit de consultation des identifiants. Pour TeamViewer, elle affiche l’ID. Les comptes Web, SSH et Bureau à distance se modifient dans « Identifiants par accès ». Un ancien compte peut être repris sur un accès vide depuis cette section.

La création utilise le même TreeView et la même modale enfant d’identifiants que la modification. Les comptes saisis restent en mémoire jusqu’à la création de l’équipement, puis sont enregistrés par les routes du coffre avec leurs contrôles de droits. Les brouillons suivent le type et le système choisis. Si une écriture dans le coffre échoue, le formulaire conserve les comptes restants et permet de reprendre sur l’équipement créé. Les champs de l’équipement sont alors figés pour conserver la cohérence avec la fiche enregistrée.

Le stockage reste specialise aux configurations de devices. La synchronisation automatique est executee par le runner de l'API ; elle n'est pas encore planifiee par un moteur d'automation commun. Une destination SMB sous Linux requiert un chemin deja monte et les dependances systeme adequates.

L'identification du proxy dans un scan requiert une URL publique configuree et resolvable en IPv4 depuis le serveur ITops. Les autres hotes ne sont pas classes comme proxy sur la seule base d'une reponse HTTP Caddy.
