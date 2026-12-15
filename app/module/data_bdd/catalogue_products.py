"""Produits autonomes et lignes de prix des nouvelles demandes."""

GENERAL_PRODUCT_CODES = (
    "PanneauFontaine", "Phonebooth", "VideoLivreOr", "LivreOr",
    "PanneauBienvenue", "Holo3D",
)
XXL_CODE = "panneaux_xxl"
PROMOTED_PRODUCT_CODES = (*GENERAL_PRODUCT_CODES, XXL_CODE)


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
        if code not in selected_codes:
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
