from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from app.models import Client, Event, EventAcompte, EventDetails, EventPostPrestation


TOKEN = "synthetic-test-token-for-board-api-only"


@override_settings(BOARD_ACTIONS_TOKEN=TOKEN)
class BoardActionsApiTests(TestCase):
    def setUp(self):
        self.customer = Client.objects.create(nom="Client exemple", mail="test@example.invalid", autorisation_mail=True)
        self.today = timezone.localdate()

    def event(self, status, day, **fields):
        details = EventDetails.objects.create(date_evenement=day, adresse_evenement="Test", ville_evenement="Paris", code_postal_evenement=75001)
        return Event.objects.create(client=self.customer, event_details=details, status=status, prix_brut=500, **fields)

    def test_token_is_accepted_only_in_header_for_reads(self):
        route = "/board-actions/"
        self.assertEqual(self.client.get(route, {"token": TOKEN}).status_code, 401)
        self.assertEqual(self.client.get(route, HTTP_X_PRIVATE_API_TOKEN=TOKEN).status_code, 401)
        self.assertEqual(self.client.post(route, HTTP_AUTHORIZATION=f"Bearer {TOKEN}").status_code, 405)
        result = self.client.get(route, HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
        self.assertEqual(result.status_code, 200)
        self.assertIn("no-store", result["Cache-Control"])

    def test_open_quotes_and_confirmed_overdue_payments(self):
        future = self.today + timedelta(days=3)
        past = self.today - timedelta(days=3)
        prepare = self.event("Calculed", future)
        sign = self.event("Sended", future)
        self.event("Sended", future, signer_at=timezone.now())
        self.event("Refused", future)
        self.event("Sended", past)
        payment = EventAcompte.objects.create(montant_restant=250)
        post = EventPostPrestation.objects.create(client_paid=False, sent=True)
        unpaid = self.event("Post Presta", past, event_acompte=payment, event_post_presta=post)
        self.event("Acompte OK", future)
        paid = EventPostPrestation.objects.create(client_paid=True, sent=True)
        self.event("Post Presta", past, event_post_presta=paid)

        actions = self.client.get("/board-actions/", HTTP_AUTHORIZATION=f"Bearer {TOKEN}").json()["actions"]
        self.assertEqual([(a["event_id"], a["action"]) for a in actions], [
            (prepare.id, "prepare_quote"), (sign.id, "quote_signature"), (unpaid.id, "payment"),
        ])
        self.assertEqual(actions[-1]["balance"], 250)
        self.assertNotIn("test@example.invalid", str(actions))
