"""Régression : ne plus perdre les demandes à l'étape de confirmation."""
import io
import importlib
from datetime import datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch

from django.core.management import call_command
from django.test import RequestFactory, TestCase
from django.utils import timezone

from app.models import Event
from newsletter.models import Consent
from quote_control.models import AutoQuoteLog, CatalogEntry
from app.views.frontend_views import FORM_PENDING, confirmation, demande_devis

frontend_module = importlib.import_module('app.views.frontend_views')


class BlackFridayBannerTests(TestCase):
    def test_black_friday_banner_is_never_displayed(self):
        for instant in [
            datetime(2026, 11, 25, 12, 0),
            datetime(2026, 11, 30, 22, 59),
            datetime(2026, 12, 1, 8, 0),
        ]:
            with self.subTest(instant=instant), patch.object(
                frontend_module.timezone, 'now',
                return_value=instant.replace(tzinfo=datetime_timezone.utc),
            ):
                request = RequestFactory().get('/')
                request.session = {}
                response = demande_devis(request)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                self.assertNotIn('id="black-friday-title"', html)
                self.assertNotIn('Black Friday · jusqu’au 30 novembre', html)
                self.assertIn('Composez votre animation événementielle', html)
                self.assertIn('id="monFormulaire"', html)


def payload():
    return {
        "nom": "Essai", "prenom": "Camille",
        "mail": "client@example.invalid", "numero_telephone": "0612345678",
        "date_evenement": str(timezone.localdate() + timedelta(days=60)),
        "adresse_evenement": "1 rue du Test", "ville_evenement": "Paris",
        "code_postal_evenement": "75001", "client_how_find": "INSTAGRAM",
        "selectedImages": "Photobooth", "selectedOption": "",
        "magnets_range": "0", "PorteCles_range": "0",
        "MagnetsSimple_range": "0", "livraison": "1",
        "heure_range": "5",
    }


class QuoteCaptureTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.session = {}

    def first_step(self, data=None):
        request = self.factory.post("/", data or payload())
        request.session = self.session
        return demande_devis(request)

    def final_step(self, data=None):
        request = self.factory.post("/confirmation/", data or {})
        request.session = self.session
        with patch.object(frontend_module, "create_google_contact"), \
             patch.object(frontend_module, "process_instant_quote", return_value=False):
            return confirmation(request)

    def test_website_source_prefills_quote_form(self):
        for url, headers in (
            ("/?source=site-internet", {}),
            ("/", {"HTTP_REFERER": "https://myselfiebooth-paris.fr/"}),
            ("/", {"HTTP_REFERER": "https://www.myselfiebooth-paris.fr/photobooth-ia/"}),
        ):
            with self.subTest(url=url, headers=headers):
                request = self.factory.get(url, **headers)
                request.session = {}
                response = demande_devis(request)
                self.assertContains(response, 'value="SITE INTERNET" selected')

    def test_direct_or_external_source_has_no_default_instagram(self):
        for headers in ({}, {"HTTP_REFERER": "https://myselfiebooth-paris.fr.example.com/"}):
            with self.subTest(headers=headers):
                request = self.factory.get("/", **headers)
                request.session = {}
                response = demande_devis(request)
                self.assertContains(response, 'value="" disabled selected')
                self.assertNotContains(response, 'value="INSTAGRAM" selected')

    def test_website_source_does_not_override_previous_choice(self):
        request = self.factory.get("/?source=site-internet")
        request.session = {"demande_devis_data": {"client_how_find": "LINKEDIN"}}
        response = demande_devis(request)
        self.assertContains(response, 'value="LINKEDIN" selected')
        self.assertNotContains(response, 'value="SITE INTERNET" selected')

    def test_first_step_persists_single_lead_before_second_confirmation(self):
        response = self.first_step()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Event.objects.count(), 1)
        event = Event.objects.get()
        self.assertEqual(event.history_status, FORM_PENDING)
        self.assertIsNone(event.event_token)
        self.assertEqual(event.client.mail, "client@example.invalid")
        self.assertEqual(event.event_product.photobooth, True)
        self.assertEqual(self.session["draft_event_id"], event.id)

        final = self.final_step()
        self.assertEqual(final.status_code, 302)
        self.assertEqual(Event.objects.count(), 1)
        event.refresh_from_db()
        self.assertTrue(event.event_token)
        self.assertEqual(event.history_status, "Formulaire : demande confirmée")
        self.assertNotIn("draft_event_id", self.session)
        self.assertFalse(Consent.objects.exists())

        repeat = self.final_step()
        self.assertEqual(repeat.status_code, 302)
        self.assertEqual(Event.objects.count(), 1)

    def test_optional_newsletter_consent_is_recorded_only_after_confirmation(self):
        response = self.first_step()
        self.assertContains(response, 'name="newsletter_opt_in"')
        self.assertFalse(Consent.objects.exists())
        self.assertEqual(self.final_step({"newsletter_opt_in": "yes"}).status_code, 302)
        self.assertEqual(Consent.objects.get().client, Event.objects.get().client)

    def test_editing_previous_step_updates_same_lead(self):
        self.first_step()
        previous = Event.objects.get()
        number = previous.num_devis
        edited = payload()
        edited.update(nom="EssaiModifié", ville_evenement="Lyon",
                      selectedImages="Miroirbooth")
        self.assertEqual(self.first_step(edited).status_code, 200)
        self.assertEqual(Event.objects.count(), 1)
        previous.refresh_from_db()
        previous.client.refresh_from_db()
        previous.event_product.refresh_from_db()
        previous.event_details.refresh_from_db()
        self.assertEqual(previous.client.nom, "Camille EssaiModifié")
        self.assertEqual(previous.event_details.ville_evenement, "Lyon")
        self.assertTrue(previous.event_product.miroirbooth)
        self.assertFalse(previous.event_product.photobooth)
        self.assertEqual(previous.num_devis, number)

    def test_confirmation_persists_options_and_blocks_automatic_mail(self):
        CatalogEntry.objects.filter(kind="product", code="photobooth").update(auto_enabled=True)
        data = payload()
        data.update(selectedOption="Phonebooth, VideoLivreOr", magnets_range="50",
                    PorteCles_range="100", MagnetsSimple_range="150",
                    avec_panneaux="on", panneaux_xxl="4")
        self.assertEqual(self.first_step(data).status_code, 200)
        request = self.factory.get("/")
        request.session = self.session
        html = demande_devis(request).content.decode()
        self.assertIn('value="50" name="magnets_range"', html)
        self.assertIn('value="100" name="PorteCles_range"', html)
        self.assertIn('value="150" name="MagnetsSimple_range"', html)
        event = Event.objects.get()
        # Une incohérence du brouillon ne doit jamais effacer la sélection confirmée.
        event.event_option.Phonebooth = False
        event.event_option.save()
        request = self.factory.post("/confirmation/", {})
        request.session = self.session
        with patch.object(frontend_module, "create_google_contact"), \
             patch.object(frontend_module, "send_mail_event") as sender:
            self.assertEqual(confirmation(request).status_code, 302)
            sender.assert_not_called()
        event.refresh_from_db()
        option = event.event_option
        self.assertTrue(option.Phonebooth and option.VideoLivreOr)
        self.assertEqual((option.magnets, option.PorteCles, option.MagnetsSimple, option.panneaux_xxl), (50, 100, 150, 4))
        self.assertEqual(event.status, "Initied")
        log = AutoQuoteLog.objects.get(event_id=event.pk)
        self.assertEqual(log.outcome, "manual")
        for code in ("Phonebooth", "VideoLivreOr", "magnets=50", "PorteCles=100", "MagnetsSimple=150", "panneaux_xxl=4"):
            self.assertIn(code, log.reason)

    def test_general_options_can_be_confirmed_without_a_booth(self):
        CatalogEntry.objects.filter(kind="product", code="photobooth").update(auto_enabled=True)
        data = dict(payload(), selectedImages="", selectedProducts="Phonebooth",
                    avec_panneaux="on", panneaux_xxl="3")
        response = self.first_step(data)
        self.assertContains(response, "Livre d’or audio")
        self.assertContains(response, "Panneau XXL × 3")
        self.assertNotContains(response, "Animateur sur place")
        event = Event.objects.get()
        self.assertFalse(event.event_product.get_selected_booths())
        self.assertTrue(event.event_option.Phonebooth)
        self.assertEqual(event.event_option.panneaux_forfait, 350)

        request = self.factory.post("/confirmation/", {})
        request.session = self.session
        with patch.object(frontend_module, "create_google_contact"), \
             patch.object(frontend_module, "send_mail_event") as sender:
            self.assertEqual(confirmation(request).status_code, 302)
            sender.assert_not_called()
        self.assertEqual(Event.objects.count(), 1)
        self.assertEqual(AutoQuoteLog.objects.get(event_id=event.pk).outcome, "manual")

        from app.module.devis_pdf.generate_pdf import generate_pdf_devis
        from pypdf import PdfReader

        event.refresh_from_db()
        pdf = generate_pdf_devis(event)
        pdf_text = PdfReader(pdf).pages[0].extract_text()
        self.assertIn("audio", pdf_text)
        self.assertIn("Panneau XXL", pdf_text)
        self.assertNotIn("Galerie Web", pdf_text)

    def test_catalogue_prices_are_saved_and_used_once_through_crm_edits(self):
        from app.module.devis_pdf.make_table import make_tableau
        from app.views.backend_views import update_event

        catalogue = CatalogEntry.objects.filter(code="Phonebooth", kind="product")
        catalogue.update(price=125)
        data = dict(payload(), selectedImages="", selectedProducts="Phonebooth")
        self.assertEqual(self.first_step(data).status_code, 200)
        event = Event.objects.get()
        line = event.quote_product_lines.get()
        self.assertEqual((line.product.code, line.amount, line.quantity), ("Phonebooth", 125, 1))

        catalogue.update(price=195)
        self.assertEqual(self.first_step(data).status_code, 200)
        self.assertEqual(self.final_step().status_code, 302)
        event.refresh_from_db()
        line.refresh_from_db()
        self.assertEqual(line.amount, 125)
        self.assertEqual(Event.objects.count(), 1)
        self.assertEqual(event.quote_product_lines.count(), 1)

        edit = {
            "client_nom": event.client.nom, "client_mail": event.client.mail,
            "client_numero_telephone": event.client.numero_telephone,
            "date_evenement": data["date_evenement"], "adresse_evenement": data["adresse_evenement"],
            "ville_evenement": data["ville_evenement"], "code_postal_evenement": data["code_postal_evenement"],
            "Phonebooth": "on", "Phonebooth_reduc_prix": "25", "duree": "5", "livraison": "on",
        }
        request = self.factory.post("/", edit)
        self.assertEqual(update_event(request, event.pk).status_code, 302)
        event.refresh_from_db()
        line.refresh_from_db()
        self.assertEqual((line.amount, line.discount, line.total), (125, 25, 100))
        rows, total, _ = make_tableau(event)
        self.assertEqual(sum(row[0] == line.label for row in rows), 1)
        self.assertEqual(event.prix_proposed, total)
        self.assertIn([line.label, "125 €", "1", "25 €", "100 €"], rows)

        edit.update(Phonebooth_reduc_prix="126", ville_evenement="Lyon")
        self.assertEqual(update_event(self.factory.post("/", edit), event.pk).status_code, 400)
        event.refresh_from_db()
        line.refresh_from_db()
        self.assertEqual(event.event_details.ville_evenement, data["ville_evenement"])
        self.assertEqual(line.discount, 25)

        # Un devis historique garde la grille historique même après une modification du catalogue.
        line.delete()
        old_rows, _, _ = make_tableau(event)
        self.assertIn(["PhoneBooth", "50 €", "1", "25 €", "25 €"], old_rows)

    def test_inactive_catalogue_product_cannot_be_requested(self):
        CatalogEntry.objects.filter(code="Phonebooth").update(active=False)
        response = self.first_step(dict(payload(), selectedImages="", selectedProducts="Phonebooth"))
        self.assertContains(response, "plus disponible", status_code=400)
        self.assertFalse(Event.objects.exists())

    def test_panneaux_can_be_requested_alone(self):
        data = dict(payload(), selectedImages="", avec_panneaux="on", panneaux_xxl="1")
        self.assertContains(self.first_step(data), "Panneau XXL × 1")
        event = Event.objects.get()
        self.assertEqual(event.event_option.panneaux_xxl, 1)
        line = event.quote_product_lines.get()
        self.assertEqual((line.product.code, line.amount, line.quantity), ("panneaux_xxl", 150, 1))
        self.assertEqual(self.final_step().status_code, 302)

    def test_empty_selection_and_linked_options_alone_are_rejected(self):
        for fields in ({}, {"selectedOption": "Fond360"}, {"magnets_range": "50"},
                       {"selectedOption": "Phonebooth,Fond360"}):
            with self.subTest(fields=fields):
                data = dict(payload(), selectedImages="", **fields)
                self.assertEqual(self.first_step(data).status_code, 400)
        self.assertFalse(Event.objects.exists())

    def test_final_guard_blocks_even_if_engine_returns_eligible(self):
        from quote_control.service import process_instant_quote
        from app.module.data_bdd.instant_quote import preparer_et_envoyer_devis
        CatalogEntry.objects.filter(kind="product", code="photobooth").update(auto_enabled=True)
        data = payload()
        data.update(selectedOption="LivreOr")
        self.first_step(data)
        event = Event.objects.get()
        fake_eligible = {"eligible": True, "pack": None, "amount": 400, "label": "Photobooth", "calculation": {}}
        with patch("quote_control.service.analyse_quote", return_value=fake_eligible), \
             patch.object(frontend_module, "send_mail_event") as sender:
            self.assertFalse(process_instant_quote(event, sender))
            self.assertFalse(preparer_et_envoyer_devis(event, sender))
            sender.assert_not_called()
        self.assertEqual(AutoQuoteLog.objects.filter(event_id=event.pk, outcome="manual").count(), 2)

    def test_manual_mail_remains_available_for_request_with_options(self):
        from app.views import backend_views
        data = payload()
        data.update(selectedOption="LivreOr")
        self.first_step(data)
        event = Event.objects.get()
        with patch.object(backend_views, "send_mail_event", return_value=True) as sender:
            response = backend_views.envoi_mail_devis(self.factory.post("/"), event.pk)
            self.assertEqual(response.status_code, 200)
            sender.assert_called_once()
        event.refresh_from_db()
        self.assertEqual(event.status, "Sended")

    def test_invalid_form_is_rejected_without_creating_ghosts(self):
        invalid = payload()
        invalid["mail"] = "invalid"
        self.assertEqual(self.first_step(invalid).status_code, 400)
        self.assertEqual(Event.objects.count(), 0)
        request = self.factory.post("/confirmation/", {})
        request.session = {}
        self.assertEqual(confirmation(request).status_code, 400)

    def test_abandoned_lead_alert_only_once_then_confirmation_still_works(self):
        self.first_step()
        event = Event.objects.get()
        Event.objects.filter(pk=event.pk).update(
            created_at=timezone.now() - timedelta(hours=2)
        )
        with patch("app.management.commands.notify_pending_quotes.send_admin_alert", return_value=True) as send:
            call_command("notify_pending_quotes", stdout=io.StringIO())
            self.assertEqual(send.call_count, 1)
            call_command("notify_pending_quotes", stdout=io.StringIO())
            self.assertEqual(send.call_count, 1)
        self.assertIn("équipe alertée", Event.objects.get(pk=event.pk).history_status)
        self.assertEqual(self.final_step().status_code, 302)
        self.assertEqual(Event.objects.count(), 1)

    def test_abandoned_notification_retries_if_admin_mail_fails(self):
        self.first_step()
        event = Event.objects.get()
        Event.objects.filter(pk=event.pk).update(
            created_at=timezone.now() - timedelta(hours=2)
        )
        with patch("app.management.commands.notify_pending_quotes.send_admin_alert", return_value=False):
            call_command("notify_pending_quotes", stdout=io.StringIO(), stderr=io.StringIO())
        self.assertEqual(Event.objects.get(pk=event.pk).history_status, FORM_PENDING)
