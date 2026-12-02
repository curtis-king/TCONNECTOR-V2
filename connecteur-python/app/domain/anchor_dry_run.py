"""Dry-run de l'ancrage comptable (LECTURE SEULE) : attendu vs payload vs comptabilite.

Pour une facture de vente Sage, applique l'ancrage (meme avec le drapeau eteint), construit
le payload SFEC puis le valide, sans rien certifier, ecrire ni appeler SFEC. Le resultat
est une ligne a plat par facture, utilisable en CSV par le comptable.

Statuts :
  prete     : payload valide, rien a signaler ;
  a_revoir  : payload valide, mais des lignes a 0 ont ete retirees : le comptable les revoit ;
  erreur    : l'ancrage s'applique mais le payload a encore des erreurs (hors destinataire) ;
  bloquee   : arbitrage comptable requis (groupe D/E, taxe inconnue, lignes != HT...).
"""
from app.domain import accounting_anchor as anchor_mod
from app.integration.sfec import endpoints

STATUSES = ("prete", "a_revoir", "erreur", "bloquee")

COLUMNS = (
    "numero", "tiers_nom", "groupe", "statut",
    "ttc_compta", "ht_compta", "tva_compta", "centime_compta",
    "total_payload", "subtotal_payload", "tva_payload", "centime_payload", "ecart_total",
    "items_payload", "lignes_sage", "lignes_retirees",
    "a_revoir", "blocages", "erreurs", "erreurs_destinataire",
)


def _is_recipient(message):
    return str(message).startswith("recipient")


def dry_run_invoice(invoice, reader=None):
    """Ligne de rapport (dict `COLUMNS`) pour une facture de vente d'origine Sage."""
    invoice = dict(invoice)
    invoice.setdefault("source", "sage")
    anchored = anchor_mod.anchor(invoice, reader=reader, force=True)
    meta = anchored.get(anchor_mod.ANCHOR_KEY)
    row = {key: "" for key in COLUMNS}
    row.update(numero=invoice.get("numero", ""), tiers_nom=invoice.get("tiers_nom", ""),
               lignes_sage=len(invoice.get("lignes") or []))
    if not meta:
        row["statut"] = "hors perimetre"
        return row

    accounting = meta.get("accounting") or {}
    row.update(groupe=meta.get("group") or "", ttc_compta=accounting.get("ttc", ""),
               ht_compta=accounting.get("ht", ""), tva_compta=accounting.get("tva", ""),
               centime_compta=accounting.get("centime", ""))
    review = [item["message"] for item in meta.get("review") or []]
    row["a_revoir"] = " | ".join(review)
    row["lignes_retirees"] = len(review)
    blockers = list(meta.get("blockers") or [])
    row["blocages"] = " | ".join(blockers)

    payload = endpoints.db_invoice_to_sfec(anchored)
    errors = endpoints.validate_sfec_payload(payload)
    if not blockers:
        errors = errors + endpoints.check_sage_totals(anchored, payload)
    fiscal = [e for e in errors if not _is_recipient(e)]
    row.update(
        total_payload=payload.get("total_amount"), subtotal_payload=payload.get("subtotal"),
        tva_payload=payload.get("total_tax_amount"),
        centime_payload=payload.get("additional_cent_tax"),
        items_payload=len(payload.get("items") or []),
        erreurs=" | ".join(fiscal),
        erreurs_destinataire=" | ".join(e for e in errors if _is_recipient(e)))
    if accounting and payload.get("total_amount") is not None:
        row["ecart_total"] = round(float(payload["total_amount"]) - float(accounting.get("ttc", 0)), 2)

    if blockers:
        row["statut"] = "bloquee"
    elif fiscal:
        row["statut"] = "erreur"
    elif review:
        row["statut"] = "a_revoir"
    else:
        row["statut"] = "prete"
    return row
