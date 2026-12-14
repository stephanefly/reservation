import os
from tempfile import NamedTemporaryFile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management.base import BaseCommand, CommandError

from team_push.delivery import vapid_key_path, vapid_public_key


class Command(BaseCommand):
    help = "Initialise la clé Web Push du planning sans remplacer une clé existante."

    def handle(self, *args, **options):
        path = vapid_key_path()
        try:
            if not path.exists():
                key = ec.generate_private_key(ec.SECP256R1())
                with NamedTemporaryFile(dir=path.parent) as temp:
                    temp.write(key.private_bytes(
                        serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption(),
                    ))
                    temp.flush()
                    try:
                        os.link(temp.name, path)
                    except FileExistsError:
                        pass
            if not vapid_public_key():
                raise CommandError("La clé Web Push existante est illisible ou invalide.")
        except OSError as exc:
            raise CommandError("Impossible d'initialiser la clé Web Push.") from exc
        self.stdout.write(self.style.SUCCESS("Clé Web Push prête."))
