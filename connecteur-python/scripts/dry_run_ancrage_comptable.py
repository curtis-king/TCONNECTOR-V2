"""Dry-run de l'ancrage comptable SFEC (LECTURE SEULE).

Pour chaque facture du miroir, relit la facture et ses lignes dans Sage, applique l'ancrage
comptable (sans toucher au drapeau `sfec.accounting_anchor`), construit et valide le payload
SFEC. Ne certifie rien, n'appelle pas SFEC, n'ecrit ni dans Sage ni dans SQLite.

Usage (depuis connecteur-python, avec le venv) :
    .venv/bin/python scripts/dry_run_ancrage_comptable.py
    .venv/bin/python scripts/dry_run_ancrage_comptable.py --statut CERTIFIE
    .venv/bin/python scripts/dry_run_ancrage_comptable.py --out /tmp/dry_run.csv

CSV en UTF-8 avec BOM, separateur « ; ». Statuts : prete / a_revoir / erreur / bloquee
(voir app/domain/anchor_dry_run.py).
"""
import argparse
import csv
import logging
import os
import sys
from collections import Counter

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from app.domain.anchor_dry_run import COLUMNS, STATUSES, dry_run_invoice  # noqa: E402
from scripts.rapport_comptable_factures import load_pieces  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--statut", default="A_SURVEILLER",
                        help="statut SFEC du miroir a analyser (defaut : A_SURVEILLER)")
    parser.add_argument("--tous", action="store_true", help="analyser toutes les factures")
    parser.add_argument("--out", help="ecrit le detail dans ce fichier CSV")
    args = parser.parse_args(argv)
    logging.disable(logging.WARNING)  # le journal de ventilation fiscale est tres bavard

    from app.integration.sage.writer import read_invoices_from_sage
    wanted = set(load_pieces(None if args.tous else args.statut))
    rows = [dry_run_invoice(inv) for inv in read_invoices_from_sage(force_all=True)
            if inv.get("numero") in wanted and inv.get("type_doc", "vente") == "vente"]
    rows.sort(key=lambda r: (r["groupe"] or "~", r["numero"]))

    print("Factures analysees : {}".format(len(rows)))
    table = Counter((r["groupe"] or "-", r["statut"]) for r in rows)
    print("{:<8}".format("groupe") + "".join("{:>10}".format(s) for s in STATUSES) + "{:>8}".format("total"))
    for group in sorted({g for g, _ in table}):
        counts = [table.get((group, s), 0) for s in STATUSES]
        print("{:<8}".format(group) + "".join("{:>10}".format(c) for c in counts)
              + "{:>8}".format(sum(counts)))
    totals = Counter(r["statut"] for r in rows)
    print("{:<8}".format("total") + "".join("{:>10}".format(totals.get(s, 0)) for s in STATUSES)
          + "{:>8}".format(len(rows)))
    ecarts = [abs(float(r["ecart_total"])) for r in rows
              if r["statut"] in ("prete", "a_revoir") and r["ecart_total"] != ""]
    if ecarts:
        print("Ecart max payload - TTC comptable (prete / a_revoir) : {} FCFA".format(max(ecarts)))

    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter=";")
            writer.writeheader()
            writer.writerows(rows)
        print("Detail ecrit dans {}".format(args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
