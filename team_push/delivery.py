import base64
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from pywebpush import WebPushException, webpush


def vapid_key_path():
    return Path(getattr(settings, "TEAM_PUSH_KEY_PATH", settings.BASE_DIR / ".team-push-vapid.pem"))


def vapid_public_key():
    try:
        private_key = serialization.load_pem_private_key(vapid_key_path().read_bytes(), password=None)
        if isinstance(private_key, ec.EllipticCurvePrivateKey) and private_key.curve.name == "secp256r1":
            public_key = private_key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
            )
            return base64.urlsafe_b64encode(public_key).decode("ascii").rstrip("=")
    except (OSError, ValueError, TypeError):
        return None


def endpoint_hash(endpoint):
    if not isinstance(endpoint, str) or not re.fullmatch(r"[!-~]{1,2048}", endpoint):
        return None
    try:
        parsed = urlsplit(endpoint)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or parsed.netloc.lower() not in {host, f"{host}:443"}:
            return None
    except ValueError:
        return None
    if parsed.fragment or not parsed.path:
        return None
    if not (host in {
        "web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com",
    } or host.endswith(".push.apple.com")):
        return None
    return hashlib.sha256(endpoint.encode("ascii")).hexdigest()


def subscription_keys(keys):
    if not isinstance(keys, dict):
        return None
    p256dh, auth = keys.get("p256dh"), keys.get("auth")
    if not (
        isinstance(p256dh, str) and re.fullmatch(r"[A-Za-z0-9_-]{87}", p256dh)
        and isinstance(auth, str) and re.fullmatch(r"[A-Za-z0-9_-]{22}", auth)
    ):
        return None
    try:
        point = base64.urlsafe_b64decode(p256dh + "=")
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except ValueError:
        return None
    return {"p256dh": p256dh, "auth": auth}


class PushSession(requests.Session):
    def post(self, url, **kwargs):
        return super().post(url, **kwargs, allow_redirects=False)


def deliver(devices, payload):
    accepted, expired, failed = 0, 0, 0
    data = json.dumps(payload, ensure_ascii=False)
    with PushSession() as session:
        for device in devices:
            if endpoint_hash(device.endpoint) != device.endpoint_hash:
                failed += 1
                continue
            try:
                webpush(
                    subscription_info={
                        "endpoint": device.endpoint,
                        "keys": {"p256dh": device.p256dh, "auth": device.auth},
                    },
                    data=data,
                    vapid_private_key=str(vapid_key_path()),
                    vapid_claims={"sub": "mailto:contact@myselfiebooth-paris.fr"},
                    ttl=300,
                    timeout=5,
                    requests_session=session,
                )
                accepted += 1
            except WebPushException as exc:
                if exc.response is not None and exc.response.status_code in {404, 410}:
                    type(device).objects.filter(
                        pk=device.pk, p256dh=device.p256dh, auth=device.auth,
                    ).delete()
                    expired += 1
                else:
                    failed += 1
            except (requests.RequestException, OSError, ValueError):
                failed += 1
    return {"accepted": accepted, "expired": expired, "failed": failed}
