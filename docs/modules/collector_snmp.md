# Collecteur universel et SNMP

## Etat

Implémentation en cours sur `feature/collecteur-snmp`, désactivée par défaut.
Le diagnostic ponctuel SNMPv2c historique reste indépendant. Consulter le
[journal de recette](collecteur/livraison.md) avant toute activation.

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

**Synchronisation → SNMP** ouvre directement la liste des profils enregistrés
dans la colonne de droite. Rechercher un nom ou un code et filtrer par
affectation ou présence de tables. Les administrateurs peuvent créer un
profil, le modifier ou le supprimer après retrait de ses affectations.
**Retour à la liste** conserve la recherche et les filtres.

La roue crantée en fin de barre d’actions ouvre **Paramètres du moteur SNMP**.
Elle ouvre la planification et les anciens accès. **Affectations** regroupe les règles des équipements. **Supervision** présente les cibles, le profil appliqué, son origine, le dernier relevé et le diagnostic. Elle donne aussi accès au journal, aux mesures, à l’historique, aux tests et aux alertes.

### Piloter la collecte automatique

Dans **Synchronisation → SNMP → Profils → ⚙️**, cocher **Activer la collecte automatique** puis choisir la fréquence par défaut et la plage quotidienne. **Toute la journée** conserve le comportement antérieur. Les heures de début et de fin sont exprimées dans le fuseau du serveur. Le début est inclus et la fin exclue. Une plage de 22 h à 6 h traverse minuit. Les lectures déjà lancées peuvent se terminer après la fermeture. Cliquer sur **Enregistrer la planification**.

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

1. Créer le compte local SNMP dans **Comptes techniques**. Dans **Synchronisation → SNMP → Profils**, choisir ou préparer un profil.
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

Le compte se sélectionne dans **Synchronisation → SNMP → Affectations**. Le profil porte les OID et les fréquences.

### Fiche Détails SNMP

Dans Équipements, Monitoring et les inventaires personnalisés, l’icône graphique de la colonne Actions ouvre les mesures de la fiche en lecture seule. Pour une ancienne règle OS en attente d’approbation, l’icône grisée permet de rejoindre **Synchronisation → SNMP → Affectations**. Les droits de lecture et les exclusions individuelles sont vérifiés même lorsque la planification est suspendue.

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

Dans **Synchronisation → SNMP → Affectations → Générer le script de configuration**, un administrateur choisit Linux (Debian ou Ubuntu) ou Proxmox VE, un compte technique SNMPv3 et l’IPv4 source du collecteur telle que la voit l’hôte (après NAT le cas échéant). Le fichier contient le nom d’utilisateur, le protocole et l’adresse source. Aucun mot de passe n’est téléchargé.

Sur un premier hôte de test sans agent configuré, relire le fichier puis lancer `sudo bash itops-snmp.sh` (ou `bash itops-snmp.sh` en root). Saisir les deux secrets du compte dans l’ordre authentification puis chiffrement. Le script accepte 8 à 255 caractères ASCII visibles sans espace, guillemets, apostrophe, antislash ni dièse. Il requiert systemd, iproute2 et des dépôts APT accessibles. Il refuse une configuration existante, y compris celle d’un paquet déjà configuré.

Le script installe snmpd, snmp et nftables. Il limite les lectures aux branches du profil, impose authPriv et AES-128, et crée une table nftables dédiée chargée avant chaque démarrage de snmpd. Les autres pare-feu doivent aussi permettre UDP 161 depuis ITops. Après une recharge globale du pare-feu, vérifier la présence de la table avec `sudo nft list table inet itops_snmp`. Si elle a été supprimée, redémarrer snmpd pour la rétablir. En cas d’échec de la configuration, les paquets restent installés.

Le test local vérifie le compte avant et après redémarrage du service. Il ne valide ni le chemin réseau ni la concordance avec les secrets du coffre. Tester ensuite depuis ITops et vérifier le filtrage depuis une autre adresse avant de généraliser.

#### Affecter les profils

1. Sur chaque hôte, vérifier que Net-SNMP expose en lecture les branches système et interfaces, HOST-RESOURCES-MIB et UCD-SNMP-MIB. Le collecteur doit pouvoir joindre l’agent sur son port UDP configuré.
2. Dans **Comptes techniques**, sélectionner ou créer un compte SNMPv3 correspondant aux réglages de l’agent.
3. Dans **Synchronisation → SNMP → Créer un profil**, choisir **Linux** ou **Proxmox VE** comme **Modèle de départ**, puis enregistrer. Répéter pour le second modèle si nécessaire.
4. Dans **Affectations**, associer chaque OS au profil et au compte correspondant. Si les hôtes Proxmox sont classés Linux, utiliser une affectation par équipement ou un OS distinct pour les différencier.
5. Dans **Supervision**, tester un hôte de chaque famille et vérifier les mesures avant de lancer la planification.

Les deux modèles suivent l’hôte (système, processeurs, mémoire, processus, stockage et interfaces). Le tableau de stockage peut aussi contenir de la mémoire et du swap. L’occupation est calculée par index sur les unités utilisées et totales. Les modèles sont indépendants après enregistrement. Aucun inventaire des VM, des conteneurs ou du cluster Proxmox n’est effectué.

### Utiliser le profil Synology DSM

1. Dans **Synchronisation → SNMP**, ouvrir **Synology DSM** avec **Modifier**.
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
**Synchronisation → SNMP → Profils**. Un profil peut servir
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
