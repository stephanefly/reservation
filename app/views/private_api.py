from datetime import timedelta
from zoneinfo import ZoneInfo
from secrets import compare_digest

from django.conf import settings
from django.db.models import Sum
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from app.models import Event
from app.module.data_bdd.catalogue_products import PHOTO_OPTIONS, manual_quote_line

PARIS_TIME_ZONE = ZoneInfo("Europe/Paris")
CONFIRMED_STATUS_LIST = ["Acompte OK", "Presta FINI", "Post Presta", "Sent Media"]


def _now_paris():
    return timezone.now().astimezone(PARIS_TIME_ZONE)


def _today_paris():
    return _now_paris().date()


def _json_error(message, status=400):
    return JsonResponse(
        {
            "status": "error",
            "message": message,
        },
        status=status,
        json_dumps_params={"ensure_ascii": False},
    )


def _get_private_api_token():
    return getattr(settings, "PRIVATE_API_TOKEN", "")


def _check_private_token(request):
    expected_token = _get_private_api_token()

    if not expected_token:
        return False, _json_error(
            "PRIVATE_API_TOKEN n'est pas configuré côté serveur.",
            status=500,
        )

    received_token = request.headers.get("X-Private-Api-Token") or request.GET.get("token", "")

    if not compare_digest(received_token.encode("utf-8"), expected_token.encode("utf-8")):
        return False, _json_error("Token invalide ou manquant.", status=403)

    return True, None


def _safe_int(value):
    if value is None:
        return 0

    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _safe_text(value):
    if value is None:
        return ""

    return str(value)


def _selected_products(event_product):
    if event_product is None:
        return ""

    try:
        value = event_product.get_selected_booths()
    except Exception:
        value = ""

    return _safe_text(value)


def _selected_options(event_option):
    if event_option is None:
        return ""

    try:
        value = event_option.get_selected_options()
    except Exception:
        value = ""

    return _safe_text(value)


def _team_members(event):
    try:
        return [member.name for member in event.event_team_members.all()]
    except Exception:
        return []


def _base_event_queryset():
    return Event.objects.select_related(
        "client",
        "event_details",
        "event_product",
        "event_option",
        "event_acompte",
        "event_template",
        "event_post_presta",
    )


def _event_queryset_with_team():
    return _base_event_queryset().prefetch_related("event_team_members", "quote_product_lines__product")


def _get_limit_and_days(request):
    limit = _safe_int(request.GET.get("limit")) or 20
    days = _safe_int(request.GET.get("days")) or 90

    if limit < 1:
        limit = 20
    if limit > 100:
        limit = 100
    if days < 1:
        days = 90
    if days > 730:
        days = 730

    return limit, days


def _event_to_dict(event):
    client = event.client
    details = event.event_details
    acompte = event.event_acompte
    template = event.event_template
    post_presta = event.event_post_presta
    products = _selected_products(event.event_product)
    options = _selected_options(event.event_option)
    ai_line = manual_quote_line(event)
    if ai_line:
        products = ", ".join(filter(None, (products, ai_line.label)))
        sources = (
            f"{PHOTO_OPTIONS[code]} · Photos : {source['label']}"
            for code, source in ai_line.photo_sources.items() if code in PHOTO_OPTIONS
        )
        options = ", ".join(filter(None, (options, *sources)))

    return {
        "id": event.id,
        "num_devis": event.num_devis,
        "status": _safe_text(event.status),
        "client": _safe_text(client.nom if client else ""),
        "date_evenement": details.date_evenement.isoformat() if details and details.date_evenement else None,
        "horaire": _safe_text(details.horaire if details else ""),
        "adresse": _safe_text(details.adresse_evenement if details else ""),
        "ville": _safe_text(details.ville_evenement if details else ""),
        "code_postal": details.code_postal_evenement if details else None,
        "commentaire_interne": _safe_text(details.comment if details else ""),
        "commentaire_client": _safe_text(details.comment_client if details else ""),
        "prestations": products,
        "options": options,
        "prix_brut": _safe_int(event.prix_brut),
        "prix_proposed": event.prix_proposed if ai_line else _safe_int(event.prix_proposed),
        "prix_valided": event.prix_valided if ai_line else _safe_int(event.prix_valided),
        "acompte": _safe_int(acompte.montant_acompte if acompte else 0),
        "reste_a_payer": _safe_int(acompte.montant_restant if acompte else 0),
        "mode_paiement_acompte": _safe_text(acompte.mode_payement if acompte else ""),
        "date_paiement_acompte": acompte.date_payement.isoformat() if acompte and acompte.date_payement else None,
        "template_ok": bool(template.statut) if template else False,
        "template_directory": _safe_text(template.directory_name if template else ""),
        "post_media_sent": bool(post_presta.sent) if post_presta else False,
        "post_client_paid": bool(post_presta.client_paid) if post_presta else False,
        "post_members_paid": bool(post_presta.members_paid) if post_presta else False,
        "equipe": _team_members(event),
        "created_at": event.created_at.isoformat() if event.created_at else None,
        "signer_at": event.signer_at.isoformat() if event.signer_at else None,
    }


@require_GET
def private_api_ping(request):
    is_allowed, error_response = _check_private_token(request)
    if not is_allowed:
        return error_response

    now_paris = _now_paris()

    return JsonResponse(
        {
            "status": "ok",
            "message": "API privée active",
            "server_date": now_paris.isoformat(),
            "timezone": "Europe/Paris",
        },
        json_dumps_params={"ensure_ascii": False},
    )


@require_GET
def private_api_crm_summary(request):
    is_allowed, error_response = _check_private_token(request)
    if not is_allowed:
        return error_response

    today = _today_paris()
    month_start = today.replace(day=1)

    events = _base_event_queryset()
    confirmed_events = events.filter(status__in=CONFIRMED_STATUS_LIST)

    total_events = events.count()
    upcoming_events = events.filter(event_details__date_evenement__gte=today).count()
    upcoming_confirmed_events = confirmed_events.filter(event_details__date_evenement__gte=today).count()
    month_events = events.filter(event_details__date_evenement__gte=month_start).count()
    month_confirmed_events = confirmed_events.filter(event_details__date_evenement__gte=month_start).count()
    done_events = events.filter(status__in=["Presta FINI", "Post Presta", "Sent Media"]).count()
    pending_events = events.filter(status__in=["Initied", "Calculed", "Sended", "Pending"]).count()

    ca_total_valide = events.aggregate(total=Sum("prix_valided")).get("total") or 0
    ca_confirme = confirmed_events.aggregate(total=Sum("prix_valided")).get("total") or 0
    ca_mois = events.filter(event_details__date_evenement__gte=month_start).aggregate(total=Sum("prix_valided")).get("total") or 0
    ca_mois_confirme = confirmed_events.filter(event_details__date_evenement__gte=month_start).aggregate(total=Sum("prix_valided")).get("total") or 0
    reste_total = confirmed_events.aggregate(total=Sum("event_acompte__montant_restant")).get("total") or 0
    impayes_count = confirmed_events.filter(event_acompte__montant_restant__gt=0).count()

    media_non_envoyes = confirmed_events.filter(
        status__in=["Presta FINI", "Post Presta"],
        event_post_presta__sent=False,
    ).count()

    return JsonResponse(
        {
            "status": "ok",
            "date_reference": today.isoformat(),
            "timezone": "Europe/Paris",
            "total_events": total_events,
            "events_a_venir": upcoming_events,
            "events_confirmes_a_venir": upcoming_confirmed_events,
            "events_ce_mois_et_apres": month_events,
            "events_confirmes_ce_mois_et_apres": month_confirmed_events,
            "events_termines": done_events,
            "events_en_attente": pending_events,
            "ca_total_valide": ca_total_valide,
            "ca_total_confirme": ca_confirme,
            "ca_mois_et_apres": ca_mois,
            "ca_mois_confirme_et_apres": ca_mois_confirme,
            "reste_a_payer_total_confirme": reste_total,
            "impayes_confirmes_count": impayes_count,
            "media_non_envoyes_count": media_non_envoyes,
        },
        json_dumps_params={"ensure_ascii": False},
    )


@require_GET
def private_api_upcoming_events(request):
    is_allowed, error_response = _check_private_token(request)
    if not is_allowed:
        return error_response

    today = _today_paris()
    limit, days = _get_limit_and_days(request)
    date_max = today + timedelta(days=days)

    events = (
        _event_queryset_with_team()
        .filter(
            event_details__date_evenement__gte=today,
            event_details__date_evenement__lte=date_max,
        )
        .order_by("event_details__date_evenement", "event_details__horaire")[:limit]
    )

    event_list = [_event_to_dict(event) for event in events]

    return JsonResponse(
        {
            "status": "ok",
            "date_reference": today.isoformat(),
            "timezone": "Europe/Paris",
            "days": days,
            "limit": limit,
            "count": len(event_list),
            "events": event_list,
        },
        json_dumps_params={"ensure_ascii": False},
    )


@require_GET
def private_api_confirmed_events(request):
    is_allowed, error_response = _check_private_token(request)
    if not is_allowed:
        return error_response

    today = _today_paris()
    limit, days = _get_limit_and_days(request)
    date_max = today + timedelta(days=days)

    events = (
        _event_queryset_with_team()
        .filter(
            status__in=CONFIRMED_STATUS_LIST,
            event_details__date_evenement__gte=today,
            event_details__date_evenement__lte=date_max,
        )
        .order_by("event_details__date_evenement", "event_details__horaire")[:limit]
    )

    event_list = [_event_to_dict(event) for event in events]

    return JsonResponse(
        {
            "status": "ok",
            "date_reference": today.isoformat(),
            "timezone": "Europe/Paris",
            "statuses": CONFIRMED_STATUS_LIST,
            "days": days,
            "limit": limit,
            "count": len(event_list),
            "events": event_list,
        },
        json_dumps_params={"ensure_ascii": False},
    )


@require_GET
def private_api_event_detail(request, event_id):
    is_allowed, error_response = _check_private_token(request)
    if not is_allowed:
        return error_response

    try:
        event = _event_queryset_with_team().get(id=event_id)
    except Event.DoesNotExist:
        return _json_error("Événement introuvable.", status=404)

    from app.views.private_api_data import event_data

    event_dict = _event_to_dict(event)
    event_dict["details_complets"] = event_data(event)

    response = JsonResponse(
        {
            "status": "ok",
            "event": event_dict,
        },
        json_dumps_params={"ensure_ascii": False},
    )
    response["Cache-Control"] = "no-store"
    return response

