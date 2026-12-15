from django.db import migrations


PRODUCTS = (
    ("PanneauFontaine", "Panneau Fontaine", "Panneau fontaine", 200, "Panneau-fontaine.jpg"),
    ("Phonebooth", "Phonebooth audio", "Livre d’or audio", 50, "phonebooth.jpg"),
    ("VideoLivreOr", "Livre d'or video", "Livre d’or vidéo", 200, "Livre-dor-video.jpg"),
    ("LivreOr", "Livre d'or", "Livre d’or papier", 70, "Livre-dor.jpg"),
    ("PanneauBienvenue", "Panneau de bienvenue", "Panneau de bienvenue", 70, "Welcomeboard.jpg"),
    ("Holo3D", "Hologramme 3D", "Hologramme 3D", 50, "3dHolo.jpg"),
)


def promote(apps, schema_editor):
    entries = apps.get_model("quote_control", "CatalogEntry").objects.using(schema_editor.connection.alias)
    for code, old_name, name, price, image in PRODUCTS:
        product, created = entries.get_or_create(code=code, defaults={
            "kind": "product", "name": name, "price": price,
            "image_url": f"/static/img/{image}", "public_enabled": True,
        })
        if not created:
            product.kind = "product"
            product.auto_enabled = False
            if product.name == old_name:
                product.name = name
            if not product.image_url or (code == "VideoLivreOr" and product.image_url == "/static/img/livre-dor-video.jpg"):
                product.image_url = f"/static/img/{image}"
            product.save(update_fields=["kind", "auto_enabled", "name", "image_url"])
    entries.get_or_create(code="panneaux_xxl", defaults={
        "kind": "product", "name": "Panneau XXL", "price": 150, "public_enabled": True,
        "description": "Panneaux photo personnalisés de 2 × 1 m, disponibles de 1 à 6.",
        "image_url": "/static/img/panneaux-xxl-cinema-duo.webp",
    })


def reverse(apps, schema_editor):
    entries = apps.get_model("quote_control", "CatalogEntry").objects.using(schema_editor.connection.alias)
    entries.filter(code__in=[code for code, *_ in PRODUCTS], kind="product").update(kind="option")


class Migration(migrations.Migration):
    dependencies = [("quote_control", "0004_quote_product_lines")]
    operations = [migrations.RunPython(promote, reverse)]
