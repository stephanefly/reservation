import uuid
from contextlib import nullcontext
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from datetime import datetime

class Client(models.Model):
    nom = models.CharField(max_length=100)
    mail = models.CharField(max_length=100)
    numero_telephone = models.CharField(max_length=15)

    HOW_FIND = [
        ('INSTAGRAM', 'INSTAGRAM'),
        ('LINKEDIN', 'LINKEDIN'),
        ('SITE INTERNET', 'SITE INTERNET'),
        ('LEBONCOIN', 'LEBONCOIN'),
        ('RECOMMENDATION', 'RECOMMENDATION'),
    ]
    how_find = models.CharField(max_length=255, default='', choices=HOW_FIND, null=True)
    raison_sociale = models.BooleanField(default=False)
    nb_relance_devis = models.IntegerField(default=0, null=True)
    nb_relance_avis = models.IntegerField(default=0, null=True)
    autorisation_mail = models.BooleanField(default=True)
    code_espace_client = models.CharField(max_length=6, unique=True, null=True, blank=True)
    mail_sondage = models.BooleanField(default=False)


class EventDetails(models.Model):
    date_evenement = models.DateField()
    adresse_evenement = models.CharField(max_length=100)
    ville_evenement = models.CharField(max_length=100)
    code_postal_evenement = models.IntegerField()
    comment = models.TextField(null=True)
    comment_client = models.TextField(null=True)
    horaire = models.CharField(max_length=100, null=True)

    def get_adresse(self):
        return f"{self.adresse_evenement}, {self.code_postal_evenement} {self.ville_evenement}"


class EventTemplate(models.Model):
    url_modele = models.TextField(null=True)
    text_template = models.TextField(null=True)
    statut = models.BooleanField(default=False)
    directory_name = models.CharField(max_length=100, null=True)
    image_name = models.CharField(max_length=100, null=True)
    num_template = models.IntegerField(default=1)
    url_pcloud_template_folder = models.URLField(null=True, blank=True)
    url_music_360 = models.CharField(max_length=100, null=True)


class EventProduct(models.Model):
    photobooth = models.BooleanField(default=False)
    miroirbooth = models.BooleanField(default=False)
    videobooth = models.BooleanField(default=False)
    voguebooth = models.BooleanField(default=False)
    ipadbooth = models.BooleanField(default=False)
    airbooth = models.BooleanField(default=False)

    def get_selected_booths(self):
        booths = {
            "photobooth": self.photobooth,
            "miroirbooth": self.miroirbooth,
            "videobooth": self.videobooth,
            "voguebooth": self.voguebooth,
            "ipadbooth": self.ipadbooth,
            "airbooth": self.airbooth
        }

        # Filtrer les booths sélectionnés
        selected_booths = [name for name, selected in booths.items() if selected]
        # Gérer le formatage pour une liste de plus de 1 élément
        if len(selected_booths) > 1:
            return ', '.join(selected_booths[:-1]) + ' et ' + selected_booths[-1]
        elif selected_booths:
            return selected_booths[0]

    def need_design(self):
        if self.photobooth or self.miroirbooth:
            return True
        else:
            return False

    def need_music(self):
        if self.videobooth or self.airbooth:
            return True
        else:
            return False


class EventOption(models.Model):

    MurFloral = models.BooleanField(default=False)
    mur_floral_style = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        choices=[
            ('rideau_blanc', 'Rideau blanc'),
            ('gatsby', 'Gatsby'),
            ('rose_blanche', 'Rose Blanche'),
            ('rose_blanche', 'Rose Blanche'),
            ('rose_rouge', 'Roses rouge'),
            ('paillette_rose', 'Paillette rose'),
            ('vegetale', 'Végétale'),
            ('blanc_rose', 'Blanc & Rose'),
            ('fond_lumineux', 'Fond lumineux'),
            ('rose_rose', 'Roses Rose'),
            ('paillette_doree', 'Paillette dorée'),
            ('fleurs_rouge_blanc', 'Fleurs rouge & blanc'),
        ]
    )
    MurFloral_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_MurFloral(self):
        return 50

    Phonebooth = models.BooleanField(default=False)
    Phonebooth_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_Phonebooth(self):
        return 50

    LivreOr = models.BooleanField(default=False)
    LivreOr_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_LivreOr(self):
        return 70

    Fond360 = models.BooleanField(default=False)
    Fond360_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_Fond360(self):
        return 100

    PanneauBienvenue = models.BooleanField(default=False)
    PanneauBienvenue_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_PanneauBienvenue(self):
        return 70

    PhotographeVoguebooth = models.BooleanField(default=False)
    PhotographeVoguebooth_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_PhotographeVoguebooth(self):
        return 150

    ImpressionVoguebooth = models.BooleanField(default=False)
    ImpressionVoguebooth_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_ImpressionVoguebooth(self):
        return 100

    DecorVoguebooth = models.BooleanField(default=False)
    DecorVoguebooth_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_DecorVoguebooth(self):
        return 50

    Holo3D = models.BooleanField(default=False)
    Holo3D_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_Holo3D(self):
        return 50

    PanneauFontaine = models.BooleanField(default=False)
    PanneauFontaine_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_PanneauFontaine(self):
        return 200

    VideoLivreOr = models.BooleanField(default=False)
    VideoLivreOr_reduc_prix = models.IntegerField(null=True, default=False)
    def prix_base_VideoLivreOr(self):
        return 200

    panneaux_xxl = models.PositiveSmallIntegerField(null=True, blank=True)
    panneaux_forfait = models.PositiveIntegerField(null=True, blank=True)
    panneaux_remise = models.PositiveIntegerField(null=True, blank=True)

    @property
    def panneaux_libelle(self):
        return f"{self.panneaux_xxl} panneau{'x' if self.panneaux_xxl != 1 else ''} XXL"

    magnets = models.IntegerField(null=True, blank=True)
    magnets_reduc_prix = models.IntegerField(null=True, default=False)

    def prix_base_magnets(self, magnets):
        return magnets * 2

    PorteCles = models.IntegerField(null=True, blank=True)
    PorteCles_reduc_prix = models.IntegerField(null=True, default=False)

    def prix_base_PorteCles(self, PorteCles):
        return PorteCles * 2

    MagnetsSimple = models.IntegerField(null=True, blank=True)
    MagnetsSimple_reduc_prix = models.IntegerField(null=True, default=False)

    def prix_base_MagnetsSimple(self, MagnetsSimple):
        return MagnetsSimple * 2

    def total_reduction(self):
        reduction_fields = [
            self.MurFloral_reduc_prix or 0,
            self.Phonebooth_reduc_prix or 0,
            self.LivreOr_reduc_prix or 0,
            self.Fond360_reduc_prix or 0,
            self.PanneauBienvenue_reduc_prix or 0,
            self.PhotographeVoguebooth_reduc_prix or 0,
            self.ImpressionVoguebooth_reduc_prix or 0,
            self.DecorVoguebooth_reduc_prix or 0,
            self.Holo3D_reduc_prix or 0,
            self.PanneauFontaine_reduc_prix or 0,
            self.VideoLivreOr_reduc_prix or 0,
            self.panneaux_remise or 0,
            self.magnets_reduc_prix or 0
        ]
        return sum(reduction_fields)

    livraison = models.BooleanField(default=False)
    duree = models.IntegerField(null=True, blank=True)

    def get_selected_options(self):
        options = []

        if self.MurFloral:
            options.append("Mur floral")
        if self.Phonebooth:
            options.append("Phonebooth")
        if self.LivreOr:
            options.append("Livre d'or")
        if self.Fond360:
            options.append("Fond 360")
        if self.PanneauBienvenue:
            options.append("Panneau de bienvenue")
        if self.PhotographeVoguebooth:
            options.append("Photographe Voguebooth")
        if self.ImpressionVoguebooth:
            options.append("Impression Voguebooth")
        if self.DecorVoguebooth:
            options.append("Décor Voguebooth")
        if self.Holo3D:
            options.append("Holo 3D")
        if self.PanneauFontaine:
            options.append("Panneau Fontaine")
        if self.VideoLivreOr:
            options.append("Vidéo livre d'or")
        if self.panneaux_xxl:
            options.append(self.panneaux_libelle)
        if self.magnets:
            options.append(f"{self.magnets} magnets")
        if self.PorteCles:
            options.append(f"{self.PorteCles} PorteCles")
        if self.MagnetsSimple:
            options.append(f"{self.MagnetsSimple} MagnetsSimple")

        return ", ".join(options)


class EventPostPrestation(models.Model):
    feedback_message = models.BooleanField(default=False)
    feedback_google = models.BooleanField(default=False)
    feedback_posted = models.BooleanField(default=False)
    collected = models.BooleanField(default=False)

    STATUS_CHOICES = [
        ("oui", "Oui"),
        ("non", "Non"),
        ("à définir", "À définir"),
    ]

    go_post_photo = models.CharField(
        max_length=12,  # important
        choices=STATUS_CHOICES,
        null=True,
        blank=True,
        default=None
    )

    post_photo = models.BooleanField(default=False)
    rush_collected = models.BooleanField(default=False)
    sent = models.BooleanField(default=False)
    date_media_sent = models.DateTimeField(null=True, blank=True)
    link_media_shared = models.URLField(null=True, blank=True)
    link_video_360 = models.URLField(max_length=1000, null=True, blank=True, default=None)
    link_guestbook = models.URLField(max_length=1000, null=True, blank=True, default=None)
    members_paid = models.BooleanField(default=False)
    client_paid = models.BooleanField(default=True)
    sold_ok = models.BooleanField(default=False)
    charge = models.IntegerField(default=0)
    membre_salary = models.IntegerField(default=0)
    go_montage = models.BooleanField(default=False)
    post_montage = models.BooleanField(default=False)
    commentaire = models.TextField(default="", blank=True)

    def save(self, *args, **kwargs):
        if self.sent and self.date_media_sent is None:
            self.date_media_sent = datetime.now()
        super().save(*args, **kwargs)


class EventAcompte(models.Model):
    montant_acompte = models.IntegerField(null=True, blank=True)
    MOYEN_PAIEMENT = [
        ('', ''),
        ('PayPal', 'PayPal'),
        ('Virement SG', 'Virement SG'),
        ('Virement LCL', 'Virement LCL'),
        ('Espece', 'Espece'),
        ('Lydia', 'Lydia'),
        ('Revolut', 'Revolut'),
        ('N26', 'N26'),
        ('Sumup', 'Sumup'),
    ]
    mode_payement = models.CharField(max_length=255, default='PayPal', choices=MOYEN_PAIEMENT, null=True, blank=True)
    date_payement = models.DateField(null=True, blank=True)
    montant_restant = models.IntegerField(null=True, blank=True)


class TeamMember(models.Model):
    name = models.CharField(max_length=100)
    email = models.EmailField(null=True, blank=True)
    phone = models.CharField(max_length=20, null=True, blank=True)
    def __str__(self):
        return self.name


class Event(models.Model):
    id_card = models.CharField(max_length=100, null=True)
    num_devis = models.IntegerField(null=True)
    event_token = models.CharField(max_length=100, null=True)

    client = models.ForeignKey(Client, on_delete=models.CASCADE)
    event_details = models.ForeignKey(EventDetails, on_delete=models.CASCADE)
    event_product = models.ForeignKey(EventProduct, on_delete=models.CASCADE, null=True)
    event_option = models.ForeignKey(EventOption, on_delete=models.CASCADE, null=True)
    event_acompte = models.ForeignKey(EventAcompte, on_delete=models.CASCADE, null=True)
    event_template = models.ForeignKey(EventTemplate, on_delete=models.CASCADE, null=True)
    event_post_presta = models.ForeignKey(EventPostPrestation, on_delete=models.CASCADE, null=True)
    event_team_members = models.ManyToManyField(TeamMember, related_name="events")

    prix_brut = models.IntegerField()
    reduc_product = models.IntegerField(null=True, blank=True)
    reduc_all = models.IntegerField(null=True, blank=True)

    prix_proposed = models.IntegerField(null=True, blank=True)
    prix_valided = models.IntegerField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    signer_at = models.DateTimeField(null=True, blank=True)

    STATUS = [
        ('Initied', 'Initied'),
        ('Calculed', 'Calculed'),
        ('Sended', 'Sended'),
        ('Acompte OK', 'Acompte OK'),
        ('Refused', 'Refused'),
        ('Presta FINI', 'Presta FINI'),
        ('Post Presta', 'Post Presta'),
        ('Sent Media', 'Sent Media'),
        ('Resended', 'Resended'),
        ('Last Chance', 'Last Chance'),
        ('First Rappel', 'First Rappel'),
        ('Last Rappel', 'Last Rappel'),
        ('Prolongation', 'Prolongation'),
        ('Temoignage', 'Temoignage'),
        ('Phonebooth Offert', 'Phonebooth Offert'),
        ('Pending', 'Pending'),
        ('Media KO', 'Media KO'),
    ]
    status = models.CharField(max_length=255, default='Initied', choices=STATUS, null=True)
    history_status = models.TextField(default="", blank=True)  # Stocke l'historique des statuts

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        saves_status = update_fields is None or "status" in update_fields
        saves_post_presta_status = saves_status and self.status == "Post Presta"

        with transaction.atomic() if saves_post_presta_status else nullcontext():
            previous_event = None
            if self.pk and saves_status:
                events = Event.objects.select_for_update() if saves_post_presta_status else Event.objects
                previous_event = events.filter(pk=self.pk).first()

            status_changed = previous_event is not None and previous_event.status != self.status
            if status_changed:
                history = previous_event.history_status
                self.history_status = f"{history}, {self.status}" if history else self.status
                if update_fields is not None:
                    kwargs["update_fields"] = {*update_fields, "history_status"}

            if saves_post_presta_status and (previous_event is None or status_changed) and self.client.raison_sociale:
                # Le règlement pro sera confirmé après vérification des comptes.
                if update_fields is not None and "event_post_presta" not in update_fields:
                    self.event_post_presta_id = previous_event.event_post_presta_id if previous_event else None
                if self.event_post_presta_id:
                    self.event_post_presta.client_paid = False
                    self.event_post_presta.save(update_fields=["client_paid"])
                else:
                    self.event_post_presta = EventPostPrestation.objects.create(client_paid=False)
                    if update_fields is not None:
                        kwargs["update_fields"] = {*kwargs["update_fields"], "event_post_presta"}

            super().save(*args, **kwargs)

            if status_changed:
                from app.module.external_sync import queue_google_contact_sync

                event_id = self.pk
                transaction.on_commit(lambda: queue_google_contact_sync(event_id))


class NameCost(models.Model):
    name = models.CharField(max_length=100)
    def __str__(self):
        return self.name


class Cost(models.Model):
    name_cost = models.ForeignKey(NameCost, on_delete=models.CASCADE)
    TYPE = [
        ('Membre', 'Membre'),
        ('Invest', 'Invest'),
        ('Charge', 'Charge'),
        ('Marketing', 'Marketing'),
        ('Delegation', 'Delegation'),
    ]
    type_cost = models.CharField(max_length=255, default='Charge', choices=TYPE, null=True)
    price_cost = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(null=True, blank=True)
    FREQUENCY = [
        ('Ponctuel', 'Ponctuel'),
        ('Mensuel', 'Mensuel'),
        ('Annuel', 'Annuel'),
    ]
    frecency = models.CharField(max_length=50, choices=FREQUENCY, default='Ponctuel', null=True)


class EmailTracking(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, unique=True)
    event_traced = models.IntegerField(null=True, blank=True)
    status_devis = models.CharField(max_length=100, null=True)
    sent_at = models.DateTimeField(auto_now_add=True)
    opened = models.BooleanField(default=False)
    opened_at = models.DateTimeField(null=True, blank=True)
    # One row per mail: opening pixel and delivery result share the same identity.
    message_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    recipient = models.EmailField(max_length=254, blank=True, default="")
    mail_type = models.CharField(max_length=100, blank=True, default="")
    opening_tracked = models.BooleanField(default=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    DELIVERY_STATUS = [("legacy", "Ancien suivi : livraison inconnue"), ("preparing", "Préparation"), ("accepted", "Accepté par IONOS"),
              ("refused", "Refusé à l'envoi"), ("error", "Erreur d'envoi"),
              ("unknown", "Résultat SMTP incertain"), ("delayed", "Retour : livraison différée"),
              ("bounced", "Retour : échec de livraison"), ("delivered", "Confirmation technique de livraison")]
    delivery_status = models.CharField(max_length=20, choices=DELIVERY_STATUS, default="legacy", db_index=True)
    smtp_code = models.PositiveSmallIntegerField(null=True, blank=True)
    diagnostic = models.CharField(max_length=500, blank=True)
    copy_refused = models.BooleanField(default=False)
    feedback_at = models.DateTimeField(null=True, blank=True)


class EventRelance(models.Model):
    event = models.ForeignKey("Event", on_delete=models.CASCADE, related_name="relances")
    membre = models.CharField(max_length=100, null=True)
    date_relance = models.DateTimeField(null=True, blank=True)
    commentaire = models.TextField(blank=True, null=True)
    qualification = models.PositiveSmallIntegerField(default=0)  # Valeur entre 0 et 5


class EmailMailboxCheck(models.Model):
    key = models.CharField(max_length=30, unique=True, default="ionos")
    checked_at = models.DateTimeField(null=True, blank=True)
    success = models.BooleanField(default=False)
    scanned = models.PositiveIntegerField(default=0)
    matched = models.PositiveIntegerField(default=0)
    unmatched = models.PositiveIntegerField(default=0)
    skipped = models.PositiveIntegerField(default=0)
    diagnostic = models.CharField(max_length=250, blank=True)

