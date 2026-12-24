# Maintenance multi-OS des serveurs

Projet futur, hors du périmètre de la préparation SSH. Démarrer après validation des accès nominatifs et de la collecte des versions sur le parc isolé.

## Parcours prévu

Depuis Équipements réseau → Serveurs, afficher version constatée, date du relevé, état de support, mises à jour applicables, redémarrage prévu et dernière vérification. Un inventaire incomplet ou trop ancien doit donner un état inconnu. Réutiliser les affectations par type, OS et équipement, les exceptions, le coffre, le TreeView et le suivi partagé par étapes.

Un serveur connecté distinct récupère les index, avis de sécurité et paquets des éditeurs pour les versions et architectures inventoriées. Il calcule les dépendances, prépare un manifeste signé, daté et versionné et conserve les preuves d’origine. Aucun identifiant d’administration du parc ne quitte la zone isolée. Transférer les lots par un circuit approuvé. Vérifier les signatures éditeur, le manifeste, la fraîcheur, les empreintes et l’applicabilité avant publication dans un dépôt interne. Prévoir déduplication, quotas, révocation et conservation des versions nécessaires au retour arrière.

## Adaptateurs envisagés

Le moteur commun orchestre inventaire, analyse, simulation, approbation, exécution et contrôle. Chaque adaptateur déclare ses capacités et ses limites. Interdire toute action non prise en charge.

- Debian et Ubuntu utilisent un miroir APT par suite, architecture et composant. Étudier la réutilisation des contrôles du lot sudo. Un changement de distribution reste une opération distincte.
- Proxmox VE ajoute les dépôts Proxmox autorisés et contrôle la compatibilité du noyau, les machines invitées, les sauvegardes et, pour les clusters uniquement, le quorum et l’ordre des nœuds.
- Windows Server étudiera WSUS en mode déconnecté ou des lots Microsoft signés, avec contrôle des prérequis et des redémarrages.
- Synology DSM exige le modèle exact, la version de départ et les étapes intermédiaires. Prévoir une installation guidée si aucune interface officiellement prise en charge ne permet l’automatisation.

## Mise en service et critères de recette

1. Inventaire en lecture seule et rapport d’écarts avec date de validité du catalogue.
2. Import isolé et simulation Linux sur machine jetable. Tester signature invalide, dépendance absente, espace insuffisant, mauvaise cible et interruption du transfert.
3. Pilote sur sauvegarde restaurable, console de secours vérifiée, fenêtre approuvée et arrêt au premier échec. Séparer droits de collecte et de maintenance. Tracer opérateur, approbation, versions, résultats et redémarrages sans secrets.
4. Vérifier les services, SSH, la collecte et la version après intervention. Tester le plan de restauration propre à chaque OS avant extension par vagues. Qualifier chaque adaptateur séparément.
