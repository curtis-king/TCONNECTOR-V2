"""Lecteur comptable Sage : totaux par piece et classification A a E (lecture seule)."""
import pytest

from app.integration.sage import accounting as acc


class _Cursor:
    """Curseur factice : rend des lignes (EC_Piece, EC_RefPiece, CG_Num, EC_Sens, SUM)."""
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, sql, params=()):
        self.calls.append((sql, list(params)))

    def fetchall(self):
        return self.rows


def _read(rows, pieces):
    cursor = _Cursor(rows)
    return acc.read_accounting(pieces, cursor=cursor), cursor


def test_facture_230636_exoneree_groupe_a():
    # Comptabilite reelle de 230636 (base de test FOMICO) : aucune TVA ni centime.
    rows = [("230636", "", "411100", 0, 1218368.0),
            ("230636", "", "706160", 1, 1207500.0),
            ("230636", "", "70627", 1, 10868.0)]
    summary = _read(rows, ["230636"])[0]["230636"]
    assert (summary.ttc, summary.ht, summary.tva, summary.centime) == (1218368.0, 1218368.0, 0, 0)
    assert summary.group == acc.GROUP_EXEMPT


def test_groupe_b_tva_18_et_centime():
    rows = [("F1", "", "411100", 0, 1189.0),
            ("F1", "", "706100", 1, 1000.0),
            ("F1", "", "443100", 1, 180.0),
            ("F1", "", "446000", 1, 9.0)]
    summary = _read(rows, ["F1"])[0]["F1"]
    assert summary.group == acc.GROUP_VAT
    assert (summary.tva, summary.centime) == (180.0, 9.0)


def test_groupe_c_taxe_non_tva():
    rows = [("F2", "", "411100", 0, 1009.0),
            ("F2", "", "706100", 1, 1000.0),
            ("F2", "", "446010", 1, 9.0)]
    assert _read(rows, ["F2"])[0]["F2"].group == acc.GROUP_OTHER_TAX


def test_groupe_d_sans_comptabilite():
    summary = _read([], ["F3"])[0]["F3"]
    assert summary.entries == 0 and summary.group == acc.GROUP_NO_ACCOUNTING


def test_groupe_e_incoherent():
    # 446 sur-comptabilise (cas 100231124) et 411 seul (cas 220904)
    over = [("F4", "", "411100", 0, 1000.0), ("F4", "", "706100", 1, 900.0),
            ("F4", "", "446000", 1, 8.0)]
    only_411 = [("F5", "", "411100", 0, 500.0)]
    assert _read(over, ["F4"])[0]["F4"].group == acc.GROUP_INCONSISTENT
    assert _read(only_411, ["F5"])[0]["F5"].group == acc.GROUP_INCONSISTENT


def test_tolerance_un_franc():
    rows = [("F6", "", "411100", 0, 1000.0), ("F6", "", "706100", 1, 999.5)]
    assert _read(rows, ["F6"])[0]["F6"].group == acc.GROUP_EXEMPT
    rows = [("F7", "", "411100", 0, 1000.0), ("F7", "", "706100", 1, 997.0)]
    assert _read(rows, ["F7"])[0]["F7"].group == acc.GROUP_INCONSISTENT


def test_reglement_via_ref_piece_donne_le_paye_et_le_reste_du():
    rows = [("F8", "", "411100", 0, 1000.0), ("F8", "", "706100", 1, 1000.0),
            ("RG1", "F8", "411100", 1, 400.0), ("RG1", "F8", "521100", 0, 400.0)]
    summary = _read(rows, ["F8"])[0]["F8"]
    assert summary.paid == 400.0
    assert summary.amount_due == 600.0
    assert summary.ttc == 1000.0  # le debit du reglement (521) n'est pas du TTC


def test_pieces_dedoublonnees_et_decoupage_en_lots(monkeypatch):
    monkeypatch.setattr(acc, "CHUNK", 2)
    result, cursor = _read([], ["A", "B", "C", "A", " ", ""])
    assert list(result) == ["A", "B", "C"]
    assert len(cursor.calls) == 2  # 3 pieces, lots de 2
    sql, params = cursor.calls[0]
    assert sql.count("?") == len(params) == 4  # 2 pieces x 2 listes


def test_requete_est_en_lecture_seule_et_parametree():
    _, cursor = _read([], ["F9"])
    sql, params = cursor.calls[0]
    assert sql.lstrip().upper().startswith("SELECT")
    for word in ("INSERT", "UPDATE", "DELETE", "MERGE", "DROP"):
        assert word not in sql.upper()
    assert "F9" not in sql and params == ["F9", "F9"]
    assert "[F_ECRITUREC]" in sql
