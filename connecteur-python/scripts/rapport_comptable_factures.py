"""Rapport comptable (LECTURE SEULE) des factures a surveiller.

Classe chaque facture dans les groupes A a E de la section 8.2 du diagnostic
(docs/checking/suivi/2026-12-01-remediation-124-a-surveiller.md) a partir de la
comptabilite Sage (F_ECRITUREC). Ne certifie rien, n'ecrit ni dans Sage ni dans le
miroir SQLite (ouvert en lecture seule).

Usage (depuis connecteur-python, avec le venv) :
    .venv/bin/python scripts/rapport_comptable_factures.py
    .venv/bin/python scripts/rapport_comptable_factures.py --statut CERTIFIE
    .venv/bin/python scripts/rapport_comptable_factures.py --tous --out /tmp/compta.csv

Le CSV est en UTF-8 avec BOM pour Excel.
"""
import argparse
import csv
import os
import sqlite3
import sys
from collections import Counter

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from app.integration.sage.accounting import GROUP_LABELS, read_accounting  # noqa: E402


def _mirror_path():
    return os.environ.get("TCONNECTOR_DB_PATH") or os.path.join(
        _PROJECT_ROOT, "data", "tconnector.db")


def load_pieces(statut=None):
    """Numeros de factures du miroir (lecture seule), filtres par statut SFEC."""
    conn = sqlite3.connect("file:{}?mode=ro".format(_mirror_path()), uri=True)
    try:
        if statut:
            rows = conn.execute(
                "SELECT numero FROM invoices WHERE sfec_statut = ? ORDER BY numero", (statut,))
        else:
            rows = conn.execute("SELECT numero FROM invoices ORDER BY numero")
        return [r[0] for r in rows]
    finally:
        conn.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--statut", default="A_SURVEILLER",
                        help="statut SFEC du miroir a analyser (defaut : A_SURVEILLER)")
    parser.add_argument("--tous", action="store_true", help="analyser toutes les factures")
    parser.add_argument("--out", help="ecrit le detail dans ce fichier CSV")
    args = parser.parse_args(argv)

    pieces = load_pieces(None if args.tous else args.statut)
    summaries = read_accounting(pieces)

    counts = Counter(s.group for s in summaries.values())
    print("Factures analysees : {}".format(len(summaries)))
    for group in sorted(GROUP_LABELS):
        print("  {} {:<18} {}".format(group, GROUP_LABELS[group], counts.get(group, 0)))
    for group in ("D", "E"):
        pieces_g = sorted(p for p, s in summaries.items() if s.group == group)
        if pieces_g:
            print("Groupe {} : {}".format(group, ", ".join(pieces_g)))

    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh, delimiter=";")
            writer.writerow(["piece", "groupe", "libelle", "ttc", "ht", "tva", "centime",
                             "paye", "reste_du", "ecritures"])
            for piece, s in sorted(summaries.items()):
                writer.writerow([piece, s.group, GROUP_LABELS[s.group], s.ttc, s.ht, s.tva,
                                 s.centime, s.paid, s.amount_due, s.entries])
        print("Detail ecrit dans {}".format(args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
