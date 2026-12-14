import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import Client as HttpClient, TestCase
from django.urls import reverse
from django.utils import timezone
from requests import Response

from app.models import Client, Event, EventDetails, EventProduct, TeamMember

from .models import PushDevice


def web_push_keys():
    key = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
    )
    return {"p256dh": base64.urlsafe_b64encode(key).decode().rstrip("="), "auth": "A" * 22}


class TeamPushTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        group = Group.objects.create(name="team")
        User = get_user_model()
        cls.admin = User.objects.create_user(username="admin", is_staff=True)
        cls.assigned = User.objects.create_user(username="assigned", email="alice@example.invalid")
        cls.other = User.objects.create_user(username="other", email="other@example.invalid")
        cls.unlinked = User.objects.create_user(username="unlinked", email="unlinked@example.invalid")
        group.user_set.add(cls.assigned, cls.other, cls.unlinked)
        cls.member = TeamMember.objects.create(name="Alice", email="Alice@example.invalid")
        TeamMember.objects.create(name="Other", email=cls.other.email)
        cls.event = Event.objects.create(
            client=Client.objects.create(nom="Fiction", mail="fiction@example.invalid", numero_telephone="0100000000"),
            event_details=EventDetails.objects.create(
                date_evenement=timezone.localdate(timezone=ZoneInfo("Europe/Paris")),
                adresse_evenement="1 rue test", ville_evenement="Paris", code_postal_evenement=75001,
                horaire="18:00",
            ),
            event_product=EventProduct.objects.create(photobooth=True),
            prix_brut=500,
            signer_at=timezone.now(),
        )
        cls.event.event_team_members.add(cls.member)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.key_path = Path(temp.name) / "vapid.pem"
        settings_override = self.settings(TEAM_PUSH_KEY_PATH=self.key_path)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        call_command("init_team_push")
        self.device_url = reverse("team_push_device")
        self.event_url = reverse("team_push_event", args=[self.event.pk])
        self.endpoint = "https://web.push.apple.com/test-fictif"
        self.keys = web_push_keys()

    def post_device(self, user, action, endpoint=None):
        self.client.force_login(user)
        return self.client.post(self.device_url, {
            "action": action, "endpoint": endpoint or self.endpoint, "keys": self.keys,
        }, content_type="application/json")

    def test_manifest_worker_and_key_initialization(self):
        manifest = self.client.get(reverse("planning_manifest"))
        self.assertIn("application/manifest+json", manifest["Content-Type"])
        self.assertEqual(json.loads(manifest.content)["start_url"], "/team/planning/")
        worker = self.client.get(reverse("planning_worker"))
        self.assertIn(b"notificationclick", b"".join(worker.streaming_content))
        self.assertEqual(self.key_path.stat().st_mode & 0o777, 0o600)
        initial_key = self.key_path.read_bytes()
        call_command("init_team_push")
        self.assertEqual(self.key_path.read_bytes(), initial_key)
        self.client.force_login(self.assigned)
        data = self.client.get(reverse("team_push_config")).json()
        self.assertTrue(data["linked"])
        self.assertEqual(len(data["publicKey"]), 87)

    def test_device_ownership_opt_in_and_csrf(self):
        self.assertEqual(self.post_device(self.admin, "activate").status_code, 403)
        self.assertEqual(self.post_device(self.unlinked, "activate").status_code, 409)
        self.assertEqual(self.post_device(self.assigned, "activate", "https://web.push.apple.com.example.invalid/test").status_code, 400)
        self.assertEqual(self.post_device(self.assigned, "activate").status_code, 200)
        self.assertTrue(self.post_device(self.assigned, "status").json()["active"])
        self.assertEqual(self.post_device(self.other, "activate").status_code, 409)
        self.assertEqual(self.post_device(self.other, "test").status_code, 409)
        self.post_device(self.other, "disable")
        self.assertEqual(PushDevice.objects.get().user, self.assigned)
        client = HttpClient(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(self.event_url).status_code, 403)
        self.post_device(self.assigned, "disable")
        self.assertFalse(PushDevice.objects.exists())

    @patch("team_push.delivery.PushSession.post")
    def test_deliver_only_to_assigned_and_remove_expired_devices(self, post):
        self.post_device(self.assigned, "activate")
        self.post_device(self.other, "activate", "https://web.push.apple.com/other")
        self.assertEqual(self.client.post(self.event_url).status_code, 403)
        self.client.force_login(self.admin)
        response = Response()
        response.status_code = 201
        post.return_value = response
        result = self.client.post(self.event_url)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["accepted"], 1)
        self.assertEqual(post.call_args.args[0], self.endpoint)
        self.assertIn("Authorization", post.call_args.kwargs["headers"])
        response.status_code = 410
        result = self.client.post(self.event_url)
        self.assertEqual(result.json()["expired"], 1)
        self.assertEqual(PushDevice.objects.get().user, self.other)

    @patch("team_push.delivery.webpush")
    def test_push_payload_for_own_test_and_event(self, send):
        self.post_device(self.assigned, "activate")
        self.post_device(self.assigned, "test")
        data = json.loads(send.call_args.kwargs["data"])
        self.assertEqual(data["url"], "/team/planning/")
        self.client.force_login(self.admin)
        self.client.post(self.event_url)
        data = json.loads(send.call_args.kwargs["data"])
        self.assertEqual(data["url"], f"/team/planning/#event-{self.event.pk}")
        self.assertIn("17h30", data["body"])
        self.assertNotIn(self.event.client.nom, data["body"])
        send.reset_mock()
        TeamMember.objects.create(name="Duplicate", email=self.member.email)
        self.assertEqual(self.client.post(self.event_url).status_code, 409)
        send.assert_not_called()
        self.event.status = "Refused"
        self.event.save(update_fields=["status"])
        self.assertEqual(self.client.post(self.event_url).status_code, 404)
