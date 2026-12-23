"""Alertes internes CRM. Aucune relance automatique n'est envoyée au client."""
import logging
import smtplib
from datetime import date
from email.message import EmailMessage

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.template.loader import render_to_string
from django.utils import timezone

from app.module.data_bdd.catalogue_products import manual_quote_line, quote_product_lines

logger = logging.getLogger(__name__)


def send_admin_alert(subject, body, *, recipient=None, html_body=None):
    """Alerter le responsable sans déclencher le moteur d'envoi client.

    La remise finale à la boîte du responsable reste à surveiller : IONOS
    n'accuse réception que de la soumission SMTP.
    """
    sender = str(getattr(settings, "MAIL_MYSELFIEBOOTH", "") or "").strip()
    recipient = str(recipient or getattr(settings, "CRM_ALERT_EMAIL", "") or
                    getattr(settings, "MAIL_ADMIN_CC", "") or "").strip()
    try:
        if not sender or not recipient or not recipient.isascii():
            raise ValidationError("Configuration d'alerte absente ou invalide.")
        validate_email(sender)
        validate_email(recipient)
        message = EmailMessage()
        message["From"] = sender
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        if html_body is not None:
            message.add_alternative(html_body, subtype="html")
        with smtplib.SMTP_SSL("smtp.ionos.fr", 465, timeout=20) as server:
            server.login(sender, settings.MP)
            refused = server.sendmail(sender, [recipient], message.as_string())
            if refused:
                logger.error("Alerte CRM refusée par le serveur SMTP.")
                return False
        return True
    except (ValidationError, OSError, smtplib.SMTPException, Exception):
        # Ne jamais faire échouer la demande client pour une alerte interne.
        logger.exception("Alerte CRM indisponible : consulter le tableau de suivi.")
        return False


def notify_confirmed_quote(event):
    """Signaler à l'équipe l'envoi définitif d'une demande web."""
    client = event.client
    details = event.event_details
    event_date = date.fromisoformat(str(details.date_evenement))
    days_until_event = (event_date - timezone.localdate()).days
    if days_until_event > 0:
        timing = f"J−{days_until_event}"
    elif days_until_event < 0:
        timing = f"J+{-days_until_event}"
    else:
        timing = "Aujourd’hui"

    identifier = event.num_devis or f"#{event.pk}"
    client_type = "Professionnel" if client.raison_sociale else "Particulier"
    url = f"https://reservation.myselfiebooth-paris.fr/backend/info-event/{event.pk}/"
    days_label = f"{event_date:%d/%m/%Y} · {timing}"
    city = " ".join(
        part for part in (
            str(details.code_postal_evenement).zfill(5) if details.code_postal_evenement else "",
            details.ville_evenement,
        ) if part
    )
    address = ", ".join(part for part in (details.adresse_evenement, city) if part)

    products = [
        label for field, label in (
            ("photobooth", "Photobooth"),
            ("miroirbooth", "Miroirbooth"),
            ("videobooth", "360 Booth"),
            ("voguebooth", "Vogue Booth"),
            ("ipadbooth", "iPad Booth"),
            ("airbooth", "AirBooth"),
        ) if getattr(event.event_product, field, False)
    ]
    catalogue_lines = quote_product_lines(event)
    for line in catalogue_lines.values():
        products.append(f"{line.label} × {line.quantity}" if line.quantity > 1 else line.label)
    manual = manual_quote_line(event, catalogue_lines)
    if manual and manual.amount is None:
        products.append("Tarif à renseigner")

    option = event.event_option
    options = option.get_selected_options(excluded_codes=catalogue_lines) if option else ""
    client_rows = [
        ("Client", client.nom),
        ("E-mail", client.mail),
        ("Téléphone", client.numero_telephone or "Non renseigné"),
    ]
    event_rows = [
        ("Date", days_label),
        ("Lieu", address or "Non renseigné"),
    ]
    if details.horaire:
        event_rows.append(("Horaire", details.horaire))
    if option and option.duree:
        event_rows.append(("Durée", f"{option.duree} h"))

    sections = [
        ("Client", client_rows),
        ("Événement", event_rows),
        ("Sélection", [
            ("Produits", ", ".join(products) or "Aucun produit sélectionné"),
            ("Options", options or "Aucune option sélectionnée"),
        ]),
    ]
    body = [f"Nouvelle demande de devis · {identifier}", f"Type de client : {client_type}"]
    for title, rows in sections:
        body.extend(("", title, *(f"{label} : {value}" for label, value in rows)))
    body.extend(("", f"Ouvrir le dossier : {url}"))

    html_body = render_to_string("app/mail/confirmed_quote_alert.html", {
        "identifier": identifier,
        "client_type": client_type,
        "timing": timing,
        "sections": sections,
        "url": url,
    })
    return send_admin_alert(
        f"[MySelfieBooth] Nouvelle demande de devis · {identifier} · {client_type} · {timing}",
        "\n".join(body),
        recipient="contact@myselfiebooth-paris.fr",
        html_body=html_body,
    )


def notify_failed_delivery(tracking_id):
    """Notification ponctuelle après un nouveau refus ou retour de livraison."""
    from app.models import EmailTracking, Event

    delivery = EmailTracking.objects.filter(pk=tracking_id).first()
    if delivery is None or delivery.delivery_status not in (
            "bounced", "refused", "error", "unknown", "delayed"):
        return False
    event = Event.objects.select_related("client").filter(pk=delivery.event_traced).first()
    dossier = str(delivery.event_traced or "indéfini")
    client = event.client.nom if event else "Client inconnu"
    url = f"https://reservation.myselfiebooth-paris.fr/backend/info-event/{dossier}/"
    body = (
        f"Incident de livraison MySelfieBooth\n\n"
        f"Dossier : #{dossier}\nClient : {client}\n"
        f"Destinataire : {delivery.recipient}\n"
        f"Type de mail : {delivery.mail_type}\n"
        f"État technique : {delivery.get_delivery_status_display()}\n"
        f"Code SMTP : {delivery.smtp_code or 'non communiqué'}\n"
        f"Diagnostic : {delivery.diagnostic}\n\n"
        f"Vérifier le dossier : {url}\n"
        "Ne pas renvoyer automatiquement : contacter le client par un autre canal."
    )
    return send_admin_alert(f"[ALERTE CRM] Mail non livré - dossier #{dossier}", body)
