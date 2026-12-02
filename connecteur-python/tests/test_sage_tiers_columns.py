"""Lecture des colonnes F_COMPTET : le nom du client ne doit pas etre perdu.

Regression : `_ct()` comparait `expr_col.upper()` a un ensemble de noms en casse mixte
(`CT_Intitule`), donc la comparaison etait toujours fausse et `tiers_nom` valait '' pour
toutes les factures lues depuis Sage.
"""
from app.integration.sage import database as sage_database
from app.integration.sage import writer as sage_writer
from tests.test_sage_pull_window import SFEC_COLS, _Desc, _FakeCursor

# Noms tels que SQL Server les renvoie (INFORMATION_SCHEMA), en casse mixte.
TIERS_COLS = ["CT_Num", "CT_Intitule", "CT_NIU", "CT_Identifiant", "CT_Telephone",
              "CT_Adresse", "CT_Ville", "CT_Pays", "CT_EMail"]


class _TiersCursor(_FakeCursor):
    def __init__(self, tiers_cols, **kwargs):
        super().__init__(**kwargs)
        self.tiers_cols = list(tiers_cols)

    def execute(self, sql, params=()):
        super().execute(sql, params)
        compact = " ".join(sql.split())
        if "INFORMATION_SCHEMA.COLUMNS" in compact and "F_COMPTET" in compact:
            self.rows = [(col,) for col in self.tiers_cols]


def _tiers_query(monkeypatch, tiers_cols):
    cursor = _TiersCursor(tiers_cols, doc_cols=SFEC_COLS)
    monkeypatch.setattr(sage_writer, "_get_sage_cursor", lambda: cursor)
    monkeypatch.setattr(sage_database, "fetch_doc_lines_batch", lambda *a, **k: {})
    sage_writer.read_invoices_from_sage(sage_pull_days=0)
    queries = [sql for sql, _ in cursor.calls if "FROM F_DOCENTETE d" in sql]
    assert len(queries) == 1
    return queries[0]


def test_nom_du_tiers_est_lu_malgre_la_casse_mixte(monkeypatch):
    sql = _tiers_query(monkeypatch, TIERS_COLS)
    assert "ISNULL(c.CT_Intitule, '') AS tiers_nom" in sql
    assert "LEFT JOIN F_COMPTET c ON d.DO_Tiers = c.CT_Num" in sql


def test_toutes_les_colonnes_tiers_presentes_sont_lues(monkeypatch):
    sql = _tiers_query(monkeypatch, TIERS_COLS)
    for column in ("CT_Adresse", "CT_Telephone", "CT_EMail", "CT_Ville", "CT_Pays"):
        assert "ISNULL(c.{}, '')".format(column) in sql


def test_colonne_absente_garde_le_repli_vide(monkeypatch):
    sql = _tiers_query(monkeypatch, ["CT_Num", "CT_Intitule"])
    assert "ISNULL(c.CT_Intitule, '') AS tiers_nom" in sql
    assert "c.CT_Telephone" not in sql
    assert "'' AS tiers_telephone" in sql


def test_sans_table_tiers_pas_de_jointure(monkeypatch):
    sql = _tiers_query(monkeypatch, [])
    assert "LEFT JOIN F_COMPTET" not in sql
    assert "'' AS tiers_nom" in sql
