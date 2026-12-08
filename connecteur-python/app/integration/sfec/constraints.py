"""Diagnostic lisible des contraintes SFEC d'une facture.

Le rapport ne rejoue pas les regles : il appelle les validateurs utilises
par la certification (`validate_sfec_payload` et `check_sage_totals`) puis
rattache chaque message d'erreur au champ qui l'a produit. Les champs sans
erreur sont presentes comme valides, ce qui donne un tableau exploitable
sans dupliquer la logique de validation.

Aucun appel SFEC n'est effectue et aucune donnee n'est ecrite.
"""

import re

from app.config.manager import get_config
from app.domain import accounting_anchor
from app.integration.sfec.endpoints import (
    check_sage_totals,
    sqlite_invoice_to_sfec,
    validate_sfec_payload,
)

SECTION_LABELS = {
    "invoice": "Facture",
    "recipient": "Destinataire",
    "items": "Lignes",
    "review": "A revoir par le comptable",
    "totals": "Totaux",
    "sage": "Controles Sage",
    "credit_note": "Avoir",
    "other": "Autres controles",
}

SECTION_ORDER = (
    "invoice", "recipient", "items", "review", "totals", "sage", "credit_note", "other",
)

STATUS_ORDER = {"ko": 0, "warn": 1, "ok": 2, "na": 3}


# ---------------------------------------------------------------------------
# Utilitaires
# ---------------------------------------------------------------------------
def _text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "oui" if value else "non"
    return str(value)


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _json_safe(value):
    """Rend une valeur serialisable par Flask (Decimal, dates...)."""
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _max_additional_tax_rate():
    try:
        cfg = get_config().get("validation", {}) or {}
        return float(cfg.get("max_additional_tax_rate", 10.0))
    except (TypeError, ValueError, AttributeError):
        return 10.0


def _has_unusual_additional_tax(payload):
    max_rate = _max_additional_tax_rate()
    for tax in payload.get("additional_taxes") or []:
        if _as_float(tax.get("tax_rate")) > max_rate:
            return True
    return False


def _item(payload, index):
    items = payload.get("items") or []
    if 0 <= index < len(items) and isinstance(items[index], dict):
        return items[index]
    return None


def _item_value(payload, index, field):
    item = _item(payload, index)
    if item is None:
        return ""
    return _text(item.get(field))


def normalize_invoice(invoice):
    """Uniformise les champs Sage / miroir / cache avant diagnostic.

    Le cache Sage expose `nom_tiers` et `recipient_*`, le miroir SQLite
    expose `tiers_*` : le payload SFEC attend la seconde forme.
    """
    inv = dict(invoice or {})
    aliases = {
        "tiers_code": ("tiers_code", "code_tiers"),
        "tiers_nom": ("tiers_nom", "nom_tiers"),
        "tiers_niu": ("tiers_niu", "recipient_niu"),
        "tiers_telephone": ("tiers_telephone", "recipient_phone"),
        "tiers_email": ("tiers_email", "recipient_email"),
        "tiers_adresse": ("tiers_adresse", "recipient_address"),
        "tiers_type": ("tiers_type", "recipient_type_raw"),
        "sage_type": ("sage_type", "do_type_raw"),
    }
    for target, sources in aliases.items():
        if inv.get(target) not in (None, ""):
            continue
        for source in sources:
            if inv.get(source) not in (None, ""):
                inv[target] = inv[source]
                break
    if inv.get("sage_domaine") in (None, ""):
        inv["sage_domaine"] = 0
    if not inv.get("sage_piece"):
        inv["sage_piece"] = inv.get("numero")
    if not inv.get("type_doc"):
        inv["type_doc"] = "vente"
    return inv


# ---------------------------------------------------------------------------
# Catalogue des controles
# ---------------------------------------------------------------------------
def _rule(section, field, label, pattern, expected="", actual=None,
          applies=None, na_message="Non applicable"):
    return {
        "section": section,
        "field": field,
        "label": label,
        "pattern": re.compile(pattern),
        "expected": expected,
        "actual": actual,
        "applies": applies,
        "na_message": na_message,
        "group": None,
        "line": None,
    }


def _build_rules(payload, invoice):
    rules = []

    def add(*args, **kwargs):
        rules.append(_rule(*args, **kwargs))

    def add_item(*args, **kwargs):
        add(*args, **kwargs)
        match = re.match(r"^(items\[\d+\])", str(args[1] if len(args) > 1 else ""))
        if match:
            rules[-1]["group"] = match.group(1)
            rules[-1]["line"] = int(match.group(1)[6:-1]) + 1

    # -- Facture -----------------------------------------------------------
    add("invoice", "invoice_type", "Type de facture",
        r"^invoice_type invalide",
        "salesInvoice, creditNote ou creditNoteOnAccount",
        lambda p, i: _text(p.get("invoice_type")))
    add("invoice", "currency", "Devise",
        r"^currency",
        "XAF, USD ou EUR",
        lambda p, i: _text(p.get("currency")))
    add("invoice", "payment_method", "Mode de paiement",
        r"^payment_method",
        "cash, bank_transfer, card, mobile_money, cheque ou credit",
        lambda p, i: _text(p.get("payment_method")))
    for field, limit, label in (
        ("invoice_subject", 100, "Objet de la facture"),
        ("payment_reference", 100, "Reference de paiement"),
        ("notes", 500, "Notes"),
        ("external_credit_note_number", 100, "Numero externe de l'avoir"),
    ):
        add("invoice", field, label,
            r"^{} trop long".format(re.escape(field)),
            "<= {} caracteres".format(limit),
            lambda p, i, f=field: _text(p.get(f)),
            lambda p, i, f=field: bool(_text(p.get(f))),
            "Champ vide (optionnel)")

    # -- Destinataire ------------------------------------------------------
    add("recipient", "recipient_type", "Type de destinataire",
        r"^recipient_type invalide",
        "business, individual, government ou foreign",
        lambda p, i: _text(p.get("recipient_type")))
    add("recipient", "recipient_name", "Nom du destinataire",
        r"^recipient_name",
        "non vide, <= 100 caracteres",
        lambda p, i: _text(p.get("recipient_name")))
    add("recipient", "recipient_niu", "NIU du destinataire",
        r"^recipient_niu",
        "16 ou 17 caracteres, requis pour business",
        lambda p, i: _text(p.get("recipient_niu")),
        lambda p, i: (bool(_text(p.get("recipient_niu")))
                      or _text(p.get("recipient_type")) == "business"))
    add("recipient", "recipient_phone", "Telephone du destinataire",
        r"^recipient_phone",
        "requis pour business/government/foreign",
        lambda p, i: _text(p.get("recipient_phone")),
        lambda p, i: (bool(_text(p.get("recipient_phone")))
                      or _text(p.get("recipient_type"))
                      in ("business", "government", "foreign")))
    add("recipient", "recipient_email", "Email du destinataire",
        r"^recipient_email",
        "requis pour business/government/foreign, format valide, <= 250",
        lambda p, i: _text(p.get("recipient_email")),
        lambda p, i: (bool(_text(p.get("recipient_email")))
                      or _text(p.get("recipient_type"))
                      in ("business", "government", "foreign")))
    add("recipient", "recipient_rccm", "RCCM du destinataire",
        r"^recipient_rccm trop long",
        "<= 100 caracteres",
        lambda p, i: _text(p.get("recipient_rccm")),
        lambda p, i: bool(_text(p.get("recipient_rccm"))),
        "Champ vide (optionnel)")
    add("recipient", "recipient_address", "Adresse du destinataire",
        r"^recipient_address trop long",
        "<= 250 caracteres",
        lambda p, i: _text(p.get("recipient_address")),
        lambda p, i: bool(_text(p.get("recipient_address"))),
        "Champ vide (optionnel)")

    # -- Lignes ------------------------------------------------------------
    add("items", "items", "Nombre de lignes",
        r"^items: au moins 1 ligne requise",
        ">= 1 ligne",
        lambda p, i: str(len(p.get("items") or [])))

    for index, item in enumerate(payload.get("items") or []):
        prefix = "items[{}]".format(index)
        line_label = "Ligne {}".format(index + 1)
        if not isinstance(item, dict):
            add_item("items", prefix, line_label,
                r"^{} invalide$".format(re.escape(prefix)),
                "objet ligne valide",
                lambda p, i, n=index: _text((p.get("items") or [])[n]))
            continue
        add_item("items", prefix + ".unit_price", line_label + " - Prix unitaire",
            r"^{}\.unit_price".format(re.escape(prefix)),
            ">= 1",
            lambda p, i, n=index: _item_value(p, n, "unit_price"))
        add_item("items", prefix + ".quantity", line_label + " - Quantite",
            r"^{}\.quantity".format(re.escape(prefix)),
            ">= 1",
            lambda p, i, n=index: _item_value(p, n, "quantity"))
        add("items", prefix + ".tax_rate", line_label + " - Taux de TVA",
            r"^{}\.tax_rate".format(re.escape(prefix)),
            "0, 5 ou 18",
            lambda p, i, n=index: _item_value(p, n, "tax_rate"))
        add("items", prefix + ".subtotal", line_label + " - Sous-total",
            r"^{}\.subtotal".format(re.escape(prefix)),
            ">= 0",
            lambda p, i, n=index: _item_value(p, n, "subtotal"))
        add("items", prefix + ".discount_amount",
            line_label + " - Remise",
            r"^{}\.discount_amount".format(re.escape(prefix)),
            ">= 0 et <= sous-total",
            lambda p, i, n=index: _item_value(p, n, "discount_amount"))
        add("items", prefix + ".amount_after_discount",
            line_label + " - Net apres remise",
            r"^{}\.amount_after_discount".format(re.escape(prefix)),
            "= sous-total",
            lambda p, i, n=index: _item_value(p, n, "amount_after_discount"))
        add("items", prefix + ".tax_amount", line_label + " - Montant TVA",
            r"^{}\.tax_amount".format(re.escape(prefix)),
            ">= 0",
            lambda p, i, n=index: _item_value(p, n, "tax_amount"))
        add("items", prefix + ".net_amount", line_label + " - Net",
            r"^{}\.net_amount".format(re.escape(prefix)),
            "= sous-total + TVA",
            lambda p, i, n=index: _item_value(p, n, "net_amount"))
        add("items", prefix + ".total_amount", line_label + " - Total",
            r"^{}\.total_amount".format(re.escape(prefix)),
            "= net et > 0",
            lambda p, i, n=index: _item_value(p, n, "total_amount"))
        add("items", prefix + ".designation", line_label + " - Designation",
            r"^{}\.designation".format(re.escape(prefix)),
            "non vide, <= 255 caracteres",
            lambda p, i, n=index: _item_value(p, n, "designation"))
        add("items", prefix + ".type", line_label + " - Type de ligne",
            r"^{}\.type".format(re.escape(prefix)),
            "product ou service",
            lambda p, i, n=index: _item_value(p, n, "type"))

    # -- Totaux ------------------------------------------------------------
    add("totals", "total_amount", "Total de la facture > 0",
        r"^total_amount doit etre > 0",
        "> 0",
        lambda p, i: _text(p.get("total_amount")))
    add("totals", "total_amount", "Total = lignes + centimes + taxes",
        r"^total_amount=.* != somme des lignes",
        "= somme des lignes + centimes + taxes additionnelles",
        lambda p, i: _text(p.get("total_amount")))
    add("totals", "total_amount", "Coherence globale du total",
        r"^Incoherence totaux",
        "total = sous-total + TVA + centimes + taxes",
        lambda p, i: _text(p.get("total_amount")))
    add("totals", "subtotal", "Sous-total = somme des lignes",
        r"^subtotal .* != somme des lignes",
        "= somme des lignes",
        lambda p, i: _text(p.get("subtotal")))
    add("totals", "total_line_discount_amount",
        "Total des remises de ligne",
        r"^total_line_discount_amount",
        "= somme des remises de ligne",
        lambda p, i: _text(p.get("total_line_discount_amount")))
    add("totals", "total_tax_amount", "Ventilation de la TVA",
        r"^total_tax_amount",
        "= total_tax_t_amount + total_tax_r_amount",
        lambda p, i: _text(p.get("total_tax_amount")))
    add("totals", "total_exempt_amount", "Montant exonere",
        r"^total_exempt_amount negatif",
        ">= 0",
        lambda p, i: _text(p.get("total_exempt_amount")))
    add("totals", "total_tax_t_amount", "TVA taux normal / reduit",
        r"^total_tax_t_amount/total_tax_r_amount negatifs",
        ">= 0",
        lambda p, i: "{} / {}".format(
            _text(p.get("total_tax_t_amount")),
            _text(p.get("total_tax_r_amount"))))
    add("totals", "amount_due", "Reste a payer",
        r"^amount_due",
        ">= 0 et <= total_amount",
        lambda p, i: _text(p.get("amount_due")))

    # -- Controles Sage ----------------------------------------------------
    add("sage", "montant_ht", "HT Sage",
        r"^HT Sage absent ou nul",
        "> 0",
        lambda p, i: _text(i.get("montant_ht")),
        lambda p, i: _as_float(i.get("montant_ttc")) > 0,
        "TTC Sage absent : controle non execute")
    add("sage", "montant_ttc", "TTC Sage = TTC calcule",
        r"^TTC Sage=",
        "ecart <= tolerance",
        lambda p, i: "Sage={} / calcule={}".format(
            _text(i.get("montant_ttc")), _text(p.get("total_amount"))),
        lambda p, i: (_as_float(i.get("montant_ttc")) > 0
                      and _as_float(i.get("montant_ht")) > 0
                      and not _has_unusual_additional_tax(p)),
        "Controle non execute (TTC/HT absent ou taxe hors seuil)")
    add("sage", "additional_taxes", "Taxe additionnelle",
        r"^Taxe additionnelle inhabituelle",
        "taux <= maximum configure",
        lambda p, i: _text(p.get("additional_taxes")),
        lambda p, i: (bool(p.get("additional_taxes"))
                      and _as_float(i.get("montant_ttc")) > 0
                      and _as_float(i.get("montant_ht")) > 0),
        "Aucune taxe additionnelle")

    # -- Avoir -------------------------------------------------------------
    add("credit_note", "reference_invoice_id", "Facture d'origine",
        r"^reference_invoice_id",
        "requis pour un avoir",
        lambda p, i: _text(p.get("reference_invoice_id")),
        lambda p, i: _text(p.get("invoice_type"))
        in ("creditNote", "creditNoteOnAccount"),
        "Facture de vente : non applicable")
    add("credit_note", "external_credit_note_number",
        "Numero externe de l'avoir",
        r"^external_credit_note_number requis",
        "requis pour un avoir",
        lambda p, i: _text(p.get("external_credit_note_number")),
        lambda p, i: _text(p.get("invoice_type")) == "creditNote",
        "Facture de vente : non applicable")
    add("credit_note", "original_sfec_invoice_number",
        "Numero SFEC de la facture d'origine",
        r"^original_sfec_invoice_number",
        "requis pour un avoir",
        lambda p, i: _text(p.get("original_sfec_invoice_number")),
        lambda p, i: _text(p.get("invoice_type")) == "creditNote",
        "Facture de vente : non applicable")

    return rules


def _applies(rule, payload, invoice):
    applies = rule.get("applies")
    if applies is None:
        return True
    try:
        return bool(applies(payload, invoice))
    except (KeyError, IndexError, TypeError, AttributeError):
        return True


def _actual(rule, payload, invoice):
    getter = rule.get("actual")
    if getter is None:
        return ""
    try:
        return _text(getter(payload, invoice))
    except (KeyError, IndexError, TypeError, AttributeError):
        return ""


# ---------------------------------------------------------------------------
# Rapport
# ---------------------------------------------------------------------------
def sfec_constraint_report(invoice, payload=None, include_payload=True):
    """Construit le rapport de contraintes SFEC d'une facture.

    Retourne un dict serialisable :
      - numero / facture / resume
      - sections : liste de {id, label, checks[]}
      - errors : liste exacte des messages des validateurs
      - payload : payload SFEC (optionnel)
    """
    invoice = normalize_invoice(invoice)
    if payload is None:
        payload = sqlite_invoice_to_sfec(invoice)

    errors = list(validate_sfec_payload(payload))
    errors.extend(check_sage_totals(invoice, payload))

    rules = _build_rules(payload, invoice)
    assigned = {id(rule): [] for rule in rules}
    unmatched = []

    for error in errors:
        for rule in rules:
            if rule["pattern"].search(error):
                assigned[id(rule)].append(error)
                break
        else:
            unmatched.append(error)

    sections = {}
    for rule in rules:
        messages = list(dict.fromkeys(assigned[id(rule)]))
        if messages:
            status = "ko"
            message = " ; ".join(messages)
        elif not _applies(rule, payload, invoice):
            status = "na"
            message = rule.get("na_message") or "Non applicable"
        else:
            status = "ok"
            message = ""
        sections.setdefault(rule["section"], []).append({
            "field": rule["field"],
            "label": rule["label"],
            "status": status,
            "message": message,
            "actual": _actual(rule, payload, invoice),
            "expected": rule["expected"],
            "messages": messages,
            "group": rule.get("group"),
            "line": rule.get("line"),
        })

    # Lignes a 0 retirees par l'ancrage comptable : signalement non bloquant (« Attention »).
    for item in accounting_anchor.review_items(accounting_anchor.anchor(invoice)):
        sections.setdefault("review", []).append({
            "field": "review.line.{}".format(item["line"]),
            "label": "Ligne {}{}".format(item["line"], " - " + item["label"] if item["label"] else ""),
            "status": "warn",
            "message": item["message"],
            "actual": item["code"],
            "expected": "A confirmer par le comptable",
            "messages": [item["message"]],
        })

    for message in unmatched:
        sections.setdefault("other", []).append({
            "field": "autre",
            "label": "Controle non classe",
            "status": "ko",
            "message": message,
            "actual": "",
            "expected": "",
            "messages": [message],
        })

    section_list = []
    for section_id in SECTION_ORDER:
        checks = sections.get(section_id) or []
        if not checks:
            continue
        # Les problemes d'abord, puis les champs valides, puis non applicables.
        indexed = list(enumerate(checks))
        indexed.sort(key=lambda pair: (STATUS_ORDER.get(pair[1]["status"], 9),
                                       pair[0]))
        section_list.append({
            "id": section_id,
            "label": SECTION_LABELS.get(section_id, section_id),
            "checks": [check for _, check in indexed],
        })

    all_checks = [check for section in section_list
                  for check in section["checks"]]
    summary = {"ok": 0, "ko": 0, "warn": 0, "na": 0}
    for check in all_checks:
        summary[check["status"]] = summary.get(check["status"], 0) + 1

    report = {
        "numero": _text(invoice.get("numero")),
        "facture": {
            "numero": _text(invoice.get("numero")),
            "type_doc": _text(invoice.get("type_doc")),
            "tiers_code": _text(invoice.get("tiers_code")),
            "tiers_nom": _text(invoice.get("tiers_nom")),
            "date_facture": _text(invoice.get("date_facture")),
            "montant_ht": _json_safe(invoice.get("montant_ht")),
            "montant_tva": _json_safe(invoice.get("montant_tva")),
            "montant_ttc": _json_safe(invoice.get("montant_ttc")),
            "sage_domaine": _json_safe(invoice.get("sage_domaine")),
            "sage_type": _json_safe(invoice.get("sage_type")),
            "sage_piece": _text(invoice.get("sage_piece")),
        },
        "global_status": "ko" if errors else ("warn" if summary.get("warn") else "ok"),
        "summary": summary,
        "error_count": len(errors),
        "errors": list(errors),
        "blocking": list(errors),
        "sections": section_list,
    }
    if include_payload:
        report["payload"] = _json_safe(payload)
    return report
