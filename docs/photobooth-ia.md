# Photobooth IA dans le CRM

Le produit `photobooth-ia` appartient au catalogue des prestations. Le formulaire de réservation affiche sa carte avec la mention « Sur devis » lorsque les cases **Visible et disponible** et **Publier sur le site et la brochure** sont cochées.

[Lien de demande de devis à placer sur le site vitrine](https://reservation.myselfiebooth-paris.fr/?prestations=photobooth-ia)

## Utilisation commerciale

1. Après confirmation web, le dossier contient une ligne Photobooth IA, éventuellement avec d’autres prestations. Le client reçoit un accusé de réception et l’équipe reçoit l’alerte CRM existante.
2. Saisir le tarif TTC en euros entiers sur la fiche. Une saisie vide laisse le dossier en attente de chiffrage. La valeur explicite 0 est acceptée.
3. Enregistrer et valider le devis. Vérifier le PDF, puis utiliser **Envoyer le devis**. Les relances de rappel et de prolongation sont autorisées après acceptation du premier message par SMTP.
4. Si le devis change avant signature, enregistrer, valider de nouveau et envoyer la version mise à jour. Pour une offre promotionnelle qui change le prix ou la composition, modifier le devis depuis la fiche et suivre ces mêmes étapes.
5. Après accord, confirmer la réservation. Le CRM vérifie la capacité de bornes sur la journée entière. Une capacité absente ou épuisée bloque cette confirmation.

Les variantes et prix existants des magnets, magnets simples et porte-clés sont réutilisés. Le choix de leur source photo est conservé sur le dossier et dans les PDF. Le catalogue active séparément chaque compatibilité IA. La capacité retenue est un stock global par date. L’affectation par borne et par créneau reste à définir.

Les listes d’événements de l’API privée exposent la prestation IA et le libellé de la source photo. Le prix proposé ou validé est `null` lorsqu’il manque dans un dossier IA. Le tableau commercial présente aussi un filtre Photobooth IA et compte chaque dossier une seule fois dans ses totaux.

## Vérification avant mise en production

1. Relever le commit exécuté sur PythonAnywhere. Depuis son environnement virtuel, lancer `python scripts/backup_mysql.py --retain-days 0` et vérifier l’archive avec `python scripts/backup_mysql.py --verify CHEMIN_ARCHIVE`. Copier l’archive et son fichier de contrôle vers le stockage privé prévu, puis tester la restauration sur une base distincte. [Procédure de sauvegarde et de restauration](sauvegarde-mysql-pythonanywhere.md)
2. Sur un environnement isolé sans SMTP réel, appliquer la migration et tester le produit seul et en combinaison. Vérifier la notification, les sources photo, le devis approuvé, la facturation, les relances et deux réservations concurrentes pour la même journée. Ouvrir quelques anciens devis et factures de référence.
3. Sur la base restaurée, examiner l’entrée catalogue `photobooth-ia`, les lignes de devis qui la référencent et les éventuels packs ou notes historiques qui la mentionnent. Une ligne historique préexistante conserve sa référence, son montant et sa qualification. Les dossiers ambigus sont à traiter individuellement.

## Mise en production ultérieure sur PythonAnywhere

Le workflow de rechargement du CRM ne lance pas les migrations. Organiser une fenêtre de maintenance, suspendre les écritures et les tâches planifiées concernées, puis prendre une sauvegarde vérifiée. Programmer la mise à jour manuelle du code approuvé et des migrations dans la même fenêtre. Coordonner cette intervention avec le réglage de déploiement automatique avant la fusion. [Procédure PythonAnywhere du dépôt](deploiement-pythonanywhere.md)

Après avoir placé la copie de déploiement sur le commit approuvé et activé le virtualenv du CRM, exécuter `python manage.py showmigrations quote_control`, `python manage.py migrate quote_control --plan`, puis `python manage.py migrate quote_control`. Vérifier l’application de `0006_photobooth_ia`, exécuter `python manage.py check`, recharger l’application depuis l’onglet Web et contrôler le formulaire public et un dossier historique. Reprendre ensuite les tâches planifiées.

La migration réutilise la clé de l’entrée catalogue et enrichit le modèle de lignes de devis. Elle conserve les montants des lignes existantes et laisse l’offre désactivée. Elle ne modifie aucune table historique de l’application `app` et ne régénère aucun document.

## Retour arrière

Dépublier la carte dans le catalogue et suspendre les envois si nécessaire. Avant toute demande IA, la migration peut revenir à `0005_promote_general_products` après sauvegarde et vérification du plan. Ce retour replace l’entrée dans les options désactivées. Dès qu’une ligne IA manuelle existe, la migration inverse refuse de retirer les colonnes utilisées par les dossiers. Conserver alors le schéma et traiter le problème par un correctif en avant. Un retour à la version précédente du code après création de dossiers IA exige une revue des envois et des traitements planifiés pour les dossiers concernés.

## Paramètres avant publication

Renseigner la description et l’image définitives, l’ordre de la carte, le stock par jour et la compatibilité effective des compléments photo. Arrêter séparément les formules, durées, tirages et générations IA. La demande IA seule recueille une durée à définir, et la durée du parcours mixte s’applique aux prestations classiques. Le lancement utilise la tarification manuelle et le catalogue existant. Les durées et formules IA administrables ainsi que le suivi des volumes d’impressions et de générations restent à compléter.

Après validation du parcours, publier dans le catalogue CRM, vérifier la carte et la présélection en navigation privée, puis placer le lien sur la page du site vitrine. Si la publication est retirée, les dossiers déjà enregistrés restent consultables.
