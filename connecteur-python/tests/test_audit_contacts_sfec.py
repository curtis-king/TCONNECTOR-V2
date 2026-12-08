"""Audit lecture seule des contacts SFEC (script `audit_contacts_sfec`)."""
from scripts import audit_contacts_sfec as audit


def test_row_prefere_sage_et_detecte_contact_incomplet():
    info = {
        "tiers_nom": "Client Miroir",
        "mirror_email": "",
        "mirror_telephone": "060000000",
        "mirror_niu": "",
        "numeros": ["FA-1", "FA-2"],
    }
    contact = {
        "sage_nom": "Client Sage",
        "sage_niu": "M0000000000000001",
        "sage_email": "client@example.com",
        "sage_telephone": "",
    }

    row = audit._row("411TEST", info, contact)

    assert row["tiers_nom"] == "Client Sage"
    assert row["niu"] == "M0000000000000001"
    assert row["email"] == "client@example.com"
    assert row["telephone"] == "060000000"
    assert row["email_source"] == "sage"
    assert row["telephone_source"] == "miroir"
    assert row["contact_complet"] == "oui"
    assert row["factures"] == 2


def test_row_signale_absence_de_contact():
    info = {
        "tiers_nom": "Sans Contact",
        "mirror_email": "",
        "mirror_telephone": "",
        "mirror_niu": "",
        "numeros": ["FA-3"],
    }

    row = audit._row("411VIDE", info, {})

    assert row["contact_complet"] == "non"
    assert row["email_source"] == "-"
    assert row["telephone_source"] == "-"


def test_main_mirror_only_ne_lit_pas_sage(monkeypatch, capsys):
    monkeypatch.setattr(audit, "_load_mirror", lambda statut: {
        "411TEST": {
            "tiers_nom": "Client Test",
            "mirror_email": "client@example.com",
            "mirror_telephone": "060000000",
            "mirror_niu": "M0000000000000001",
            "numeros": ["FA-1"],
        },
    })
    monkeypatch.setattr(
        audit, "_sage_contacts",
        lambda codes: (_ for _ in ()).throw(AssertionError("Sage ne doit pas etre lu")))

    assert audit.main(["--mirror-only"]) == 0
    out = capsys.readouterr().out
    assert "Contacts complets : 1" in out
    assert "411TEST" in out
