
import logging
import secrets
from datetime import date
from types import SimpleNamespace
from urllib.parse import urlsplit
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.views.decorators.cache import never_cache

from django.http import HttpResponseBadRequest, QueryDict
from app.module.data_bdd.panneau_xxl import TARIFS_PANNEAUX, QUANTITE_PAR_DEFAUT, quantite_panneaux
from django.shortcuts import render, redirect, get_object_or_404
from datetime import timedelta, datetime

from ..models import Event
from ..module.data_bdd.post_form import initialize_event, get_confirmation_data, selection_codes
from app.module.data_bdd.catalogue_products import (
    AI_BOOTH_CODE, GENERAL_PRODUCT_CODES, PHOTO_OPTIONS, PROMOTED_PRODUCT_CODES,
    XXL_CODE, photo_sources, public_ai_booth, quote_product_lines,
)
from quote_control.models import CatalogEntry
from app.module.data_bdd.event_pricing import OPTION_NAMES
from quote_control.service import process_instant_quote
from quote_control.public_pricing import get_public_catalogue
from app.module.mail.alerts import notify_confirmed_quote
from app.module.mail.send_mail_event import send_mail_event

from ..module.google.contact import create_google_contact

logger = logging.getLogger(__name__)

FORM_PENDING = 'Formulaire : confirmation non terminée'

def _validate_quote_fields(post):
    """Contrôle serveur : la première étape est désormais enregistrée en base."""
    required = ('mail', 'numero_telephone', 'date_evenement', 'ville_evenement',
                'code_postal_evenement', 'adresse_evenement')
    if any(not str(post.get(field) or '').strip() for field in required):
        raise ValueError('Veuillez compléter tous les champs obligatoires.')
    if not (post.get('raison_sociale') or (post.get('nom') and post.get('prenom'))):
        raise ValueError('Veuillez renseigner votre nom ou votre société.')
    try:
        validate_email(post['mail'])
        date_event = date.fromisoformat(post['date_evenement'])
        duration = int(post.get('heure_range') or 0)
        quantities = [int(post.get(field) or 0) for field in
                      ('magnets_range', 'PorteCles_range', 'MagnetsSimple_range')]
    except (ValidationError, ValueError, TypeError):
        raise ValueError('Adresse e-mail, date ou quantité invalide.') from None
    if date_event < timezone.localdate() or date_event > timezone.localdate() + timedelta(days=730):
        raise ValueError("La date de l'événement est hors de la période autorisée.")
    products = selection_codes(post.get('selectedImages'))
    ai_selected = AI_BOOTH_CODE in products
    valid_durations = (0,) if products == {AI_BOOTH_CODE} else range(3, 8)
    if duration not in valid_durations or any(q < 0 or q > 10000 for q in quantities):
        raise ValueError('Durée ou quantité invalide.')
    if not (str(post.get('numero_telephone') or '').isdigit() and
            len(post['numero_telephone']) == 10 and post['numero_telephone'].startswith('0')):
        raise ValueError('Numéro de téléphone invalide.')
    if not (str(post.get('code_postal_evenement') or '').isdigit() and len(post['code_postal_evenement']) == 5):
        raise ValueError('Code postal invalide.')
    allowed = {'Photobooth', 'Miroirbooth', '360Booth', 'Voguebooth', 'Ipadbooth', '360Airbooth'}
    booth = public_ai_booth() if ai_selected else None
    if booth:
        allowed.add(AI_BOOTH_CODE)
    if not products <= allowed:
        raise ValueError('Sélectionnez une prestation valide.')
    if 'selectedOption' not in post:
        raise ValueError('Sélection des options manquante : veuillez reprendre le formulaire.')
    options = selection_codes(post.get('selectedOption'))
    catalogue_products = selection_codes(post.get('selectedProducts'))
    if catalogue_products.difference(GENERAL_PRODUCT_CODES):
        raise ValueError('Sélection de produits invalide.')
    if not options <= set(OPTION_NAMES):
        raise ValueError('Sélection des options invalide : veuillez reprendre le formulaire.')
    if booth:
        linked_options = {
            "MurFloral": {"Photobooth", "Miroirbooth"},
            "Fond360": {"360Booth", "360Airbooth"},
            "PhotographeVoguebooth": {"Voguebooth"},
            "ImpressionVoguebooth": {"Voguebooth"},
            "DecorVoguebooth": {"Voguebooth"},
        }
        if any(code in options and not products.intersection(compatible)
               for code, compatible in linked_options.items()):
            raise ValueError('Une option sélectionnée nécessite une animation compatible.')
    if not products:
        if options.difference(GENERAL_PRODUCT_CODES) or any(quantities):
            raise ValueError('Les options liées nécessitent une animation compatible.')
        if not options and not catalogue_products and post.get('avec_panneaux') != 'on':
            raise ValueError('Sélectionnez au moins une prestation.')
    if post.get('type') == 'entreprise' and not str(post.get('raison_sociale') or '').strip():
        raise ValueError('Veuillez renseigner votre société.')
    return photo_sources(booth, products, dict(zip(PHOTO_OPTIONS, quantities)), post) if booth else {}


def demande_devis(request):
    today_date = timezone.localdate()
    date_dans_deux_ans = today_date + timedelta(days=365 * 2)
    today_date_str = today_date.strftime("%Y-%m-%d")
    date_dans_deux_ans_str = date_dans_deux_ans.strftime("%Y-%m-%d")

    if request.method == 'POST':
        form_data = request.POST.dict()
        form_data.setdefault('selectedImages', '')
        try:
            quantite = quantite_panneaux(request.POST)
            form_data["avec_panneaux"] = "on" if quantite else ""
            form_data["panneaux_xxl"] = str(quantite)
            form_data["panneaux_forfait"] = TARIFS_PANNEAUX.get(quantite, 0)
            sources = _validate_quote_fields(form_data)
            data = get_confirmation_data(SimpleNamespace(POST=form_data))
            data["photo_sources"] = sources
            data['panneaux_xxl'] = quantite
            previous_id = request.session.get('draft_event_id')
            draft = Event.objects.filter(pk=previous_id, status='Initied',
                                         history_status__startswith=FORM_PENDING, event_token__isnull=True).first() if previous_id else None
            event = initialize_event(data, existing=draft)
            event.history_status = FORM_PENDING
            event.save(update_fields=['history_status'])
            request.session['draft_event_id'] = event.id
            request.session.pop('quote_confirmed_event_id', None)
            request.session.pop('quote_analytics_pending', None)
        except (ValueError, TypeError, KeyError, ValidationError) as error:
            logger.warning('Première étape devis refusée : données invalides.')
            return HttpResponseBadRequest(str(error))
        lines = quote_product_lines(event)
        if quantite:
            form_data["panneaux_forfait"] = lines[XXL_CODE].amount
        request.session['demande_devis_data'] = form_data
        return render(request, 'app/frontend/confirmation.html', {
            'form_data': form_data,
            'product_lines': [line for code, line in lines.items() if code != XXL_CODE],
            'option_labels': data['options'],
            'photo_sources': sources.values(),
            'photo_option_details': [
                (PHOTO_OPTIONS[code], source["label"]) for code, source in sources.items()
            ],
            'selected_legacy_booths': ", ".join(sorted(
                selection_codes(form_data['selectedImages']) - {AI_BOOTH_CODE}
            )),
            'ai_booth_line': lines.get(AI_BOOTH_CODE),
        })

    form_data = request.session.get('demande_devis_data', {})
    initial_data = QueryDict(mutable=True)
    initial_data.update(form_data)
    if not initial_data.get('client_how_find'):
        # Le paramètre explicite fonctionne même si le navigateur supprime le référent.
        from_website = request.GET.get('source') == 'site-internet'
        if not from_website:
            try:
                referrer = urlsplit(request.META.get('HTTP_REFERER', ''))
                from_website = referrer.scheme == 'https' and referrer.hostname in {
                    'myselfiebooth-paris.fr', 'www.myselfiebooth-paris.fr',
                }
            except ValueError:
                from_website = False
        if from_website:
            initial_data['client_how_find'] = 'SITE INTERNET'
    initial_data['today_date'] = today_date_str
    initial_data['date_dans_deux_ans'] = date_dans_deux_ans_str

    products = {
        product.code: product
        for product in CatalogEntry.objects.filter(
            code__in=PROMOTED_PRODUCT_CODES, kind="product", active=True, public_enabled=True,
        )
    }
    panel_prices = dict(TARIFS_PANNEAUX)
    panel_quantity = int(form_data.get('panneaux_xxl') or 0)
    if panel_quantity and form_data.get("panneaux_forfait") is not None:
        panel_prices[panel_quantity] = form_data["panneaux_forfait"]
    booth = public_ai_booth()
    return render(request, 'app/frontend/demande_devis.html', {
        'today_date': today_date_str,
        'date_dans_deux_ans': date_dans_deux_ans_str,
        'autonomous_products': [products[code] for code in GENERAL_PRODUCT_CODES if code in products],
        'xxl_product': products.get(XXL_CODE),
        'quantites_panneaux': panel_prices.items(),
        'panneaux_choisis': panel_quantity or QUANTITE_PAR_DEFAUT,
        'form': initial_data,
        'ai_booth': booth,
        'ai_photo_options': booth.photo_option_codes if booth else [],
    })

def confirmation(request):
    if request.method == 'POST':
        if request.session.get('quote_confirmed_event_id'):
            return redirect('remerciement')

        form_data = request.session.get('demande_devis_data')
        if not form_data:
            return HttpResponseBadRequest('Session expirée : veuillez recommencer le formulaire.')
        try:
            sources = _validate_quote_fields(form_data)
            panneaux = quantite_panneaux(form_data)
            post_data = get_confirmation_data(SimpleNamespace(POST=form_data))
            post_data["photo_sources"] = sources
            post_data['panneaux_xxl'] = panneaux
        except (ValueError, TypeError, KeyError, ValidationError):
            return HttpResponseBadRequest('Demande invalide : veuillez reprendre le formulaire.')

        try:
            with transaction.atomic():
                draft_id = request.session.get('draft_event_id')
                if draft_id:
                    draft = Event.objects.select_for_update().filter(pk=draft_id, status='Initied',
                                                 history_status__startswith=FORM_PENDING,
                                                 event_token__isnull=True).first()
                    if draft is None:
                        return HttpResponseBadRequest('Cette demande a déjà été traitée ou a expiré.')
                    # La sélection confirmée en session est sauvegardée avant toute décision.
                    event = initialize_event(post_data, existing=draft)
                else:
                    # Compatibilité avec les sessions créées avant la mise à jour du site.
                    event = initialize_event(post_data)
                event.event_token = secrets.token_hex(32)
                event.history_status = 'Formulaire : demande confirmée'
                event.save(update_fields=['event_token', 'history_status'])
                transaction.on_commit(lambda: notify_confirmed_quote(event), robust=True)
                if AI_BOOTH_CODE in selection_codes(post_data['product']):
                    transaction.on_commit(lambda: send_mail_event(event, "demande_recue"), robust=True)
        except ValueError as error:
            return HttpResponseBadRequest(str(error))

        if getattr(settings, "NEWSLETTER_AVAILABLE", False):
            from newsletter.services import record_quote

            record_quote(
                event, request.POST.get("newsletter_opt_in") == "yes",
                request.session.pop("newsletter_click", None),
            )

        try:
            create_google_contact(event)
        except Exception:
            logger.exception("Contact Google non créé pour dossier %s", event.id)

        process_instant_quote(event, send_mail_event)
        request.session.pop('draft_event_id', None)
        request.session.pop('demande_devis_data', None)
        request.session['quote_confirmed_event_id'] = event.id
        request.session['quote_analytics_pending'] = True
        return redirect('remerciement')

    return render(request, 'app/frontend/confirmation.html')


def desabonner(request, token):
    event = Event.objects.get(event_token=token)
    event.client.autorisation_mail = False
    if event.status not in ['Refused', 'Presta FINI']:
        event.status = 'Mail_Refused'
        event.save()
    event.client.save()  # Enregistrer l'objet client
    return render(request, 'app/frontend/desabonnement.html')

@never_cache
def remerciement(request):
    quote_analytics_confirmed = request.session.pop('quote_analytics_pending', False)
    return render(request, 'app/frontend/remerciement.html', {
        'quote_analytics_confirmed': quote_analytics_confirmed,
    })

def tarifs(request):
    context = get_public_catalogue()
    context["tarifs_panneaux"] = TARIFS_PANNEAUX.items()
    return render(request, 'app/frontend/tarifs.html', context)

def brochure(request):
    context = get_public_catalogue()
    context["tarifs_panneaux"] = TARIFS_PANNEAUX.items()
    return render(request, 'app/frontend/brochure.html', context)
