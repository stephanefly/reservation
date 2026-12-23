from app.module.data_bdd.catalogue_products import (
    AI_BOOTH_CODE, GENERAL_PRODUCT_CODES, selected_catalogue_products, sync_quote_product_lines,
)
from app.module.data_bdd.event_pricing import OPTION_NAMES
from app.module.data_bdd.panneau_xxl import appliquer_panneaux
from django.apps import apps
from django.db import transaction
from datetime import datetime
from app.module.data_bdd.price import PRIX_PRODUITS

def selection_codes(raw_value):
    return {code.strip() for code in (raw_value or "").split(",") if code.strip()}


def get_confirmation_data(request):
    options = selection_codes(request.POST.get('selectedOption'))
    products = selection_codes(request.POST.get('selectedProducts'))
    # Les liens et sessions antérieurs transmettaient ces articles dans selectedOption.
    products.update(options.intersection(GENERAL_PRODUCT_CODES))
    options.difference_update(GENERAL_PRODUCT_CODES)

    if request.POST.get('raison_sociale'):
        nom = request.POST.get('raison_sociale').strip()
        raison_sociale = True
    else:
        nom = request.POST.get('prenom').strip() + " " + request.POST.get('nom').strip()
        raison_sociale = False

    post_data = {
        "page_client": {
            "nom": nom,
            "raison_sociale": raison_sociale,
            "mail": request.POST.get('mail').strip(),
            "telephone": request.POST.get('numero_telephone').strip(),
            "how_find": request.POST.get('client_how_find'),
        },
        "event": {
            "date": request.POST.get('date_evenement'),
            "adresse": request.POST.get('adresse_evenement'),
            "ville": request.POST.get('ville_evenement'),
            "code_postal": request.POST.get('code_postal_evenement').strip(),
        },
        "product": request.POST.get('selectedImages') or '',
        "options": ','.join(sorted(options)),
        "catalogue_products": products,
        "magnets_range": int(request.POST.get('magnets_range') or 0),
        "PorteCles_range": int(request.POST.get('PorteCles_range') or 0),
        "MagnetsSimple_range": int(request.POST.get('MagnetsSimple_range') or 0),
        "livraison": True if request.POST.get('livraison') else False,
        "heure_range": int(request.POST.get('heure_range')) if request.POST.get('heure_range') else None
    }
    return post_data


def initialize_event(post_data, existing=None):
    Client = apps.get_model("app", "Client")
    EventDetails = apps.get_model("app", "EventDetails")
    EventProduct = apps.get_model("app", "EventProduct")
    EventOption = apps.get_model("app", "EventOption")
    Event = apps.get_model("app", "Event")
    with transaction.atomic():
        if existing is not None:
            existing = Event.objects.select_for_update().select_related(
                'client', 'event_details', 'event_product', 'event_option'
            ).get(pk=existing.pk)
            if existing.status != 'Initied' or existing.event_token:
                raise ValueError('Ce dossier a déjà été confirmé et ne peut plus être modifié.')
        # -------------------------------------------------------------
        client_data = post_data['page_client']
        event_data = post_data['event']
        product_data = selection_codes(post_data['product'])
        options_data = post_data['options']
        catalogue_products = post_data.get('catalogue_products', set())
        # -------------------------------------------------------------
        # Création et sauvegarde de l'objet Client
        client = existing.client if existing else Client()
        client.nom = client_data['nom']
        client.mail = client_data['mail']
        client.numero_telephone = client_data['telephone'].strip()
        client.how_find = client_data['how_find']
        client.raison_sociale = client_data['raison_sociale']
        client.save()
        # -------------------------------------------------------------
        # Création et sauvegarde de l'objet EventDetails
        event_details = existing.event_details if existing else EventDetails()
        event_details.date_evenement = event_data['date']
        event_details.adresse_evenement = event_data['adresse']
        event_details.ville_evenement = event_data['ville']
        event_details.code_postal_evenement = event_data['code_postal']
        event_details.save()
        # -------------------------------------------------------------
        # Initialisation des attributs du produit à False
        product_attrs = {
            'photobooth': False,
            'miroirbooth': False,
            'videobooth': False,
            'voguebooth': False,
            'ipadbooth': False,
            'airbooth': False,
        }

        # Mise à jour des attributs en fonction de la présence des mots-clés dans product_data
        if "Photobooth" in product_data:
            product_attrs['photobooth'] = True
        if "Miroirbooth" in product_data:
            product_attrs['miroirbooth'] = True
        if "360Booth" in product_data:
            product_attrs['videobooth'] = True
        if "Voguebooth" in product_data:
            product_attrs['voguebooth'] = True
        if "Ipadbooth" in product_data:
            product_attrs['ipadbooth'] = True
        if "360Airbooth" in product_data:
            product_attrs['airbooth'] = True

        # Création et sauvegarde de l'objet EventProduct avec les attributs mis à jour
        event_product = existing.event_product if existing else EventProduct()
        for field, value in product_attrs.items():
            setattr(event_product, field, value)
        event_product.save()
        # -------------------------------------------------------------
        # Création et sauvegarde de l'objet EventOption
        options = selection_codes(options_data) if isinstance(options_data, str) else set(options_data)
        event_option = existing.event_option if existing else EventOption()
        # Projection utilisée par le planning, les packs et les intégrations historiques.
        for code in OPTION_NAMES:
            setattr(event_option, code, code in options or code in catalogue_products)
        appliquer_panneaux(event_option, post_data.get("panneaux_xxl", 0))
        event_option.magnets = post_data['magnets_range']
        event_option.PorteCles = post_data['PorteCles_range']
        event_option.MagnetsSimple = post_data['MagnetsSimple_range']
        event_option.livraison = post_data['livraison']
        event_option.duree = post_data['heure_range']
        event_option.save()
        # -------------------------------------------------------------

        # Création de l'objet Event
        if existing:
            event = existing
        else:
            event = Event(client=client, event_details=event_details,
                          event_product=event_product, event_option=event_option, prix_brut=0)
            event.save()
            make_num_devis(event)
        event.reduc_product = 0
        event.prix_brut = prix_brut_calculs(event)
        event.save()
        codes = selected_catalogue_products(event_option)
        if codes or existing is not None:
            sync_quote_product_lines(event, codes, public=True)
        if AI_BOOTH_CODE in product_data:
            from quote_control.models import CatalogEntry, QuoteProductLine

            booth = CatalogEntry.objects.select_for_update().filter(
                code=AI_BOOTH_CODE, kind="product", active=True, public_enabled=True,
            ).first()
            if booth is None:
                raise ValueError("Le Photobooth IA n’est plus disponible.")
            line, _ = QuoteProductLine.objects.get_or_create(
                event=event, product=booth,
                defaults={"label": booth.name, "manual_pricing": True},
            )
            if not line.manual_pricing:
                raise ValueError("La ligne historique du dossier doit être vérifiée.")
            line.photo_sources = post_data.get("photo_sources", {})
            line.save(update_fields=["photo_sources"])
        elif existing is not None:
            event.quote_product_lines.filter(product__code=AI_BOOTH_CODE, manual_pricing=True).delete()

        return event


def prix_brut_calculs(event):

    # Calcul du prix brut en sommant les prix des produits sélectionnés
    prix_brut = sum(prix for produit, prix in PRIX_PRODUITS.items() if getattr(event.event_product, produit, False))

    if prix_brut == 450:
        event.reduc_product = 50
    if prix_brut == 1100:
        event.reduc_product = 250

    return prix_brut


def make_num_devis(event):

    today = datetime.now()
    formatted_date = today.strftime("%y%m")
    event.num_devis = int(f"{formatted_date}{event.id}1")  # Convertir en entier
    event.save()
