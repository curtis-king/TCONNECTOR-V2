"""Diagnostic « Contraintes SFEC » : rapport lisible et API lecture seule.

Le rapport ne rejoue pas les regles : il doit exposer exactement les messages
de `validate_sfec_payload` et `check_sage_totals`. Ces tests verrouillent
cette equivalence, l'absence de champ non classe, et l'API GET.
"""
from flask import session

from app.integration.sfec.constraints import (
    normalize_invoice,
    sfec_constraint_report,
)
from app.integration.sfec.endpoints import (
    check_sage_totals,
    sqlite_invoice_to_sfec,
    validate_sfec_payload,
)
from app.storage import db as sqlite_db
from app.web.auth.security import _required_permission


def _bad_invoice():
    return {
        "numero": "FA-CONS-1",
        "type_doc": "vente",
        "tiers_code": "411TEST",
        "tiers_nom": "",
        "tiers_niu": "",
        "tiers_telephone": "",
        "tiers_email": "",
        "tiers_adresse": "",
        "tiers_type": "business",
        "montant_ht": 1000,
        "montant_tva": 180,
        "montant_ttc": 1180,
        "montant_restant": 1180,
        "lignes": [{
            "designation": "Produit",
            "quantite": 1,
            "prix_unitaire": 0,
            "montant_ht": 0,
            "montant_tva": 0,
            "montant_ttc": 0,
            "taux_tva": 18,
        }],
    }


def _valid_payload():
    return {
        "invoice_type": "salesInvoice",
        "currency": "XAF",
        "recipient_type": "business",
        "payment_method": "bank_transfer",
        "recipient_name": "Client Test",
        "recipient_niu": "M0000000000000001",
        "recipient_phone": "+242060000000",
        "recipient_email": "client@example.com",
        "recipient_address": "",
        "items": [{
            "unit_price": 1000,
            "quantity": 1,
            "subtotal": 1000,
            "discount_amount": 0,
            "amount_after_discount": 1000,
            "tax_amount": 180,
            "net_amount": 1180,
            "total_amount": 1180,
            "tax_rate": "18",
            "designation": "Produit",
            "type": "product",
        }],
        "total_amount": 1180,
        "subtotal": 1000,
        "total_line_discount_amount": 0,
        "total_tax_amount": 180,
        "total_tax_t_amount": 180,
        "total_tax_r_amount": 0,
        "total_exempt_amount": 0,
        "amount_due": 1180,
        "additional_cent_tax": 0,
        "electronic_stamp_duty": 0,
    }


def test_rapport_reprend_exactement_les_validateurs():
    invoice = normalize_invoice(_bad_invoice())
    payload = sqlite_invoice_to_sfec(invoice)
    expected = list(validate_sfec_payload(payload))
    expected += list(check_sage_totals(invoice, payload))

    report = sfec_constraint_report(invoice, payload=payload)

    assert report["global_status"] == "ko"
    assert report["blocking"] == expected
    assert report["errors"] == expected
    # Aucune regle du rapport ne doit laisser un message sans champ.
    assert [s for s in report["sections"] if s["id"] == "other"] == []
    assert report["summary"]["ko"] >= 2


def test_rapport_identifie_les_champs_en_echec():
    report = sfec_constraint_report(normalize_invoice(_bad_invoice()))
    fields = {
        check["field"]: check
        for section in report["sections"]
        for check in section["checks"]
    }
    assert fields["recipient_name"]["status"] == "ko"
    assert fields["recipient_name"]["message"] == "recipient_name requis"
    assert fields["items[0].unit_price"]["status"] == "ko"
    assert fields["items[0].unit_price"]["line"] == 1
    assert fields["items[0].unit_price"]["group"] == "items[0]"


def test_rapport_facture_valide_sans_echec():
    invoice = {
        "numero": "FA-CONS-OK",
        "type_doc": "vente",
        "tiers_nom": "Client Test",
        "montant_ht": 1000,
        "montant_ttc": 1180,
        "lignes": [],
    }
    report = sfec_constraint_report(
        normalize_invoice(invoice), payload=_valid_payload())

    assert report["global_status"] == "ok"
    assert report["error_count"] == 0
    assert report["summary"]["ko"] == 0
    assert report["summary"]["ok"] > 0
    assert report["payload"]["recipient_name"] == "Client Test"


def test_rapport_business_sans_contact_affiche_email_et_telephone_ko():
    """Depuis le 2026-12-04, SFEC exige email + telephone pour business.

    Le diagnostic doit le voir avant le POST : les deux champs sont en `ko`
    et les messages sont ceux de `validate_sfec_payload`.
    """
    invoice = {
        "numero": "FA-CONS-BUSINESS",
        "type_doc": "vente",
        "tiers_code": "411BUSINESS",
        "tiers_nom": "Client Business",
        "tiers_niu": "M0000000000000001",
        "tiers_telephone": "",
        "tiers_email": "",
        "tiers_adresse": "",
        "tiers_type": "business",
        "montant_ht": 1000,
        "montant_tva": 180,
        "montant_ttc": 1189,
        "montant_restant": 1189,
        "lignes": [{
            "designation": "Produit",
            "quantite": 1,
            "prix_unitaire": 1000,
            "montant_ht": 1000,
            "montant_tva": 180,
            "montant_ttc": 1189,
            "taux_tva": 18,
        }],
    }
    normalized = normalize_invoice(invoice)
    payload = sqlite_invoice_to_sfec(normalized)
    report = sfec_constraint_report(normalized, payload=payload)
    fields = {
        check["field"]: check
        for section in report["sections"]
        for check in section["checks"]
    }

    assert payload["recipient_type"] == "business"
    assert fields["recipient_phone"]["status"] == "ko"
    assert fields["recipient_phone"]["message"] == (
        "recipient_phone requis pour recipient_type=business")
    assert fields["recipient_email"]["status"] == "ko"
    assert fields["recipient_email"]["message"] == (
        "recipient_email requis pour recipient_type=business")
    assert report["global_status"] == "ko"


def test_normalize_accepte_les_alias_du_cache_sage():
    invoice = normalize_invoice({
        "numero": "FA-CACHE-1",
        "nom_tiers": "Client Cache",
        "code_tiers": "411CACHE",
        "recipient_niu": "M0000000000000001",
        "recipient_phone": "690000000",
        "recipient_email": "client@example.com",
        "recipient_address": "Yaounde",
        "recipient_type_raw": "individual",
        "type_doc": "vente",
        "montant_ht": 1000,
        "montant_ttc": 1180,
        "sage_type": 6,
    })

    assert invoice["tiers_nom"] == "Client Cache"
    assert invoice["tiers_code"] == "411CACHE"
    assert invoice["tiers_niu"] == "M0000000000000001"
    assert invoice["tiers_telephone"] == "690000000"
    assert invoice["tiers_email"] == "client@example.com"
    assert invoice["tiers_adresse"] == "Yaounde"
    assert invoice["tiers_type"] == "individual"
    assert invoice["sage_piece"] == "FA-CACHE-1"


def test_api_constraints_numero_requis(client):
    response = client.get("/api/sfec/constraints")
    assert response.status_code == 400
    assert "numero" in response.get_json()["error"]


def test_api_constraints_facture_inconnue(client):
    response = client.get("/api/sfec/constraints?numero=INTROUVABLE-999")
    assert response.status_code == 404
    assert "introuvable" in response.get_json()["error"]


def test_api_constraints_facture_existante(client):
    with sqlite_db.get_cursor() as cur:
        cur.execute("SELECT numero FROM invoices ORDER BY id LIMIT 1")
        row = cur.fetchone()
    assert row is not None
    numero = str(row["numero"])

    response = client.get("/api/sfec/constraints?numero=" + numero)

    assert response.status_code == 200
    data = response.get_json()
    assert data["numero"] == numero
    assert isinstance(data["sections"], list)
    assert isinstance(data["blocking"], list)
    assert isinstance(data["warnings"], list)
    assert "payload" in data


def test_permission_diagnostic_ouverte_aux_lecteurs_factures(app_instance):
    with app_instance.test_request_context(
            "/api/sfec/constraints", method="GET"):
        session["user_role"] = "caissiere"
        permission, _ = _required_permission("/api/sfec/constraints", "GET")
    assert permission == "factures.voir"


def test_pages_exposent_le_bouton_contraintes(client, monkeypatch):
    import app.web.routes.dashboard as dashboard

    fake_invoice = {
        "id": 999999,
        "numero": "FA-BTN-1",
        "date_facture": "2026-01-01",
        "nom_tiers": "Client Test",
        "montant_ttc": 1180,
        "statut": "",
        "type_doc": "vente",
        "sage_type": 6,
        "sfec_statut": "A_SURVEILLER",
    }
    monkeypatch.setattr(
        dashboard, "get_cache",
        lambda: {"sales_invoices": [fake_invoice], "purchase_invoices": []})

    pending = client.get("/pending").get_data(as_text=True)
    invoices = client.get("/invoices").get_data(as_text=True)
    assert "sfecConstraints(" in pending
    assert "sfecConstraints(" in invoices
