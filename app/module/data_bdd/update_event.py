from app.module.cloud.get_pcloud_data import create_pcloud_event_folder
from app.module.devis_pdf.make_table import calcul_prix_distance
from app.module.espace_client.data_client import generate_code_espace_client
from app.module.cloud.rennaming import normalize_name
from app.module.external_sync import queue_pcloud_rename
from app.module.data_bdd.catalogue_products import (
    AI_BOOTH_CODE, PHOTO_OPTIONS, manual_quote_line, photo_sources,
    selected_catalogue_products, sync_quote_product_lines,
)
from app.module.data_bdd.event_pricing import calculate_event_options_and_products, parse_int, update_event_option
from app.models import EventTemplate, EventAcompte
from app.module.mail.send_mail_event import send_mail_event
from django.db import transaction
from django.utils.timezone import now
from app.module.notion.notion_service import create_notion_card
from quote_control.manual_quote import may_confirm_booking, quote_snapshot

def update_data(event, request, previous_products):

    client = event.client
    event_details = event.event_details
    event_product = event.event_product
    event_option = event.event_option

    # Mise à jour des informations du page_client
    client.raison_sociale = request.POST.get('raison_sociale') == 'on'

    client.nom = request.POST.get('client_nom')
    client.mail = request.POST.get('client_mail')
    client.numero_telephone = request.POST.get('client_numero_telephone')
    client.how_find = request.POST.get('client_how_find')
    client.save()

    # Mise à jour des détails de l'événement
    event_details.date_evenement = request.POST.get('date_evenement')
    event_details.adresse_evenement = request.POST.get('adresse_evenement')
    event_details.ville_evenement = request.POST.get('ville_evenement')
    event_details.code_postal_evenement = request.POST.get('code_postal_evenement')
    event_details.comment = request.POST.get('comment')
    event_details.comment_client = request.POST.get('comment_client')
    event_details.horaire = request.POST.get('horaire')
    event_details.save()

    if event.prix_valided:
        event_template = event.event_template or EventTemplate(statut=False)
        event_template.url_modele = request.POST.get('url_modele')
        event_template.text_template = request.POST.get('text_template')
        if event_product.videobooth and event.prix_valided:
            event_template.url_music_360 = request.POST.get('url_music_360')
        event_template.save()

        if event.event_post_presta:
            event.event_post_presta.link_media_shared = request.POST.get('link_media_shared') or None
            event.event_post_presta.save(update_fields=['link_media_shared'])

        if not event.event_template:
            event.event_template = event_template
            event.save()

        else:
            new_directory_name = normalize_name(event)
            if new_directory_name != event.event_template.directory_name:
                queue_pcloud_rename(event.event_template.directory_name, new_directory_name)
                event.event_template.directory_name = new_directory_name
                event.event_template.save()
                event.save()

    # Mise à jour des produits de l'événement
    event_product.photobooth = request.POST.get('photobooth') == 'on'
    event_product.miroirbooth = request.POST.get('miroirbooth') == 'on'
    event_product.videobooth = request.POST.get('videobooth') == 'on'
    event_product.voguebooth = request.POST.get('voguebooth') == 'on'
    event_product.ipadbooth = request.POST.get('ipadbooth') == 'on'
    event_product.airbooth = request.POST.get('airbooth') == 'on'
    event_product.save()



    # Mise à jour des options de l'événement et calcul du total
    update_event_option(request, event_option, calculate_total=False)
    new_products = selected_catalogue_products(event_option) - previous_products
    if previous_products or new_products:
        sync_quote_product_lines(event, new_products)
    manual = manual_quote_line(event)
    if manual:
        selected = {
            code for code, field in (("Photobooth", "photobooth"), ("Miroirbooth", "miroirbooth"))
            if getattr(event_product, field)
        }
        sources = photo_sources(
            manual.product, selected, {code: getattr(event_option, code) for code in PHOTO_OPTIONS},
            request.POST, existing=manual.photo_sources,
        )
        raw = request.POST.get("ai_amount", "").strip()
        if raw and (not raw.isascii() or not raw.isdigit() or len(raw) > 6 or int(raw) > 100000):
            raise ValueError("Saisissez un tarif Photobooth IA entier entre 0 et 100 000 €.")
        if event.signer_at and manual.amount != (int(raw) if raw else None):
            raise ValueError("Le prix Photobooth IA du devis signé est verrouillé.")
        manual.amount = int(raw) if raw else None
        manual.photo_sources = sources
        manual.save(update_fields=["amount", "photo_sources"])
    total_option = calculate_event_options_and_products(event)

    # Mise à jour de la tarification
    event.prix_brut = parse_int(request.POST.get('prix_brut'))
    event.reduc_product = parse_int(request.POST.get('reduc_product', '0'))
    event.reduc_all = parse_int(request.POST.get('reduc_all', '0'))

    int_prix_livraison, str_prix_livraison = calcul_prix_distance(event)

    event.prix_proposed = None if total_option is None else (
        event.prix_brut - event.reduc_product - event.reduc_all + total_option + int_prix_livraison
    )

    if event.status == 'Initied' and event.prix_proposed is not None:
        event.status = 'Calculed'
    if manual and manual.approved_quote:
        event_details.refresh_from_db()
    if manual and manual.approved_quote and quote_snapshot(event, manual) != manual.approved_quote:
        if event.signer_at:
            raise ValueError("Cette modification changerait le devis signé.")
        manual.approved_quote = manual.sent_quote = None
        manual.save(update_fields=["approved_quote", "sent_quote"])
        event.status = "Calculed" if event.prix_proposed is not None else "Initied"
    event.save()

    return event


def process_event_update_bdd(event, form):
    """
    Process the event by creating or updating associated EventAcompte and EventTemplate,
    and updating the event details.

    Args:
        event: The event object to process.
        form: The form containing the cleaned data for acompte and other event details.

    Returns:
        bool: True if the transaction is successful, False otherwise.
    """
    try:
        with transaction.atomic():  # Garantit une transaction atomique

            # 1. Calculer le montant d'acompte
            montant_acompte = (
                form.data.get('autre_montant')
                if form.data.get('montant_acompte') == 'autre_montant'
                else form.data.get('montant_acompte')
            )

            montant_acompte = int(montant_acompte)

            # 2. Mise à jour ou création de l'acompte
            acompte, created_acompte = EventAcompte.objects.update_or_create(
                event=event,
                defaults={
                    'montant_acompte': montant_acompte,
                    'mode_payement': form.data.get('mode_payement', ''),  # Valeur par défaut vide
                    'date_payement': form.data.get('date_payement', None),  # Valeur par défaut None
                    'montant_restant': event.prix_proposed - montant_acompte,
                }
            )

            # 3. Mise à jour ou création du template de l'événement
            event_template, created_template = EventTemplate.objects.update_or_create(
                pk=event.event_template.pk if event.event_template else None,
                defaults={
                    'directory_name': normalize_name(event),
                }
            )

            # 4. Mise à jour des détails de l'événement
            event.event_template = event_template
            event.prix_valided = event.prix_proposed
            event.event_acompte = acompte
            event.signer_at = now()
            event.status = 'Acompte OK'
            event.save()  # Sauvegarde les changements

        # Retour succès
        return True

    except Exception as e:
        return False


def process_validation_event(event, form):
    """
    Retourne :
        all_success : bool
        failing_steps : liste de tuples (step_name, error_message)
    """

    booking_recorded = False
    if manual_quote_line(event):
        from app.models import Event
        from quote_control.models import CatalogEntry, QuoteProductLine

        with transaction.atomic():
            event = Event.objects.select_for_update().get(pk=event.pk)
            if not may_confirm_booking(event):
                return False, [("Validation", "Validez et envoyez manuellement le devis à jour avant la réservation.")]
            if not event.signer_at:
                booth = CatalogEntry.objects.select_for_update().get(code=AI_BOOTH_CODE)
                reserved = QuoteProductLine.objects.filter(
                    product=booth, manual_pricing=True, event__signer_at__isnull=False,
                    event__event_details__date_evenement=event.event_details.date_evenement,
                ).exclude(event=event).exclude(event__status="Refused").count()
                if booth.equipment_capacity is None or reserved >= booth.equipment_capacity:
                    return False, [("Disponibilité", "Capacité Photobooth IA inconnue ou entièrement réservée à cette date.")]
                if not process_event_update_bdd(event, form):
                    return False, [("Validation", "La réservation Photobooth IA n'a pas été enregistrée.")]
                booking_recorded = True

    steps = [
        ("MAJ Event BDD",                     lambda: process_event_update_bdd(event, form)),
        ("Envoyer mail confirmation",         lambda: send_mail_event(event, 'validation')),
        ("Création Calendrier Notion",        lambda: create_notion_card(event)),
        ("Génération du code espace client",  lambda: generate_code_espace_client(event)),
        ("Création du dossier PREPA",         lambda: create_pcloud_event_folder(event, prepa=True)),
        ("Création du dossier CLIENT",        lambda: create_pcloud_event_folder(event)),
        ("Création du dossier MONTAGE",       lambda: create_pcloud_event_folder(event, montage=True)),
    ]

    if booking_recorded:
        steps = [(name, fn) for name, fn in steps if name != "MAJ Event BDD"]
    elif event.signer_at:
        steps = [
            (name, fn) for name, fn in steps
            if name not in {"Envoyer mail confirmation"}
        ]

    failing = []

    for step_name, fn in steps:
        try:
            result = fn()
            if not result:
                failing.append((step_name, "La fonction a renvoyé False ou None"))
        except Exception as e:
            failing.append((step_name, str(e)))

    all_success = len(failing) == 0

    return all_success, failing

