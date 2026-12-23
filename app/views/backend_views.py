import logging

from django.shortcuts import render, redirect, get_object_or_404
from ..forms import ValidationForm
from ..models import Event, EventAcompte, EventTemplate, EmailTracking

from ..module.data_bdd.update_event import update_data, process_validation_event
from app.module.mail.send_mail_event import send_mail_event
from app.module.mail.delivery import InvoiceDeliveryBlocked
from django.utils.timezone import now

from ..module.mail.test_mail_devis import test_mail_devis
from ..module.devis_pdf.generate_pdf import InvoiceDataError, generate_pdf_devis, generate_pdf_facture
from django.views.decorators.http import require_http_methods
from django.http import HttpResponse, HttpResponseBadRequest
from app.module.data_bdd.panneau_xxl import TARIFS_PANNEAUX, QUANTITE_PAR_DEFAUT, quantite_panneaux, appliquer_panneaux
from django.shortcuts import render
from django.db import transaction
from django.db.models import Q
from app.module.data_bdd.catalogue_products import (
    AI_BOOTH_CODE, GENERAL_PRODUCT_CODES, PHOTO_BOOTHS, PHOTO_OPTIONS, PROMOTED_PRODUCT_CODES, XXL_CODE,
    manual_quote_line, quote_product_lines, selected_catalogue_products,
)
from quote_control.models import CatalogEntry
from quote_control.manual_quote import approve_quote, check_manual_invoice, quote_snapshot
from datetime import timedelta
from django.utils import timezone
from app.models import EmailMailboxCheck


logger = logging.getLogger(__name__)


def lst_devis(request):
    # Récupération des paramètres de filtre
    nom = request.GET.get('nom', '').strip()
    tel = request.GET.get('tel', '').strip()
    date_event = request.GET.get('date_event', '').strip()
    prix_min = request.GET.get('prix_min', '').strip()
    prix_max = request.GET.get('prix_max', '').strip()
    status = request.GET.get('status', '').strip()
    pending = request.GET.get('pending') == '1'

    # Initialisation de la requête avec les 15 derniers événements
    event_queryset = Event.objects.select_related(
        'client',
        'event_details',
        'event_product',
        'event_option',
        'event_acompte',
    ).prefetch_related('quote_product_lines').order_by('-created_at')
    all_event = event_queryset[:15]

    # Appliquer les filtres dynamiquement
    filters = Q()  # Initialisez une requête vide

    if nom:
        filters &= Q(client__nom__icontains=nom)
    if tel:
        filters &= Q(client__numero_telephone__icontains=tel)
    if date_event:
        filters &= Q(event_details__date_evenement__icontains=date_event)
    if prix_min.isdigit():
        filters &= Q(prix_proposed__gte=int(prix_min))
    if prix_max.isdigit():
        filters &= Q(prix_proposed__lte=int(prix_max))
    if status:
        filters &= Q(status=status)  # Filtre exact sur le statut
    if pending:
        filters &= Q(status='Initied', history_status__startswith='Formulaire : confirmation non terminée')

    # Appliquer les filtres si spécifiés
    if filters:
        all_event = event_queryset.filter(filters)

    # Signaux visibles dès l'ouverture, indépendants du statut commercial.
    pending_count = Event.objects.filter(status='Initied', history_status__startswith='Formulaire : confirmation non terminée').count()
    incidents_count = EmailTracking.objects.filter(
        delivery_status__in=('refused', 'error', 'unknown', 'delayed', 'bounced'),
        sent_at__gte=timezone.now() - timedelta(days=30),
    ).count()
    mailbox_check = EmailMailboxCheck.objects.filter(key='ionos').first()
    mailbox_stale = not mailbox_check or not mailbox_check.checked_at or mailbox_check.checked_at < timezone.now() - timedelta(hours=3)
    return render(request, 'app/backend/lst_devis.html', {
        'pending': pending,
        'pending_count': pending_count,
        'delivery_incidents_count': incidents_count,
        'mailbox_check': mailbox_check,
        'mailbox_stale': mailbox_stale,
        'all_event': all_event,
        'filters': {
            'nom': nom,
            'tel': tel,
            'date_event': date_event,
            'prix_min': prix_min,
            'prix_max': prix_max,
            'status': status,
        },
        'status_choices': Event.STATUS,  # Passer les choix de status au template
    })


def info_event(request, id):
    event = get_object_or_404(
        Event.objects.select_related(
            'client',
            'event_details',
            'event_product',
            'event_option',
            'event_template',
            'event_post_presta',
        ),
        id=id,
    )
    product_lines = quote_product_lines(event)
    manual = manual_quote_line(event, product_lines)
    snapshot = quote_snapshot(event, manual) if manual else None
    entries = CatalogEntry.objects.filter(code__in=PROMOTED_PRODUCT_CODES, kind="product")
    option = event.event_option
    general_products = []
    for entry in entries:
        if entry.code not in GENERAL_PRODUCT_CODES:
            continue
        selected = getattr(option, entry.code, False)
        if not (entry.active or selected):
            continue
        line = product_lines.get(entry.code)
        general_products.append({
            "code": entry.code,
            "name": line.label if line else entry.name,
            "selected": selected,
            "amount": line.amount if line else (
                getattr(option, f"prix_base_{entry.code}")() if selected else entry.price
            ),
            "discount": (line.discount if line else getattr(option, f"{entry.code}_reduc_prix", 0)) or 0,
        })
    saved_quantity = getattr(option, "panneaux_xxl", 0)
    xxl_product = next((entry for entry in entries if entry.code == XXL_CODE), None)
    panel_prices = dict(TARIFS_PANNEAUX)
    if saved_quantity:
        panel_prices[saved_quantity] = option.panneaux_forfait
    return render(request, 'app/backend/info_event.html', {
        'event': event,
        'ai_line': manual,
        'ai_approved': bool(snapshot and snapshot == manual.approved_quote),
        'ai_sent': bool(snapshot and snapshot == manual.sent_quote),
        'ai_options': [
            {
                "code": code, "label": label,
                "source": manual.photo_sources.get(code, {}).get("code"),
                "choices": {
                    **PHOTO_BOOTHS,
                    **({AI_BOOTH_CODE: manual.label}
                       if code in manual.product.photo_option_codes
                       or manual.photo_sources.get(code, {}).get("code") == AI_BOOTH_CODE else {}),
                },
            }
            for code, label in PHOTO_OPTIONS.items()
        ] if manual else [],
        'general_products': general_products,
        'show_xxl': bool(saved_quantity or (xxl_product and xxl_product.active)),
        'quantites_panneaux': panel_prices.items(),
        'panneaux_choisis': saved_quantity or QUANTITE_PAR_DEFAUT,
    })


@require_http_methods(["POST"])
def update_event(request, id):
    try:
        with transaction.atomic():
            event = get_object_or_404(Event.objects.select_for_update(), id=id)
            if request.POST.get("approve_ai_quote") == "1" and not getattr(request.user, "is_staff", False):
                return HttpResponse(status=403)
            previous_products = selected_catalogue_products(event.event_option)
            if "panneaux_form" in request.POST:
                quantite = quantite_panneaux(request.POST)
                appliquer_panneaux(event.event_option, quantite, request.POST.get("panneaux_remise"))
            update_data(event, request, previous_products)
            if request.POST.get("approve_ai_quote") == "1":
                event.refresh_from_db()
                line = manual_quote_line(event)
                if line is None or not event.event_token:
                    raise ValueError("La demande doit être confirmée avant validation du devis.")
                approve_quote(event, line)
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect('info_event', id=event.id)


# Vue qui affiche la page de confirmation
def confirmation_del_devis(request, event_id):
    event = Event.objects.get(id=event_id)
    return render(request, 'app/backend/confirmation_del_devis.html', {'event': event})


def confirmation_val_devis(request, id):
    event = get_object_or_404(Event, pk=id)
    form = ValidationForm(request.POST or None)

    if request.method == 'POST' and form.is_valid():

        all_success, failing_steps = process_validation_event(event, form)

        return render(request, 'app/backend/validation_process_event.html', {
            'failing_steps': failing_steps,  # liste de tuples
            'all_success': all_success,
            'event': event,
        })


    return render(request, 'app/backend/confirmation_val_devis.html', {
        'form': form,
        'event': event
    })


def refused_devis(request, id):
    event = get_object_or_404(Event, id=id)
    event.status = 'Refused'
    event.save()
    return redirect('info_event', id=event.id)


def del_devis(request, id):
    event = get_object_or_404(Event, id=id)
    event.delete()
    return redirect('lst_devis')


def generate_devis_pdf(request, event_id):
    event = Event.objects.get(id=event_id)
    line = manual_quote_line(event)
    if line and quote_snapshot(event, line) is None:
        return HttpResponseBadRequest("Tarif à renseigner avant de générer le devis.")
    buffer = generate_pdf_devis(event)
    buffer.seek(0)
    response = HttpResponse(buffer, content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="devis.pdf"'
    return response


def generate_facture_pdf(request, event_id):
    event = Event.objects.get(id=event_id)
    try:
        if check_manual_invoice(event):
            buffer = generate_pdf_facture(event, check_validated_total=True)
        else:
            buffer = generate_pdf_facture(event)
    except InvoiceDataError as error:
        return HttpResponseBadRequest(str(error))
    buffer.seek(0)
    response = HttpResponse(buffer, content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="facture.pdf"'
    return response


@require_http_methods(["POST"])
def envoi_mail_facture(request, event_id):
    event = get_object_or_404(Event.objects.select_related("client"), pk=event_id)
    mail = False
    error = None
    status = 200
    try:
        mail = send_mail_event(event, "facture")
    except InvoiceDeliveryBlocked as exc:
        error, status = str(exc), 409
    except InvoiceDataError as exc:
        error, status = str(exc), 400
    except Exception:
        logger.exception("Échec de l’envoi de la facture du dossier %s", event.pk)
    if not mail and error is None:
        error = "L’envoi n’a pas été confirmé. Consultez le journal des envois avant de réessayer."
        status = 502
    return render(request, "app/backend/retour_lst_devis.html", {
        "mail": mail,
        "facture_event": event,
        "invoice_error": error,
    }, status=status)


# Vue qui affiche la page de confirmation
def confirmation_envoi_mail(request, event_id):
    event = Event.objects.get(id=event_id)
    return render(request, 'app/backend/confirmation_envoi_mail.html', {'event': event})


# Vue modifiée pour l'envoi de l'email
def envoi_mail_devis(request, event_id):
    if request.method == 'POST':  # Assurez-vous que la confirmation a été faite
        event = Event.objects.get(id=event_id)
        if manual_quote_line(event):
            if not getattr(request.user, "is_staff", False):
                return HttpResponse(status=403)
            delivered = send_mail_event(event, "devis", manual=True)
            return render(request, 'app/backend/retour_lst_devis.html',
                          {'mail': delivered}, status=200 if delivered else 409)
        if send_mail_event(event,'devis'):

            # MAJ BDD
            if event.signer_at is None:
                event.status = 'Sended'
                event.save()

            return render(request, 'app/backend/retour_lst_devis.html', {'mail': True})
        else:
            return render(request, 'app/backend/retour_lst_devis.html', {'mail': False}, status=500)
    else:
        # Redirigez vers la page de confirmation si la méthode n'est pas POST
        return redirect('confirmation_envoi_mail', event_id=event_id)


def view_test_mail_devis(request, event_id):
    event = get_object_or_404(Event, pk=event_id)
    if manual_quote_line(event):
        return HttpResponseBadRequest("Utilisez les actions d’envoi et de relance du dossier Photobooth IA.")
    test_mail_devis(event)
    return redirect('info_event', id=event.id)

def rappel_devis_client(request, event_id):
    event = get_object_or_404(Event, pk=event_id)
    if not send_mail_event(event, 'rappel_devis'):
        return HttpResponseBadRequest("Le devis doit être validé et envoyé avant la relance.")
    event.status = 'First Rappel'
    event.save(update_fields=['status'])
    event.client.nb_relance_devis += 1
    event.client.save()
    return redirect('info_event', id=event.id)

def last_rappel_devis_client(request, event_id):
    event = get_object_or_404(Event, pk=event_id)
    if not send_mail_event(event, 'last_rappel_devis'):
        return HttpResponseBadRequest("Le devis doit être validé et envoyé avant la relance.")
    event.status = 'Last Rappel'
    event.save(update_fields=['status'])
    event.client.nb_relance_devis += 1
    event.client.save()
    return redirect('info_event', id=event.id)

def prolongation_devis_client(request, event_id):
    event = get_object_or_404(Event, pk=event_id)
    if not send_mail_event(event, 'prolongation_devis'):
        return HttpResponseBadRequest("Le devis doit être validé et envoyé avant la relance.")
    event.status = 'Prolongation'
    event.save(update_fields=['status'])
    event.client.nb_relance_devis += 1
    event.client.save()
    return redirect('info_event', id=event.id)

def phonebooth_offert_devis_client(request, event_id):
    event = get_object_or_404(Event, pk=event_id)
    if not send_mail_event(event, 'phonebooth_offert_devis'):
        return HttpResponseBadRequest("Validez la nouvelle offre et envoyez le devis mis à jour.")
    event.status = 'Phonebooth Offert'
    event.save(update_fields=['status'])
    event.client.nb_relance_devis += 1
    event.client.save()
    return redirect('info_event', id=event.id)

def last_chance_devis_client(request, event_id):
    event = get_object_or_404(Event, pk=event_id)
    if not send_mail_event(event, 'last_chance_devis'):
        return HttpResponseBadRequest("Validez la nouvelle offre et envoyez le devis mis à jour.")
    event.status = 'Last Chance'
    event.save(update_fields=['status'])
    event.client.nb_relance_devis += 1
    event.client.save()
    return redirect('info_event', id=event.id)


def track_devis(request, uuid):
    try:
        tracking = EmailTracking.objects.get(uuid=uuid)
        tracking.opened = True
        tracking.opened_at = now()
        tracking.save()
    except EmailTracking.DoesNotExist:
        pass

    # Retourner une image pixel transparente
    pixel = b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xFF\xFF\xFF\x21\xF9\x04\x01\x00\x00\x00\x00\x2C\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3B'
    return HttpResponse(pixel, content_type="image/gif")


