import json
from collections import Counter
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.storage import staticfiles_storage
from django.http import FileResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from app.models import Event, TeamMember
from app.module.team.planning_schedule import get_team_planning_values

from .delivery import deliver, endpoint_hash, subscription_keys, vapid_public_key
from .models import PushDevice

PLANNING_URL = "/team/planning/"
EMAIL_INSTRUCTIONS = (
    "Demandez à l’administrateur de vérifier que votre compte CRM et votre fiche équipe "
    "ont la même adresse e-mail et qu’elle est unique."
)


def planning_manifest(request):
    return JsonResponse({
        "id": PLANNING_URL,
        "name": "Planning MySelfieBooth",
        "short_name": "Planning MSB",
        "lang": "fr",
        "start_url": PLANNING_URL,
        "scope": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#0b3b82",
        "icons": [
            {
                "src": staticfiles_storage.url(f"img/planning-{size}.png"),
                "sizes": f"{size}x{size}",
                "type": "image/png",
            }
            for size in (192, 512)
        ],
    }, content_type="application/manifest+json")


@never_cache
def planning_worker(request):
    path = Path(__file__).parent / "assets" / "planning-sw.js"
    return FileResponse(path.open("rb"), content_type="text/javascript")


def error(message, status):
    return JsonResponse({"message": message}, status=status)


def is_team_user(user):
    return user.is_authenticated and user.is_active and user.groups.filter(name="team").exists()


def active_team_accounts():
    return get_user_model().objects.filter(is_active=True, groups__name="team").exclude(email="")


def member_is_linked(user):
    return (
        bool(user.email)
        and TeamMember.objects.filter(email__iexact=user.email).count() == 1
        and active_team_accounts().filter(email__iexact=user.email).count() == 1
    )


@never_cache
@require_GET
def configuration(request):
    if not is_team_user(request.user):
        return error("Connectez-vous à l’espace équipe.", 403)
    public_key = vapid_public_key()
    if not public_key:
        return error("L’envoi de notifications est momentanément indisponible.", 503)
    return JsonResponse({"publicKey": public_key, "linked": member_is_linked(request.user)})


@never_cache
@require_POST
def device(request):
    user = request.user
    if not is_team_user(user):
        return error("Connectez-vous à l’espace équipe.", 403)
    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeError):
        return error("Abonnement invalide.", 400)
    if not isinstance(payload, dict):
        return error("Abonnement invalide.", 400)
    endpoint = payload.get("endpoint")
    digest = endpoint_hash(endpoint)
    if digest is None:
        return error("Ce navigateur utilise un service de notifications non pris en charge.", 400)
    action = payload.get("action")
    owned = PushDevice.objects.filter(endpoint_hash=digest, user=user)
    if action == "status":
        return JsonResponse({"active": owned.exists()})
    if action == "disable":
        owned.delete()
        return JsonResponse({"message": "Notifications désactivées sur cet appareil."})
    if action not in ("activate", "test"):
        return error("Action inconnue.", 400)
    if not member_is_linked(user):
        return error(EMAIL_INSTRUCTIONS, 409)
    if not vapid_public_key():
        return error("L’envoi de notifications est momentanément indisponible.", 503)
    if action == "test":
        if not owned.exists():
            return error("Activez d’abord les notifications sur cet appareil.", 409)
        result = deliver(owned, {
            "title": "MySelfieBooth · Notification test",
            "body": "Votre appareil reçoit les notifications du planning.",
            "url": PLANNING_URL,
            "tag": "planning-test",
        })
        if result["expired"]:
            return error("Abonnement expiré. Réactivez les notifications.", 410)
        if not result["accepted"]:
            return error("Le service de notifications n’a pas accepté le test. Réessayez.", 502)
        return JsonResponse({"message": "Test envoyé à cet appareil."})

    keys = subscription_keys(payload.get("keys"))
    if keys is None:
        return error("Abonnement invalide.", 400)
    subscription, created = PushDevice.objects.get_or_create(
        endpoint_hash=digest, defaults={"user": user, "endpoint": endpoint, **keys},
    )
    if subscription.user_id != user.pk:
        return error("Cet appareil est déjà associé à un autre compte CRM.", 409)
    if not created:
        owned.update(**keys)
    return JsonResponse({"message": "Notifications activées sur cet appareil."})


def email_counts(emails):
    return Counter(email.lower() for email in emails if email)


def assigned_accounts(event):
    assigned = email_counts(event.event_team_members.values_list("email", flat=True))
    all_members = email_counts(TeamMember.objects.values_list("email", flat=True))
    accounts = list(active_team_accounts().values_list("pk", "email"))
    all_accounts = email_counts(email for _, email in accounts)
    return [
        user_id for user_id, email in accounts
        if assigned[email.lower()] and all_members[email.lower()] == all_accounts[email.lower()] == 1
    ]


@never_cache
@require_POST
def send_event(request, event_id):
    if not request.user.is_authenticated or not request.user.is_active or not request.user.is_staff:
        return error("Seul un administrateur peut notifier l’équipe.", 403)
    today = timezone.localdate(timezone=ZoneInfo("Europe/Paris"))
    event = Event.objects.select_related("event_details", "event_option", "event_product").filter(
        pk=event_id, signer_at__isnull=False,
        event_details__date_evenement__range=(today, today + timedelta(days=30)),
    ).exclude(status__in=("Refused", "Mail_Refused", "Presta FINI", "Post Presta", "Sent Media")).first()
    if event is None:
        return error("Cette prestation ne figure pas parmi les événements signés à venir.", 404)
    if not vapid_public_key():
        return error("L’envoi de notifications est momentanément indisponible.", 503)
    users = assigned_accounts(event)
    devices = list(PushDevice.objects.filter(user_id__in=users))
    if not devices:
        return error("Aucun membre affecté n’a activé les notifications sur un appareil.", 409)

    arrival, _ = get_team_planning_values(event)
    date = event.event_details.date_evenement.strftime("%d/%m/%Y")
    body = f"Prestation du {date}."
    if arrival:
        body += f" Début équipe à {arrival}."
    result = deliver(devices, {
        "title": "MySelfieBooth · Prestation",
        "body": body,
        "url": f"{PLANNING_URL}#event-{event.pk}",
        "tag": f"planning-event-{event.pk}",
    })
    accepted, expired, failed = result["accepted"], result["expired"], result["failed"]
    message = (
        f"Push transmis au service de notification pour {accepted} appareil(s). "
        f"{expired} abonnement(s) expiré(s), {failed} échec(s)."
    )
    return JsonResponse({"message": message, **result}, status=200 if accepted else 502)
