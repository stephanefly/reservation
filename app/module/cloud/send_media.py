from django.conf import settings
from django.shortcuts import get_object_or_404, redirect

from app.models import Event
from app.module.cloud.create_timelaps import get_pcloud_print_folder, create_timelaps
from app.module.cloud.get_pcloud_data import find_pcloud_empty_folder, get_pcloud_link_event_folder
from app.module.cloud.media_collection import list_pcloud_folder, media_ready, required_media_folders
from app.module.mail.send_mail_event import send_mail_event

def send_media_logic(event_id):

    event = get_object_or_404(Event, pk=event_id)

    post = event.event_post_presta
    if post is None or not event.event_template or not event.event_template.directory_name:
        raise ValueError('Dossier pCloud ou suivi post-prestation manquant.')
    root = list_pcloud_folder(settings.ROOT_FOLDER_ID)
    folder_id = next((
        entry['folderid'] for entry in root['contents']
        if entry['isfolder'] and entry['name'] == event.event_template.directory_name
    ), None)
    folder_data = list_pcloud_folder(folder_id, recursive=True) if folder_id is not None else None
    ready = media_ready(event, folder_data)
    if post.collected != ready:
        post.collected = ready
        post.save(update_fields=['collected'])
    if not ready:
        raise ValueError('Les médias attendus ne sont pas tous disponibles dans pCloud.')

    if "Prints" in required_media_folders(event):
        print_folder_data = get_pcloud_print_folder(folder_data)
        create_timelaps(event, folder_data, print_folder_data)

    if not event.event_post_presta.link_media_shared:
        event.event_post_presta.link_media_shared = get_pcloud_link_event_folder(folder_data)
        event.event_post_presta.save(update_fields=["link_media_shared"])

    send_mail_event(event, 'send_media')

    find_pcloud_empty_folder(folder_data)
    event.status = 'Sent Media'
    event.save(update_fields=["status", "history_status"])
