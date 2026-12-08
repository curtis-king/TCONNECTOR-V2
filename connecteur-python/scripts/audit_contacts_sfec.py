"""Audit LECTURE SEULE des contacts SFEC des clients (`business`).

Depuis le 2026-12-04, SFEC exige un email et un telephone valides pour un
destinataire `business`, en plus du NIU et du nom. Ce script liste, par
client, les coordonnees presentes dans le miroir SQLite et dans Sage
`F_COMPTET`, puis signale les factures qui ne pourront pas etre certifiees.

Aucune ecriture : ni Sage, ni SQLite, ni appel SFEC.

Usage (depuis connecteur-python, avec le venv) :
    .venv/bin/python scripts/audit_contacts_sfec.py
    .venv/bin/python scripts/audit_contacts_sfec.py --statut A_SURVEILLER
    .venv/bin/python scripts/audit_contacts_sfec.py --tous --out /tmp/contacts.csv

CSV en UTF-8 avec BOM, separateur « ; ».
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


COLUMNS = [
    "tiers_code",
    "tiers_nom",
    "tiers_type",
    "factures",
    "niu",
    "email",
    "telephone",
    "email_source",
    "telephone_source",
    "contact_complet",
    "factures_liste",
]


def _mirror_path():
    return os.environ.get("TCONNECTOR_DB_PATH") or os.path.join(
        _PROJECT_ROOT, "data", "tconnector.db")


def _load_mirror(statut):
    """Retourne {code: {nom, email, telephone, niu, numeros}} depuis SQLite."""
    where = ""
    params = []
    if statut:
        where = " WHERE sfec_statut = ?"
        params.append(statut)
    sql = (
        "SELECT numero, tiers_code, tiers_nom, tiers_email, tiers_telephone, "
        "tiers_niu, tiers_type FROM invoices" + where + " ORDER BY tiers_code, numero"
    )
    conn = sqlite3.connect("file:{}?mode=ro".format(_mirror_path()), uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = list(conn.execute(sql, params))
    finally:
        conn.close()
    clients = {}
    for row in rows:
        code = str(row["tiers_code"] or "").strip()
        if not code:
            continue
        current = clients.setdefault(code, {
            "tiers_nom": str(row["tiers_nom"] or "").strip(),
            "mirror_email": str(row["tiers_email"] or "").strip(),
            "mirror_telephone": str(row["tiers_telephone"] or "").strip(),
            "mirror_niu": str(row["tiers_niu"] or "").strip(),
            "tiers_type": str(row["tiers_type"] or "").strip(),
            "numeros": [],
        })
        current["numeros"].append(str(row["numero"] or "").strip())
        if not current["tiers_nom"] and row["tiers_nom"]:
            current["tiers_nom"] = str(row["tiers_nom"]).strip()
    return clients


def _sage_contacts(codes):
    """Lit F_COMPTET en lecture seule. Retourne {} si Sage est indisponible."""
    if not codes:
        return {}
    from app.integration.sage.connection import get_cursor

    contacts = {}
    codes = sorted(codes)
    for start in range(0, len(codes), 500):
        batch = codes[start:start + 500]
        placeholders = ",".join("?" for _ in batch)
        sql = (
            "SELECT CT_Num, CT_Intitule, ISNULL(CT_NIU, '') AS niu, "
            "ISNULL(CT_Identifiant, '') AS identifiant, "
            "ISNULL(CT_EMail, '') AS email, "
            "ISNULL(CT_Telephone, '') AS telephone "
            "FROM F_COMPTET WHERE CT_Num IN ({})".format(placeholders)
        )
        with get_cursor() as cur:
            cur.execute(sql, batch)
            for row in cur.fetchall():
                code = str(row[0] or "").strip()
                contacts[code] = {
                    "sage_nom": str(row[1] or "").strip(),
                    "sage_niu": (str(row[2] or "").strip()
                                 or str(row[3] or "").strip()),
                    "sage_email": str(row[4] or "").strip(),
                    "sage_telephone": str(row[5] or "").strip(),
                }
    return contacts


def _row(code, info, contact):
    email = contact.get("sage_email") or info["mirror_email"]
    telephone = contact.get("sage_telephone") or info["mirror_telephone"]
    email_source = "sage" if contact.get("sage_email") else (
        "miroir" if info["mirror_email"] else "-")
    telephone_source = "sage" if contact.get("sage_telephone") else (
        "miroir" if info["mirror_telephone"] else "-")
    niu = contact.get("sage_niu") or info["mirror_niu"]
    return {
        "tiers_code": code,
        "tiers_nom": contact.get("sage_nom") or info["tiers_nom"],
        "tiers_type": info.get("tiers_type", ""),
        "factures": len(info["numeros"]),
        "niu": niu,
        "email": email,
        "telephone": telephone,
        "email_source": email_source,
        "telephone_source": telephone_source,
        "contact_complet": "oui" if email and telephone else "non",
        "factures_liste": " ".join(info["numeros"]),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--statut", default="A_SURVEILLER",
                        help="statut SFEC du miroir (defaut : A_SURVEILLER)")
    parser.add_argument("--tous", action="store_true",
                        help="ignorer le statut et analyser toutes les factures")
    parser.add_argument("--out", help="ecrit le detail dans ce fichier CSV")
    parser.add_argument("--mirror-only", action="store_true",
                        help="ne pas interroger Sage (audit limite au miroir)")
    args = parser.parse_args(argv)

    clients = _load_mirror(None if args.tous else args.statut)
    if not clients:
        print("Aucun client trouve pour ce filtre.")
        return 0

    if args.mirror_only:
        sage = {}
        print("Audit limite au miroir SQLite (option --mirror-only).")
    else:
        try:
            sage = _sage_contacts(clients.keys())
        except Exception as exc:  # noqa: BLE001
            print("Sage indisponible : {}".format(exc))
            print("Audit base sur le miroir SQLite uniquement.")
            sage = {}

    rows = [_row(code, info, sage.get(code, {}))
            for code, info in sorted(clients.items())]
    rows.sort(key=lambda r: (r["contact_complet"] != "non", -r["factures"], r["tiers_code"]))

    print("Clients analyses : {}".format(len(rows)))
    print("Sage F_COMPTET : {}".format(
        "{} clients lus".format(len(sage)) if sage else "non lisible"))
    statuts = Counter(r["contact_complet"] for r in rows)
    print("Contacts complets : {} ; incomplets : {}".format(
        statuts.get("oui", 0), statuts.get("non", 0)))
    factures_incompletes = sum(r["factures"] for r in rows
                               if r["contact_complet"] == "non")
    print("Factures impactees par un contact incomplet : {}".format(
        factures_incompletes))

    print("\n{:<14}{:<11}{:>8} {:<4} {:<4} {:<4}  {}".format(
        "client", "type", "fact.", "NIU", "mail", "tel", "intitule"))
    for row in rows:
        print("{:<14}{:<11}{:>8} {:<4} {:<4} {:<4}  {}".format(
            row["tiers_code"], row["tiers_type"] or "-", row["factures"],
            "OK" if row["niu"] else "--",
            "OK" if row["email"] else "--",
            "OK" if row["telephone"] else "--",
            row["tiers_nom"][:45]))

    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter=";")
            writer.writeheader()
            writer.writerows(rows)
        print("\nDetail ecrit dans {}".format(args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
