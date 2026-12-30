"""Lancer un parcours commercial dans Chromium avec base et mails de test."""
import json
import os
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from wsgiref.simple_server import make_server

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

RESULTS = Path("test-results/quote-flow")
MESSAGES = []
ADMIN_MESSAGES = []


def query_database(query):
    # Playwright utilise une boucle asyncio : exécuter l'ORM dans un autre thread.
    def run():
        from django.db import connections
        try:
            return query()
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(run).result()


def load_event():
    from app.models import Event

    return query_database(lambda: Event.objects.select_related("event_option").get())


class CapturedSMTP:
    """Capturer le mail construit par le véritable code, sans ouvrir de connexion."""
    def __init__(self, *args, **kwargs):
        pass

    def login(self, username, password):
        assert username == "crm@example.invalid"
        assert password == "not-a-production-password"

    def sendmail(self, sender, recipients, message):
        assert sender == "crm@example.invalid"
        if set(recipients) == {"contact@myselfiebooth-paris.fr"}:
            ADMIN_MESSAGES.append(BytesParser(policy=policy.default).parsebytes(message.encode("utf-8")))
        else:
            assert set(recipients) == {"client@example.invalid", "archive@example.invalid"}
            MESSAGES.append(message.encode("utf-8"))
        return {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.quit()

    def quit(self):
        pass


def check_received_mail(expected_total, expected_deposit, expected_quantity, expected_discount):
    message = BytesParser(policy=policy.default).parsebytes(MESSAGES[-1])
    assert message["To"] == "client@example.invalid"
    attachments = list(message.iter_attachments())
    assert len(attachments) == 1
    attachment = attachments[0]
    assert attachment.get_content_type() == "application/pdf"
    pdf_bytes = attachment.get_payload(decode=True)
    reader = PdfReader(BytesIO(pdf_bytes))
    text = "\n".join(page.extract_text() for page in reader.pages)
    assert f"Total :\n{expected_total} €" in text, text
    assert f"Un acompte de {expected_deposit} €" in text, text
    html = BeautifulSoup(message.get_body(preferencelist=("html",)).get_content(), "html.parser")
    assert html.select_one("b.acompte").get_text(strip=True) == f"{expected_deposit} €"
    if expected_quantity:
        option = load_event().event_option
        unit_price = option.panneaux_forfait / expected_quantity
        from app.module.devis_pdf.make_table import format_prix
        expected_line = [
            "Panneau XXL", format_prix(unit_price), str(expected_quantity),
            format_prix(expected_discount) if expected_discount else "",
            format_prix(option.panneaux_forfait - expected_discount),
        ]
        assert "\n".join(item for item in expected_line if item) in text, text
    else:
        assert "Panneau XXL" not in text
    stem = f"devis-{expected_total}"
    (RESULTS / f"{stem}.pdf").write_bytes(pdf_bytes)
    (RESULTS / f"{stem}.eml").write_bytes(MESSAGES[-1])
    return text


def run_browser(base_url):
    from django.db import close_old_connections
    from django.utils import timezone

    with sync_playwright() as playwright:
        executable = os.environ.get("CRM_E2E_BROWSER_EXECUTABLE")
        browser = playwright.chromium.launch(
            executable_path=executable,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route(
            "**/*",
            lambda route: route.continue_() if route.request.url.startswith(base_url + "/")
            else route.abort(),
        )
        google_tag_requests = []
        def stub_google_tag(route):
            google_tag_requests.append(route.request.url)
            route.fulfill(status=200, content_type="application/javascript", body="")

        page.route("https://www.googletagmanager.com/gtag/js?*", stub_google_tag)

        def analytics_events():
            return page.evaluate(
                "(window.dataLayer || []).filter(entry => entry[0] === 'event').map(entry => entry[1])"
            )

        try:
            assert page.goto(base_url + "/remerciement/").ok
            assert page.locator("#crm-analytics-consent").is_visible()
            assert not page.locator("[data-quote-confirmed]").count()
            assert analytics_events() == []
            assert not google_tag_requests
            page.locator("#crm-analytics-refuse").click()
            assert page.reload().ok
            assert not page.locator("#crm-analytics-consent").is_visible()
            assert analytics_events() == []
            assert not google_tag_requests

            page.locator("#crm-analytics-settings").click()
            page.locator("#crm-analytics-accept").click()
            assert analytics_events() == ["page_view"]
            assert page.goto(base_url + "/").ok
            assert page.locator("#client_how_find").input_value() == ""
            assert analytics_events() == ["page_view"]
            assert google_tag_requests
            audio = page.get_by_role("button", name="Livre d’or audio")
            assert audio.is_visible()
            page.locator("#nextStep").click()
            assert "au moins une prestation" in page.locator("#formMessage").inner_text()
            audio.press("Space")
            assert audio.get_attribute("aria-pressed") == "true"
            assert page.locator("#selectedProducts").input_value() == "Phonebooth"
            assert page.locator("#selectedOption").input_value() == ""
            assert "Livre d’or audio" in page.locator("#summaryProducts").inner_text()
            page.locator("#nextStep").click()
            assert page.locator(".wizard-step.active").get_attribute("data-title") == "Durée"
            page.locator("#prevStep").click()
            assert audio.get_attribute("aria-pressed") == "true"
            audio.click()
            page.locator('.selectable-image[data-value="Photobooth"]').click()
            page.locator(".panneaux-option img").scroll_into_view_if_needed()
            page.wait_for_function(
                "document.querySelector('.panneaux-option img').naturalWidth > 0"
            )
            assert not page.locator("#avec_panneaux").is_checked()
            for quantity, price in {1: 150, 2: 300, 3: 350, 4: 400, 5: 450, 6: 500}.items():
                page.locator(f'.panneau-choice[data-quantite="{quantity}"]').click()
                assert page.locator("#panneaux_xxl").input_value() == str(quantity)
                assert f"{price} €" in page.locator(".panneaux-selection").inner_text()
            page.locator('.panneau-choice[data-quantite="0"]').click()
            assert "Panneau XXL" not in page.locator("#summaryProducts").inner_text()
            page.locator(".panneaux-toggle").click()
            assert page.locator("#panneaux_xxl").input_value() == "4"
            page.screenshot(path=str(RESULTS / "option-client.png"))
            page.locator("#nextStep").click()
            assert page.locator("#relatedOptionsStep").is_visible()
            page.locator("#nextStep").click()
            page.locator("#nextStep").click()
            fields = {
                "nom": "Essai", "prenom": "Camille", "mail": "client@example.invalid",
                "numero_telephone": "0100000000",
                "date_evenement": str(timezone.localdate() + timedelta(days=60)),
                "adresse_evenement": "1 rue du Test", "ville_evenement": "Paris",
                "code_postal_evenement": "75000",
            }
            for name, value in fields.items():
                page.locator("#id_" + name).fill(value)
            page.locator("#client_how_find").select_option("INSTAGRAM")
            page.locator("#submitStep").click()
            page.locator("#btn-confirm").wait_for()
            assert not ADMIN_MESSAGES
            assert "Panneau XXL × 4 — 400 €" in page.locator("body").inner_text()

            # Vérifier que le retour ne perd pas la quantité choisie.
            page.locator(".btn-edit-custom").click()
            assert page.locator("#client_how_find").input_value() == "INSTAGRAM"
            assert page.locator("#panneaux_xxl").input_value() == "4"
            assert page.locator("#avec_panneaux").is_checked()
            assert page.locator('.selectable-image[data-value="Photobooth"]').evaluate(
                "(card) => card.classList.contains('selected')"
            )
            for _ in range(3):
                page.locator("#nextStep").click()
            page.locator("#submitStep").click()
            page.locator("#btn-confirm").click()
            page.wait_for_url("**/remerciement/")
            assert analytics_events() == ["page_view", "generate_lead"]
            assert page.reload().ok
            assert analytics_events() == ["page_view"]
            close_old_connections()
            event = load_event()
            assert event.event_option.panneaux_xxl == 4
            assert event.event_option.panneaux_forfait == 400
            assert event.event_option.get_selected_options() == "4 panneaux XXL"
            assert len(ADMIN_MESSAGES) == 1
            alert = ADMIN_MESSAGES[0]
            assert alert["To"] == "contact@myselfiebooth-paris.fr"
            assert "Nouvelle demande de devis" in alert["Subject"]
            assert str(event.num_devis) in alert["Subject"]
            assert "Particulier" in alert["Subject"]
            assert "J−60" in alert["Subject"]
            dossier_url = f"https://reservation.myselfiebooth-paris.fr/backend/info-event/{event.pk}/"
            alert_text = alert.get_body(preferencelist=("plain",)).get_content()
            assert dossier_url in alert_text
            assert "Produits : Photobooth" in alert_text
            assert "× 4" in alert_text
            assert "Options : Aucune option sélectionnée" in alert_text
            alert_html = BeautifulSoup(alert.get_body(preferencelist=("html",)).get_content(), "html.parser")
            assert "Particulier" in alert_html.get_text()
            assert "J−60" in alert_html.get_text()
            assert alert_html.find("a", href=dossier_url).get_text(strip=True) == "Ouvrir le dossier CRM"

            detail_url = f"{base_url}/backend/info-event/{event.id}/"
            assert page.goto(detail_url).ok
            page.locator("#panneaux_remise").fill("25")
            page.locator("#event-save-button").press("Enter")
            page.wait_for_function("document.querySelector('#prix_proposed')?.value === '775'")
            page.screenshot(path=str(RESULTS / "fiche-crm.png"))

            def send_quote(total, deposit, quantity=4, discount=25):
                previous = len(MESSAGES)
                page.locator('form[action*="confirmation/envoi-mail"] button').press("Enter")
                page.locator('form[action*="/envoi-mail/"] button').press("Enter")
                page.get_by_text("E-mail envoyé", exact=True).wait_for()
                assert len(MESSAGES) == previous + 1
                close_old_connections()
                saved = load_event()
                assert saved.prix_proposed == total
                assert saved.status == "Sended"
                check_received_mail(total, deposit, quantity, discount)
                assert page.goto(detail_url).ok

            send_quote(775, 100)

            # Même calcul dans la facture téléchargée par sa véritable route.
            response = page.request.get(
                f"{base_url}/backend/info-event/generate-facture-pdf/{event.id}/"
            )
            assert response.ok
            invoice = response.body()
            invoice_text = "\n".join(
                part.extract_text() for part in PdfReader(BytesIO(invoice)).pages
            )
            assert "Panneau XXL" in invoice_text and "775 €" in invoice_text
            (RESULTS / "facture-775.pdf").write_bytes(invoice)

            # Rejeter une remise trop élevée avant la sauvegarde.
            data = page.locator("#event-update-form").evaluate(
                "(form) => Object.fromEntries(new FormData(form))"
            )
            data["panneaux_remise"] = "401"
            rejected = page.request.post(
                f"{base_url}/backend/info-event/event/update/{event.id}/", form=data,
            )
            assert rejected.status == 400
            close_old_connections()
            assert load_event().event_option.panneaux_remise == 25

            # Contrôler les quatre bornes sur de véritables mails et PDF.
            for total, deposit in [(1000, 150), (999, 100), (600, 100), (599, 50)]:
                page.locator("#prix_brut").fill("650")
                page.locator("#reduc_product").fill("50")
                page.locator("#panneaux_remise").fill("0")
                page.locator("#reduc_all").fill(str(1000 - total))
                page.locator("#event-save-button").press("Enter")
                page.wait_for_function(
                    f"document.querySelector('#prix_proposed')?.value === '{total}'"
                )
                send_quote(total, deposit, discount=0)

            # Supprimer l'option et vérifier son absence du devis reçu.
            page.locator("#panneaux_xxl").select_option("0")
            page.locator("#prix_brut").fill("450")
            page.locator("#reduc_all").fill("0")
            page.locator("#event-save-button").press("Enter")
            page.wait_for_function("document.querySelector('#prix_proposed')?.value === '400'")
            send_quote(400, 50, quantity=0, discount=0)
            close_old_connections()
            option = load_event().event_option
            assert option.panneaux_xxl == 0 and option.panneaux_remise == 0

            from app.models import Event
            from quote_control.models import CatalogEntry

            ai_url = base_url + "/?prestations=photobooth-ia,inconnue"
            ai_card = page.locator('.selectable-image[data-value="photobooth-ia"]')
            assert page.goto(ai_url).ok
            assert ai_card.count() == 0
            query_database(lambda: CatalogEntry.objects.filter(code="photobooth-ia").update(
                active=True, public_enabled=True, photo_option_codes=["magnets"],
            ))
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.goto(ai_url).ok
            assert ai_card.get_attribute("aria-pressed") == "true"
            assert page.locator(".product-grid .selectable-image[data-value='photobooth-ia']").count() == 0
            assert page.locator(".general-options-list .featured-ai-option[data-value='photobooth-ia']").count() == 1
            assert ai_card.locator("img").get_attribute("src").endswith("photobooth-ia-mariage.webp")
            assert ai_card.bounding_box()["width"] >= 0.95 * page.locator(".general-options-list").bounding_box()["width"]
            assert page.locator("#selectedImages").input_value() == "photobooth-ia"
            assert page.goto(base_url + "/?source=site-internet&options=photobooth-ia").ok
            assert page.locator("#client_how_find").input_value() == "SITE INTERNET"
            assert ai_card.get_attribute("aria-pressed") == "true"
            assert page.locator("#selectedImages").input_value() == "photobooth-ia"
            assert page.locator("#selectedOption").input_value() == ""
            assert page.locator("#heureRange").is_disabled()
            page.locator('.selectable-image[data-value="Photobooth"]').click()
            page.locator("#nextStep").click()
            page.locator('[data-target="MagnetsRange"][data-value="100"]').click()
            source = page.locator('[name="photo_source_magnets"]')
            assert source.is_visible()
            page.locator("#nextStep").click()
            assert "fournit les photos" in page.locator("#formMessage").inner_text()
            source.select_option("photobooth-ia")
            page.locator("#nextStep").click()
            page.locator("#nextStep").click()
            for name, value in fields.items():
                page.locator("#id_" + name).fill(value)
            page.locator("#submitStep").click()
            page.locator("#btn-confirm").wait_for()
            assert "Photos : Photobooth IA" in page.locator("body").inner_text()
            assert "SITE INTERNET" in page.locator("body").inner_text()
            before_mail, before_alert = len(MESSAGES), len(ADMIN_MESSAGES)
            page.locator("#btn-confirm").click()
            page.wait_for_url("**/remerciement/")
            assert len(MESSAGES) == before_mail + 1
            assert len(ADMIN_MESSAGES) == before_alert + 1
            acknowledgement = BytesParser(policy=policy.default).parsebytes(MESSAGES[-1])
            assert not list(acknowledgement.iter_attachments())
            assert "demande de devis" in acknowledgement["Subject"]
            close_old_connections()
            ai_event = query_database(lambda: Event.objects.exclude(pk=event.pk).get())
            assert ai_event.prix_proposed is None
            assert query_database(lambda: ai_event.quote_product_lines.get(product__code="photobooth-ia").amount) is None
            assert not errors, errors
            return {"mails_captures": len(MESSAGES), "alertes_internes": len(ADMIN_MESSAGES), "bornes_acompte": [599, 600, 999, 1000], "photobooth_ia": "demande mixte sur mobile, tarif absent"}
        except Exception:
            try:
                page.screenshot(path=str(RESULTS / "echec.png"), timeout=3000)
            except Exception:
                pass
            raise
        finally:
            browser.close()


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    report = {"status": "failed"}
    with TemporaryDirectory(prefix="crm-e2e-") as directory:
        os.environ["CRM_E2E_SQLITE_PATH"] = str(Path(directory) / "test.sqlite3")
        os.environ["DJANGO_SETTINGS_MODULE"] = "tests_e2e.settings"
        import django
        django.setup()
        from tests_e2e.boundaries import install_boundaries
        install_boundaries()
        from django.core.management import call_command
        from django.core.wsgi import get_wsgi_application
        from django.db import connections

        call_command("migrate", run_syncdb=True, verbosity=0)
        with patch("smtplib.SMTP_SSL", CapturedSMTP), patch(
            "smtplib.SMTP", side_effect=AssertionError("SMTP réel interdit")
        ), patch(
            "requests.sessions.Session.request",
            side_effect=AssertionError("Appel HTTP externe interdit dans le test"),
        ):
            server = make_server("127.0.0.1", 0, get_wsgi_application())
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                report.update(run_browser(f"http://127.0.0.1:{server.server_port}"))
                report["status"] = "passed"
            finally:
                server.shutdown()
                worker.join(timeout=5)
                server.server_close()
                connections.close_all()
                (RESULTS / "resultat.json").write_text(
                    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
                )
    print("Parcours validé : formulaire, CRM, facture, mails capturés et devis PDF.")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
