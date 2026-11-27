"""Profils de schéma Sage : chargement, replis SQL et écritures adaptatives.

Ces tests simulent les deux générations de schéma rencontrées :

- BIJOU : `DO_TotalTTC` / `DO_NetAPayer` présents, type 7 = avoir ;
- FOMICO : ces colonnes absentes, type 7 = facture comptabilisée
  (l'avoir exige un montant négatif), `CG_NumPrinc` obligatoire.
"""
from contextlib import contextmanager

import pytest

from app.integration.sage import profiles, schema, writer


@pytest.fixture(autouse=True)
def _clear_profile_cache():
    profiles.refresh_profiles()
    yield
    profiles.refresh_profiles()


class _FakeCursor:
    def __init__(self, fetch_rows=None):
        self.sql = None
        self.params = ()
        self._rows = list(fetch_rows or [])

    def execute(self, sql, params=()):
        self.sql = " ".join(sql.split())
        self.params = tuple(params)

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@contextmanager
def _fake_cursor_ctx(cursor):
    yield cursor


def _use_profile(monkeypatch, name):
    monkeypatch.setattr(profiles, "get_active_profile",
                        lambda force=False: profiles.resolve_profile(name))


def _use_columns(monkeypatch, columns):
    monkeypatch.setattr(schema, "_TABLE_MAP", {"documents": "F_DOCENTETE"})
    monkeypatch.setattr(schema, "_TABLE_COLUMNS",
                        {"F_DOCENTETE": set(columns)})


BIJOU_COLS = {
    "DO_TOTALHT", "DO_TOTALTTC", "DO_NETAPAYER",
    "DO_TAXE1", "DO_TAXE2", "DO_TAXE3", "DO_TYPE",
}
FOMICO_COLS = {
    "DO_TOTALHT", "DO_TAXE1", "DO_TAXE2", "DO_TAXE3", "DO_TYPE",
}


def test_les_trois_profils_sont_disponibles():
    assert profiles.list_profiles() == ["sage_core", "bijou", "fomico"]


def test_heritage_fomico_active_la_regle_du_signe():
    resolved = profiles.resolve_profile("fomico")
    assert resolved["_chain"] == ["fomico", "sage_core"]
    assert resolved["documents"]["types"]["credit_requires_negative"] is True
    # Les champs non surchargés viennent du socle.
    assert resolved["documents"]["fields"]["montant_ttc"]["fallback"]


def test_cle_inconnue_refusee(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: bad\ninconnue: true\n", encoding="utf-8")
    with pytest.raises(profiles.ProfileError, match="inconnues"):
        profiles.load_profile_file(str(bad))


def test_heritage_circulaire_refuse(tmp_path, monkeypatch):
    (tmp_path / "a.yaml").write_text(
        "name: a\nextends: b\n", encoding="utf-8")
    (tmp_path / "b.yaml").write_text(
        "name: b\nextends: a\n", encoding="utf-8")
    monkeypatch.setattr(profiles, "profile_dirs", lambda: [str(tmp_path)])
    with pytest.raises(profiles.ProfileError, match="circulaire"):
        profiles.resolve_profile("a")


def test_repli_fomico_calcule_le_ttc_sans_colonne_dediee(monkeypatch):
    _use_profile(monkeypatch, "fomico")
    _use_columns(monkeypatch, FOMICO_COLS)

    ttc = schema.resolve_doc_field("montant_ttc")
    assert "DO_TotalHT" in ttc and "DO_Taxe1" in ttc
    assert "DO_TotalTTC" not in ttc
    # Le reste à payer retombe sur le TTC calculé.
    assert schema.resolve_doc_field("montant_restant") == ttc


def test_repli_bijou_garde_les_colonnes_dediees(monkeypatch):
    _use_profile(monkeypatch, "bijou")
    _use_columns(monkeypatch, BIJOU_COLS)

    assert schema.resolve_doc_field("montant_ttc") == "ISNULL(d.[DO_TotalTTC], 0)"
    assert schema.resolve_doc_field("montant_restant") == "ISNULL(d.[DO_NetAPayer], 0)"


def test_avoir_fomico_exige_un_montant_negatif(monkeypatch):
    _use_profile(monkeypatch, "fomico")
    _use_columns(monkeypatch, FOMICO_COLS)
    case = schema.credit_type_case("d")
    assert "DO_TotalHT, 0) < 0" in case
    assert "'avoir'" in case


def test_avoir_bijou_se_fie_au_type(monkeypatch):
    _use_profile(monkeypatch, "bijou")
    _use_columns(monkeypatch, BIJOU_COLS)
    case = schema.credit_type_case("d")
    assert "DO_TotalHT, 0) < 0" not in case
    assert case.startswith("CASE WHEN d.DO_Type IN (7, 8)")


def test_classification_python_suit_le_profil(monkeypatch):
    _use_profile(monkeypatch, "fomico")
    assert schema.is_credit_document(7, 1000) is False
    assert schema.is_credit_document(7, -1000) is True
    assert schema.is_credit_document(8, -50) is True
    assert schema.is_credit_document(6, -50) is False

    _use_profile(monkeypatch, "bijou")
    assert schema.is_credit_document(7, 1000) is True


def test_miroir_reclasse_les_factures_comptabilisees(monkeypatch):
    from app.sync import bidirectional

    _use_profile(monkeypatch, "fomico")
    base = {
        "numero": "2402310", "sage_type": 7, "do_type_raw": 7,
        "montant_ht": 1000, "montant_ttc": 1180, "lignes": [],
    }
    assert bidirectional._mirror_fields(base)["type_doc"] == "vente"
    avoir = dict(base, montant_ht=-275053, montant_ttc=-324562)
    assert bidirectional._mirror_fields(avoir)["type_doc"] == "avoir"


def test_contact_ecrit_cg_numprinc_quand_il_est_obligatoire(monkeypatch):
    _use_profile(monkeypatch, "fomico")
    cursor = _FakeCursor(fetch_rows=[])  # tiers absent -> INSERT
    monkeypatch.setattr(writer, "_get_sage_cursor",
                        lambda: _fake_cursor_ctx(cursor))
    monkeypatch.setattr(schema, "_has_col",
                        lambda table, column: column.upper() == "CG_NUMPRINC")
    monkeypatch.setattr(writer, "get_sqlite_cursor",
                        lambda: _fake_cursor_ctx(_FakeCursor()))
    monkeypatch.setattr(writer, "log_sync",
                        lambda *a, **k: None)

    result = writer.write_contact_to_sage(
        {"id": 1, "code": "CLI001", "nom": "Client test", "type": "client"})

    assert result["success"] is True
    assert "CG_NumPrinc" in cursor.sql
    assert "411100" in cursor.params


def test_contact_bijou_n_ajoute_pas_de_colonne_obligatoire(monkeypatch):
    _use_profile(monkeypatch, "bijou")
    cursor = _FakeCursor(fetch_rows=[])
    monkeypatch.setattr(writer, "_get_sage_cursor",
                        lambda: _fake_cursor_ctx(cursor))
    monkeypatch.setattr(writer, "get_sqlite_cursor",
                        lambda: _fake_cursor_ctx(_FakeCursor()))
    monkeypatch.setattr(writer, "log_sync",
                        lambda *a, **k: None)

    writer.write_contact_to_sage(
        {"id": 1, "code": "CLI001", "nom": "Client test", "type": "client"})

    assert "CG_NumPrinc" not in cursor.sql


def test_facture_fomico_n_ecrit_pas_les_colonnes_absentes(monkeypatch):
    _use_profile(monkeypatch, "fomico")
    cursor = _FakeCursor()
    monkeypatch.setattr(writer, "_get_sage_cursor",
                        lambda: _fake_cursor_ctx(cursor))
    monkeypatch.setattr(writer, "ensure_contact_in_sage",
                        lambda code: {"success": True, "ct_num": code})
    monkeypatch.setattr(writer, "get_sqlite_cursor",
                        lambda: _fake_cursor_ctx(_FakeCursor()))
    monkeypatch.setattr(writer, "log_sync",
                        lambda *a, **k: None)
    monkeypatch.setattr(schema, "_has_col",
                        lambda table, column: column.upper() in {
                            "DO_STATUT", "DO_VALIDE"})
    monkeypatch.setattr(schema, "_get_tiers_col", lambda: "DO_Tiers")

    result = writer.write_invoice_to_sage({
        "id": 7, "numero": "FA000007", "date_facture": "2026-11-01",
        "tiers_code": "CLI001", "type_doc": "vente",
        "montant_ht": 1000, "montant_tva": 180, "montant_ttc": 1180,
        "lignes": [],
    })

    assert result["success"] is True
    assert "INSERT INTO F_DOCENTETE" in cursor.sql
    assert "DO_TotalTTC" not in cursor.sql
    assert "DO_NetAPayer" not in cursor.sql
    assert "DO_Statut" in cursor.sql and "DO_Valide" in cursor.sql
