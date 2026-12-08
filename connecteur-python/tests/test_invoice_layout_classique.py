"""Modele de facture « classique », logo televersable et pied de page editable."""
import io
import os
from io import BytesIO

import pytest
from PIL import Image
from pypdf import PdfReader

from app.config.manager import get_config, save_config
from app.domain import invoice_classique as cq
from app.domain import pdf as pdf_generator


def _csrf(client):
    return client.get("/api/csrf").get_json()["token"]


def _png(color=(200, 30, 30), size=(300, 200)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    buf.seek(0)
    return buf


@pytest.fixture
def company_backup():
    """Sauvegarde / restaure la section company de la config de test."""
    original = dict(get_config().get("company", {}))
    yield
    cfg = get_config()
    cfg["company"] = original
    save_config(cfg)


@pytest.fixture
def logo_dir(tmp_path, monkeypatch):
    from app.web.routes import config as config_routes
    monkeypatch.setattr(config_routes, "_logo_dir", lambda: str(tmp_path / "branding"))
    return tmp_path / "branding"


def _invoice():
    return {
        "numero": "100240779", "date_facture": "2024-12-19", "reference": "240779",
        "tiers_code": "BC70043", "tiers_nom": "CONGO TERMINAL", "tiers_adresse": "POINTE NOIRE",
        "type_doc": "vente",
        "lignes": [{"designation": "GAINE THERMO", "code_produit": "GRP240", "quantite": 5,
                    "prix_unitaire": 73356, "montant_ht": 366780, "unite": "Unité"}],
        "montant_ht": 366780, "total_tax_t_amount": 66020.40, "additional_cent_tax": 3301.02,
        "montant_ttc": 436101.42, "devise": "XAF",
    }


def _pdf_text(company, invoice=None):
    pdf_generator._get_company = lambda: company
    try:
        raw = pdf_generator.generate_invoice_pdf(invoice or _invoice())
    finally:
        pdf_generator._get_company = lambda: get_config().get("company", {})
    return "\n".join(p.extract_text() for p in PdfReader(BytesIO(raw)).pages)


def test_modele_par_defaut_reste_sage():
    assert cq.invoice_layout({}) == "sage"
    assert cq.invoice_layout({"invoice_layout": "n'importe quoi"}) == "sage"
    assert cq.is_classique({"invoice_layout": "Classique"})


def test_couleur_invalide_retombe_sur_defaut():
    assert cq.accent_color({"invoice_accent_color": "rouge"}) == cq.DEFAULT_ACCENT
    assert cq.accent_color({"invoice_accent_color": "#112233"}) == "#112233"


def test_totaux_classiques_retombent_sur_le_ttc():
    rows = cq.total_rows({"currency_symbol": "FCFA"}, "XAF", 366780, 66020.40, 0, 3301.02,
                         0, 436101.42, cent_rate=5)
    labels = [r[0] for r in rows]
    assert labels == ["Prix Total H.T FCFA", "TVA (18%)", "CA (5%)", "Prix Total TTC FCFA"]
    assert rows[-1][2] is True
    assert [r[3] for r in rows] == [False, False, False, False]  # taxes non nulles : pas de ligne neutre


def test_totaux_isolent_les_taxes_inconnues():
    rows = cq.total_rows({}, "XAF", 1000, 180, 0, 9, 0, 1219)
    assert ("Autres taxes", "30.00 XAF", False, False) in rows


def test_pdf_classique_contient_les_elements_du_modele():
    company = {"name": "SARL FOMICO", "currency_symbol": "FCFA", "invoice_layout": "classique",
               "invoice_mentions": "Pénalités de retard: 1,5% / mois",
               "footer_sites": "|05 683 47 47||01 Rue de la piscine",
               "footer_legal": "SARL FOMICO - RCCM X", "footer_banks": "Compte Bancaire: BCH"}
    text = _pdf_text(company)
    assert "FACTURE N° 100240779" in text
    assert "Référence Client : BC70043" in text
    assert "Prix Total TTC FCFA" in text
    assert "CA (5%)" in text
    assert "Pénalités de retard" in text
    assert "Compte Bancaire: BCH" in text
    assert "Page 1 sur 1" in text


def test_pdf_sage_inchange_par_defaut():
    text = _pdf_text({"name": "X", "invoice_layout": "sage"})
    assert "Facture cpta" in text
    assert "Prix Total TTC" not in text


def test_televersement_logo(client, company_backup, logo_dir):
    token = _csrf(client)
    response = client.post(
        "/api/config/logo",
        data={"logo": (_png(size=(3000, 2000)), "logo.png")},
        headers={"X-CSRF-Token": token},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    assert max(response.get_json()["width"], response.get_json()["height"]) <= 1200
    stored = get_config()["company"]["logo_file_name"]
    assert stored == os.path.join(str(logo_dir), "logo.png") and os.path.exists(stored)
    assert client.get("/config/logo").status_code == 200

    reset = client.post("/api/config/logo/reset", headers={"X-CSRF-Token": token})
    assert reset.get_json()["ok"] is True
    assert get_config()["company"]["logo_file_name"] == ""
    assert not os.path.exists(stored)


def test_logo_refuse_un_faux_fichier_image(client, company_backup, logo_dir):
    token = _csrf(client)
    response = client.post(
        "/api/config/logo",
        data={"logo": (io.BytesIO(b"<script>alert(1)</script>"), "logo.png")},
        headers={"X-CSRF-Token": token},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert not logo_dir.exists()


def test_modele_et_couleur_enregistres_ou_refuses(client, company_backup):
    token = _csrf(client)
    ok = client.post("/api/config/company", headers={"X-CSRF-Token": token},
                     json={"invoice_layout": "classique", "invoice_accent_color": "#d9262c",
                           "invoice_mentions": "Ligne 1"})
    assert ok.get_json()["ok"] is True
    company = get_config()["company"]
    assert company["invoice_layout"] == "classique" and company["invoice_mentions"] == "Ligne 1"
    assert client.post("/api/config/company", headers={"X-CSRF-Token": token},
                       json={"invoice_layout": "inconnu"}).status_code == 400
    assert client.post("/api/config/company", headers={"X-CSRF-Token": token},
                       json={"invoice_accent_color": "rouge"}).status_code == 400


def test_page_config_expose_logo_et_modele(client):
    html = client.get("/config").get_data(as_text=True)
    assert 'id="logo-file"' in html
    assert 'name="invoice_layout"' in html
    assert 'name="invoice_mentions"' in html


def test_impression_navigateur_modele_classique(client, monkeypatch, company_backup):
    from app.web.routes import dashboard
    from tests.test_print_certified_invoice import _fake_invoice, _sage_line

    cfg = get_config()
    cfg["company"] = dict(cfg.get("company", {}), invoice_layout="classique",
                          invoice_accent_color="#112233",
                          invoice_mentions="Pénalités de retard: 1,5% / mois",
                          footer_legal="SARL FOMICO - RCCM X", footer_banks="Compte BCH",
                          footer_sites="|05 683 47 47")
    save_config(cfg)

    class FakeSfecClient:
        def get_invoice(self, _invoice_id):
            return _fake_invoice()

    monkeypatch.setattr(dashboard, "SfecClient", FakeSfecClient)
    monkeypatch.setattr(dashboard, "_print_local_lines",
                        lambda numero, type_doc="vente": ({"numero": numero, "source": "sage",
                                                           "tiers_code": "BAGUES"}, []))
    monkeypatch.setattr(dashboard, "_print_sage_lines",
                        lambda numero, type_doc="vente", domaine=None, sage_type=None: [_sage_line()])

    response = client.get("/certified/93e873b3-186a-4498-9ab5-99842be826a9/print")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "FACTURE N° FCDFG016" in html
    assert "--accent: #112233" in html
    assert "Référence Client : BAGUES" in html
    assert "Prix Total TTC" in html
    assert "Pénalités de retard" in html
    assert "Compte BCH" in html
    assert "Facture cpta" not in html


FOREIGN_MARKERS = ("bernab", "alucongo", "yeshi", "batignolles", "mr.b", "donnons aux hommes")


def test_pied_de_page_sans_config_ne_montre_aucune_autre_societe():
    """Regression : le pied par defaut etait celui d'Alucongo Bernabe."""
    for company in ({}, {"name": "FOMICO", "phone": "05 683 47 47", "city": "Brazzaville",
                         "rc_number": "CG-BZV-01-2021-B13-00240", "tax_number": "M21"}):
        footer = pdf_generator.invoice_footer(company)
        blob = str(footer).lower()
        assert not any(marker in blob for marker in FOREIGN_MARKERS)
    assert pdf_generator.invoice_footer({}) ["sites"] == []
    assert pdf_generator.invoice_footer({})["banks"] == []


def test_pied_de_page_derive_des_informations_societe():
    footer = pdf_generator.invoice_footer({
        "name": "FOMICO", "phone": "05 683 47 47", "city": "Brazzaville",
        "address": "1 Rue de la Piscine", "rc_number": "CG-BZV-01-2021-B13-00240",
        "tax_regime": "Réel", "bank_name": "BPC", "bank_account": "CG39 0000"})
    assert footer["sites"][0]["name"] == "Brazzaville"
    assert any("FOMICO" in line for line in footer["legal"])
    assert any("CG-BZV-01-2021-B13-00240" in line for line in footer["legal"])
    assert footer["banks"] == ["BPC - CG39 0000"]


def test_aucun_logo_livre_par_defaut():
    """Regression : un logo Bernabe/Alucongo etait imprime quand aucun logo n'etait configure."""
    assert pdf_generator.company_image_path({}, "logo_file_name") == ""
    assert pdf_generator.company_image_path({}, "footer_logo") == ""


def test_pdf_sans_config_societe_ne_contient_aucune_autre_societe():
    text = _pdf_text({"name": "FOMICO", "invoice_layout": "sage"}).lower()
    assert not any(marker in text for marker in FOREIGN_MARKERS)


def test_client_exonere_affiche_tva_et_ca_a_zero():
    rows = cq.total_rows({"currency_symbol": "FCFA"}, "XAF", 100000, 0, 0, 0, 0, 100000,
                         cent_rate=5, fmt=lambda x: "{:.2f}".format(x))
    # TVA et CA a 0 : lignes « neutres » (fond blanc, texte noir gras)
    assert rows == [
        ("Prix Total H.T FCFA", "100000.00 XAF", False, False),
        ("TVA (18%)", "0.00 XAF", False, True),
        ("CA (5%)", "0.00 XAF", False, True),
        ("Prix Total TTC FCFA", "100000.00 XAF", True, False),
    ]


def test_pdf_client_exonere_imprime_tva_et_ca_a_zero():
    invoice = dict(_invoice(), montant_ht=100000, montant_ttc=100000,
                   total_tax_t_amount=0, additional_cent_tax=0,
                   lignes=[{"designation": "X", "quantite": 1, "prix_unitaire": 100000,
                            "montant_ht": 100000}])
    text = _pdf_text({"name": "FOMICO", "currency_symbol": "FCFA",
                      "invoice_layout": "classique"}, invoice)
    assert "TVA (18%)" in text and "CA (5%)" in text
    assert text.count("0,00 XAF") >= 2


def _y_of(text_needle, raw_pdf):
    """Ordonnee (pt, depuis le bas de la page) de la premiere occurrence d'un texte."""
    found = []

    def visitor(text, cm, tm, font_dict, font_size):
        if text_needle in text and not found:
            found.append(cm[5] + tm[5])  # position absolue : translation du contexte + du texte

    PdfReader(BytesIO(raw_pdf)).pages[0].extract_text(visitor_text=visitor)
    return found[0] if found else None


def test_bas_de_facture_colle_au_pied_de_page():
    """Les conditions, la certification et les totaux sont ancres contre la ligne du pied,
    quel que soit le nombre de lignes (une seule ou beaucoup)."""
    company = {"name": "FOMICO", "currency_symbol": "FCFA", "invoice_layout": "classique",
               "footer_legal": "SARL FOMICO", "footer_sites": "|05 683 47 47"}
    positions = []
    for n in (1, 12):
        invoice = _invoice()
        invoice["lignes"] = [dict(_invoice()["lignes"][0], designation="Article {}".format(i))
                             for i in range(n)]
        pdf_generator._get_company = lambda: company
        try:
            raw = pdf_generator.generate_invoice_pdf(invoice)
        finally:
            pdf_generator._get_company = lambda: get_config().get("company", {})
        positions.append((_y_of("Voir les conditions", raw), _y_of("Prix Total TTC", raw)))
    for conditions_y, ttc_y in positions:
        assert conditions_y is not None and ttc_y is not None
        assert conditions_y < 190 and ttc_y < 190  # bas de la page A4 (842 pt)
    # meme position avec 1 ou 12 lignes : le tableau absorbe la difference
    assert abs(positions[0][1] - positions[1][1]) < 2


def test_numero_de_facture_a_la_hauteur_du_logo(tmp_path):
    """Le titre « FACTURE N° ... » est centre sur la hauteur du logo (meme ligne)."""
    logo = tmp_path / "logo.png"
    Image.new("RGB", (400, 400), (200, 30, 30)).save(logo)
    company = {"name": "FOMICO", "invoice_layout": "classique", "logo_file_name": str(logo)}
    pdf_generator._get_company = lambda: company
    try:
        raw = pdf_generator.generate_invoice_pdf(_invoice())
    finally:
        pdf_generator._get_company = lambda: get_config().get("company", {})

    page = PdfReader(BytesIO(raw)).pages[0]
    image_box = []

    def operand(op, args, cm, tm):
        if op == b"Do":
            image_box.append((cm[5], cm[3]))  # (bas, hauteur) de l'image, en points

    page.extract_text(visitor_operand_before=operand)
    assert image_box, "logo introuvable dans le PDF"
    bottom, height = image_box[0]
    title_y = _y_of("FACTURE N", raw)
    assert title_y is not None
    # le texte est pose sur sa ligne de base : on accepte +- 8 pt autour du milieu du logo
    assert abs((title_y + 4) - (bottom + height / 2.0)) < 8


def test_lignes_tva_et_ca_a_zero_sont_neutres_dans_le_pdf():
    """TVA / CA a 0 : texte noir gras (pas le blanc des libelles colores)."""
    invoice = dict(_invoice(), montant_ht=100000, montant_ttc=100000, total_tax_t_amount=0,
                   additional_cent_tax=0,
                   lignes=[{"designation": "X", "quantite": 1, "prix_unitaire": 100000,
                            "montant_ht": 100000}])
    company = {"name": "FOMICO", "currency_symbol": "FCFA", "invoice_layout": "classique"}
    pdf_generator._get_company = lambda: company
    try:
        raw = pdf_generator.generate_invoice_pdf(invoice)
    finally:
        pdf_generator._get_company = lambda: get_config().get("company", {})
    fonts = {}

    def visitor(text, cm, tm, font_dict, font_size):
        if text.strip() in ("TVA (18%)", "CA (5%)", "Prix Total H.T FCFA"):
            fonts[text.strip()] = font_dict.get("/BaseFont") if font_dict else None

    PdfReader(BytesIO(raw)).pages[0].extract_text(visitor_text=visitor)
    assert "TVA (18%)" in fonts and "CA (5%)" in fonts
    assert "Bold" in str(fonts["TVA (18%)"]) and "Bold" in str(fonts["CA (5%)"])
