"""Ancrage du payload SFEC sur la comptabilite Sage (decision 8.6 n° 1).

Sur la base FOMICO, l'en-tete Sage (`DO_Taxe1..3` = 0) et les codes de taxe des lignes
(`TX18`, `CAD1`) ne disent pas la verite fiscale ; la comptabilite (`F_ECRITUREC`) la
dit. Quand le drapeau `sfec.accounting_anchor` est actif, une facture de VENTE issue
de Sage est reconstruite ainsi :

  - TTC, HT, TVA, centime et reste du viennent de la comptabilite ;
  - taux des lignes : 0 si aucune TVA n'est comptabilisee, sinon le taux implicite
    (TVA / HT, 18 %) ; jamais le `9` de `CAD1` ;
  - lignes pseudo-taxes (`TVA`, `CAD`, `CENTIMES`) : gardees seulement si elles sont du
    revenu, c'est-a-dire si la somme de toutes les lignes egale le HT comptable ;
  - centime : valeur comptabilisee (446), imposee au calcul fiscal.

Lignes a 0 (certificats « inclus », transport, emballage, lignes vides) : SFEC exige un
prix et un total > 0, donc elles sont retirees des items MAIS signalees au comptable
(`review_items`, section « A revoir » du diagnostic). Une ligne dont le montant est > 0
alors que sa quantite ou son prix vaut 0 est incoherente : facture bloquee.

Ce que l'ancrage NE decide PAS (facture bloquee, motif lisible, a arbitrer) :
groupe D (aucune ecriture), groupe E (comptabilite incoherente), taxe non-TVA
qui n'est ni le centime 0,9 % ni une taxe additionnelle munie d'un code SFEC,
somme des lignes != HT comptable, comptabilite indisponible.

Taxe additionnelle (ex. 9 %) : le centime legal reste 0,9 % du HT ; le surplus
comptabilise en 446 est une taxe additionnelle. Elle est declaree dans
`additional_taxes` avec le code SFEC configure dans
`validation.additional_tax_codes` (cle = taux, ex. "9"). Sans code, la facture
est bloquee : SFEC refuse un `tax_code` inconnu (aucun code a 9 % dans la
configuration live au 2026-12-02).

Desactive par defaut : sans le drapeau, ce module ne change rien.
"""
import copy
import dataclasses
import logging

from app.config.manager import get_config
from app.domain.taxes import resolve_additional_tax, snap_rate
from app.integration.sage import accounting as accounting_reader

logger = logging.getLogger("t-connector.sfec.anchor")

PSEUDO_TAX_LABELS = {"TVA", "CAD", "CENTIME", "CENTIMES", "CENTIME ADDITIONNEL"}
VAT_RATES = (5.0, 18.0)
CENTIME_HT_RATE = 0.9
CENTIME_MARGIN = 0.005
TOLERANCE = 1.0
ANCHOR_KEY = "_accounting_anchor"


def enabled():
    try:
        return bool((get_config().get("sfec") or {}).get("accounting_anchor"))
    except Exception:  # noqa: BLE001
        return False


def _validation_config():
    try:
        return get_config().get("validation", {}) or {}
    except Exception:  # noqa: BLE001
        return {}


def _has_line_rate(invoice, target, margin=0.1):
    """True si une ligne Sage porte le taux `target` (ex. 9 %)."""
    for line in (invoice or {}).get("lignes") or []:
        try:
            rate = abs(float(line.get("taux_tva") or 0))
        except (TypeError, ValueError):
            continue
        if abs(rate - target) <= margin:
            return True
    return False


def applies_to(invoice):
    """Facture de VENTE issue de Sage (les avoirs ont des ecritures inversees ; les
    factures locales n'ont pas d'ecriture Sage)."""
    invoice = invoice or {}
    return (
        str(invoice.get("accounting_origin") or invoice.get("source") or "").lower() == "sage"
        and str(invoice.get("type_doc") or "vente") == "vente"
        and bool(str(invoice.get("numero") or "").strip())
    )


def _label(line):
    for key in ("designation", "description", "article_design"):
        value = str(line.get(key) or "").strip()
        if value:
            return value.upper()
    return ""


def _net(line):
    try:
        return abs(float(line.get("montant_ht") or 0))
    except (TypeError, ValueError):
        return 0.0


def _near(value, targets, margin):
    for target in targets:
        if abs(value - target) <= margin:
            return target
    return None


def _with_blockers(invoice, group, blockers, summary=None):
    result = dict(invoice)
    result[ANCHOR_KEY] = {"group": group, "blockers": blockers, "review": [], "applied": False,
                          "accounting": dataclasses.asdict(summary) if summary else None}
    return result


def _zero_kind(line):
    """'vide' | 'gratuite' | None pour une ligne dont le montant net est 0."""
    if _net(line) >= 0.005:
        return None
    try:
        quantity = abs(float(line.get("quantite") or 0))
        price = abs(float(line.get("prix_unitaire") or 0))
    except (TypeError, ValueError):
        quantity = price = 0.0
    code = str(line.get("code_produit") or line.get("code_article") or "").strip()
    if not _label(line) and not code and quantity == 0 and price == 0:
        return "vide"
    return "gratuite"


def _review_item(line, position, kind):
    number = line.get("numero_ligne") or position
    label = str(line.get("designation") or line.get("description")
                or line.get("article_design") or "").strip()
    code = str(line.get("code_produit") or line.get("code_article") or "").strip()
    if kind == "vide":
        message = "Ligne {} vide (sans designation, quantite ni prix) ignoree".format(number)
    else:
        message = ("Ligne {} « {} »{} a 0 retiree de la facture SFEC (SFEC exige un prix et "
                   "un total > 0) : a revoir par le comptable").format(
            number, label or "sans designation", " ({})".format(code) if code else "")
    return {"line": number, "kind": kind, "label": label, "code": code, "message": message}


def anchor(invoice, reader=None, force=False):
    """Retourne la facture ancree (copie) ; l'original n'est jamais modifie.

    `invoice[ANCHOR_KEY]` = {group, blockers, review, applied}. Idempotent. Sans drapeau
    (sauf `force=True`, utilise par le dry-run), ou pour une facture hors perimetre,
    retourne la facture telle quelle.
    """
    if invoice is None or ANCHOR_KEY in invoice or not (force or enabled()) \
            or not applies_to(invoice):
        return invoice

    numero = str(invoice.get("numero")).strip()
    reader = reader or accounting_reader.read_accounting
    try:
        summary = reader([numero])[numero]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Comptabilite Sage indisponible pour %s: %s", numero, exc)
        return _with_blockers(invoice, None, [
            "Comptabilite Sage indisponible ({}): certification bloquee tant que "
            "l'ancrage comptable est actif".format(type(exc).__name__)])

    group = summary.group
    if group == accounting_reader.GROUP_NO_ACCOUNTING:
        return _with_blockers(invoice, group, [
            "Facture sans ecriture comptable : arbitrage requis (certifier depuis les "
            "lignes ou attendre la comptabilisation dans Sage)"], summary)
    if group == accounting_reader.GROUP_INCONSISTENT:
        ecart = round(summary.ttc - (summary.ht + summary.tva + summary.centime), 2)
        return _with_blockers(invoice, group, [
            "Comptabilite incoherente : 411={} != 70x+taxes={} (ecart {}) : corriger la "
            "comptabilite avant certification".format(
                summary.ttc, round(summary.ht + summary.tva + summary.centime, 2), ecart)],
            summary)

    blockers = []
    ht = summary.ht
    anchor_centime = summary.centime
    additional_tax_rate = None
    additional_tax_amount = 0.0
    if summary.tva > 0:
        implicit = summary.tva / ht * 100.0 if ht else 0.0
        rate = _near(implicit, VAT_RATES, 0.5)
        if rate is None:
            blockers.append("Taux de TVA implicite inhabituel : {} % (TVA {} / HT {}) : "
                            "arbitrage comptable requis".format(round(implicit, 2), summary.tva, ht))
            rate = 18.0
        expected_centime = round(summary.tva * 0.05, 2)
        # Sage arrondit le centime a sa facon (ecarts de quelques francs sur 85 000) : on
        # tolere 0,5 % de l'attendu ; un centime a 9 % au lieu de 0,9 % reste detecte.
        if abs(summary.centime - expected_centime) > max(TOLERANCE, expected_centime * CENTIME_MARGIN):
            blockers.append("Centime comptabilise {} != 5 % de la TVA ({}) : arbitrage requis"
                            .format(summary.centime, expected_centime))
    else:
        rate = 0.0
        if summary.centime > 0:
            expected_centime = round(ht * CENTIME_HT_RATE / 100.0, 2)
            centime_rate = summary.centime / ht * 100.0 if ht else 0.0
            if centime_rate < CENTIME_HT_RATE - 0.1:
                blockers.append(
                    "Centime comptabilise {} ({} % du HT) inferieur a 0,9 % : arbitrage requis"
                    .format(summary.centime, round(centime_rate, 2)))
            elif abs(centime_rate - CENTIME_HT_RATE) <= 0.1:
                # Centime seul (0,9 % du HT), avec la tolerance de taux de Sage.
                pass
            else:
                # 446 contient le centime 0,9 % + une taxe additionnelle (ex. 9 %).
                extra = round(summary.centime - expected_centime, 2)
                extra_rate = snap_rate(extra / ht * 100.0) if ht else 0.0
                code, label = resolve_additional_tax(extra_rate, _validation_config())
                anchor_centime = expected_centime
                additional_tax_rate = extra_rate
                additional_tax_amount = extra
                if code == "AUTRE":
                    hint = ""
                    if _has_line_rate(invoice, 9.0) and abs(extra_rate - 9.0) > 0.1:
                        hint = (" La ligne Sage est a 9 % mais la comptabilite ne separe pas "
                                "le centime 0,9 % : verifier que le centime est bien en 446010 "
                                "et non en 70x.")
                    blockers.append(
                        "Taxe additionnelle de {} % du HT (446 = {}, dont centime 0,9 % = {}) : "
                        "aucun code SFEC configure pour ce taux (additional_taxes). Renseigner "
                        "validation.additional_tax_codes[\"{}\"] ou demander le code au support "
                        "SFEC.{}".format(extra_rate, summary.centime, expected_centime,
                                         "%g" % extra_rate, hint))

    # Lignes a 0 : retirees des items mais signalees au comptable (aucun effet fiscal).
    review = []
    lines = []
    for position, line in enumerate(invoice.get("lignes") or [], 1):
        kind = _zero_kind(line)
        if kind:
            review.append(_review_item(line, position, kind))
        else:
            lines.append(line)

    if abs(sum(_net(l) for l in lines) - ht) <= TOLERANCE:
        kept = lines
    else:
        kept = [l for l in lines if _label(l) not in PSEUDO_TAX_LABELS]
        kept_total = sum(_net(l) for l in kept)
        if abs(kept_total - ht) > TOLERANCE:
            blockers.append(
                "Somme des lignes ({}) != HT comptable ({}) : certification impossible sans "
                "arbitrage".format(round(kept_total, 2), ht))

    for position, line in enumerate(kept, 1):
        try:
            missing = float(line.get("quantite") or 0) == 0 or float(line.get("prix_unitaire") or 0) == 0
        except (TypeError, ValueError):
            missing = True
        if missing:  # montant > 0 mais quantite ou prix a 0 : on ne devine pas
            blockers.append("Ligne {} « {} » : montant {} avec quantite ou prix a 0 : a corriger "
                            "dans Sage".format(line.get("numero_ligne") or position,
                                               _label(line) or "sans designation", _net(line)))

    result = copy.deepcopy(invoice)
    result["lignes"] = []
    for line in kept:
        line = dict(line)
        line["taux_tva"] = "{:g}".format(rate)
        result["lignes"].append(line)
    # Montants Sage en francs entiers : les taxes sont arrondies au franc (taxes.tax_decimals).
    result["source"] = "sage"
    result["montant_ht"] = ht
    result["montant_tva"] = summary.tva
    result["montant_ttc"] = summary.ttc
    result["montant_restant"] = summary.amount_due
    result["anchor_centime"] = anchor_centime
    result["anchor_tva"] = summary.tva if summary.tva > 0 else None
    result[ANCHOR_KEY] = {"group": group, "blockers": blockers, "review": review,
                          "applied": True, "accounting": dataclasses.asdict(summary),
                          "additional_tax_rate": additional_tax_rate,
                          "additional_tax_amount": additional_tax_amount}
    return result


def blockers(invoice):
    """Motifs de blocage de l'ancrage (liste vide si rien a arbitrer ou ancrage inactif)."""
    meta = (invoice or {}).get(ANCHOR_KEY) or {}
    return list(meta.get("blockers") or [])


def review_items(invoice):
    """Signalements non bloquants pour le comptable (lignes a 0 retirees, lignes vides)."""
    meta = (invoice or {}).get(ANCHOR_KEY) or {}
    return list(meta.get("review") or [])
