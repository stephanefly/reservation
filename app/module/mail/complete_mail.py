from datetime import datetime, timedelta

from django.apps import apps


def complete_mail(event, soup, mail_type, tracking=None):
    # Complétion des champs communs
    soup.find('b', class_='client_nom').string = str(event.client.nom)
    try:
        soup.find('a', class_='date_event').string = str(event.event_details.date_evenement.strftime('%d/%m/%Y'))
    except AttributeError:
        pass

    if 'devis' in mail_type:
        _handle_reduc(event, soup, mail_type)
        _handle_date_butoire(event, soup, mail_type)
        _handle_acompte(event, soup)
        _handle_tracer(event, soup, tracking=tracking)

    elif mail_type == 'send_media':
        _handle_send_media(event, soup)

    elif mail_type == 'relance_espace_client':
        _handle_relance_espace_client(event, soup)

    elif mail_type == 'facture':
        soup.find('b', class_='numero_facture').string = f'F{event.num_devis}'

    _handle_unsubscribe(event, soup)

    return soup


def _handle_acompte(event, soup):

    if event.client.raison_sociale:
        balise_acompte = soup.find('div', class_='acompte_particulier')
        balise_acompte.extract()
    else:
        from app.module.devis_pdf.make_table import make_tableau
        balise_acompte = soup.find('div', class_='acompte_entreprise')
        balise_acompte.extract()
        _, _, acompte = make_tableau(event)
        soup.find('b', class_='acompte').string = f"{acompte} €"


def _handle_date_butoire(event, soup, mail_type):
    # Ajouter X jours à la date butoir
    if mail_type == 'devis':
        jours_restant = 8
    if mail_type == 'rappel_devis':
        jours_restant = 6
    if mail_type == 'last_rappel_devis':
        jours_restant = 3
    if mail_type == 'prolongation_devis':
        jours_restant = 5
    if mail_type == 'phonebooth_offert_devis':
        jours_restant = 5
    if mail_type == 'last_chance_devis':
        jours_restant = 5

    date_j_plus_10 = datetime.now() + timedelta(days=jours_restant)
    soup.find('b', class_='date_butoire').string = date_j_plus_10.strftime('%d/%m/%Y')


def _handle_reduc(event, soup, mail_type):

    # Gestion des réductions
    if mail_type == 'phonebooth_offert_devis':
        event.event_option.Phonebooth = True
        event.event_option.Phonebooth_reduc_prix = 50
        event.event_option.save()

    if mail_type == 'last_chance_devis':
        event.reduc_all = event.reduc_all+50
        event.prix_proposed = event.prix_proposed-50
        event.save()
    reduction = event.reduc_product + event.reduc_all + event.event_option.total_reduction()

    if reduction > 0:
        soup.find('a', class_='txt_reduc').string = " et bénéficier de la réduction de "
        soup.find('a', class_='reduc_all').string = f"{reduction}€"
    else:
        soup.find('a', class_='txt_reduc').string = ""
        soup.find('a', class_='reduc_all').string = ""

    if mail_type == 'relance_devis' or mail_type == 'last_chance_devis':
        soup.find('a', class_='reduc_all_title').string = f"-{reduction}€"


def _handle_send_media(event, soup):
    soup.find('b', class_='client_nom').string = str(event.client.nom)
    a_tag = soup.find('a', class_='cta-button btn-download')
    a_tag['href'] = str(event.event_post_presta.link_media_shared)
    video_tag = soup.find('a', class_='btn-video-360')
    if video_tag:
        link = getattr(event.event_post_presta, 'link_video_360', None)
        if link:
            video_tag['href'] = link
        else:
            video_tag.decompose()
    guestbook_tag = soup.find('a', class_='btn-guestbook')
    if guestbook_tag:
        link = getattr(event.event_post_presta, 'link_guestbook', None)
        if link:
            guestbook_tag['href'] = link
        else:
            guestbook_tag.decompose()

def _handle_relance_espace_client(event, soup):
    """Vérifie les éléments manquants dans l'espace client pour relance."""
    manquants = []

    # Vérifications
    if not event.event_details.horaire:
        manquants.append("🕒 Horaire de début de prestation")
    if not event.event_template.text_template:
        manquants.append("✍️ Texte personnalisé")
    if event.event_option.MurFloral and not event.event_option.mur_floral_style:
        manquants.append("🌸 Mur Floral")
    if event.event_product.need_design() and not event.event_template.url_modele:
        manquants.append("📸🎨 Modèle de design")
    if event.event_product.need_music() and not event.event_template.url_music_360:
        manquants.append("🎵 Musique pour le 360 Booth")

    # Si des infos sont manquantes, on peut préparer un message ou injecter dans le HTML
    # Injection dans la balise <ul> avec id
    ul_tag = soup.find("ul", id="elements-a-renseigner")
    if ul_tag:
        ul_tag.clear()  # au cas où il y aurait déjà du contenu
        for item in manquants:
            li_tag = soup.new_tag("li")
            li_tag.string = item
            ul_tag.append(li_tag)

    return soup


def _handle_unsubscribe(event, soup):
    event_token = event.event_token
    unsubscribe_url = f"https://reservation.myselfiebooth-paris.fr/desabonner/{event_token}"
    soup.find('a', class_='mail_desabonnement')['href'] = unsubscribe_url
    soup.find('a', class_='mail_client').string = str(event.client.mail)


def _handle_tracer(event, soup, tracking=None):
    EmailTracking = apps.get_model("app", "EmailTracking")
    # Enregistrer le tracking en base de données
    email_traced = tracking or EmailTracking.objects.create(
        event_traced=event.id,
        status_devis=event.status,
    )
    if email_traced.event_traced != event.id:
        raise ValueError("Le suivi ne correspond pas au dossier.")
    email_traced.opening_tracked = True
    email_traced.save(update_fields=["opening_tracked"])

    tracer_link = f"https://reservation.myselfiebooth-paris.fr/track_devis/{email_traced.uuid}"

    # Trouver l'élément avec la classe `traceur_devis`
    soup.find('img', class_='traceur_devis')['src'] = tracer_link

