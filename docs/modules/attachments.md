# Documents lies

## Etat actuel

Les configurations de devices utilisent un stockage specialise : import, versions, telechargement, suppression et sauvegarde distante sont documentes dans [monitoring.md](monitoring.md). Ce mecanisme est volontairement lie aux devices et ne doit pas etre presente comme une gestion generique de pieces jointes.

## Documents des modules No-Code

Les modules personnalisés utilisent les rubriques documentaires configurées dans leur définition et le stockage partagé. Une référence texte et les fichiers associés restent distincts. Les dossiers se construisent à partir de valeurs lisibles de la fiche ou d'une relation. Voir [no_code.md](no_code.md) pour leur paramétrage.

Le rattachement explicite déclenche `document_linked`. La liaison, les automatisations, les relations créées, l'arrêt des relances devenues inutiles et leur journal sont enregistrés sous le verrou de la fiche, dans une même transaction MariaDB. Rejouer la liaison du même fichier conserve son identifiant sans rejouer la réception. Le journal conserve aussi l'auteur, le nom, la rubrique et l'identifiant du document, indépendamment des règles configurées.

Une rubrique peut afficher les documents d'une fiche liée sans copie physique. La lecture exige les droits des modules concernés. Ces documents restent gérés depuis leur fiche d'origine ; retirer le lien à la source les fait disparaître des vues liées. Une fiche sans relation conserve ses propres documents.

## Retrait, remplacement et suppression

La dissociation exige la modification du module source et conserve le fichier dans le stockage. La suppression physique exige aussi son droit de suppression. Le serveur vérifie à nouveau le propriétaire sous le verrou de la fiche : un document hérité ne peut pas être supprimé depuis le module qui le consulte. Une relance en cours d'envoi bloque le rattachement et le retrait avec un message explicite.

Le retrait ne revient pas sur les dates, statuts ou fiches créées et ne réactive pas les relances annulées. Pour remplacer un devis, dissocier l'ancien document puis rattacher le nouveau ; les règles de réception conservent les premières dates et la relation existante évite de créer une seconde commande. La confirmation partagée explique les conséquences avant l'action.

Lors d'une suppression physique, le fichier est provisoirement renommé dans le même dossier ; une erreur de base ou de validation du commit restaure son emplacement. Après commit, le fichier provisoire est effacé. MariaDB et le stockage ne partagent pas de transaction distribuée : un arrêt brutal peut laisser un fichier `.itops-delete-*`, conservé pour récupération manuelle. Un échec de nettoyage après commit est signalé avec son emplacement ; aucune purge automatique ne détruit ces fichiers.

Recette locale du 27 novembre 2026 : réception puis retrait/remplacement, commande unique, premières dates conservées, disparition du document projeté, relance préparée annulée sans réactivation, droits, stockage en lecture seule et restauration après échec du journal ou du commit. Les tests utilisent des tables temporaires MariaDB et un stockage local temporaire ; ils ne valident pas les droits SMB du compte de production.
