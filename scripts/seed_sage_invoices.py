#!/usr/bin/env python3
"""Remplit Sage 100 de factures de vente de test (F_DOCENTETE / F_DOCLIGNE).

Le script est idempotent : il complete la base jusqu'a `--target` factures de
vente (DO_Domaine=0, DO_Type=6) sans jamais reutiliser un numero existant.
Les factures creees portent `DO_Ref = 'SEED-<n>'`, ce qui permet de les
retrouver et de les supprimer avec `--purge`.

Aucun mot de passe n'est code en dur : utiliser --password ou la variable
d'environnement TCONNECTOR_SAGE_PASSWORD.

Exemples :
    python scripts/seed_sage_invoices.py --dry-run
    python scripts/seed_sage_invoices.py --target 2000
    python scripts/seed_sage_invoices.py --purge --dry-run
    python scripts/seed_sage_invoices.py --purge
"""
import argparse
import decimal
import os
import random
import sys
from datetime import date, datetime, timedelta

try:
    import pyodbc
except ImportError:  # pragma: no cover - depend de l'environnement client
    print("ERREUR: pyodbc est requis (pip install pyodbc)", file=sys.stderr)
    raise SystemExit(2)

DOMAINE_VENTE = 0
TYPE_FACTURE = 6
TAXE1 = 18.0
TAXE2 = 0.9
COEF_TTC = 1.0 + TAXE1 / 100.0 + TAXE2 / 100.0
REF_PREFIX = "SEED-"
EXEMPT_REF_PREFIX = "SEEDX-"
SEED_PATTERN = "SEED%"
DEFAULT_TARGET = 2000


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--server", default=os.environ.get("TCONNECTOR_SAGE_SERVER", "127.0.0.1,1444"))
    p.add_argument("--database", default=os.environ.get("TCONNECTOR_SAGE_DATABASE", "BIJOU"))
    p.add_argument("--user", default=os.environ.get("TCONNECTOR_SAGE_USER", "sageUser"))
    p.add_argument("--password", default=os.environ.get("TCONNECTOR_SAGE_PASSWORD", ""))
    p.add_argument("--driver", default=os.environ.get("TCONNECTOR_SAGE_DRIVER", ""))
    p.add_argument("--target", type=int, default=DEFAULT_TARGET,
                   help="nombre total de factures de vente vise (defaut: 2000)")
    p.add_argument("--batch", type=int, default=100,
                   help="factures par transaction (defaut: 100)")
    p.add_argument("--max-lines", type=int, default=3,
                   help="nombre maximum de lignes par facture (defaut: 3)")
    p.add_argument("--date-start", default="2025-01-01")
    p.add_argument("--date-end", default=date.today().isoformat())
    p.add_argument("--prefix", default="FA",
                   help="prefixe des numeros de piece (defaut: FA)")
    p.add_argument("--seed", type=int, default=20261124,
                   help="graine du generateur aleatoire (defaut: 20261124)")
    p.add_argument("--dry-run", action="store_true",
                   help="affiche le plan sans ecrire dans Sage")
    p.add_argument("--exempt", type=int, default=0,
                   help="ajoute N factures exonerees de taxes (0 %%, TTC = HT) "
                        "au lieu de viser --target")
    p.add_argument("--purge", action="store_true",
                   help="supprime les factures SEED* (lignes puis entetes)")
    p.add_argument("--timeout", type=int, default=30)
    return p.parse_args(argv)


def connect(args):
    driver = args.driver
    if not driver:
        available = [d.strip() for d in pyodbc.drivers()]
        preferred = ["ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server",
                     "SQL Server Native Client 11.0", "SQL Server"]
        driver = next((d for d in preferred if d in available), "SQL Server")
    cs = ("DRIVER={%s};SERVER=%s;DATABASE=%s;UID=%s;PWD=%s;"
          "Encrypt=no;TrustServerCertificate=yes" % (
              driver, args.server, args.database, args.user, args.password))
    return pyodbc.connect(cs, timeout=args.timeout, autocommit=False)


def load_clients(cur):
    cur.execute("""
        SELECT CT_Num, CO_No, CG_NumPrinc, CA_Num, N_CatCompta
        FROM F_COMPTET
        WHERE CT_Type = 0 AND ISNULL(CT_Sommeil, 0) = 0
        ORDER BY CT_Num
    """)
    clients = []
    for num, co_no, cg_num, ca_num, cat in cur.fetchall():
        if not num:
            continue
        clients.append({
            "num": str(num).strip(),
            "co_no": int(co_no) if co_no is not None else 0,
            "cg_num": (str(cg_num).strip() if cg_num else "4110000"),
            "ca_num": (str(ca_num).strip() if ca_num else None),
            "cat_compta": int(cat) if cat is not None else 1,
        })
    return clients


def load_articles(cur):
    cur.execute("""
        SELECT AR_Ref, AR_Design, AR_PrixVen, AR_PrixAch, AR_UniteVen
        FROM F_ARTICLE
        WHERE ISNULL(AR_PrixVen, 0) > 0
          AND ISNULL(AR_Sommeil, 0) = 0
          AND ISNULL(AR_Type, 0) <= 1
        ORDER BY AR_Ref
    """)
    articles = []
    for ref, design, prix_ven, prix_ach, unite in cur.fetchall():
        if not ref:
            continue
        articles.append({
            "ref": str(ref).strip(),
            "design": (str(design or ref).strip())[:50],
            "prix_ven": float(prix_ven or 0),
            "prix_ach": float(prix_ach or 0),
            "unite": int(unite) if unite is not None else 1,
        })
    return articles


def count_existing(cur):
    """Nombre total de factures de vente, tous prefixes confondus."""
    cur.execute("""
        SELECT COUNT(*) FROM F_DOCENTETE
        WHERE DO_Domaine = ? AND DO_Type = ?
    """, DOMAINE_VENTE, TYPE_FACTURE)
    return int(cur.fetchone()[0])


def existing_pieces(cur, prefix):
    cur.execute("""
        SELECT DO_Piece FROM F_DOCENTETE
        WHERE DO_Domaine = ? AND DO_Type = ? AND DO_Piece LIKE ?
    """, DOMAINE_VENTE, TYPE_FACTURE, prefix + "%")
    pieces = set()
    for (piece,) in cur.fetchall():
        if piece:
            pieces.add(str(piece).strip())
    return pieces


def next_sequence(pieces, prefix):
    """Retourne le prochain entier libre apres les pieces <prefix><n>."""
    highest = 0
    for piece in pieces:
        suffix = piece[len(prefix):]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return highest + 1


def max_line_no(cur):
    cur.execute("SELECT ISNULL(MAX(DL_No), 0) FROM F_DOCLIGNE")
    return int(cur.fetchone()[0])


def spread_dates(count, start, end):
    if count <= 0:
        return []
    if end < start:
        start, end = end, start
    span = max((end - start).days, 0)
    if count == 1 or span == 0:
        return [start] * count
    return [start + timedelta(days=round(i * span / float(count - 1)))
            for i in range(count)]


def round_franc(value):
    """Arrondi commercial au franc, identique a app.domain.taxes.round_amount.

    Sage XAF edite les montants au franc entier. Utiliser round() de Python
    (arrondi bancaire) produirait des TTC differents de ceux que le
    connecteur recalcule pour le payload SFEC.
    """
    return int(decimal.Decimal(str(float(value))).quantize(
        decimal.Decimal("1"), rounding=decimal.ROUND_HALF_UP))


def build_invoices(args, clients, articles, first_number, count, line_no,
                   exempt=False):
    rng = random.Random(args.seed + (1 if exempt else 0))
    tax1 = 0.0 if exempt else TAXE1
    tax2 = 0.0 if exempt else TAXE2
    ref_prefix = EXEMPT_REF_PREFIX if exempt else REF_PREFIX
    dates = spread_dates(count, datetime.strptime(args.date_start, "%Y-%m-%d").date(),
                         datetime.strptime(args.date_end, "%Y-%m-%d").date())
    invoices = []
    for i in range(count):
        client = clients[i % len(clients)]
        day = dates[i]
        nb_lines = rng.randint(1, max(1, min(args.max_lines, len(articles))))
        chosen = rng.sample(articles, nb_lines)
        lines = []
        total_ht = 0
        for j, article in enumerate(chosen):
            qty = rng.choice([1, 1, 1, 2, 2, 3, 5, 10])
            # Prix au franc : le HT de ligne doit etre entier pour que le
            # recalcul fiscal du connecteur (arrondi au franc) retombe
            # exactement sur le TTC stocke.
            pu = max(1, round_franc(article["prix_ven"]))
            ht = qty * pu
            total_ht += ht
            lines.append({
                "article": article,
                "ligne": (j + 1) * 1000,
                "no_ref": j + 1,
                "qte": qty,
                "pu": pu,
                "ht": ht,
                "tax1": tax1,
                "tax2": tax2,
                "line_no": line_no,
            })
            line_no += 1

        if exempt:
            total_ttc = total_ht
            for line in lines:
                line["ttc"] = line["ht"]
                line["puttc"] = line["pu"]
        else:
            vat = round_franc(total_ht * TAXE1 / 100.0)
            centime = round_franc(vat * 5.0 / 100.0)
            total_ttc = total_ht + vat + centime
            remaining = vat + centime
            for idx, line in enumerate(lines):
                if idx == len(lines) - 1:
                    line_tax = remaining
                else:
                    line_tax = round_franc(remaining * line["ht"] / float(total_ht))
                    remaining -= line_tax
                line["ttc"] = line["ht"] + line_tax
                line["puttc"] = round(line["pu"] * COEF_TTC, 6)

        invoices.append({
            "piece": "{}{:06d}".format(args.prefix, first_number + i),
            "ref": "{}{:06d}".format(ref_prefix, first_number + i),
            "date": day,
            "client": client,
            "lines": lines,
            "total_ht": total_ht,
            "total_ttc": total_ttc,
            "exempt": exempt,
        })
    return invoices, line_no


def insert_header(cur, inv):
    c = inv["client"]
    day = datetime.combine(inv["date"], datetime.min.time())
    heure = inv["date"].strftime("%H%M%S") + "000"
    if inv["exempt"]:
        transaction, regime = 11, 21
        tax1, tax2, code1, code2 = 0.0, 0.0, None, None
    else:
        transaction, regime = 21, 25
        tax1, tax2, code1, code2 = TAXE1, TAXE2, "C18", "C009"
    cur.execute("""
        INSERT INTO F_DOCENTETE (DO_Domaine, DO_Type, DO_Piece, DO_Date, DO_Ref, DO_Tiers,
            CO_No, DO_Period, DO_Devise, DO_Cours, DE_No, LI_No, CT_NumPayeur,
            DO_Expedit, DO_NbFacture, DO_BLFact, CA_Num, DO_Souche, DO_DateLivr,
            DO_Condition, DO_Tarif, DO_Colisage, DO_TypeColis, DO_Transaction, DO_Langue,
            DO_Regime, N_CatCompta, CG_Num, DO_Statut, DO_Heure, DO_Provenance,
            DO_Taxe1, DO_Taxe2, DO_DateLivrRealisee, DO_CodeTaxe1, DO_CodeTaxe2,
            DO_TotalHT, DO_Escompte, DO_DocType, DO_TotalHTNet, DO_TotalTTC,
            DO_NetAPayer, DO_MontantRegle, DO_Valide)
        VALUES (?,?,?,?,?,?,
            ?,1,0,1,1,1,?,
            1,1,0,?,0,?,
            1,1,1,1,?,0,
            ?,?,?,2,?,1,
            ?,?,?,?,?,
            ?,1,?,?,?,
            ?,0,0)
    """, DOMAINE_VENTE, TYPE_FACTURE, inv["piece"], day, inv["ref"], c["num"],
         c["co_no"], c["num"], c["ca_num"], day,
         transaction,
         regime, c["cat_compta"], c["cg_num"], heure,
         tax1, tax2, day, code1, code2,
         inv["total_ht"], TYPE_FACTURE, inv["total_ht"], inv["total_ttc"],
         inv["total_ttc"])


def insert_lines(cur, inv):
    c = inv["client"]
    day = datetime.combine(inv["date"], datetime.min.time())
    code1 = None if inv["exempt"] else "C18"
    code2 = None if inv["exempt"] else "C009"
    for line in inv["lines"]:
        a = line["article"]
        cur.execute("""
            INSERT INTO F_DOCLIGNE (DO_Domaine, DO_Type, CT_Num, DO_Piece, DO_Date,
                DL_Ligne, DO_Ref, AR_Ref, DL_Design, DL_Qte, DL_QteBC, DL_QteBL,
                DL_PrixUnitaire, DL_Taxe1, DL_Taxe2, CO_No, DL_PrixRU, DL_CMUP,
                EU_Enumere, EU_Qte, DL_NoRef, DL_TypePL, DL_PUTTC, DO_DateLivr,
                CA_Num, DL_Valorise, DL_MontantHT, DL_MontantTTC, DL_DatePL,
                DL_QtePL, DL_CodeTaxe1, DL_CodeTaxe2, DL_No, DO_DocType, PF_Num)
            VALUES (?,?,?,?,?,
                ?,?,?,?,?,?,?,
                ?,?,?,?,?,?,
                ?,?,?,?,?,?,
                ?,1,?,?,?,
                ?,?,?,?,?,'')
        """, DOMAINE_VENTE, TYPE_FACTURE, c["num"], inv["piece"], day,
             line["ligne"], inv["ref"], a["ref"], a["design"], line["qte"],
             line["qte"], line["qte"], line["pu"], line["tax1"], line["tax2"],
             c["co_no"], a["prix_ach"], a["prix_ach"], "Unite", line["qte"],
             line["no_ref"], 1, line["puttc"], day, c["ca_num"], line["ht"],
             line["ttc"], day, line["qte"], code1, code2, line["line_no"],
             TYPE_FACTURE)


def purge(cur):
    cur.execute("""
        DELETE FROM F_DOCLIGNE
        WHERE DO_Domaine = ? AND DO_Type = ? AND DO_Ref LIKE ?
    """, DOMAINE_VENTE, TYPE_FACTURE, SEED_PATTERN)
    lines = cur.rowcount
    cur.execute("""
        DELETE FROM F_DOCENTETE
        WHERE DO_Domaine = ? AND DO_Type = ? AND DO_Ref LIKE ?
    """, DOMAINE_VENTE, TYPE_FACTURE, SEED_PATTERN)
    headers = cur.rowcount
    return headers, lines


def main(argv=None):
    args = parse_args(argv)
    if not args.password:
        print("ERREUR: mot de passe Sage manquant (--password ou "
              "TCONNECTOR_SAGE_PASSWORD)", file=sys.stderr)
        return 2
    if args.target < 0:
        print("ERREUR: --target doit etre positif", file=sys.stderr)
        return 2
    if args.exempt < 0:
        print("ERREUR: --exempt doit etre positif", file=sys.stderr)
        return 2

    conn = connect(args)
    cur = conn.cursor()
    try:
        if args.purge:
            headers, lines = purge(cur)
            if args.dry_run:
                conn.rollback()
                print("[dry-run] purge annulee : {} entete(s), {} ligne(s)".format(headers, lines))
            else:
                conn.commit()
                print("Purge : {} entete(s), {} ligne(s) supprime(s)".format(headers, lines))
            return 0

        clients = load_clients(cur)
        articles = load_articles(cur)
        pieces = existing_pieces(cur, args.prefix)
        if not clients:
            print("ERREUR: aucun client (F_COMPTET CT_Type=0)", file=sys.stderr)
            return 2
        if not articles:
            print("ERREUR: aucun article vendable (F_ARTICLE)", file=sys.stderr)
            return 2

        first = next_sequence(pieces, args.prefix)
        line_no = max_line_no(cur) + 1

        if args.exempt > 0:
            count = args.exempt
            invoices, _ = build_invoices(args, clients, articles, first, count,
                                         line_no, exempt=True)
            print("Clients: {} | articles: {} | factures exonerees a creer: {}".format(
                len(clients), len(articles), count))
        else:
            existing = count_existing(cur)
            missing = args.target - existing
            print("Clients: {} | articles: {} | factures vente existantes: {} | a creer: {}".format(
                len(clients), len(articles), existing, max(missing, 0)))
            if missing <= 0:
                print("Objectif deja atteint, rien a faire.")
                return 0
            count = missing
            invoices, _ = build_invoices(args, clients, articles, first, count,
                                         line_no, exempt=False)

        total_lines = sum(len(i["lines"]) for i in invoices)
        print("Plage: {} .. {} | {} lignes".format(
            invoices[0]["piece"], invoices[-1]["piece"], total_lines))
        if args.dry_run:
            for inv in invoices[:5]:
                print("  {} {} {} HT={} TTC={} lignes={} exoneree={}".format(
                    inv["piece"], inv["date"], inv["client"]["num"],
                    inv["total_ht"], inv["total_ttc"], len(inv["lines"]),
                    inv["exempt"]))
            print("  ... ({} factures au total)".format(len(invoices)))
            print("[dry-run] aucune ecriture effectuee")
            return 0

        done = 0
        for start in range(0, len(invoices), args.batch):
            batch = invoices[start:start + args.batch]
            try:
                for inv in batch:
                    insert_header(cur, inv)
                    insert_lines(cur, inv)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            done += len(batch)
            print("  {}/{} factures".format(done, len(invoices)))
        print("Termine : {} factures ajoutees.".format(done))
        return 0
    except Exception as exc:
        conn.rollback()
        print("ERREUR: {}".format(exc), file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
