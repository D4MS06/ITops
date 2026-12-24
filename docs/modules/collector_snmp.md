# Collecte multiprotocole · SNMP et API Proxmox VE

## Etat

Implémentation en cours sur `feature/collecteur-snmp`, désactivée par défaut.
Le diagnostic ponctuel SNMPv2c historique reste indépendant. Consulter le
[journal de recette](collecteur/livraison.md) avant toute activation.

## Collecte multiprotocole

Le modèle de départ fixe le protocole. Les deux connecteurs partagent la planification, les comptes techniques, les affectations, les permissions, les relevés et les historiques. Les profils antérieurs sans protocole explicite utilisent SNMP. Le nom interne de permission `snmp` reste inchangé. Aucun changement de cible ou d’identifiant n’est appliqué automatiquement.

### Switchs

1. Dans **Synchronisation → Collecte → Profils → Créer un profil**, enregistrer **Switch · Détection automatique**. Garder les mesures système et identifiant matériel actives.
2. Dans **Affectations**, choisir le type Switch, le profil et le compte SNMP de lecture. Utiliser une règle plus spécifique pour les appareils qui ont besoin d’un autre compte.
3. Tester la connexion sur une fiche autorisée. Le test lit sysDescr et sysObjectID. L'identification apparaît aussi dans les détails de collecte. Aucun balayage du réseau ni modification des fiches.
4. Si nécessaire, créer un autre profil en sélectionnant **Hériter de…** puis choisir une famille dans **Application automatique**. Ajouter ses seules métriques supplémentaires avec des clés distinctes. L’affectation du profil parent suffit. Un modèle inconnu conserve les mesures communes.

La détection couvre les descriptions HP 1920, 2530, A5120, HPE 5130, OfficeConnect 1820, Aruba CX 6000, Instant On 1930 et 1960 et D-Link DGS-3120-24PC. Les références génériques ou ambiguës comme « 193 » restent sans classement. Les correspondances exactes proviennent de [ARUBAWIRED-NETWORKING-OID](https://mibs.librenms.org/mib/arubaos-cx/ARUBAWIRED-NETWORKING-OID/) (270 à 280) et de la [MIB D-Link](https://oidref.com/1.3.6.1.4.1.171.10.117.1.2). Les autres correspondances utilisent le texte produit. Qualification sur le parc encore nécessaire.

Un profil manuel hérite des mesures, de la fréquence, de l’historisation et des paramètres de connexion du parent. Une clé locale remplace la mesure homonyme. La configuration refuse les cycles, les parents absents, les protocoles différents et plus de huit niveaux. Une extension automatique ajoute des mesures au parent selon le modèle détecté. Ses réglages de connexion sont ceux du parent lors de cette lecture. Une seule extension est possible par parent et par famille. Les mesures conditionnelles restent en consultation. Les changements de mesures peuvent créer une nouvelle série historique.

### Proxmox VE par HTTPS

1. Dans **Comptes techniques**, créer un compte local, par exemple **Proxmox-API**. Choisir **Jeton API**. Pour un seul serveur, filtrer par **Serveur** et **ProxmoxVE**, sélectionner l’équipement et saisir l’identifiant et le secret. Pour plusieurs équipements, cocher **Multi-jetons**, saisir l’identifiant commun (exemple `itops@pve!monitoring`) puis utiliser le tableau des jetons. Cliquer sur **+ Ajouter** au-dessus du tableau. Dans la modale, filtrer par type et OS, sélectionner l’équipement puis utiliser **Ouvrir l’interface** pour préparer le jeton dans un nouvel onglet. Ce bouton apparaît si une adresse Web sans identifiants est renseignée. Le raccourci ignore les paramètres de requête et le fragment. **Copier le login** reprend l’identifiant complet saisi sur la fiche, même avant enregistrement. Saisir le jeton et cliquer sur **Ajouter** pour faire apparaître le serveur dans le tableau. **Annuler** conserve les filtres précédents. Enregistrer la fiche. La préparation du jeton ne lance aucune collecte. La conversion d’une fiche individuelle conserve la référence du secret au coffre.
2. Choisir le modèle **Proxmox VE · API REST**. Sur un profil existant, utiliser **Ajouter les mesures Proxmox manquantes** puis enregistrer.
3. Dans **Synchronisation → Collecte → Affectations**, sélectionner le profil et le compte partagé. Exemple de cible pour des hôtes indépendants, **OS → Serveur → ProxmoxVE**. Les nouveaux comptes à un ou plusieurs jetons sont sélectionnés explicitement. Les anciens comptes Proxmox individuels conservent le mode automatique.
4. Pour compléter un compte multi-jetons, rouvrir le compte. Cliquer sur **+ Ajouter**, choisir un équipement, saisir son secret en lecture seule et cliquer sur **Ajouter**. Répéter puis **Enregistrer** la fiche. Le tableau contient uniquement les jetons renseignés. Les actions de ligne permettent de consulter, remplacer ou retirer un jeton. Le dernier peut être retiré sans supprimer la fiche. Pour revenir en Standard, retirer les affectations avant de confirmer la suppression des secrets.
5. Tester chaque serveur depuis l’affectation et vérifier son certificat. Les cibles sans jeton sont ignorées.

### Préparation par SSH depuis une affectation (L0 à L5)

Pour des hôtes **Proxmox VE autonomes**, conserver le compte technique local multi-jetons et l’affectation existants. Un compte neuf peut être enregistré avec son identifiant commun au format `utilisateur@pve!jeton` et un tableau vide. Le profil détermine le connecteur. La planification et l’arrivée d’un nouvel équipement ne lancent jamais le déploiement.

1. Dans **Équipements réseau**, utiliser le bouclier **Préparer le serveur pour ITops**. Si une affectation compatible existe, ouvrir **Déployer la collecte** à la fin de la préparation pour cibler uniquement cet équipement. Sur un serveur préparé, **Configurer la collecte** reprend le déploiement compatible ou ouvre le formulaire d’affectation limité à sa fiche. Les règles communes restent administrées dans les affectations. Dès qu’une collecte active est accessible, sa consultation remplace cette action. La préparation reste accessible via **Coffre de secrets → Politiques d’accès SSH → Préparer Linux · sudo restreint**. Vérifier la clé d’hôte et le rôle nominatif avec élévation. Voir la [procédure Linux](terminal_ssh.md). Une clé root directe, un compte partagé ou un accès interactif par su ne permettent pas le déploiement. Confirmer le mot de passe ITops par hôte et par opération. L’administration exige HTTPS ou une boucle locale et les droits SSH, équipements et comptes techniques correspondants.
2. Dans **Synchronisation → Collecte → Affectations**, choisir **Déployer la collecte** sur la ligne compatible. Vérifier les cibles et les IP. La liste respecte les priorités, les exceptions et le périmètre de l’affectation. Les hôtes sans jeton sont présélectionnés. Les jetons manuels sont protégés.
3. **Analyser** contrôle l’accès SSH, le mode autonome, le certificat et la disponibilité du compte sans modifier les comptes API. La première connexion peut inscrire la clé nominative de collecte. Un compte préexistant non géré bloque la création. Utiliser alors la saisie manuelle ou un identifiant dédié. En l’absence de certificat approuvé, ITops compare le certificat HTTPS à celui lu sur le nœud via SSH. Un changement d’empreinte déjà enregistrée impose une vérification séparée.
4. **Déployer la sélection** demande confirmation. Chaque hôte est traité séparément. ITops refait les contrôles, crée le compte du domaine interne PVE et un jeton à privilèges séparés, attribue à chacun le rôle de lecture PVEAuditor sur / avec propagation puis exige au moins une mesure valide avant l’enregistrement dans le coffre. Le certificat vérifié est enregistré avec la référence du jeton. Une modale de suivi distincte affiche une coche verte pour chaque étape terminée. Si le programme est absent ou si su est détecté, utiliser **Préparer Linux · sudo restreint**. Pour une clé d’hôte inconnue, vérifier l’empreinte sur la console de secours. Fermer tout terminal ouvert dans ITops avant de réanalyser. Une règle de rôle incompatible exige une vérification des politiques. Les jetons externes conservent leur mode de gestion manuel. Les autres résultats restent visibles. **Réanalyser** permet de répéter ce contrôle. **Retour à la sélection** conserve la liste. Relancer le déploiement exige une nouvelle confirmation.
5. Pour un jeton créé par ce déploiement, **Renouveler** génère un nouvel identifiant individuel, teste le nouveau secret, enregistre sa référence puis révoque l’ancien jeton après contrôle de propriété. L’identifiant commun de la fiche reste le modèle initial. Un remplacement manuel dissocie la gestion automatique. Le retrait manuel dans ITops ne révoque pas le jeton distant.

**Correction depuis le suivi.** Si l’accès est partagé ou sans élévation, ouvrir **Configurer la politique SSH** sur l’hôte en erreur. Vérifier les droits du rôle, choisir le niveau nominatif autorisé et conserver **Préparer et vérifier les accès Linux** pour enchaîner la préparation. Si seul le programme de collecte manque, utiliser **Préparer Linux · sudo restreint**. Après enregistrement seul ou préparation réussie, ITops réanalyse cet hôte et conserve le suivi des autres. Le déploiement nécessite toujours une confirmation séparée. Une migration des anciennes clés root reste une intervention distincte.

**Reprise après incident.** Les commandes distantes et MariaDB ne partagent pas de transaction. En cas d’échec du test, le connecteur tente de révoquer le nouveau jeton identifié. Il ne supprime aucun utilisateur. Une coupure, un délai dépassé ou une interruption de session peuvent laisser un compte ou un jeton distant à contrôler. Si la dernière étape de rotation échoue, vérifier l’ancien jeton dans Proxmox avant toute nouvelle rotation. Le suivi en mémoire est réservé à la session initiatrice pendant dix minutes. Le traitement en cours peut continuer si l’onglet est fermé. Les hôtes suivants ne démarrent plus. Les journaux du serveur indiquent l’acteur, la cible, l’opération et le nombre d’étapes terminées.

**Qualification.** Les tests utilisent une base MariaDB jetable et des réponses SSH et HTTPS simulées. La validation sur hôte physique reste à effectuer. Le connecteur ne prend en charge ni les clusters ni les serveurs Linux génériques. Le déploiement SNMP par script reste indépendant.

### Fonctionnement commun des jetons par équipement

La fiche **Jeton API** propose les équipements de l’inventaire, même sans profil, adresse IP ou affectation de collecte. Les filtres facultatifs **Type d’équipement** et **OS** sont mémorisés avec la fiche. Changer de type réinitialise le choix d’OS. Les filtres facilitent la sélection et laissent visibles tous les jetons du tableau. Ils ne constituent pas une règle d’autorisation.

Un équipement ne peut appartenir qu’à un compte de jetons. ITops vérifie à l’enregistrement les droits, la présence de chaque cible ajoutée ou modifiée dans l’inventaire et son propriétaire. Les secrets restent dans le coffre. Le tableau permet de retirer explicitement une référence même si l’équipement a quitté l’inventaire.

Le stockage d’un jeton ne crée aucune affectation. Lors de la collecte, la priorité des règles (équipement, OS, type), l’adresse approuvée, les exceptions et le jeton du compte sélectionné déterminent les cibles utilisables. Le connecteur contrôle le format avant tout envoi. Pour une cible déjà affectée et active, ITops vérifie aussi le format du nouveau jeton avant de remplacer le secret dans le coffre.

Le contrat `DeviceTokens` conserve des références au coffre indexées par module et identifiant de fiche. Les anciennes références à module unique sont qualifiées à la lecture. Le formulaire partagé et la projection des affectations sont communs aux connecteurs déclarés dans `TOKEN_PROTOCOLS`. Seul Proxmox VE dispose actuellement d’un pilote API. Un autre connecteur doit déclarer sa validation et fournir son pilote.

### Transport Proxmox VE

Lecture seule par GET HTTPS 8006, sans redirection. Le pilote lit les ressources puis, selon les mesures demandées, le statut, les disques, les compteurs réseau et les tâches de chaque nœud visible. Une rubrique secondaire indisponible ne supprime pas les mesures déjà reçues. Chaque liste secondaire est limitée à 128 lignes avec signalement de la troncature. Aucun script SNMP requis. Pour un certificat interne non reconnu ou une IP absente du certificat, **Tester la connexion** propose une vérification par empreinte. Comparer le SHA-256 affiché avec celui du certificat actif obtenu indépendamment sur la console du nœud. Pour le certificat natif, utiliser `openssl x509 -in /etc/pve/local/pve-ssl.pem -noout -fingerprint -sha256`. Si un certificat personnalisé est installé, vérifier le certificat utilisé par pveproxy.

**Approuver et tester** mémorise immédiatement le certificat public pour cette fiche et son IP, avec l’administrateur et la date. La décision est indépendante de la sauvegarde de l’affectation. Le test et les collectes vérifient ensuite le certificat exact et sa validité. La découverte seule n’envoie pas de jeton. Si le certificat change, contrôler la nouvelle empreinte avant **Remplacer et tester**. En cas de doute, annuler. Cette approbation ne change ni les autorités système ni la confiance SSH.

## Dossier de développement

Reprendre au premier critère sans preuve dans le plan de livraison.
Les annexes décrivent la cible. Les noms
techniques, seuils et paramètres de laboratoire sont des propositions à
vérifier pendant les lots, sans présumer de la configuration du parc.

1. [Cahier des charges et parcours](collecteur/fonctionnel.md) — administration, affectations, fiches et temps réel.
2. [Contrats techniques](collecteur/contrats.md) — intégrations, formats, MariaDB, HTTP et WebSocket.
3. [Exécution et exploitation](collecteur/execution.md) — droits, planification, incidents et retour arrière.
4. [Plan de développement et de recette](collecteur/livraison.md) — lots, tests, qualification matérielle et reprise.

Le périmètre validé couvre l'indépendance des profils, leur réutilisation
entre modules et les règles d'affectation. Pour avancer sans parc disponible,
utiliser des simulations isolées. Les modèles, versions SNMP, volumes et
réseaux autorisés réels restent à confirmer avant la recette terrain.

## Direction retenue

### Démarrage en laboratoire

**Synchronisation → Collecte** ouvre directement la liste des profils enregistrés
dans la colonne de droite. Rechercher un nom ou un code et filtrer par
affectation ou présence de tables. Les administrateurs peuvent créer un
profil, le modifier ou le supprimer après retrait de ses affectations.
**Retour à la liste** conserve la recherche et les filtres.

La roue crantée en fin de barre d’actions ouvre **Paramètres du moteur SNMP**.
Elle ouvre la planification et les anciens accès. **Affectations** regroupe les règles des équipements. **Supervision** présente les cibles, le profil appliqué, son origine, le dernier relevé et le diagnostic. Elle donne aussi accès au journal, aux mesures, à l’historique, aux tests et aux alertes.

### Piloter la collecte automatique

Dans **Synchronisation → Collecte → Profils → ⚙️**, cocher **Activer la collecte automatique** puis choisir la fréquence par défaut et la plage quotidienne. **Toute la journée** conserve le comportement antérieur. Les heures de début et de fin sont exprimées dans le fuseau du serveur. Le début est inclus et la fin exclue. Une plage de 22 h à 6 h traverse minuit. Les lectures déjà lancées peuvent se terminer après la fermeture. Cliquer sur **Enregistrer la planification**.

Les fréquences proposées vont d’une minute à 24 heures. **Personnalisée** accepte de 0,5 à 1 440 minutes avec arrondi à la seconde. Les réglages existants restent en secondes dans l’API. Le tableau du profil indique la fréquence et l’historisation par mesure avant les éventuelles dérogations d’affectation. Un changement du moteur s’applique aux valeurs héritées.

La planification indique le nombre d’équipements actifs accessibles, le dernier cycle et le prochain contrôle. Le moteur vérifie les échéances 15 secondes après la fin du passage précédent. Le formulaire actualise ces indicateurs toutes les 15 secondes pendant sa consultation. **Prochaine collecte** donne une estimation de la première mesure attendue en tenant compte de la plage et du délai après erreur. **Supervision** détaille cette estimation par affectation. Les dates affichées utilisent l’heure du navigateur. Un tiret indique une échéance indisponible, notamment avant la première évaluation après redémarrage ou modification, en suspension ou après un refus d’authentification.

**Lancer une collecte maintenant** demande confirmation et applique les réglages déjà enregistrés à toutes les affectations actives accessibles. Le lancement manuel peut sortir de la plage, publier des mesures et appliquer les correspondances configurées. La suspension globale le bloque. Les tests ponctuels restent possibles. **Paramètres avancés** permet de fixer de 1 à 32 interrogations simultanées par processus, avec 8 par défaut.

### Noms et références internes

ITops génère les codes des accès, profils et affectations. Le compte technique conserve son identifiant de fiche et le moteur référence son accès par un code stable. Les anciens accès non rattachés restent modifiables depuis les paramètres SNMP pour préserver les configurations existantes.

### Adresses autorisées

Le serveur vérifie la destination dans l’inventaire et les restrictions de l’accès avant lecture. Une règle collective peut suivre les nouvelles adresses et les futurs équipements si cette option est confirmée. Sinon, les identifiants de fiches et les adresses sont figés à l’enregistrement de la règle. En cas de changement, vérifier le périmètre et réenregistrer la règle. Aucun balayage du réseau.

Pour les anciens accès, dans **Paramètres avancés** de l’accès, une restriction facultative par IP ou
réseau CIDR permet de réduire encore ce périmètre. Remplacer un mot de passe
conserve le filtre existant. Pour le retirer explicitement, sélectionner
**Adresses approuvées sur les fiches uniquement**.

### À prévoir — Tester un compte SNMP sur une adresse IP

Dans la fiche du compte technique, ajouter **Tester la connexion**. Saisir une IP et lancer une lecture ponctuelle depuis le serveur ITops avec les identifiants enregistrés, avant toute association à un OS ou à une fiche. Vérifier les droits et les restrictions réseau côté serveur et demander une autorisation explicite pour cette seule cible. Distinguer réponse valide, refus d’authentification, absence de réponse et lecture interdite. Ne pas exposer les secrets, créer d’affectation, approuver durablement l’adresse ou enregistrer de mesures. Cette évolution reste à développer.

### Affecter un profil aux équipements

1. Créer le compte local SNMP dans **Comptes techniques**. Dans **Synchronisation → Collecte → Profils**, choisir ou préparer un profil.
2. Dans **Affectations**, ajouter une règle ou modifier celle de la cible. Choisir un type entier, un OS de ce type ou un équipement précis. Sélectionner le profil et le compte technique.
3. Choisir une cible de l’inventaire et **Tester la connexion**. Le serveur lit sysUpTime sans enregistrer de mesure. Ce contrôle ne garantit pas la disponibilité de tous les OID du profil.
4. Vérifier le nombre de correspondances hors exclusions et le choix **Inclure les futurs équipements**, puis confirmer. Les règles plus spécifiques peuvent réduire le nombre effectivement couvert. Une activation ou désactivation seule conserve le périmètre.
5. Contrôler le résultat dans **Supervision**. La roue crantée de **Profils** permet d’activer la planification.

La fiche propose **Automatique** ou **Désactivée**. L’exclusion individuelle prime sur toute règle. En automatique, l’équipement spécifique prime sur l’OS, puis sur le type. Une règle désactivée bloque le repli. La supprimer rend la règle moins spécifique applicable. Les affectations manuelles historiques restent prioritaires. Une ancienne règle OS marquée **À confirmer** conserve ses adresses déjà approuvées jusqu’à modification et confirmation. La roue de l’OS sert au renommage.

### Modules personnalisés

Dans les paramètres d’un module personnalisé, sous **Fiches et tuile**, cocher **Activer la collecte SNMP** puis enregistrer. L’option est désactivée par défaut. Par exemple, dans Copieur, la fiche enregistrée propose **Configurer SNMP** aux administrateurs et reprend le premier champ de type IP (adresse_ip). Vérifier le champ, le profil et l’adresse avant approbation. Désactiver l’option bloque la collecte et masque les actions sans effacer les affectations. Les modules système de l’éditeur, notamment Comptes techniques et Emails, sont exclus. Les équipements natifs conservent leurs règles par OS.

### Comptes techniques et accès SNMP

**Ajouter** crée une fiche d’origine **Local ITops**, sans dépendance à l’annuaire. Une fiche importée garde son origine **Active Directory** et affiche les attributs synchronisés en lecture seule dans un volet replié. Le nom du compte est unique. Une collision avec une fiche locale ne la rattache pas automatiquement à l’annuaire. Le renommage d’un compte local met à jour son libellé SNMP dans la même transaction, sans rotation des secrets ni réaffectation des OS.

Les comptes synchronisés sont réservés au type Standard. Créer un compte local distinct pour SNMP. Plusieurs OS peuvent sélectionner ce même compte avec des profils différents si les équipements partagent les mêmes paramètres et secrets SNMP. Le périmètre est confirmé dans les affectations. Pour créer un accès SNMP, choisir SNMPv2c ou SNMPv3 dans **Identifiants**. La fiche est enregistrée avant les secrets SNMP. En cas d’échec de cette seconde étape, reprendre la fiche existante pour compléter les identifiants.

Le tableau **Comptes techniques** regroupe les comptes standard, SNMPv2c et SNMPv3. Pour les administrateurs autorisés à consulter les identifiants, il indique le type, l’utilisateur et les OS associés. Les actions de ligne permettent de consulter séparément chaque secret après vérification de session. La liste ne contient aucun secret.

Dans **Comptes techniques → Modifier → Identifiants**, choisir le type. **Standard** conserve les champs login et mot de passe existants. **SNMPv2c** demande la communauté. **SNMPv3** demande l’utilisateur, le protocole SHA-256 ou SHA (SHA-1) et les deux secrets d’authentification et de chiffrement AES-128. Pour modifier un seul secret, laisser l’autre vide. Les icônes de consultation utilisent la vérification de session habituelle. Les droits d’administration et de consultation sont requis, ainsi que les droits de modification de la fiche et de gestion des identifiants pour écrire.

Le coffre conserve les secrets séparément des données AD et des exports de fiches. Le passage au SNMP préserve les valeurs standard. Le retour en Standard supprime les identifiants SNMP après confirmation et exige de retirer leurs associations au préalable. Un accès SNMP rattaché se modifie uniquement depuis le compte technique. La fiche et le coffre sont enregistrés successivement. Si le coffre refuse l’écriture, rouvrir la fiche après le message d’erreur et vérifier les valeurs.

Le compte se sélectionne dans **Synchronisation → Collecte → Affectations**. Le profil porte les OID et les fréquences.

### Fiche Détails SNMP

Dans Équipements, Monitoring et les inventaires personnalisés, l’icône graphique de la colonne Actions ouvre les mesures de la fiche en lecture seule. Pour une ancienne règle OS en attente d’approbation, l’icône grisée permet de rejoindre **Synchronisation → Collecte → Affectations**. Les droits de lecture et les exclusions individuelles sont vérifiés même lorsque la planification est suspendue.

Le volet affiche immédiatement les valeurs enregistrées. Si l’utilisateur peut configurer SNMP, l’ouverture vérifie les mesures manquantes ou anciennes et actualise celles qui le nécessitent en arrière-plan. **Actualiser** force une lecture complète, y compris si la planification est suspendue. La consultation ne modifie ni l’inventaire ni l’historique. En lecture seule, seules les mesures enregistrées sont affichées.

Dans **Profils → ⚙️ → Actualisation à la consultation**, le seuil par défaut est de 5 minutes. La planification reste indépendante et conserve son état. Une mesure plus fréquente suit son intervalle. Les mesures d’inventaire et les intervalles longs conservent leur cadence. Le moteur relit également les OID nécessaires aux calculs. Les demandes simultanées compatibles partagent une lecture. Les résultats ponctuels sont réutilisables en mémoire pour 128 cibles au maximum par processus, avec contrôle de la révision, des droits et de l’adresse. Le redémarrage vide ce cache. Un refus d’authentification enregistré suspend les tentatives automatiques. Après correction, utiliser une actualisation manuelle enregistrée dans Supervision pour reprendre les relevés.

Le modèle Synology utilise les catégories Inventaire (24 h), Supervision (5 min, état des disques 15 min) et Performance (5 min, capacité RAID 1 h). Le relevé courant conserve toutes les valeurs. Lorsque l’historisation est activée, les anciens relevés conservent les points de performance et les mesures en mode Hériter. Les événements d’alerte restent distincts. Les fréquences explicites sont prioritaires. Pour un profil Synology DSM existant, **Appliquer les fréquences Synology** prépare les usages et les intervalles des OID reconnus et active les courbes dans le brouillon. Vérifier les réglages puis enregistrer. Un changement de fréquence ou d’historisation peut démarrer une nouvelle série.

**Voir la fiche complète** ouvre le détail dans la colonne de contenu en conservant la navigation du portail sans relancer la lecture. La vue d’ensemble présente les données disponibles du profil. Sur Synology, elle regroupe les jauges CPU et RAM, la température, les états matériels, les disques physiques et l’occupation de chaque volume RAID. Les tuiles interactives ouvrent la rubrique correspondante au clic ou au clavier, sans relancer la collecte. Processeur ouvre Processeurs, Mémoire RAM ouvre Mémoire, Température ouvre Disques et les volumes ouvrent Stockage. Les instances sont rapprochées par index SNMP. La charge par processeur et la répartition de la mémoire peuvent être affichées dès le premier relevé. La mémoire libre estimée tient compte des tampons et du cache. Les valeurs périmées ou incomplètes ne servent pas à calculer la répartition. L’onglet **Explorateur OID** permet de rechercher une information, de voir sa valeur et son état puis de copier l’OID avec son index si le navigateur autorise le presse-papiers. La fiche conserve les rubriques du profil et le diagnostic. Les utilisateurs autorisés à consulter l’historique disposent de courbes pour huit séries numériques au maximum sur les cent derniers relevés enregistrés. Deux points valides sont nécessaires par série. Une erreur de mesure interrompt le tracé. En cas de lecture partielle, les valeurs précédentes encore affichées portent une indication de péremption. Les alertes affichées pendant cet aperçu proviennent de la dernière collecte enregistrée. **Retour au résumé** conserve le relevé courant.

Les paramètres avancés de chaque métrique proposent une rubrique, un ordre et une mise en avant des valeurs simples. Le profil DSM regroupe automatiquement les disques et le stockage par instance. Les capacités sont affichées en unités décimales. L’occupation est calculée lorsque les deux capacités sont disponibles et cohérentes. **Diagnostic** regroupe les erreurs, les valeurs périmées et les alertes. Les seuils existants restent évalués par la collecte enregistrée.

### Consultation sans correspondances

Laisser les correspondances vides évite les écritures dans les champs
d’inventaire. La fiche présente les résultats du collecteur avec les
libellés du profil. Les détails d’identification, disques et stockage
sont repliables. Avec l’historisation désactivée, une publication remplace
le dernier instantané de cette affectation dans MariaDB. Une lecture en
échec peut conserver la dernière valeur connue avec son état et sa date.
Les événements et le journal ont leur propre rétention. Pour une lecture
ponctuelle sans publication, choisir **Tester sans enregistrer**.

### Ajouter des serveurs Linux et des hôtes Proxmox VE

#### Générer le script pour une première installation

Dans **Synchronisation → Collecte → Affectations**, enregistrer une affectation Linux ou Proxmox VE avec un profil SNMP compatible et un compte technique SNMPv3. Dans les actions de la ligne, cliquer sur l’icône de téléchargement **Générer le script de configuration SNMPv3**. Seule l’IPv4 source du collecteur vue par l’hôte reste à saisir. Le système et le compte proviennent de l’affectation. L’icône est absente pour l’API Proxmox, DSM, les switchs, les règles désactivées, les types hétérogènes et les profils hors du périmètre du script (UDP 161 et branches Net-SNMP prises en charge). Le fichier contient le nom d’utilisateur, le protocole et l’adresse source. Aucun mot de passe n’est téléchargé.

Sur un premier hôte de test sans agent configuré, relire le fichier puis lancer `sudo bash itops-snmp.sh` (ou `bash itops-snmp.sh` en root). Saisir les deux secrets du compte dans l’ordre authentification puis chiffrement. Le script accepte 8 à 255 caractères ASCII visibles sans espace, guillemets, apostrophe, antislash ni dièse. Il requiert systemd, iproute2 et des dépôts APT accessibles. Il refuse une configuration existante, y compris celle d’un paquet déjà configuré.

Le script installe snmpd, snmp et nftables. Il limite les lectures aux branches du profil, impose authPriv et AES-128, et crée une table nftables dédiée chargée avant chaque démarrage de snmpd. Les autres pare-feu doivent aussi permettre UDP 161 depuis ITops. Après une recharge globale du pare-feu, vérifier la présence de la table avec `sudo nft list table inet itops_snmp`. Si elle a été supprimée, redémarrer snmpd pour la rétablir. En cas d’échec de la configuration, les paquets restent installés.

Le test local vérifie le compte avant et après redémarrage du service. Il ne valide ni le chemin réseau ni la concordance avec les secrets du coffre. Tester ensuite depuis ITops et vérifier le filtrage depuis une autre adresse avant de généraliser.

#### Affecter les profils

1. Sur chaque hôte, vérifier que Net-SNMP expose en lecture les branches système et interfaces, HOST-RESOURCES-MIB et UCD-SNMP-MIB. Le collecteur doit pouvoir joindre l’agent sur son port UDP configuré.
2. Dans **Comptes techniques**, sélectionner ou créer un compte SNMPv3 correspondant aux réglages de l’agent.
3. Dans **Synchronisation → Collecte → Créer un profil**, choisir **Linux** ou **Proxmox VE · SNMP** comme **Modèle de départ**, puis enregistrer. Répéter pour le second modèle si nécessaire.
4. Dans **Affectations**, associer chaque OS au profil et au compte correspondant. Si les hôtes Proxmox sont classés Linux, utiliser une affectation par équipement ou un OS distinct pour les différencier.
5. Dans **Supervision**, tester un hôte de chaque famille et vérifier les mesures avant de lancer la planification.

Les deux modèles suivent l’hôte (système, processeurs, mémoire, processus, stockage et interfaces). Le tableau de stockage peut aussi contenir de la mémoire et du swap. L’occupation est calculée par index sur les unités utilisées et totales. Les modèles sont indépendants après enregistrement. Aucun inventaire des VM, des conteneurs ou du cluster Proxmox n’est effectué.

### Utiliser le profil Synology DSM

1. Dans **Synchronisation → Collecte**, ouvrir **Synology DSM** avec **Modifier**.
   Le moteur propose ce profil dès le premier chargement, sans remplacer un
   profil de même code. La première sauvegarde de configuration le persiste.
   Une suppression volontaire reste effective. **Créer un profil** permet
   aussi de partir du modèle Synology avec un nouveau code automatique.
2. Choisir les mesures dans le tableau. **Activer** et **Désactiver** modifient
   le brouillon. **Modifier** ouvre les détails d'une seule métrique.
   Enregistrer le profil pour appliquer les changements.
3. Dans **Comptes techniques**, modifier la fiche et choisir le type SNMP. L’accès est limité
   aux adresses approuvées. Le coffre conserve les secrets. La version suit
   l'accès choisi (v3 SHA-256/AES par défaut, SHA-1 sur choix explicite, v2c explicite). Les échanges
   de profils JSON excluent la référence aux identifiants dans l'interface.
4. Dans **Affectations**, choisir le type Serveur, l’OS Synology DSM, le profil Synology DSM et le compte local partagé. Si DSM affiche SHA et AES, sélectionner SHA (SHA-1) et AES-128 sur le compte.
5. Tester sur le NAS choisi, confirmer la règle puis ouvrir **Supervision → Détails** pour contrôler les OID. Activer ensuite la planification. Par défaut, le moteur propose 900 secondes entre lectures, UDP 161, un délai de 3 secondes et une tentative supplémentaire. L’historisation générale est désactivée par défaut. Le nouveau modèle Synology l’active pour ses performances.

Une valeur renseignée sur la fiche prime sur celle du profil, qui prime
sur le moteur. Une fréquence explicite sur une métrique prime sur ces trois
niveaux. Vider les valeurs spécifiques pour retrouver l'héritage. Les
anciennes fréquences explicites sont conservées. Les identifiants ne
s'appliquent qu'aux réseaux autorisés. La conservation est globale.

Les 21 métriques du modèle couvrent le système, la température, l'alimentation,
la ventilation, le modèle, le numéro de série, DSM, le CPU, la RAM, quatre
informations par disque et quatre par entrée RAID. Les informations de modèle,
numéro de série et version DSM sont lues quotidiennement. Les états sont des
codes constructeur et les capacités restent des compteurs 64 bits. Le stockage
RAID ne représente pas nécessairement les volumes du système de fichiers.
Le CPU global est calculé par 100 − ssCpuIdle et la charge des processeurs par hrProcessorLoad. La RAM utilisée est estimée par (total − libre − tampons − cache) / total, en pourcentage, via [UCD-SNMP-MIB](https://www.net-snmp.org/docs/mibs/ucdavis.html). Les dépendances de used_percent sont dans l’ordre total, puis valeurs à déduire en plus de la valeur source. Une donnée absente ou incohérente invalide le calcul. DSM utilise raidStatus par entrée, raidSummary étant réservé à DSM Enterprise.
La disponibilité dépend du NAS et de DSM. Voir le [guide MIB Synology](https://global.download.synology.com/download/Document/Software/DeveloperGuide/Firmware/DSM/All/enu/Synology_DiskStation_MIB_Guide.pdf).

Cette procédure est destinée à la recette autorisée ultérieure. Aucun
équipement du parc n'a été sollicité pour le développement.

Les profils de collecte sont administres en dehors des modules, dans
**Synchronisation → Collecte → Profils**. Un profil peut servir
plusieurs modules. Un module peut utiliser plusieurs profils. Les modules
systeme et personnalises passent par le meme contrat de collecte et la meme
interface de configuration des affectations.

| Composant | Responsabilites |
| --- | --- |
| Collecteur partage | Communiquer avec les equipements, planifier et mutualiser les lectures compatibles, publier les resultats et les erreurs. |
| Profil central | Definir le protocole et les metriques avec leur identifiant stable, OID, methode de lecture, type, conversion, unite et frequence par defaut. |
| Affectation SNMP | Choisir le profil, les conditions d'application, le champ adresse IP, la reference aux identifiants, les correspondances de champs et les politiques de mise a jour. |

SNMP fonctionne sans configuration Active Directory. Son activation, ses
profils, ses accès, ses droits et sa planification sont indépendants de ceux
de l'annuaire. Suspendre une synchronisation laisse l'autre fonctionner.

Le profil reste independant des champs et des fiches des modules. Les
identifiants sont gérés séparément dans **Comptes techniques**.
Les secrets, la validation des profils, la journalisation et les droits
reutilisent les mecanismes existants.

## Affectation et reutilisation

Dans le module personnalise Copieurs, le champ Constructeur peut determiner
le profil applicable. Canon, Ricoh et Sharp ont chacun leur profil. Le profil
Copieur generique s'applique si aucune regle constructeur ne correspond.
Les profils peuvent lire des OID differents pour fournir une meme metrique,
par exemple le niveau de toner noir en pourcentage. Le module conserve un
champ unique pour cette mesure.

Un meme profil Copieur Canon peut alimenter plusieurs usages.

| Module consommateur | Informations selectionnees |
| --- | --- |
| Copieurs | Consommables, etat et compteurs |
| Equipements reseau | Nom, modele et firmware |
| Contrats de maintenance | Numero de serie et compteurs |

Ces exemples restent a verifier sur les modeles du parc. Pour une meme cible,
le collecteur regroupe les lectures compatibles en tenant compte des
identifiants et de la fraicheur demandee. Chaque module conserve ses droits
et sa propre politique d'utilisation des resultats.

## Cycle de vie des profils

- Une correction du profil central s'applique a toutes ses affectations.
  Avant enregistrement, verifier la compatibilite des metriques modifiees
  avec les champs qui les utilisent et signaler les affectations a corriger.
- La suppression d'un module retire ses affectations et conserve les profils.
- Bloquer la suppression d'un profil utilise et indiquer les affectations a
  retirer ou a reconfigurer.
- Permettre l'import et l'export des profils sans secrets ni dependance
  aux fiches des modules.

## Perimetre technique envisage

Le premier jalon envisage un orchestrateur extensible, un sous-moteur SNMPv3
et les profils `generic_snmp` et `synology_dsm`. Les contrats anticipent SSH,
WinRM et REST sans les implementer.

La roadmap et les instructions de jalon precedentes sont archivees afin de conserver les choix de perimetre sans guider automatiquement une intervention courante.
