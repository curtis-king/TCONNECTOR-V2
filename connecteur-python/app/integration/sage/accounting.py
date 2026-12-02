"""Lecture comptable Sage (LECTURE SEULE) pour ancrer le TTC des factures.

Pourquoi : sur la base FOMICO, l'en-tete Sage (`DO_Taxe1..3`) vaut 0 et les codes
de taxe de ligne (`TX18`, `CAD1`) ne sont pas fiables. La verite fiscale est dans la
comptabilite (`F_ECRITUREC`) : pour une facture de vente,

    ttc     = 411 au debit
    ht      = 70x au credit
    tva     = 443 au credit
    centime = 446 au credit
    paye    = 411 au credit (reglements et avoirs lettres sur la meme piece)

et `ttc = ht + tva + centime` a 1 FCFA pres. Ce module ne fait que des `SELECT` : il ne
certifie rien, n'ecrit ni dans Sage ni dans SQLite. Voir
docs/checking/suivi/2026-12-01-remediation-124-a-surveiller.md (section 8).
"""
import logging
from collections import defaultdict
from dataclasses import dataclass

from app.integration.sage.sql import quote_ident

logger = logging.getLogger("t-connector.sage.accounting")

ENTRIES_TABLE = "F_ECRITUREC"
RECEIVABLE = "411"
REVENUE = "70"
VAT = "443"
CENTIME = "446"

TOLERANCE = 1.0
# SQL Server limite a 2100 parametres : 2 listes de pieces par requete.
CHUNK = 500

GROUP_EXEMPT = "A"        # 411 = 70x, ni TVA ni centime
GROUP_VAT = "B"           # TVA 443 comptabilisee
GROUP_OTHER_TAX = "C"     # taxe 446 sans TVA (centime 0,9 % ou taxe a 9 %)
GROUP_NO_ACCOUNTING = "D"  # aucune ecriture pour la piece
GROUP_INCONSISTENT = "E"  # 411 != 70x + taxes

GROUP_LABELS = {
    GROUP_EXEMPT: "exonere",
    GROUP_VAT: "TVA",
    GROUP_OTHER_TAX: "taxe non-TVA",
    GROUP_NO_ACCOUNTING: "sans comptabilite",
    GROUP_INCONSISTENT: "incoherent",
}


@dataclass(frozen=True)
class AccountingSummary:
    """Totaux comptables d'une piece de vente (montants en devise de la societe)."""
    piece: str
    ttc: float = 0.0
    ht: float = 0.0
    tva: float = 0.0
    centime: float = 0.0
    paid: float = 0.0
    entries: int = 0

    @property
    def group(self):
        return classify(self)

    @property
    def amount_due(self):
        return round(max(self.ttc - self.paid, 0.0), 2)


def classify(summary, tolerance=TOLERANCE):
    """Groupe A a E d'une piece (voir la table de la section 8.2 du diagnostic)."""
    if summary.entries == 0:
        return GROUP_NO_ACCOUNTING
    if abs(summary.ttc - (summary.ht + summary.tva + summary.centime)) > tolerance:
        return GROUP_INCONSISTENT
    if summary.tva == 0 and summary.centime == 0:
        return GROUP_EXEMPT
    if summary.tva > 0:
        return GROUP_VAT
    return GROUP_OTHER_TAX


def _bucket(account, sens):
    """('ttc' | 'ht' | 'tva' | 'centime' | 'paid' | None) pour une ligne d'ecriture."""
    account = str(account or "").strip()
    debit = int(sens) == 0
    if account.startswith(RECEIVABLE):
        return "ttc" if debit else "paid"
    if debit:
        return None
    if account.startswith(VAT):
        return "tva"
    if account.startswith(CENTIME):
        return "centime"
    if account.startswith(REVENUE):
        return "ht"
    return None


def _query(table, size):
    marks = ", ".join("?" for _ in range(size))
    return (
        "SELECT EC_Piece, EC_RefPiece, CG_Num, EC_Sens, SUM(EC_Montant) "
        "FROM {} WHERE EC_Piece IN ({m}) OR EC_RefPiece IN ({m}) "
        "GROUP BY EC_Piece, EC_RefPiece, CG_Num, EC_Sens"
    ).format(quote_ident(table), m=marks)


def read_accounting(pieces, cursor=None):
    """Totaux comptables par piece : `{piece: AccountingSummary}`.

    Une ecriture compte pour une piece si `EC_Piece` ou `EC_RefPiece` la designe.
    Toute piece demandee figure dans le resultat ; sans ecriture, `entries == 0`
    (groupe D). `cursor` est optionnel (tests) ; sinon le curseur Sage du connecteur.
    """
    wanted = []
    for piece in pieces or []:
        piece = str(piece or "").strip()
        if piece and piece not in wanted:
            wanted.append(piece)
    totals = {piece: defaultdict(float) for piece in wanted}
    entries = defaultdict(int)

    def run(cur):
        for start in range(0, len(wanted), CHUNK):
            chunk = wanted[start:start + CHUNK]
            cur.execute(_query(ENTRIES_TABLE, len(chunk)), chunk + chunk)
            for ec_piece, ec_ref, account, sens, amount in cur.fetchall():
                bucket = _bucket(account, sens)
                targets = {str(ec_piece or "").strip(), str(ec_ref or "").strip()}
                for piece in targets & set(chunk):
                    entries[piece] += 1
                    if bucket:
                        totals[piece][bucket] += float(amount or 0)

    if cursor is not None:
        run(cursor)
    else:
        from app.integration.sage.connection import get_cursor
        with get_cursor() as cur:
            run(cur)

    return {
        piece: AccountingSummary(
            piece=piece,
            ttc=round(totals[piece]["ttc"], 2),
            ht=round(totals[piece]["ht"], 2),
            tva=round(totals[piece]["tva"], 2),
            centime=round(totals[piece]["centime"], 2),
            paid=round(totals[piece]["paid"], 2),
            entries=entries[piece],
        )
        for piece in wanted
    }
