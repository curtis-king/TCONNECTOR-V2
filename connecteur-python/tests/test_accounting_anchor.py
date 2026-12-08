"""Ancrage du payload SFEC sur la comptabilite Sage (decision 8.6 n° 1), derriere un drapeau."""
import pytest

from app.domain import accounting_anchor as aa
from app.integration.sage import accounting as acc
from app.integration.sfec import endpoints as ep


def _summary(piece, ttc, ht, tva=0.0, centime=0.0, paid=0.0, entries=4):
    return acc.AccountingSummary(piece=piece, ttc=ttc, ht=ht, tva=tva, centime=centime,
                                 paid=paid, entries=entries)


@pytest.fixture
def anchor_on(monkeypatch):
    """Active l'ancrage et fournit un lecteur comptable factice."""
    store = {}
    monkeypatch.setattr(aa, "enabled", lambda: True)
    monkeypatch.setattr(acc, "read_accounting",
                        lambda pieces, cursor=None: {p: store[p] for p in pieces})
    return store


def _line(name, net, rate="9", qty=1):
    return {"description": name, "designation": name, "quantite": qty,
            "prix_unitaire": net / qty, "montant_ht": net, "taux_tva": rate}


def _invoice(numero, lines, **extra):
    base = {"id": "0-6-" + numero, "numero": numero, "source": "sage", "type_doc": "vente",
            "date_facture": "2026-01-10", "tiers_code": "411X", "nom_tiers": "CLIENT TEST",
            "recipient_phone": "+242060000000", "recipient_email": "client@example.com",
            "montant_ht": sum(l["montant_ht"] for l in lines), "montant_ttc": sum(
                l["montant_ht"] for l in lines), "devise": "XAF", "lignes": lines}
    base.update(extra)
    return base


def _fiscal_errors(invoice, payload):
    errors = ep.validate_sfec_payload(payload) + ep.check_sage_totals(invoice, payload)
    return [e for e in errors if not e.startswith("recipient")]


def test_sans_drapeau_rien_ne_change(monkeypatch):
    monkeypatch.setattr(aa, "enabled", lambda: False)
    monkeypatch.setattr(acc, "read_accounting",
                        lambda *a, **k: pytest.fail("la comptabilite ne doit pas etre lue"))
    invoice = _invoice("F0", [_line("Article", 1000)])
    assert aa.anchor(invoice) is invoice
    assert aa.blockers(invoice) == []


@pytest.mark.parametrize("extra", [{"source": "pos"}, {"type_doc": "avoir"}, {"source": ""}])
def test_hors_perimetre_avoirs_et_factures_locales(anchor_on, extra):
    invoice = _invoice("F0", [_line("Article", 1000)], **extra)
    assert aa.anchor(invoice) is invoice


def test_facture_230636_exoneree_tous_les_articles_a_zero(anchor_on):
    # Lignes a 9 % (CAD1) + ligne CAD de revenu : 1 218 368 exonere, ni TVA ni centime.
    lines = [_line("Tubes", 140000, "9"), _line("Reglettes", 350000, "9"),
             _line("Piles", 717500, "9"), _line("CAD", 10868, "0")]
    anchor_on["230636"] = _summary("230636", 1218368, 1218368)
    invoice = _invoice("230636", lines, montant_ttc=1218368)
    payload = ep.db_invoice_to_sfec(invoice)
    assert payload["subtotal"] == payload["total_amount"] == 1218368
    assert payload["total_tax_amount"] == 0 and payload["additional_cent_tax"] == 0
    assert {i["tax_rate"] for i in payload["items"]} == {"0.0"} or all(
        float(i["tax_rate"]) == 0 for i in payload["items"])
    assert len(payload["items"]) == 4  # la ligne CAD est du revenu : gardee
    assert _fiscal_errors(invoice, payload) == []


def test_facture_230636_apres_reclassement_du_centime(anchor_on):
    # Apres OD : 10 868 de 70627 -> 446010. HT = 1 207 500, centime = 10 868.
    lines = [_line("Tubes", 140000, "9"), _line("Reglettes", 350000, "9"),
             _line("Piles", 717500, "9"), _line("CAD", 10868, "0")]
    anchor_on["230636"] = _summary("230636", 1218368, 1207500, centime=10868)
    invoice = _invoice("230636", lines, montant_ttc=1218368)
    payload = ep.db_invoice_to_sfec(invoice)
    assert payload["subtotal"] == 1207500
    assert payload["total_tax_amount"] == 0
    assert payload["additional_cent_tax"] == 10868
    assert "additional_taxes" not in payload
    assert payload["total_amount"] == 1218368
    assert len(payload["items"]) == 3  # la ligne CAD n'est plus du revenu
    assert _fiscal_errors(invoice, payload) == []


def test_groupe_b_tva_18_et_centime_comptabilises(anchor_on):
    anchor_on["F1"] = _summary("F1", 1189, 1000, tva=180, centime=9)
    invoice = _invoice("F1", [_line("Article", 1000, "0")], montant_ttc=1000)
    payload = ep.db_invoice_to_sfec(invoice)
    assert float(payload["items"][0]["tax_rate"]) == 18
    assert payload["total_tax_t_amount"] == 180
    assert payload["additional_cent_tax"] == 9
    assert payload["total_amount"] == 1189
    assert _fiscal_errors(invoice, payload) == []


def test_tva_comptabilisee_imposee_meme_si_l_arrondi_differe(anchor_on):
    # Cas 240210 : 18 % de 9 473 586 = 1 705 245,48 -> 1 705 245, Sage a comptabilise 1 705 246.
    anchor_on["240210"] = _summary("240210", 11264102, 9473586, tva=1705246, centime=85270)
    invoice = _invoice("240210", [_line("Article", 9473586, "0")], montant_ttc=9473586)
    payload = ep.db_invoice_to_sfec(invoice)
    assert payload["total_tax_amount"] == 1705246
    assert payload["total_amount"] == 11264102
    assert payload["amount_due"] == 11264102
    assert _fiscal_errors(invoice, payload) == []


def test_groupe_c_centime_seul_va_dans_additional_cent_tax(anchor_on):
    anchor_on["F2"] = _summary("F2", 1009, 1000, centime=9)
    invoice = _invoice("F2", [_line("Article", 1000, "9")], montant_ttc=1000)
    payload = ep.db_invoice_to_sfec(invoice)
    assert payload["total_tax_amount"] == 0
    assert payload["additional_cent_tax"] == 9
    assert "additional_taxes" not in payload
    assert payload["total_amount"] == 1009
    assert _fiscal_errors(invoice, payload) == []


def test_groupe_c_taxe_a_9_sans_code_sfec_est_bloquee(anchor_on, monkeypatch):
    monkeypatch.setattr(aa, "_validation_config", lambda: {})
    monkeypatch.setattr(ep, "_validation_config", lambda: {})
    anchor_on["F3"] = _summary("F3", 1099, 1000, centime=99)
    invoice = _invoice("F3", [_line("Article", 1000, "9")], montant_ttc=1099)
    payload = ep.db_invoice_to_sfec(invoice)
    errors = ep.check_sage_totals(invoice, payload)
    assert any("code SFEC" in e and "additional_taxes" in e for e in errors)
    assert payload["additional_cent_tax"] == 9


def test_groupe_c_taxe_a_9_avec_code_sfec_configure(anchor_on, monkeypatch):
    cfg = {"additional_tax_codes": {"9": "TAX_9"},
           "additional_tax_labels": {"9": "Taxe additionnelle 9 %"}}
    monkeypatch.setattr(aa, "_validation_config", lambda: cfg)
    monkeypatch.setattr(ep, "_validation_config", lambda: cfg)
    anchor_on["F3B"] = _summary("F3B", 1099, 1000, centime=99)
    invoice = _invoice("F3B", [_line("Article", 1000, "9")], montant_ttc=1099)
    payload = ep.db_invoice_to_sfec(invoice)
    assert payload["total_tax_amount"] == 0
    assert payload["additional_cent_tax"] == 9
    assert payload["additional_taxes"] == [{
        "tax_code": "TAX_9",
        "tax_label": "Taxe additionnelle 9 %",
        "tax_amount": 90,
        "tax_rate": 9.0,
    }]
    assert payload["total_amount"] == 1099
    assert _fiscal_errors(invoice, payload) == []


def test_groupes_d_et_e_ne_sont_jamais_certifies(anchor_on):
    anchor_on["D1"] = _summary("D1", 0, 0, entries=0)
    anchor_on["E1"] = _summary("E1", 1000, 900, centime=8)
    for numero, mot in (("D1", "sans ecriture"), ("E1", "incoherente")):
        invoice = _invoice(numero, [_line("Article", 900)])
        errors = ep.check_sage_totals(invoice, ep.db_invoice_to_sfec(invoice))
        assert errors and mot in errors[0]


def test_comptabilite_indisponible_bloque_au_lieu_de_certifier_a_l_ancienne(monkeypatch):
    monkeypatch.setattr(aa, "enabled", lambda: True)

    def boom(pieces, cursor=None):
        raise RuntimeError("Sage hors ligne")

    monkeypatch.setattr(acc, "read_accounting", boom)
    invoice = _invoice("F4", [_line("Article", 1000)])
    errors = ep.check_sage_totals(invoice, ep.db_invoice_to_sfec(invoice))
    assert errors and "indisponible" in errors[0]


def test_lignes_pseudo_taxes_exclues_quand_elles_ne_sont_pas_du_revenu(anchor_on):
    # HT comptable 1000 ; les lignes TVA/CAD (taxes, pas du revenu) sont en plus.
    anchor_on["F5"] = _summary("F5", 1189, 1000, tva=180, centime=9)
    lines = [_line("Article", 1000, "0"), _line("TVA", 180, "0"), _line("CAD", 9, "0")]
    anchored = aa.anchor(_invoice("F5", lines))
    assert [l["description"] for l in anchored["lignes"]] == ["Article"]
    assert aa.blockers(anchored) == []


def test_somme_des_lignes_differente_du_ht_comptable_est_a_arbitrer(anchor_on):
    anchor_on["F6"] = _summary("F6", 1000, 1000)
    anchored = aa.anchor(_invoice("F6", [_line("Article", 1011)]))
    assert any("Somme des lignes" in b for b in aa.blockers(anchored))


def test_tolerance_du_centime_arrondi_par_sage(anchor_on):
    # 85 270 comptabilise contre 85 262,3 attendu : arrondi Sage, pas une anomalie.
    anchor_on["F7"] = _summary("F7", 11264102, 9473586, tva=1705246, centime=85270)
    assert aa.blockers(aa.anchor(_invoice("F7", [_line("Article", 9473586)]))) == []
    # 9 % au lieu de 0,9 % reste detecte
    anchor_on["F8"] = _summary("F8", 1000 + 180 + 90, 1000, tva=180, centime=90)
    assert any("Centime" in b for b in aa.blockers(aa.anchor(_invoice("F8", [_line("A", 1000)]))))


def test_l_original_n_est_jamais_modifie_et_l_ancrage_est_idempotent(anchor_on):
    anchor_on["F9"] = _summary("F9", 1189, 1000, tva=180, centime=9)
    invoice = _invoice("F9", [_line("Article", 1000, "9")], montant_ttc=1000)
    anchored = aa.anchor(invoice)
    assert invoice["lignes"][0]["taux_tva"] == "9" and invoice["montant_ttc"] == 1000
    assert aa.anchor(anchored) is anchored


# ---------------------------------------------------------------------------
# Etape 4 : lignes a 0 retirees des items, signalees au comptable
# ---------------------------------------------------------------------------
def _zero(name, code="FOM-CER001", qty=1, price=0, net=0, numero_ligne=None):
    line = {"description": name, "designation": name, "code_produit": code, "quantite": qty,
            "prix_unitaire": price, "montant_ht": net, "taux_tva": "0"}
    if numero_ligne is not None:
        line["numero_ligne"] = numero_ligne
    return line


def test_certificat_inclus_a_zero_est_retire_et_signale(anchor_on):
    anchor_on["Z1"] = _summary("Z1", 1000, 1000)
    lines = [_line("Article", 1000, "0"), _zero("CERTIFICAT D'ORIGINE INCLUS", numero_ligne=2000)]
    invoice = _invoice("Z1", lines)
    anchored = aa.anchor(invoice)
    assert [l["description"] for l in anchored["lignes"]] == ["Article"]
    review = aa.review_items(anchored)
    assert len(review) == 1 and review[0]["kind"] == "gratuite"
    assert review[0]["line"] == 2000 and "FOM-CER001" in review[0]["message"]
    assert "a revoir par le comptable" in review[0]["message"]
    assert aa.blockers(anchored) == []
    # le payload n'a plus d'erreur de ligne a 0
    payload = ep.db_invoice_to_sfec(invoice)
    assert len(payload["items"]) == 1
    assert _fiscal_errors(invoice, payload) == []


def test_ligne_vide_est_ignoree_et_signalee(anchor_on):
    anchor_on["Z2"] = _summary("Z2", 1000, 1000)
    empty = {"description": "", "designation": "", "code_produit": "", "quantite": 0,
             "prix_unitaire": 0, "montant_ht": 0, "taux_tva": "0"}
    anchored = aa.anchor(_invoice("Z2", [_line("Article", 1000, "0"), empty]))
    review = aa.review_items(anchored)
    assert [r["kind"] for r in review] == ["vide"] and "vide" in review[0]["message"]
    assert len(anchored["lignes"]) == 1


def test_transport_et_emballage_a_zero_sont_signales(anchor_on):
    anchor_on["Z3"] = _summary("Z3", 500, 500)
    lines = [_line("Article", 500, "0"),
             _zero("TRANSPORT AERIEN", "FOM-ALL001"), _zero("EMBALLAGE PRODUIT", "FOM-BAZ016")]
    review = aa.review_items(aa.anchor(_invoice("Z3", lines)))
    assert len(review) == 2 and all(r["kind"] == "gratuite" for r in review)


def test_montant_positif_avec_prix_a_zero_est_bloque(anchor_on):
    anchor_on["Z4"] = _summary("Z4", 1000, 1000)
    bad = {"description": "Ligne louche", "designation": "Ligne louche", "quantite": 2,
           "prix_unitaire": 0, "montant_ht": 1000, "taux_tva": "0"}
    anchored = aa.anchor(_invoice("Z4", [bad]))
    assert any("quantite ou prix a 0" in b for b in aa.blockers(anchored))


def test_sans_ligne_a_zero_aucun_signalement(anchor_on):
    anchor_on["Z5"] = _summary("Z5", 1000, 1000)
    assert aa.review_items(aa.anchor(_invoice("Z5", [_line("Article", 1000, "0")]))) == []


def test_rapport_diagnostic_affiche_la_section_a_revoir(anchor_on):
    from app.integration.sfec.constraints import normalize_invoice, sfec_constraint_report
    anchor_on["Z6"] = _summary("Z6", 1000, 1000)
    lines = [_line("Article", 1000, "0"), _zero("CERTIFICAT D'ORIGINE INCLUS", numero_ligne=2000)]
    invoice = _invoice("Z6", lines, tiers_nom="Client Test", tiers_niu="M0000000000000001",
                       tiers_type="business", montant_ttc=1000)
    report = sfec_constraint_report(normalize_invoice(invoice))
    review = next(s for s in report["sections"] if s["id"] == "review")
    assert review["label"] == "A revoir par le comptable"
    assert [c["status"] for c in review["checks"]] == ["warn"]
    assert "CERTIFICAT" in review["checks"][0]["message"]
    assert report["summary"]["warn"] == 1
    assert report["blocking"] == [] and report["global_status"] == "warn"


def test_rapport_diagnostic_sans_signalement_inchange(anchor_on):
    from app.integration.sfec.constraints import normalize_invoice, sfec_constraint_report
    anchor_on["Z7"] = _summary("Z7", 1000, 1000)
    invoice = _invoice("Z7", [_line("Article", 1000, "0")], tiers_nom="Client Test",
                       tiers_niu="M0000000000000001", tiers_type="business", montant_ttc=1000)
    report = sfec_constraint_report(normalize_invoice(invoice))
    assert not any(s["id"] == "review" for s in report["sections"])
    assert report["global_status"] == "ok" and report["summary"]["warn"] == 0


# ---------------------------------------------------------------------------
# Etape 5 : dry-run attendu vs payload vs comptabilite
# ---------------------------------------------------------------------------
def _dry(invoice, summary):
    from app.domain.anchor_dry_run import dry_run_invoice
    return dry_run_invoice(invoice, reader=lambda pieces: {pieces[0]: summary})


def _ok_invoice(numero, lines, **extra):
    return _invoice(numero, lines, tiers_nom="Client Test", nom_tiers="Client Test",
                    recipient_niu="M0000000000000001", **extra)


def test_dry_run_statuts_prete_a_revoir_bloquee(monkeypatch):
    monkeypatch.setattr(aa, "enabled", lambda: False)  # le dry-run force l'ancrage
    prete = _dry(_ok_invoice("P1", [_line("Article", 1000, "0")]), _summary("P1", 1000, 1000))
    assert prete["statut"] == "prete" and prete["groupe"] == "A"
    assert prete["total_payload"] == 1000 and prete["ecart_total"] == 0

    revoir = _dry(_ok_invoice("P2", [_line("Article", 1000, "0"), _zero("CERTIFICAT INCLUS")]),
                  _summary("P2", 1000, 1000))
    assert revoir["statut"] == "a_revoir" and revoir["lignes_retirees"] == 1
    assert "CERTIFICAT" in revoir["a_revoir"]

    bloquee = _dry(_ok_invoice("P3", [_line("Article", 900, "0")]), _summary("P3", 0, 0, entries=0))
    assert bloquee["statut"] == "bloquee" and bloquee["groupe"] == "D"
    assert "sans ecriture" in bloquee["blocages"]


def test_dry_run_compare_payload_et_comptabilite_groupe_b(monkeypatch):
    monkeypatch.setattr(aa, "enabled", lambda: False)
    row = _dry(_ok_invoice("P4", [_line("Article", 1000, "0")]),
               _summary("P4", 1189, 1000, tva=180, centime=9))
    assert row["statut"] == "prete" and row["groupe"] == "B"
    assert (row["ttc_compta"], row["total_payload"], row["ecart_total"]) == (1189, 1189, 0)
    assert (row["tva_compta"], row["tva_payload"]) == (180, 180)
    assert (row["centime_compta"], row["centime_payload"]) == (9, 9)


def test_dry_run_ne_modifie_pas_la_facture_ni_la_config(monkeypatch):
    monkeypatch.setattr(aa, "enabled", lambda: False)
    invoice = _ok_invoice("P5", [_line("Article", 1000, "9")])
    before = dict(invoice)
    _dry(invoice, _summary("P5", 1000, 1000))
    assert invoice == before and aa.enabled() is False


def test_dry_run_facture_locale_hors_perimetre(monkeypatch):
    from app.domain.anchor_dry_run import dry_run_invoice
    row = dry_run_invoice({"numero": "L1", "source": "pos", "type_doc": "vente", "lignes": []})
    assert row["statut"] == "hors perimetre"
