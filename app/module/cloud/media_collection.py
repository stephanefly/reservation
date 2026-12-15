"""Détection des médias livrables dans le dossier pCloud de la prestation."""

import logging
from pathlib import PurePosixPath

import requests
from django.conf import settings

from app.models import Event, EventPostPrestation


logger = logging.getLogger(__name__)

PHOTO_EXTENSIONS = {'.jpg', '.jpeg', '.png'}
VIDEO_EXTENSIONS = {'.mp4', '.mov', '.m4v', '.avi', '.webm'}
AUDIO_EXTENSIONS = {'.mp3', '.wav', '.m4a', '.ogg', '.aac'}
MEDIA_EXTENSIONS = PHOTO_EXTENSIONS | VIDEO_EXTENSIONS | AUDIO_EXTENSIONS


def list_pcloud_folder(folder_id, recursive=False):
    params = {'access_token': settings.ACCESS_TOKEN, 'folderid': folder_id}
    if recursive:
        params['recursive'] = 1

    try:
        response = requests.get(f'{settings.API_PCLOUD_URL}/listfolder', params=params, timeout=15)
        response.raise_for_status()
        data = response.json()
        if data['result'] != 0:
            raise ValueError(f"Code pCloud {data['result']}.")
        metadata = data['metadata']
        if not isinstance(metadata['contents'], list):
            raise ValueError('Contenu pCloud invalide.')
    except (requests.RequestException, ValueError, KeyError, TypeError):
        # L'URL d'une exception requests peut contenir le jeton.
        raise RuntimeError(f'Lecture du dossier pCloud {folder_id} impossible.') from None
    return metadata


def required_media_folders(event):
    product = event.event_product
    post = event.event_post_presta
    option = event.event_option
    folders = {}
    if product and (product.photobooth or product.miroirbooth):
        folders['Prints'] = PHOTO_EXTENSIONS
    if product and (product.airbooth or (product.videobooth and not post.link_video_360)):
        folders['360'] = VIDEO_EXTENSIONS
    if product and product.voguebooth:
        folders['VOGUE'] = PHOTO_EXTENSIONS | VIDEO_EXTENSIONS
    if product and product.ipadbooth:
        folders['IPADBOOTH'] = PHOTO_EXTENSIONS | VIDEO_EXTENSIONS
    if option and option.Phonebooth and not post.link_guestbook:
        folders['AUDIO PHONEBOOTH'] = AUDIO_EXTENSIONS
    return folders


def contains_media(contents, extensions, recursive=True):
    for entry in contents:
        name = entry['name']
        if name.startswith(('.', '_')) or name.casefold() in {'thumb', 'thumbs', 'thumbnails', 'rush', 'rushs', 'rushes'}:
            continue
        if entry['isfolder']:
            if recursive and contains_media(entry.get('contents', []), extensions):
                return True
        elif entry.get('size', 0) > 0 and PurePosixPath(name).suffix.lower() in extensions:
            return True
    return False


def media_ready(event, folder):
    if not folder:
        return False

    post = event.event_post_presta
    if event.event_option and event.event_option.VideoLivreOr and not post.link_guestbook:
        return False

    contents = folder['contents']
    required = required_media_folders(event)
    if not required:
        return bool(post.link_video_360 or post.link_guestbook or contains_media(contents, MEDIA_EXTENSIONS))

    folders = {entry['name']: entry for entry in contents if entry['isfolder']}
    return all(
        name in folders and contains_media(folders[name].get('contents', []), extensions, recursive=name != 'Prints')
        for name, extensions in required.items()
    )


def sync_media_collection():
    events = list(Event.objects.filter(
        signer_at__isnull=False,
        status__in=('Post Presta', 'Media KO'),
        event_post_presta__sent=False,
    ).select_related('event_post_presta', 'event_template', 'event_product', 'event_option'))
    if not events:
        return

    root = list_pcloud_folder(settings.ROOT_FOLDER_ID)
    folders = {entry['name']: entry['folderid'] for entry in root['contents'] if entry['isfolder']}
    for event in events:
        name = event.event_template.directory_name if event.event_template else None
        try:
            folder = list_pcloud_folder(folders[name], recursive=True) if name in folders else None
            ready = media_ready(event, folder)
        except RuntimeError as exc:
            logger.warning('Détection des médias de la prestation %s impossible. %s', event.pk, exc)
            continue
        if ready != event.event_post_presta.collected:
            EventPostPrestation.objects.filter(pk=event.event_post_presta_id, sent=False).update(collected=ready)
