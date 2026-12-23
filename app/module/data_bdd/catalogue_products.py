"""Produits autonomes et lignes de prix des nouvelles demandes."""

GENERAL_PRODUCT_CODES = (
    "PanneauFontaine", "Phonebooth", "VideoLivreOr", "LivreOr",
    "PanneauBienvenue", "Holo3D",
)
XXL_CODE = "panneaux_xxl"
AI_BOOTH_CODE = "photobooth-ia"
PROMOTED_PRODUCT_CODES = (*GENERAL_PRODUCT_CODES, XXL_CODE)
PHOTO_OPTIONS = {
    "magnets": "Magnets photos",
    "PorteCles": "Porte-clés",
    "MagnetsSimple": "Magnets simples",
}
PHOTO_BOOTHS = {"Photobooth": "Photobooth", "Miroirbooth": "Miroirbooth"}


def selected_catalogue_products(option):
    if option is None:
        return set()
    return {code for code in PROMOTED_PRODUCT_CODES if getattr(option, code, False)}


def quote_product_lines(event):
    if not getattr(event, "pk", None):
        return {}
    lines = getattr(event, "quote_product_lines", None)
    if lines is None:
        return {}
    if "quote_product_lines" in getattr(event, "_prefetched_objects_cache", {}):
        return {line.product.code: line for line in lines.all()}
    return {line.product.code: line for line in lines.select_related("product")}


def sync_quote_product_lines(event, create_codes, public=False):
    """Mettre à jour les lignes sous le verrou du dossier, en gardant les prix convenus."""
    from quote_control.models import CatalogEntry, QuoteProductLine

    option = event.event_option
    selected_codes = selected_catalogue_products(option)
    existing_lines = {
        line.product.code: line for line in event.quote_product_lines.select_related("product")
    }
    new_codes = (selected_codes & create_codes) - existing_lines.keys()
    entries = CatalogEntry.objects.filter(code__in=new_codes, kind="product", active=True)
    if public:
        entries = entries.filter(public_enabled=True)
    entries = {entry.code: entry for entry in entries}
    if set(entries) != new_codes:
        raise ValueError("Un des produits sélectionnés n’est plus disponible.")

    for code, line in existing_lines.items():
        if code in PROMOTED_PRODUCT_CODES and code not in selected_codes:
            line.delete()
    for code in selected_codes & (existing_lines.keys() | entries.keys()):
        line = existing_lines.get(code)
        if line is None:
            entry = entries[code]
            line = QuoteProductLine(event=event, product=entry, label=entry.name, amount=entry.price)
        if code == XXL_CODE:
            if line.quantity != option.panneaux_xxl or line.pk is None:
                line.amount = option.panneaux_forfait
            line.quantity = option.panneaux_xxl
            line.discount = option.panneaux_remise or 0
        else:
            line.discount = getattr(option, f"{code}_reduc_prix") or 0
        if not 0 <= line.discount <= line.amount:
            raise ValueError(f"La remise de {line.label} doit être comprise entre 0 et {line.amount} €.")
        line.save()


def public_ai_booth():
    from django.db import DatabaseError
    from quote_control.models import CatalogEntry

    try:
        return CatalogEntry.objects.filter(
            code=AI_BOOTH_CODE, kind="product", active=True, public_enabled=True,
        ).first()
    except DatabaseError:
        return None


def photo_sources(booth, selected, quantities, submitted, *, existing=None):
    """Enregistrer le code et le libellé de la prestation qui fournit les photos."""
    assigned = {}
    existing = existing or {}
    for code, label in PHOTO_OPTIONS.items():
        if not quantities.get(code):
            continue
        choices = {key: name for key, name in PHOTO_BOOTHS.items() if key in selected}
        if code in booth.photo_option_codes:
            choices[AI_BOOTH_CODE] = booth.name
        previous = existing.get(code)
        if previous and previous["code"] == AI_BOOTH_CODE:
            choices.setdefault(AI_BOOTH_CODE, previous["label"])
        if not choices:
            raise ValueError(f"{label} : aucune prestation photo compatible.")
        source = submitted.get(f"photo_source_{code}")
        if not source and len(choices) == 1 and not previous:
            source = next(iter(choices))
        if source not in choices:
            raise ValueError(f"{label} : choisissez la prestation qui fournit les photos.")
        assigned[code] = {"code": source, "label": choices[source]}
    return assigned


def manual_quote_line(event, lines=None):
    if lines is None:
        lines = quote_product_lines(event)
    line = lines.get(AI_BOOTH_CODE)
    return line if line is not None and line.manual_pricing else None
