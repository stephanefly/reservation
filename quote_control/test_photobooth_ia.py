import importlib
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.db import connection
from django.test import RequestFactory, TestCase

from app.models import Event
from app.module.data_bdd.catalogue_products import AI_BOOTH_CODE, manual_quote_line
from app.module.data_bdd.update_event import process_validation_event
from app.module.devis_pdf.generate_pdf import generate_pdf_devis, generate_pdf_facture
from app.module.devis_pdf.make_table import make_tableau
from app.module.mail.send_mail_event import send_mail_event
from app.tests.test_quote_capture import payload
from app.views.backend_views import envoi_mail_devis, generate_facture_pdf, update_event
from app.views.commercial_stats_views import commercial_report
from app.views.frontend_views import confirmation, demande_devis
from app.views.private_api import _event_to_dict
from quote_control.catalog_forms import CatalogEntryForm
from quote_control.models import CatalogEntry, QuoteProductLine
from quote_control.public_pricing import get_public_catalogue
from quote_control.service import process_instant_quote

frontend_views = importlib.import_module("app.views.frontend_views")


class PhotoboothIATests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.session = {}
        self.booth = CatalogEntry.objects.get(code=AI_BOOTH_CODE)
        self.assertEqual(self.booth.kind, "product")
        self.assertFalse(self.booth.public_enabled)
        self.booth.active = self.booth.public_enabled = True
        self.booth.save()

    def start(self, products=AI_BOOTH_CODE, **fields):
        data = payload()
        data.update(selectedImages=products, heure_range="" if products == AI_BOOTH_CODE else "5")
        data.update(fields)
        request = self.factory.post("/", data)
        request.session = self.session
        return demande_devis(request)

    def confirm(self):
        request = self.factory.post("/confirmation/")
        request.session = self.session
        with patch.object(frontend_views, "notify_confirmed_quote") as alert, \
             patch.object(frontend_views, "send_mail_event") as mail, \
             self.captureOnCommitCallbacks(execute=True):
            response = confirmation(request)
        return response, alert, mail

    def edit(self, event, price, *, staff=True, approve=False, **fields):
        data = {
            "client_nom": event.client.nom, "client_mail": event.client.mail,
            "client_numero_telephone": event.client.numero_telephone,
            "client_how_find": event.client.how_find,
            "date_evenement": str(event.event_details.date_evenement),
            "adresse_evenement": event.event_details.adresse_evenement,
            "ville_evenement": event.event_details.ville_evenement,
            "code_postal_evenement": event.event_details.code_postal_evenement,
            "prix_brut": str(event.prix_brut), "ai_amount": price,
            "approve_ai_quote": "1" if approve else "", "duree": "0",
        }
        data.update(fields)
        request = self.factory.post("/backend/update/", data)
        request.user = SimpleNamespace(is_staff=staff)
        return update_event(request, event.pk)

    def test_publication_and_disabled_post_guard_on_both_steps(self):
        request = self.factory.get("/?prestations=photobooth-ia,inconnue")
        request.session = {}
        card = 'class="choice-card option-card featured-ai-option selectable-image" data-value="photobooth-ia"'
        response = demande_devis(request)
        self.assertContains(response, card)
        self.assertContains(response, "photobooth-ia-mariage.webp")
        self.assertContains(response, "Options et expériences complémentaires")
        self.assertEqual(get_public_catalogue()["ai_booth"], self.booth)
        self.assertContains(self.start(), "Sur devis")
        self.booth.public_enabled = False
        self.booth.save(update_fields=["public_enabled"])
        self.assertNotContains(demande_devis(request), card)
        self.assertIsNone(get_public_catalogue()["ai_booth"])
        self.assertEqual(self.confirm()[0].status_code, 400)
        self.assertEqual(self.start().status_code, 400)
        self.assertEqual(self.start(products="inconnue").status_code, 400)
        self.assertIsNone(Event.objects.get().event_token)

    def test_only_ia_confirmation_is_unpriced_and_sent_once(self):
        self.assertContains(self.start(), self.booth.name)
        response, alert, mail = self.confirm()
        self.assertEqual(response.status_code, 302)
        alert.assert_called_once()
        self.assertEqual([call.args[1] for call in mail.call_args_list], ["demande_recue"])
        event = Event.objects.get()
        self.assertIsNone(event.prix_proposed)
        self.assertIsNone(manual_quote_line(event).amount)
        self.assertEqual(self.confirm()[2].call_count, 0)
        self.assertEqual(generate_facture_pdf(self.factory.get("/facture/"), event.pk).status_code, 400)

    def test_mixed_quote_reuses_magnets_and_checks_photo_source(self):
        self.booth.photo_option_codes = ["magnets"]
        self.booth.save(update_fields=["photo_option_codes"])
        products = f"Photobooth,{AI_BOOTH_CODE}"
        self.assertEqual(self.start(products, magnets_range="100").status_code, 400)
        self.assertEqual(self.start(products, magnets_range="100", photo_source_magnets="Voguebooth").status_code, 400)
        self.assertContains(self.start(products, magnets_range="100", photo_source_magnets=AI_BOOTH_CODE),
                            "Photos : Photobooth IA")
        self.assertEqual(self.confirm()[0].status_code, 302)
        event = Event.objects.get()
        self.assertTrue(event.event_product.photobooth)
        self.assertEqual(event.event_option.magnets, 100)
        self.assertEqual(manual_quote_line(event).photo_sources["magnets"]["code"], AI_BOOTH_CODE)
        self.assertEqual(self.edit(event, "400", photobooth="on", duree="5", magnets="100",
                                   photo_source_magnets=AI_BOOTH_CODE).status_code, 302)
        event.refresh_from_db()
        table, gross, _ = make_tableau(event)
        self.assertEqual(event.prix_proposed, gross)
        self.assertTrue(any("Photos : Photobooth IA" in row[0] for row in table))
        self.assertTrue(generate_pdf_devis(event).getvalue().startswith(b"%PDF"))
        with patch("app.module.mail.send_mail_event._send_mail_event") as smtp:
            self.assertFalse(process_instant_quote(event, smtp))
            smtp.assert_not_called()

    def test_compatibility_and_reassignment_are_enforced_on_server(self):
        self.assertEqual(self.start(magnets_range="100", photo_source_magnets=AI_BOOTH_CODE).status_code, 400)
        self.booth.photo_option_codes = ["magnets"]
        self.booth.save(update_fields=["photo_option_codes"])
        self.assertEqual(self.start(f"Photobooth,{AI_BOOTH_CODE}", magnets_range="100",
                                    photo_source_magnets="Photobooth").status_code, 200)
        self.confirm()
        event = Event.objects.get()
        self.assertEqual(self.edit(event, "350", magnets="100",
                                   photo_source_magnets="Photobooth").status_code, 400)
        self.assertEqual(self.edit(event, "350", magnets="100",
                                   photo_source_magnets=AI_BOOTH_CODE).status_code, 302)
        self.assertEqual(manual_quote_line(event).photo_sources["magnets"]["code"], AI_BOOTH_CODE)

    def test_approval_and_manual_send_gate_including_explicit_zero(self):
        self.start()
        self.confirm()
        event = Event.objects.get()
        with patch("app.module.mail.send_mail_event._send_mail_event", return_value=True) as smtp:
            self.assertFalse(send_mail_event(event, "devis", manual=True))
            self.assertFalse(send_mail_event(event, "rappel_devis"))
            self.assertEqual(self.edit(event, "0", approve=True, staff=False).status_code, 403)
            self.assertEqual(self.edit(event, "0", approve=True).status_code, 302)
            event.refresh_from_db()
            self.assertEqual(event.prix_proposed, 0)
            self.assertEqual(manual_quote_line(event).amount, 0)
            self.assertFalse(send_mail_event(event, "devis"))
            self.assertFalse(send_mail_event(event, "rappel_devis"))
            request = self.factory.post("/backend/send/")
            request.user = SimpleNamespace(is_staff=False)
            self.assertEqual(envoi_mail_devis(request, event.pk).status_code, 403)
            smtp.assert_not_called()
            request.user.is_staff = True
            self.assertEqual(envoi_mail_devis(request, event.pk).status_code, 200)
            self.assertFalse(send_mail_event(event, "devis", manual=True))
            self.assertTrue(send_mail_event(event, "rappel_devis"))
            self.assertFalse(send_mail_event(event, "last_chance_devis"))
            self.assertEqual(self.edit(event, "125").status_code, 302)
            self.assertFalse(send_mail_event(event, "rappel_devis"))
            self.assertFalse(send_mail_event(event, "devis", manual=True))
            self.assertEqual(self.edit(event, "125", approve=True).status_code, 302)
            self.assertFalse(send_mail_event(event, "rappel_devis"))
            self.assertTrue(send_mail_event(event, "devis", manual=True))
            self.assertTrue(send_mail_event(event, "rappel_devis"))

    def test_booking_requires_capacity_and_prevents_same_day_conflict(self):
        self.start()
        self.confirm()
        event = Event.objects.get()
        self.edit(event, "400", approve=True)
        with patch("app.module.mail.send_mail_event._send_mail_event", return_value=True):
            self.assertTrue(send_mail_event(event, "devis", manual=True))
        form = SimpleNamespace(data={"montant_acompte": "50"})
        self.assertIn("Capacité", process_validation_event(event, form)[1][0][1])
        self.booth.equipment_capacity = 1
        self.booth.save(update_fields=["equipment_capacity"])
        with patch("app.module.data_bdd.update_event.send_mail_event", return_value=True), \
             patch("app.module.data_bdd.update_event.generate_code_espace_client", return_value=True):
            process_validation_event(event, form)
        event.refresh_from_db()
        self.assertIsNotNone(event.signer_at)
        self.assertTrue(generate_pdf_facture(event).getvalue().startswith(b"%PDF"))

        self.session.clear()
        self.start()
        self.confirm()
        conflicting = Event.objects.exclude(pk=event.pk).get()
        self.edit(conflicting, "400", approve=True)
        with patch("app.module.mail.send_mail_event._send_mail_event", return_value=True):
            self.assertTrue(send_mail_event(conflicting, "devis", manual=True))
        self.assertIn("Capacité", process_validation_event(conflicting, form)[1][0][1])

    def test_stats_count_an_unpriced_mixed_request_once(self):
        self.start(f"Photobooth,{AI_BOOTH_CODE}")
        report = commercial_report(self.factory.get("/?product=photobooth-ia"))
        self.assertEqual(report["totals"]["requests"], 1)
        self.assertEqual(report["totals"]["signed_amount"], 0)
        self.assertEqual(report["missing_amounts"], 1)
        row = next(item for item in report["insight_products"] if item["field"] == AI_BOOTH_CODE)
        self.assertEqual(row["requests"], 1)
        exported = _event_to_dict(Event.objects.get())
        self.assertIn("Photobooth IA", exported["prestations"])
        self.assertIsNone(exported["prix_proposed"])

    def test_catalogue_and_legacy_line_keep_their_ids_and_amount(self):
        self.start(products="Photobooth")
        event = Event.objects.get()
        original = QuoteProductLine.objects.create(event=event, product=self.booth,
                                                   label="Option historique", amount=37)
        CatalogEntry.objects.filter(pk=self.booth.pk).update(kind="option")
        migrate = importlib.import_module("quote_control.migrations.0006_photobooth_ia").promote
        migrate(apps, SimpleNamespace(connection=connection))
        original.refresh_from_db()
        self.assertEqual(original.product_id, self.booth.pk)
        self.assertEqual(original.amount, 37)
        self.assertIsNone(manual_quote_line(event))
        self.assertFalse(get_public_catalogue()["ai_booth"])

    def test_catalogue_rejects_enabling_automatic_ia(self):
        form = CatalogEntryForm(
            data={"name": self.booth.name, "active": True, "auto_enabled": True},
            instance=self.booth,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("auto_enabled", form.errors)
