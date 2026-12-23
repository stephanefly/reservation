"""Validation commerciale du devis avant sa transmission au client."""
from app.module.data_bdd.catalogue_products import manual_quote_line
from app.module.devis_pdf.make_table import make_tableau


QUOTE_MAILS = {
    "devis", "rappel_devis", "last_rappel_devis", "prolongation_devis",
    "temoingnage_client_devis", "phonebooth_offert_devis", "last_chance_devis",
}
OFFER_MAILS = {"phonebooth_offert_devis", "last_chance_devis"}


def quote_snapshot(event, line):
    if line.amount is None or event.prix_proposed is None:
        return None
    table, gross, _ = make_tableau(event)
    if gross - (event.reduc_all or 0) != event.prix_proposed or event.prix_proposed < 0:
        return None
    return {
        "table": table,
        "total": event.prix_proposed,
        "company": bool(event.client.raison_sociale),
        "client": event.client.nom,
        "email": event.client.mail,
        "telephone": event.client.numero_telephone,
        "discount": event.reduc_all or 0,
        "duration": event.event_option.duree,
        "schedule": str(event.event_details.horaire or ""),
        "photo_sources": line.photo_sources,
    }


def approve_quote(event, line):
    snapshot = quote_snapshot(event, line)
    if snapshot is None:
        raise ValueError("Renseignez le tarif et vérifiez le total du devis avant validation.")
    if line.approved_quote != snapshot:
        line.approved_quote = snapshot
        line.sent_quote = None
        line.save(update_fields=["approved_quote", "sent_quote"])


def may_send_quote(event, line, mail_type, *, manual=False):
    if mail_type in OFFER_MAILS:
        return False
    snapshot = quote_snapshot(event, line)
    if snapshot is None or snapshot != line.approved_quote:
        return False
    if mail_type == "devis":
        return manual and line.sent_quote != snapshot
    return line.sent_quote == snapshot


def may_confirm_booking(event):
    line = manual_quote_line(event)
    if not line:
        return True
    return may_send_quote(event, line, "rappel_devis")


def check_manual_invoice(event):
    line = manual_quote_line(event)
    if not line:
        return False
    _, gross, _ = make_tableau(event)
    if (line.amount is None or event.signer_at is None or event.prix_valided is None
            or gross - (event.reduc_all or 0) != event.prix_valided):
        from app.module.devis_pdf.generate_pdf import InvoiceDataError

        raise InvoiceDataError("Vérifiez le montant et la confirmation de la réservation Photobooth IA.")
    return True
