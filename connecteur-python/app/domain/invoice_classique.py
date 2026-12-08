"""Modele de facture « classique » (inspire des factures FOMICO).

Le connecteur sait imprimer deux modeles, choisis dans /config
(`company.invoice_layout`) :

  - `sage`      : modele Sage « Facture cpta » (defaut, inchange) ;
  - `classique` : titre « FACTURE N° ... », bloc client encadre, tableau
                  Item / Article / Qte / Unite / Prix Net HT / Montant, mentions
                  libres, encadre de totaux aux couleurs de la societe.

Ce module regroupe ce que les deux moteurs de rendu (reportlab pour le PDF,
Jinja pour l'impression navigateur) partagent pour le modele classique.
"""
import re

LAYOUT_SAGE = "sage"
LAYOUT_CLASSIQUE = "classique"
LAYOUTS = (LAYOUT_SAGE, LAYOUT_CLASSIQUE)

DEFAULT_ACCENT = "#d9262c"
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

CONDITIONS_LINE = "Voir les conditions générales de ventes"


def invoice_layout(company):
    value = str((company or {}).get("invoice_layout") or "").strip().lower()
    return value if value in LAYOUTS else LAYOUT_SAGE


def is_classique(company):
    return invoice_layout(company) == LAYOUT_CLASSIQUE


def accent_color(company):
    """Couleur d'accent (#rrggbb) ; une valeur invalide retombe sur le rouge par defaut."""
    value = str((company or {}).get("invoice_accent_color") or "").strip()
    return value if _HEX_COLOR.match(value) else DEFAULT_ACCENT


def mention_lines(company):
    """Mentions libres imprimees au-dessus des totaux (une par ligne)."""
    raw = str((company or {}).get("invoice_mentions") or "")
    return [line.strip() for line in raw.splitlines() if line.strip()]


def total_rows(company, devise, total_ht, tva18, tva5, centime, timbre, total_ttc,
               cent_rate=5.0, fmt=None):
    """Lignes de l'encadre de totaux : liste de (libelle, montant, est_total, neutre).

    `neutre` : ligne « TVA (18%) » ou « CA » a 0 (client exonere) : le rendu la met en fond
    blanc et texte noir gras, au lieu du libelle colore des autres lignes.

    La TVA 18 % et le CA sont toujours presents (0 si exonere). Les montants sont des nombres ; `fmt` (optionnel) les formate. Les ecarts
    entre le TTC et HT + taxes connues sont regroupes en « Autres taxes » pour
    que l'encadre retombe toujours sur le TTC imprime.
    """
    symbol = str((company or {}).get("currency_symbol") or "").strip() or devise
    fmt = fmt or (lambda x: "{:.2f}".format(x))

    def money(x):
        return "{} {}".format(fmt(x), devise)

    def pct(x):
        x = float(x)
        return "{:g}".format(round(x, 2)).replace(".", ",")

    # TVA 18 % et centime additionnel (CA) sont toujours imprimes, meme a 0 :
    # un client exonere voit ainsi explicitement qu'il ne paie ni l'un ni l'autre.
    rows = [("Prix Total H.T {}".format(symbol), money(total_ht), False, False),
            ("TVA (18%)", money(tva18), False, not tva18)]
    if tva5:
        rows.append(("TVA (5%)", money(tva5), False, False))
    rows.append(("CA ({}%)".format(pct(cent_rate)), money(centime), False, not centime))
    if timbre:
        rows.append(("Timbre électronique", money(timbre), False, False))
    autres = round(total_ttc - total_ht - tva18 - tva5 - centime - timbre, 2)
    if autres > 0.5:
        rows.append(("Autres taxes", money(autres), False, False))
    rows.append(("Prix Total TTC {}".format(symbol), money(total_ttc), True, False))
    return rows
