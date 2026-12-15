"""Tests de la synthèse post-prestation (sans accès à la base de production)."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
import importlib

from django.http import HttpRequest
from django.template.loader import get_template
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.utils import timezone

from app.models import Client, Event, EventDetails, EventPostPrestation, EventTemplate

post_views = importlib.import_module("app.views.post_presta_views")


class PostPrestaDashboardTests(SimpleTestCase):
    def _context_for(self, events):
        with (
            patch.object(post_views.Event.objects, "filter") as filter_events,
            patch.object(post_views, "render") as render,
        ):
            filter_events.return_value.select_related.return_value.prefetch_related.return_value.order_by.return_value = events
            post_views.post_presta(HttpRequest())
            return render.call_args.args[2]

    def test_overview_counts_only_open_events(self):
        complete = SimpleNamespace(event_post_presta=SimpleNamespace(
            collected=True, sent=True, client_paid=True, members_paid=True,
            feedback_message=False, feedback_google=True,
            post_photo=True, post_montage=True,
        ))
        incomplete = SimpleNamespace(event_post_presta=SimpleNamespace(
            collected=True, sent=False, client_paid=False, members_paid=True,
            feedback_message=False, feedback_google=False,
            post_photo=False, post_montage=False,
        ))
        without_post_record = SimpleNamespace(event_post_presta=None)

        context = self._context_for([complete, incomplete, without_post_record])

        self.assertEqual(context["post_stats"], {
            "total": 3,
            "media_pending": 2,
            "payment_pending": 2,
            "feedback_pending": 2,
            "media_posted": 1,
        })
        self.assertEqual(context["lst_post_event"], [complete, incomplete, without_post_record])

    def test_empty_list_has_zero_counters(self):
        context = self._context_for([])
        self.assertEqual(context["post_stats"], {
            "total": 0,
            "media_pending": 0,
            "payment_pending": 0,
            "feedback_pending": 0,
            "media_posted": 0,
        })

    def test_media_posted_counts_photos_and_montages_without_duplicates(self):
        def record(photo=False, montage=False):
            return SimpleNamespace(event_post_presta=SimpleNamespace(
                collected=True, sent=True, client_paid=True, members_paid=True,
                feedback_message=True, feedback_google=True,
                post_photo=photo, post_montage=montage,
            ))

        context = self._context_for([
            record(photo=True),
            record(montage=True),
            record(photo=True, montage=True),
            record(),
            SimpleNamespace(event_post_presta=None),
        ])

        self.assertEqual(context["post_stats"]["media_posted"], 3)
        self.assertEqual(context["post_stats"]["total"], 5)

    def test_template_offers_posted_filter_with_saved_publication_status(self):
        template = get_template("app/backend/post_presta.html")
        source = template.template.source
        self.assertIn('data-post-filter="posted"', source)
        self.assertIn('{{ post_stats.media_posted }}', source)
        self.assertIn('data-post-published=', source)
        self.assertIn("event.event_post_presta.post_photo or event.event_post_presta.post_montage", source)
        self.assertIn("activeFilter === 'posted'", source)
        self.assertIn("row.dataset.postPublished === 'ok'", source)
        self.assertIn('data-post-publication="photo"', source)
        self.assertIn('data-post-publication="montage"', source)

    def test_template_compiles(self):
        self.assertIsNotNone(get_template("app/backend/post_presta.html"))


class PostPrestaProfessionalPaymentTests(TestCase):
    def make_event(self, professional, post=None, status="Acompte OK"):
        return Event.objects.create(
            client=Client.objects.create(nom="Test", raison_sociale=professional),
            event_details=EventDetails.objects.create(
                date_evenement=date(2026, 12, 1), code_postal_evenement=75001,
            ),
            event_post_presta=post,
            prix_brut=350, signer_at=timezone.now(), status=status,
        )

    def test_entering_post_presta_resets_professional_payment_once(self):
        post = EventPostPrestation.objects.create(client_paid=True, members_paid=True)
        event = self.make_event(professional=True, post=post)
        event.status = "Post Presta"
        event.save(update_fields=["prix_brut"])
        post.refresh_from_db()
        self.assertTrue(post.client_paid)

        event.save(update_fields=["status"])
        post.refresh_from_db()
        self.assertFalse(post.client_paid)
        self.assertTrue(post.members_paid)

        request = RequestFactory().post("/")
        self.assertEqual(post_views.mark_client_paid(request, event.pk).status_code, 200)
        event.save(update_fields=["status"])
        post.refresh_from_db()
        self.assertTrue(post.client_paid)

    def test_professional_transition_initializes_missing_post_presta(self):
        event = self.make_event(professional=True)
        event.status = "Post Presta"
        event.save(update_fields=["status"])
        event.refresh_from_db()
        self.assertIsNotNone(event.event_post_presta)
        self.assertFalse(event.event_post_presta.client_paid)

    def test_particular_keeps_existing_payment(self):
        post = EventPostPrestation.objects.create()
        event = self.make_event(professional=False, post=post)
        event.status = "Post Presta"
        event.save()
        post.refresh_from_db()
        self.assertTrue(post.client_paid)

class PostPrestaBulkActionTests(TestCase):
    def setUp(self):
        self.event = Event.objects.create(
            client=Client.objects.create(nom="Test", mail="test@example.com"),
            event_details=EventDetails.objects.create(
                date_evenement=date(2026, 12, 1), code_postal_evenement=75001,
            ),
            event_template=EventTemplate.objects.create(directory_name="Test"),
            event_post_presta=EventPostPrestation.objects.create(client_paid=False),
            prix_brut=350, signer_at=timezone.now(), status="Post Presta",
        )

    def apply(self, action, **data):
        request = RequestFactory().post("/", {"action": action, **data})
        request.user = SimpleNamespace(is_authenticated=True)
        return post_views.post_presta_bulk_action(request, self.event.pk)

    def test_media_requires_collection_and_is_queued_only_once(self):
        self.assertEqual(self.apply("media").status_code, 409)
        post = self.event.event_post_presta
        post.collected = True
        post.save(update_fields=["collected"])

        self.assertEqual(self.apply("media").status_code, 200)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, "Pending")
        self.assertFalse(self.event.event_post_presta.sent)
        self.assertIn(b'"skipped": true', self.apply("media").content)
        self.assertIn(b'"skipped": true', self.apply("finish").content)

    def test_finish_removes_the_event_from_bulk_actions(self):
        self.assertEqual(self.apply("finish").status_code, 200)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, "Presta FINI")
        self.assertIn(b'"skipped": true', self.apply("client_paid").content)

    def test_payments_preserve_the_amount_already_recorded(self):
        self.assertEqual(self.apply("client_paid").status_code, 200)
        self.assertEqual(self.apply("members_paid", salary_total="-5").status_code, 400)
        self.assertEqual(self.apply("members_paid", salary_total="175").status_code, 200)
        self.assertIn(b'"skipped": true', self.apply("members_paid", salary_total="0").content)
        self.event.event_post_presta.refresh_from_db()
        self.assertTrue(self.event.event_post_presta.client_paid)
        self.assertTrue(self.event.event_post_presta.members_paid)
        self.assertEqual(self.event.event_post_presta.membre_salary, 175)

    @patch.object(post_views, "send_mail_event")
    def test_review_only_contacts_clients_without_recorded_feedback(self, send):
        self.assertEqual(self.apply("review").status_code, 200)
        send.assert_called_once_with(self.event, "relance_avis")
        self.event.event_post_presta.feedback_google = True
        self.event.event_post_presta.save(update_fields=["feedback_google"])
        self.assertIn(b'"skipped": true', self.apply("review").content)
        self.assertEqual(send.call_count, 1)

    @patch("app.module.cloud.media_collection.list_pcloud_folder")
    def test_collection_follows_actual_pcloud_contents(self, list_folder):
        from app.models import EventProduct
        from app.module.cloud.media_collection import sync_media_collection

        self.event.event_product = EventProduct.objects.create(photobooth=True, videobooth=True)
        self.event.save(update_fields=["event_product"])
        post = self.event.event_post_presta
        photo = {"name": "photo.JPG", "isfolder": False, "size": 20}
        prints = {"name": "Prints", "isfolder": True, "contents": [photo]}
        videos = {"name": "360", "isfolder": True, "contents": []}
        root = {"contents": [{"name": "Test", "isfolder": True, "folderid": 123}]}
        folder = {"contents": [prints, videos]}

        list_folder.side_effect = [root, folder]
        sync_media_collection()
        post.refresh_from_db()
        self.assertFalse(post.collected)

        videos["contents"] = [{"name": "clip.mp4", "isfolder": False, "size": 25}]
        list_folder.side_effect = [root, folder]
        sync_media_collection()
        post.refresh_from_db()
        self.assertTrue(post.collected)

        list_folder.side_effect = [root, RuntimeError("pCloud temporairement indisponible")]
        sync_media_collection()
        post.refresh_from_db()
        self.assertTrue(post.collected)

        photo["size"] = 0
        list_folder.side_effect = [root, folder]
        sync_media_collection()
        post.refresh_from_db()
        self.assertFalse(post.collected)
