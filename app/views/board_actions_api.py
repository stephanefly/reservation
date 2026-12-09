import os
from secrets import compare_digest

from django.conf import settings
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from app.models import Event
from app.views.private_api import _today_paris


PREPARATION = ("Initied", "Calculed", "Pending")
SIGNATURE = ("Sended", "Resended", "Last Chance", "First Rappel", "Last Rappel",
             "Prolongation", "Temoignage", "Phonebooth Offert", "Mail_Refused")
POST_PRESTATION = ("Presta FINI", "Post Presta", "Sent Media", "Media KO")


@never_cache
@require_GET
def board_actions(request):
    token = getattr(settings, "BOARD_ACTIONS_TOKEN", os.getenv("BOARD_ACTIONS_TOKEN", ""))
    authorization = request.headers.get("Authorization", "")
    if len(token) < 32 or not compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        return JsonResponse({"status": "error"}, status=401)

    today = _today_paris()
    unsigned = Q(signer_at__isnull=True, event_details__date_evenement__gte=today)
    preparation = unsigned & Q(status__in=PREPARATION)
    signature = unsigned & Q(status__in=SIGNATURE, client__autorisation_mail=True)
    completed = Q(status__in=POST_PRESTATION, event_details__date_evenement__lte=today)
    unpaid = completed & Q(event_post_presta__client_paid=False, event_acompte__montant_restant__gt=0)
    media = completed & Q(event_post_presta__sent=False) & ~Q(status="Sent Media")
    events = Event.objects.filter(preparation | signature | unpaid | media).values(
        "id", "status", "num_devis", "client__nom", "event_details__date_evenement",
        "event_post_presta__client_paid", "event_post_presta__sent", "event_acompte__montant_restant",
    ).order_by("id")

    actions = []
    for event in events:
        status = event["status"]
        common = {
            "event_id": event["id"], "client": event["client__nom"] or "",
            "quote_ref": str(event["num_devis"] or ""), "event_date": event["event_details__date_evenement"],
        }
        if status in PREPARATION:
            actions.append({**common, "action": "prepare_quote"})
        elif status == "Mail_Refused":
            actions.append({**common, "action": "quote_delivery"})
        elif status in SIGNATURE:
            actions.append({**common, "action": "quote_signature"})
        else:
            balance = event["event_acompte__montant_restant"]
            if event["event_post_presta__client_paid"] is False and balance and balance > 0:
                actions.append({**common, "action": "payment", "balance": balance})
            if event["event_post_presta__sent"] is False and status != "Sent Media":
                actions.append({**common, "action": "media"})
    return JsonResponse({"status": "ok", "version": 1, "actions": actions})
