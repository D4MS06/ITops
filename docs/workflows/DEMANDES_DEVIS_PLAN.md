# ITops — Plan incrémental : workflow demandes de devis

**État général :** P0, P1 et premier lot texte de P2 validés en recette locale. P3 implémenté et vérifié localement, avec SMTP simulé.
**Référence fonctionnelle :** `DEMANDES_DEVIS_SPEC.md`
**Principe :** un lot à la fois ; audit ciblé → proposition → accord → code et tests → validation → mise à jour du présent plan.

## 1. État initial confirmé par les audits Codex

- Services No-Code réels actifs : `fournisseurs` (22 fiches ; aucune adresse email remplie), `marches` (0), `commandes_informatiques` (216), `engagements` (217).
- Relations et sélection de fiches liées déjà disponibles : pas besoin d'attendre un nouveau type de liste dynamique pour le premier workflow.
- Templates limités aux variables simples (`task.*`, `module.code`, `record.id`, etc.) ; relations non injectées ; destinataires dynamiques partiellement disponibles.
- Notifications `pending` envoyées automatiquement à échéance ; ni brouillon rendu persistant, ni validation humaine structurée, ni pièces jointes sortantes.
- Planificateur existant (cycle d'une minute) ; risques de réactivation et d'envoi de relances après réception faute de garde finale.
- Déclencheur `document_linked` utilisable et champ date préremplissable ; absence de `document_unlinked`, droits documentaires insuffisants sur certaines routes, chemin de stockage globalement unique.
- Moteur d'automatisation : `set_field`, ajout/retrait de relations, tâches ; **pas** de `create_record`, mapping ni chaîne automatisée interservices sûre.
- Commande `Brouillon` disponible ; Engagements `En préparation` absent, `reference` et `date_debut` obligatoires.
- Ne pas conclure que les scripts du dépôt reflètent la base en cours : s'appuyer sur le relevé MariaDB récent et recontrôler avant migration.

## 2. Prérequis bloquants et ordre d'exécution

| Prérequis | Conséquence | Responsable / moment |
|---|---|---|
| Définir une adresse email pour les fournisseurs ciblés ou permettre la saisie libre vérifiée | Bloque l'envoi effectif sinon | Avant tests d'envoi réel |
| `engagements.reference` et `date_debut` | Données propres au contrat, sans copie du bon | Organisation validée |
| Création d'engagement | Facultative pour un contrat ou abonnement ; aucune création automatique par commande | Organisation validée |
| Évaluer `montant_ht` / « Montant TTC » et `montant_annuel` | Évite des engagements erronés | Avant mapping des montants |
| Confirmer la cardinalité de la relation 31 | Évite associations indésirables | Avant Lot 5 |
| Vérifier les valeurs accentuées et les règles existantes | Risque de transitions/notifications défaillantes | Lors des tests ciblés |
| Règles de jours ouvrés, après-première-relance, responsable | Pour calcul/suivi précis | Avant Lot 4 |

## 3. Lots de développement

### Lot 0 — Configuration No-Code et contrats de données

**État :** validé en recette locale le 23 novembre 2026.

- Vérifier les schémas MariaDB et propriétés des quatre services en lecture seule, puis valider la structure minimale de `Demandes de devis`.
- Préparer les champs, statut, option `suite_demande`, rubrique Devis reçu et relations facultatives vers Fournisseurs/Marchés, futures relations Commande/Engagement.
- Utiliser les sélecteurs relationnels existants ; ne pas développer de listes dynamiques supplémentaires pour ce lot.
- Identifier les règles existantes activables (notamment `document_linked` → date).
- Ne créer/configurer le service qu'après accord ; sauvegarder la configuration préalable ; ne modifier aucun code générique sans besoin démontré.

**Acceptation :** fiche indépendante enregistrable en mode libre ou référencé ; aucun marché requis ; rubrique de Devis reçu exploitable ; aucune régression.

### Lot 1 — Contexte générique des enregistrements et relations

**État :** validé en recette locale le 24 novembre 2026. Dans Edge, le portail a été testé avec des réponses API simulées : insertion dans le sujet, aperçus libre et lié, masquage après modification et affichage d’une erreur de relation. L’API a été vérifiée séparément.

Dans « Modèles de messages », choisir le module et l’usage « Courrier préparé depuis une fiche ». Le sélecteur propose les champs déclarés de la fiche et des modules No-Code directement liés et lisibles. Pour vérifier le sujet, le corps et le destinataire, indiquer l’identifiant d’une fiche puis sélectionner un champ d’adresse ou saisir une adresse libre. La sélection du destinataire sert à cet aperçu. L’aperçu ne crée aucune tâche.

Le contrôle API couvre les deux syntaxes de variables, les droits aux deux extrémités du lien, les relations absentes ou multiples et les adresses vides ou invalides. Les champs réservés aux identifiants sont exclus du catalogue et du rendu. Une demande libre se prévisualise sans consulter les relations. Les automatisations excluent les modèles réservés à l’aperçu. Suite complète du 24 novembre 2026 avec le test MariaDB activé : 411 tests réussis.

- Étendre le résolveur des templates pour exposer les champs de la fiche source et d'une relation au maximum dans un premier temps.
- Résoudre la destination email à partir d'un champ lié (ou adresse libre validée) ; gérer relation manquante, multiple, donnée vide et permissions.
- Utiliser des identifiants stables et un sélecteur de variables lisible dans l'éditeur de templates ; préserver `{var}` et `{{var}}` existants.
- Séparer la résolution métier de l'envoi SMTP pour réemploi dans les futurs mappings interservices.

**Acceptation :** aperçu de variables correct, données relationnelles non dupliquées, erreurs explicites, tests de non-régression des templates/Monitoring.

### Lot 2 — Brouillon d'email et validation humaine

**État :** lot texte validé en recette locale le 24 novembre 2026. Les pièces jointes sont reportées conformément à la décision fonctionnelle.

Depuis une fiche enregistrée, « Prévisualiser un courrier » ouvre le composeur. L’utilisateur sélectionne un modèle actif du module, charge son texte, ajuste le destinataire, le sujet et le message, puis enregistre le brouillon ou choisit « Valider et envoyer ». Le modèle initial « Demande de devis » utilise l’objet et la description du besoin. Sa configuration reproductible se trouve dans `scripts/configure_demande_devis_mail.sql`.

Depuis le 2 décembre 2026, l'accès depuis les fiches est explicitement activé dans les paramètres du module, étape Automatisations > Courriers depuis les fiches. Le modèle par défaut se choisit dans cette section et peut y être personnalisé avec l'éditeur de modèles partagé. Le script SQL ci-dessus installe le modèle ; l'activation du module se configure séparément. La base locale de développement active cette capacité uniquement sur Demandes de devis, avec le modèle initial par défaut. Le moteur générique ne teste aucun code métier pour autoriser cette fonction ; la préparation et l'approbation vérifient la capacité côté serveur.

Le brouillon réutilise la persistance et le journal des demandes de suivi. Seule l’approbation réserve l’envoi sous verrou MariaDB, après vérification des droits et de la révision. Le contenu approuvé, son auteur, la date de remise confirmée (`sent_at`) et les événements restent consultables. Après une remise incertaine, une vérification en messagerie permet de confirmer le résultat. Le planificateur des notifications ne consomme pas ces brouillons.

La sauvegarde accepte un brouillon dont le destinataire reste à compléter. La validation exige une adresse valide. Lorsque le courrier contient des données issues d’un module lié, le composeur et le suivi contrôlent le droit de lecture de ce module. MariaDB renvoie la révision enregistrée dans la transaction de la demande.

Recette locale : choix du modèle et ajustements dans Edge avec API simulée. Tests API sur tables temporaires MariaDB avec transport SMTP simulé : annulation, réouverture, sauvegarde sans destinataire, refus d’une révision périmée, retrait des droits, validation répétée et remise incertaine. Une panne d’enregistrement après remise SMTP a également été simulée : la confirmation manuelle après vérification ne réexpédie pas le courrier. Suite complète : 414 tests réussis.

- Réutiliser templates, transport SMTP et tâches existantes ; persister snapshot rendu du destinataire, sujet, corps et décision d'approbation.
- Introduire un état ou indicateur `awaiting_approval` distinct des tâches expédiables ; prévisualiser, éditer, accepter, annuler.
- Prévoir l'extension de pièces jointes ou documenter son report après décision fonctionnelle.
- Empêcher toute exécution automatique d'un email externe non approuvé ; gérer envoi en doublon et état SMTP ambigu, erreurs persistantes et traçabilité.
- Envoi initial confirmé → événement exploitable et date d'envoi.

**Acceptation :** demande libre et référencée envoyables après approbation ; impossible d'envoyer sans approbation ; contenu envoyé auditable ; notifications internes existantes inchangées.

### Lot 3 — Échéances, notifications et relances conditionnelles

**État :** implémenté et vérifié localement le 27 novembre 2026.

Le calendrier approuvé est lundi-vendredi hors jours fériés nationaux français, dans Europe/Paris. Les propositions réutilisent le suivi `provider_requests` et le composeur approuvé ; `notification_tasks` porte uniquement les notifications internes destinées aux rôles abonnés. Le courrier initial est conservé et chaque proposition possède un journal et une révision. Le suivi général propose prévisualisation, report et abandon. La réception, l'annulation et les changements de règle sont contrôlés avant l'approbation ; le rattachement documentaire et l'arrêt du suivi partagent la transaction de la fiche. Les régressions couvrent les changements d'heure, jours fériés, échéances reportées, absence de doublons, rollback documentaire et remise SMTP incertaine. Le parcours du composeur et les contrôles No-Code ont été vérifiés dans Edge avec API simulée. La délivrabilité SMTP réelle n'est pas couverte.

Installation locale reproductible par `python -m scripts.configure_devis_reminders`, sans modification des rôles ni réactivation des anciens courriers. Voir `docs/modules/no_code.md` pour le paramétrage partagé. Aucun déploiement de configuration en production n'a été effectué.

Vérification finale : 470 tests Python avec MariaDB activé et 56 tests JavaScript réussis, dont le rendu exact des accents dans les libellés et choix de relance. Les scénarios MariaDB sont isolés dans des tables temporaires ; aucun courriel réel n'a été envoyé pendant la recette. Le composeur, la reprise après vérification, le report et les contrôles de configuration ont aussi été exercés dans Edge avec réponses API simulées.

- Calculer la première échéance J+7 ouvrés depuis l'envoi confirmé, avec calendrier validé.
- Réutiliser le suivi partagé pour l'approbation, le report, l'abandon et leur journal, et `notification_tasks` pour la notification interne, avec garde au dernier instant et protection contre les doublons/réactivations.
- Afficher la relance dans une vue/tâche existante et produire une notification interne, sans email externe automatique.
- Contrôle des droits avant validation, unicité par demande/échéance et exclusion des demandes terminées/annulées.
- Stratégie des relances suivantes configurable ou action explicite, pas de répétition infinie par défaut.

**Acceptation :** une seule proposition à J+7 ouvrés ; destinataire informé via ITops ; envoi uniquement après accord ; report/ignorance historisés ; aucune relance après devis reçu.

### Lot 4 — Réception documentaire et arrêt du suivi

**État :** finalisé et validé en recette locale le 27 novembre 2026.

La recette couvre le rattachement répété sans nouvelle réception, l'annulation d'une relance déjà préparée, puis le retrait et le remplacement du PDF. La première date d'envoi, la première date de réception, la commande et sa relation sont conservées ; la commande consulte le nouveau document sans copie. Le retrait ne réactive pas les relances annulées. Les références textuelles restent distinctes des fichiers.

Le moteur documentaire partagé verrouille également le retrait et journalise les associations/dissociations avec leur auteur. Les droits du propriétaire sont revérifiés côté serveur ; les documents hérités sont en consultation seule. Les tests couvrent le refus de suppression physique sans droit, le stockage en lecture seule et la restauration du fichier/lien après échec du journal ou du commit. La confirmation partagée explique les conséquences et réserve la suppression physique aux utilisateurs autorisés. Voir [attachments.md](../modules/attachments.md) pour le contrat et la limite de récupération après arrêt brutal du stockage/processus. La recette utilise MariaDB et des fichiers temporaires ; les droits SMB de production et le SMTP réel restent hors de cette validation locale.

Vérifications : suite Python complète avec MariaDB activé, 471 tests réussis ; suite JavaScript, 57 tests réussis ; syntaxe du portail et contrôle du diff sans erreur. Aucun commit ni déploiement en production effectué pour ce lot.

Audit complémentaire du 27 novembre : décisions sur relances reportées corrigées, protection des notifications déjà envoyées contre un ancien état en mémoire, verrou conservé après retrait d'une règle et métadonnées invalides bloquées sans envoi. Les contrôles de suivi réutilisent la définition dans la transaction et évitent les repropositions déjà traitées. Régressions : 478 tests Python et 57 tests JavaScript réussis.

- Exploiter `document_linked` sur rubrique Devis reçu : date, statut, annulation des relances en attente.
- Corriger l'accès et les permissions sur l'association documentaire ; traiter retrait/remplacement sans rollback automatique dangereux.
- Permettre, avec une extension générique, la référence à un même fichier physique depuis plusieurs fiches si indispensable au Lot 5.
- Prévoir une séparation claire référence texte/document lié et une traçabilité de l'événement.

**Acceptation :** une liaison de devis déclenche une seule réception ; relances bloquées/annulées, y compris celles préparées ; accès document sécurisé.

### Lot 5 — Création de fiche liée et relations interservices

**État :** organisation contrats/abonnements validée et appliquée localement le 27 novembre 2026. Commandes autonomes pour les achats ponctuels ; regroupement facultatif de plusieurs commandes par engagement. La recette globale reste à compléter.

Mise à jour du 30 novembre 2026 : trois destinations explicites dans Demandes de devis (suivi, matériel, renouvellement). Seul le matériel peut créer une commande ; les renouvellements ne modifient aucune commande ni l'échéance du contrat à réception. La relation Demande → Engagement accepte plusieurs demandes annuelles pour un même contrat et partage leurs devis. Le rappel J−30 et le passage à Échu réutilisent l'exécuteur commun, avec une notification propre à chaque échéance et une garde avant envoi des anciens rappels. L'utilisateur confirme le renouvellement par la mise à jour historisée de l'échéance et du statut de l'engagement.

Recette de cette évolution : 495 tests Python avec MariaDB et suite JavaScript réussis. Tests des trois destinations, compatibilité avec l'ancienne valeur, exclusion du logiciel des commandes automatiques, absence de modification d'une commande déjà liée, deux devis pour le même engagement sans modification de date, répétition annuelle du rappel, annulation après déplacement de date et absence de réactivation des contrats terminés/annulés. Activation locale idempotente via `python -m scripts.configure_devis_destinations` : huit anciennes valeurs de destination renommées avec historique et sauvegarde préalable ; nombres de fiches, liens et documents conservés, autres valeurs métier inchangées. Aucun déploiement en production.

Décision retenue : le devis est porté par Demandes de devis ; le bon et la réception par Commandes ; la durée et les échéances d'un contrat, abonnement ou maintenance par Engagements. L'émission du bon ne crée aucun engagement. Le contrat possède sa référence et ses dates propres. Plusieurs commandes peuvent lui être rattachées sans modifier ses informations. Aucun suivi de paiement n'est prévu.

La configuration passe par les moteurs partagés, sans évolution locale d'interface. La rubrique Bon de commande d'Engagements consulte les bons des commandes associées, avec provenance, lecture seule et droits sur le module source. Activation idempotente via `python -m scripts.configure_commande_engagements` avec sauvegarde des configurations ; aucune suppression de fiche, de document ou de relation existants. Les règles génériques de création liée restent disponibles pour les autres usages explicitement configurés. Le lien direct Demande → Engagement n'est pas alimenté automatiquement.

Vérification locale : 484 tests Python avec MariaDB activé et 57 tests JavaScript réussis. Scénarios : commande autonome sans droit Engagements, rattachement et sauvegarde sans création automatique, deux commandes partageant un contrat sans écrasement, deux bons visibles sans copie depuis ce contrat, refus de suppression d'un document hérité, respect des droits source et migration idempotente des seules règles gérées. Après activation, les fiches des trois modules, tous les liens et les métadonnées documentaires ont été comparés et sont inchangés. Aucun déploiement en production effectué.

Dans le module source, étape Automatisations, choisir **Créer ou mettre à jour une fiche liée**. Sélectionner une relation sortante à cible unique (un à un ou plusieurs à un), le comportement si la cible manque, puis les champs source ou valeurs fixes à reprendre. Chaque champ cible peut être conservé, complété si vide ou modifié. Une condition sur la fiche existante limite les transitions autorisées.

Pour **Commande → Engagement**, plusieurs commandes peuvent partager le même contrat ou abonnement. Le rattachement se fait par la relation facultative existante ; aucun engagement n'est exigé pour un achat ponctuel.

Le brouillon préparé fait passer la demande de Brouillon à À valider. La confirmation du courrier conserve la première date d’envoi et passe la demande en attente du devis. Une commande liée encore en Brouillon passe à Demande de devis. La réception documentaire sur une demande non annulée conserve la première date de réception. En circuit d’achat, elle crée une commande au statut Devis reçu ou actualise une commande encore en Brouillon ou Demande de devis. Les autres statuts de commande sont conservés. En suivi uniquement, la réception intervient sur la demande seule.

Les règles utilisent le compte qui effectue l’action et les droits de lecture, création ou modification du module cible. Lors d’une réception, la liaison au document, les changements de fiches, le lien entre modules et le journal partagent la transaction MariaDB. Un champ requis manquant est signalé à l’utilisateur qui peut compléter la demande puis relier le document. Installation locale reproductible via `python -m scripts.configure_devis_automations`.
- Vérifier côté serveur les droits et champs obligatoires du service cible.
- Introduire idempotence par identité d'origine et reprise sûre après échec partiel ; relation vers la nouvelle fiche dans le même traitement logique.
- Réutiliser la relation facultative Commande → Engagement (39), de cardinalité plusieurs-vers-un.
- En circuit d’achat, le statut initial de la commande à réception est **Devis reçu**. L'émission du bon ne crée aucun engagement.
- Référence et dates de l'engagement propres au contrat. Aucun transfert de montant HT/TTC ou annuel.
- Document lié référencé dans les fiches cibles sans duplication binaire, après correction générique nécessaire.

**Acceptation :** commande créée une fois ; achat ponctuel autonome ; plusieurs commandes partageant un contrat sans écrasement ; bons consultables sans copie ; suivi uniquement sans créations ; champs financiers cohérents.

### Lot 6 — Parcours complet et stabilisation

**État :** ☐ À faire

- Scénarios de bout en bout : libre sans fournisseur/marché ; avec fournisseur ; avec marché ; suivi uniquement ; circuit d'achat ; annulation ; réception pendant validation d'une relance ; document retiré ; erreurs SMTP ; reprise après panne.
- Vérifier régressions sur 216 Commandes et 217 Engagements existants et sur les automatisations des échéances.
- Compléter uniquement les documents d'architecture pertinents ; bilan des tests et limites ; aucune réécriture des historiques.

**Acceptation :** critères de `DEMANDES_DEVIS_SPEC.md` satisfaits et démontrés en environnement de test.

## 4. Règles de travail Codex

1. Lire `AGENTS.md` et uniquement la documentation pertinente au lot en cours.
2. Pour chaque lot : inventaire ciblé des fonctionnalités existantes → proposition courte et fichiers impactés → attente d'accord → implémentation limitée → tests → bilan.
3. Ne pas modifier le lot suivant par anticipation ni reconstruire le moteur No-Code.
4. Ne pas créer de règles codées pour les achats ; toute nouvelle capacité est générique et configurable.
5. En cas de doute sur un choix métier, inscrire le blocage ici et demander validation au lieu d'inventer un comportement.
6. Après validation d'un lot, mettre à jour seulement son état, les tests, les décisions et le prochain lot, sans longues narrations ni duplication de la SPEC.
7. Adapter l'ordre uniquement avec justification technique explicite, sans perdre les critères d'acceptation.

## 5. Journal de suivi (à tenir brièvement)

| Date | Lot | Statut | Tests / décision / blocage |
|---|---|---|---|
| 2026-10-16 | Cadrage | Spécifié | Attente validation des deux fichiers et décisions de la SPEC §10 |
| 2026-11-23 | Lot 0 | Validé en recette locale | Configuration et parcours vérifiés ci-dessous. |
| 2026-11-24 | Lot 1 | Validé en recette locale | API et régressions vérifiées, parcours de l’éditeur contrôlé dans Edge. |

### Recette du lot 0 sur main, 23 novembre 2026

Le module actif `demandes_de_devis` possède 18 champs. La suite proposée à la création est « Suivi uniquement ». « Circuit d'achat » est sélectionnable. Catégorie, priorité et mode d'achat reprennent les listes de Commandes et restent facultatifs à ce stade. Les relations vers Commande et Engagement sont facultatives et de cardinalité un à un.

La rubrique « Devis reçu » est ancrée sur `reference_devis` et utilise le stockage « Devis Informatique » avec un dossier par fiche. Une liaison explicite renseigne `date_reception_devis` si elle est vide. Les nouveaux dépôts des utilisateurs de modules utilisent un dossier isolé par module, fiche et rubrique. Rejouer la liaison conserve son identifiant. Un fichier déjà associé à une autre fiche ou rubrique reste sur sa fiche d’origine. La consultation des fichiers déjà liés dans les anciens dossiers reste soumise au droit de lecture du module.

La liaison et son automatisation s’enregistrent dans une même transaction MariaDB, après verrouillage de la fiche. La recette sur tables temporaires vérifie l’annulation après un échec d’écriture de la fiche ou du journal, puis la reprise et la répétition sans doublon. Le fichier déposé reste disponible pour la reprise.

Les trois créations via l’API (libre, fournisseur sans marché, fournisseur avec marché) ont été relues dans MariaDB. Le dépôt, la liaison, la date et le téléchargement ont été vérifiés sur un répertoire temporaire. La transaction de recette a été annulée et les trois demandes initiales comparées. Le chemin SMB configuré était accessible en lecture. La recette ne couvre pas un dépôt sur le SMB avec le compte du service déployé.

Sauvegarde locale préalable : `exports/devis_config_avant_phase0_20261123_132146.json` (définition et relations). Les règles externes d’envoi, de relance et de création de fiches relèvent des lots suivants.
