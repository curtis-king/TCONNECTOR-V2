"""Contrat SFEC du destinataire `business` (sandbox, verifie le 2026-12-04).

SFEC exige desormais, pour un destinataire `business`, le NIU, le nom, le
telephone et un email au format valide. Le telephone et l'email ne sont plus
limites a `government`/`foreign`. Ces tests verrouillent la validation locale
pour que l'echec soit visible dans « Contraintes SFEC » avant tout POST.

Reference : docs/checking/suivi/2026-12-04-contact-business-obligatoire-sfec.md
"""
import copy

import pytest

from app.integration.sfec import endpoints
from app.integration.sfec.endpoints import validate_sfec_payload


def _payload(**overrides):
    payload = {
        "invoice_type": "salesInvoice",
        "currency": "XAF",
        "recipient_type": "business",
        "payment_method": "bank_transfer",
        "recipient_name": "Test Buyer Company",
        "recipient_niu": "P12BUYER123456789",
        "recipient_phone": "+242060000000",
        "recipient_email": "buyer@example.cg",
        "recipient_address": "",
        "recipient_rccm": "",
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
    payload.update(overrides)
    return payload


def _contact_errors(payload):
    return [e for e in validate_sfec_payload(payload)
            if e.startswith(("recipient_email", "recipient_phone",
                             "recipient_niu", "recipient_rccm",
                             "recipient_address"))]


def test_business_avec_contact_valide_passe():
    assert _contact_errors(_payload()) == []


def test_business_sans_email_est_refuse():
    payload = _payload()
    payload.pop("recipient_email")
    errors = _contact_errors(payload)
    assert any(e == "recipient_email requis pour recipient_type=business"
               for e in errors)


def test_business_email_vide_est_refuse():
    errors = _contact_errors(_payload(recipient_email=""))
    assert any(e == "recipient_email requis pour recipient_type=business"
               for e in errors)


def test_business_email_invalide_est_refuse():
    errors = _contact_errors(_payload(recipient_email="pas-un-mail"))
    assert any(e.startswith("recipient_email invalide") for e in errors)


def test_business_email_sans_domaine_est_refuse():
    errors = _contact_errors(_payload(recipient_email="buyer@local"))
    assert any(e.startswith("recipient_email invalide") for e in errors)


def test_business_email_avec_espaces_est_refuse():
    errors = _contact_errors(_payload(recipient_email="  buyer@example.cg  "))
    assert any(e.startswith("recipient_email invalide") for e in errors)


def test_business_email_trop_long_est_refuse():
    email = "a" * 246 + "@x.cg"
    errors = _contact_errors(_payload(recipient_email=email))
    assert any(e.startswith("recipient_email trop long") for e in errors)


def test_business_sans_telephone_est_refuse():
    payload = _payload()
    payload.pop("recipient_phone")
    errors = _contact_errors(payload)
    assert any(e == "recipient_phone requis pour recipient_type=business"
               for e in errors)


def test_business_sans_niu_est_refuse():
    payload = _payload()
    payload.pop("recipient_niu")
    errors = _contact_errors(payload)
    assert any(e == "recipient_niu requis pour recipient_type=business"
               for e in errors)


def test_individual_sans_contact_passe():
    payload = _payload(recipient_type="individual")
    payload.pop("recipient_niu")
    payload.pop("recipient_phone")
    payload.pop("recipient_email")
    assert _contact_errors(payload) == []


def test_government_sans_niu_mais_avec_contact_passe():
    payload = _payload(recipient_type="government")
    payload.pop("recipient_niu")
    assert _contact_errors(payload) == []


def test_government_sans_email_est_refuse():
    payload = _payload(recipient_type="government")
    payload.pop("recipient_email")
    errors = _contact_errors(payload)
    assert any(e == "recipient_email requis pour recipient_type=government"
               for e in errors)


def test_foreign_sans_telephone_est_refuse():
    payload = _payload(recipient_type="foreign")
    payload.pop("recipient_phone")
    errors = _contact_errors(payload)
    assert any(e == "recipient_phone requis pour recipient_type=foreign"
               for e in errors)


def test_adresse_limitee_a_250_caracteres():
    errors = _contact_errors(_payload(recipient_address="a" * 251))
    assert any(e.startswith("recipient_address trop long") for e in errors)


def test_rccm_limite_a_100_caracteres():
    errors = _contact_errors(_payload(recipient_rccm="a" * 101))
    assert any(e.startswith("recipient_rccm trop long") for e in errors)


def test_le_payload_dorigine_nest_pas_modifie():
    payload = _payload()
    original = copy.deepcopy(payload)
    validate_sfec_payload(payload)
    assert payload == original


def _business_invoice(**overrides):
    invoice = {
        "numero": "FA-BUSINESS-1",
        "type_doc": "vente",
        "nom_tiers": "Client Business",
        "recipient_type_raw": "business",
        "recipient_niu": "M0000000000000001",
        "recipient_phone": "+242060000000",
        "recipient_email": "client@example.com",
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
    invoice.update(overrides)
    return invoice


@pytest.mark.parametrize("field", ["recipient_email", "recipient_phone"])
def test_certification_business_sans_contact_bloque_avant_http(
        monkeypatch, field):
    """Un contact manquant doit produire un 422 local, sans créer de client SFEC."""
    created = []

    class FakeClient:
        def __init__(self):
            created.append(True)

        def certify(self, payload):  # pragma: no cover - ne doit pas etre appele
            raise AssertionError("aucun POST SFEC ne doit partir")

    monkeypatch.setattr(endpoints, "SfecClient", FakeClient)
    invoice = _business_invoice(**{field: ""})

    with pytest.raises(Exception) as exc:
        endpoints.certify_invoice(invoice)

    assert "{} requis pour recipient_type=business".format(field) in str(exc.value)
    assert getattr(exc.value, "status_code", None) == 422
    assert created == []

