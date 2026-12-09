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

from app.module.cloud.media_collection import sync_media_collection

try:
    sync_media_collection()
except Exception:
    logging.getLogger(__name__).exception("Vérification pCloud des médias indisponible.")

from app.models import Event
from app.module.cloud.send_media import send_media_logic

events = Event.objects.filter(status='Pending')

for event in events:
    print(f"\n==============================")
    print(f"[TEMPLATE] {event.event_template.directory_name}")
    print(f"[STATUS] Starting send_media_logic...")

    try:
        send_media_logic(event.id)
        event.status = "Sent Media"
        event.save(update_fields=["status"])
        print(f"[RESULT] Sent Media OK")

    except Exception as e:
        event.status = "Media KO"
        event.save(update_fields=["status"])
        print(f"[RESULT] Media KO")
        print(f"[ERROR] {str(e)}")
