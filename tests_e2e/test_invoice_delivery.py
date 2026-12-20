from email import message_from_string
from pathlib import Path
from unittest.mock import Mock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client as HttpClient, TestCase, override_settings
from django.urls import reverse

from app.models import Client, EmailTracking, Event, EventDetails, EventOption, EventProduct


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    MIDDLEWARE=[*settings.MIDDLEWARE, "myselfiebooth.middleware.BackendAuthMiddleware"],
)
class InvoiceDeliveryTests(TestCase):
    def setUp(self):
        customer = Client.objects.create(nom="Client test", mail="client@example.invalid")
        details = EventDetails.objects.create(date_evenement="2026-12-15", ville_evenement="Paris", code_postal_evenement=75001)
        self.event = Event.objects.create(
            client=customer,
            event_details=details,
            event_product=EventProduct.objects.create(miroirbooth=True),
            event_option=EventOption.objects.create(livraison=False),
            num_devis=261233882,
            prix_brut=600,
            prix_valided=600,
            status="Post Presta",
        )
        self.url = reverse("envoi_mail_facture", args=[self.event.pk])
        self.staff = get_user_model().objects.create_user(username="invoice-staff", is_staff=True)
        self.client.force_login(self.staff)
        self.smtp = Mock()
        self.smtp.has_extn.return_value = False
        self.smtp.sendmail.return_value = {}

    def test_sends_html_and_real_invoice_once_without_changing_the_quote(self):
        with patch("app.module.mail.delivery.smtplib.SMTP_SSL", return_value=self.smtp):
            self.assertContains(self.client.post(self.url), "Facture envoyée")
            self.assertContains(self.client.post(self.url), "déjà été envoyée", status_code=409)

        self.smtp.sendmail.assert_called_once()
        _, recipients, wire_message = self.smtp.sendmail.call_args.args
        self.assertIn("client@example.invalid", recipients)
        message = message_from_string(wire_message)
        self.assertEqual(message["Subject"], "Votre facture MySelfieBooth F261233882")
        related, attachment = message.get_payload()
        self.assertEqual(related.get_content_type(), "multipart/related")
        html, logo = related.get_payload()
        self.assertEqual(html.get_content_type(), "text/html")
        content = html.get_payload(decode=True).decode(html.get_content_charset())
        self.assertIn("Client test", content)
        self.assertIn("15/12/2026", content)
        self.assertIn("Logo MySelfieBooth", content)
        self.assertIn("nous vous les enverrons prochainement dans un e-mail séparé", content)
        self.assertIn(f'src="cid:{logo["Content-ID"][1:-1]}"', content)
        self.assertNotIn("mcusercontent.com", content)
        self.assertEqual(logo.get_content_type(), "image/png")
        self.assertEqual(logo.get_content_disposition(), "inline")
        logo_path = Path(settings.BASE_DIR) / "app/static/img/logo-myselfiebooth-mail.png"
        self.assertEqual(logo.get_payload(decode=True), logo_path.read_bytes())
        self.assertEqual(attachment.get_content_type(), "application/pdf")
        self.assertEqual(attachment.get_filename(), "Facture-F261233882.pdf")
        self.assertTrue(attachment.get_payload(decode=True).startswith(b"%PDF-"))

        delivery = EmailTracking.objects.get(event_traced=self.event.pk)
        self.assertEqual((delivery.mail_type, delivery.delivery_status), ("facture", "accepted"))
        self.event.refresh_from_db()
        self.assertEqual((self.event.num_devis, self.event.status), (261233882, "Post Presta"))

    def test_rejects_an_invoice_when_the_pdf_total_does_not_match(self):
        self.event.prix_valided = 700
        self.event.save(update_fields=["prix_valided"])
        with patch("app.module.mail.delivery.smtplib.SMTP_SSL") as smtp:
            self.assertContains(self.client.post(self.url), "diffère du montant validé", status_code=400)
        smtp.assert_not_called()

    def test_requires_staff_post_and_csrf(self):
        anonymous = HttpClient()
        staff_with_csrf = HttpClient(enforce_csrf_checks=True)
        staff_with_csrf.force_login(self.staff)
        with patch("app.module.mail.delivery.smtplib.SMTP_SSL") as smtp:
            self.assertEqual(anonymous.post(self.url).status_code, 302)
            self.assertEqual(self.client.get(self.url).status_code, 405)
            self.assertEqual(staff_with_csrf.post(self.url).status_code, 403)
        smtp.assert_not_called()
