from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError


def promote(apps, schema_editor):
    entries = apps.get_model("quote_control", "CatalogEntry").objects.using(schema_editor.connection.alias)
    entry, _ = entries.get_or_create(
        code="photobooth-ia",
        defaults={"kind": "product", "name": "Photobooth IA", "active": False},
    )
    entries.filter(pk=entry.pk).update(
        kind="product", active=False, public_enabled=False, auto_enabled=False,
    )


def revert(apps, schema_editor):
    database = schema_editor.connection.alias
    lines = apps.get_model("quote_control", "QuoteProductLine").objects.using(database)
    if lines.filter(manual_pricing=True).exists():
        raise IrreversibleError("Des devis Photobooth IA existent. Conservez les données et le schéma.")
    entries = apps.get_model("quote_control", "CatalogEntry").objects.using(database)
    entries.filter(code="photobooth-ia").update(kind="option", active=False, public_enabled=False)


class Migration(migrations.Migration):
    dependencies = [("quote_control", "0005_promote_general_products")]

    operations = [
        migrations.AddField("catalogentry", "photo_option_codes", models.JSONField(blank=True, default=list)),
        migrations.AddField("catalogentry", "display_order", models.PositiveSmallIntegerField(default=0)),
        migrations.AddField("catalogentry", "equipment_capacity", models.PositiveSmallIntegerField(blank=True, null=True)),
        migrations.AlterField("quoteproductline", "amount", models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField("quoteproductline", "manual_pricing", models.BooleanField(default=False)),
        migrations.AddField("quoteproductline", "photo_sources", models.JSONField(blank=True, default=dict)),
        migrations.AddField("quoteproductline", "approved_quote", models.JSONField(blank=True, null=True)),
        migrations.AddField("quoteproductline", "sent_quote", models.JSONField(blank=True, null=True)),
        migrations.RunPython(promote, revert),
    ]
