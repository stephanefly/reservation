import os
import sys


# Chemin absolu du répertoire parent de 'myselfiebooth'
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(os.path.dirname(current_dir))
sys.path.append(parent_dir)

# Maintenant, vous pouvez importer 'myselfiebooth'

# Configurer Django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'myselfiebooth.settings')
import django

django.setup()

# Lecture seule de la boîte ; une panne IMAP ne bloque pas les autres tâches.
from django.core.management import call_command
import logging
try:
    call_command('sync_email_bounces')
except Exception:
    logging.getLogger(__name__).warning('Contrôle des retours mail indisponible : consulter la configuration IMAP et les migrations.')

# Pré-demandes non confirmées depuis une heure : alerte distincte des relances clients.
try:
    call_command('notify_pending_quotes')
except Exception:
    logging.getLogger(__name__).exception('Contrôle des formulaires abandonnés indisponible.')

from app.models import Event
from app.module.cloud.send_media import send_media_logic
from django.db import transaction

events = Event.objects.filter(status='Pending')

for event in events:
    print(f"\n==============================")
    print(f"[EVENT] {event.pk}")
    print("[STATUS] Starting send_media_logic...")

    try:
        if send_media_logic(event.pk):
            print("[RESULT] Sent Media OK")
        else:
            print("[RESULT] Dossier sorti de la file d’envoi")

    except Exception as e:
        with transaction.atomic():
            pending = Event.objects.select_for_update().filter(pk=event.pk, status="Pending").first()
            if pending is not None:
                pending.status = "Media KO"
                pending.save(update_fields=["status"])
                print("[RESULT] Media KO")
        print(f"[ERROR] {str(e)}")
