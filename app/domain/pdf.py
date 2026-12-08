import base64
import os
import logging
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape as _xml_escape
from app.config.manager import get_config

logger = logging.getLogger("t-connector.pdf")


def _xml(value):
    """Echappe les donnees utilisateur pour le mini-XML ReportLab."""
    from xml.sax.saxutils import escape
    return escape(str(value if value is not None else ""))

try:
    import qrcode
    HAS_QRCODE = True
except ImportError:
    HAS_QRCODE = False
    logger.warning("qrcode non installe - generation QR desactivee")

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, A5
    from reportlab.lib.units import mm, cm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, HRFlowable
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
    from reportlab.pdfgen import canvas as _rl_canvas
    HAS_REPORTLAB = True
except ImportError:
    HAS_REPORTLAB = False
    logger.warning("reportlab non installe - generation PDF desactivee")


def _get_company():
    cfg = get_config()
    return cfg.get("company", {})


def _styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Title2", fontSize=16, alignment=TA_CENTER, spaceAfter=6, fontName="Helvetica-Bold"))
    styles.add(ParagraphStyle(name="SubTitle", fontSize=10, alignment=TA_CENTER, textColor=colors.grey, spaceAfter=4))
    styles.add(ParagraphStyle(name="SmallLeft", fontSize=8, alignment=TA_LEFT, textColor=colors.Color(0.3, 0.3, 0.3)))
    styles.add(ParagraphStyle(name="SmallRight", fontSize=8, alignment=TA_RIGHT, textColor=colors.Color(0.3, 0.3, 0.3)))
    styles.add(ParagraphStyle(name="BoldRight", fontSize=11, alignment=TA_RIGHT, fontName="Helvetica-Bold"))
    styles.add(ParagraphStyle(name="CellText", fontSize=8, alignment=TA_LEFT))
    styles.add(ParagraphStyle(name="CellRight", fontSize=8, alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name="CellBold", fontSize=8, alignment=TA_LEFT, fontName="Helvetica-Bold"))
    # Gabarit facture standard (modele Sage "Facture cpta")
    styles.add(ParagraphStyle(name="NumeroDoc", fontSize=15, alignment=TA_RIGHT, fontName="Helvetica-Bold"))
    styles.add(ParagraphStyle(name="DocLabel", fontSize=11, alignment=TA_RIGHT, fontName="Helvetica-Bold"))
    styles.add(ParagraphStyle(name="MetaHead", fontSize=7.5, alignment=TA_LEFT, textColor=colors.Color(0.35, 0.35, 0.35)))
    styles.add(ParagraphStyle(name="MetaVal", fontSize=8, alignment=TA_LEFT))
    styles.add(ParagraphStyle(name="SmallCenter", fontSize=8, alignment=TA_CENTER))
    styles.add(ParagraphStyle(name="TinyLeft", fontSize=6.5, alignment=TA_LEFT, textColor=colors.Color(0.3, 0.3, 0.3)))
    return styles

_UNITES = ["", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf",
           "dix", "onze", "douze", "treize", "quatorze", "quinze", "seize",
           "dix-sept", "dix-huit", "dix-neuf"]
_DIZAINES = ["", "", "vingt", "trente", "quarante", "cinquante", "soixante", "soixante-dix", "quatre-vingt", "quatre-vingt-dix"]


def _centaines_en_lettres(n):
    if n == 0:
        return ""
    c, r = divmod(n, 100)
    parts = []
    if c > 0:
        parts.append("cent" if c == 1 else "{} cent".format(_UNITES[c]))
        if c > 1 and r == 0:
            parts[-1] += "s"
    if r > 0:
        if r < 20:
            parts.append(_UNITES[r])
        else:
            d, u = divmod(r, 10)
            if d in (7, 9):
                d -= 1
                u += 10
            dizaine = _DIZAINES[d]
            if u == 1 and d not in (8,):
                parts.append("{} et un".format(dizaine))
            elif u > 0:
                parts.append("{}-{}".format(dizaine, _UNITES[u]))
            else:
                parts.append(dizaine + "s" if d == 8 else dizaine)
    return " ".join(parts)


def _montant_en_lettres(amount, devise="XAF"):
    """Convertit un montant en toutes lettres (francais), sans decimales."""
    try:
        n = int(round(amount))
    except (TypeError, ValueError):
        return ""
    labels = {
        "XAF": ("franc CFA", "francs CFA"),
        "XOF": ("franc CFA", "francs CFA"),
        "USD": ("dollar US", "dollars US"),
        "EUR": ("euro", "euros"),
    }
    singulier, pluriel = labels.get((devise or "XAF").upper(), (devise or "XAF", devise or "XAF"))
    if n == 0:
        return "Zero {}".format(singulier)
    negatif = n < 0
    n = abs(n)

    tranches = [
        (1_000_000_000_000, "billion", "billions"),
        (1_000_000_000, "milliard", "milliards"),
        (1_000_000, "million", "millions"),
        (1_000, "mille", "mille"),
    ]
    parts = []
    reste = n
    for valeur, sing, plur in tranches:
        q, reste = divmod(reste, valeur)
        if q > 0:
            if valeur == 1_000 and q == 1:
                parts.append("mille")
            else:
                mot = _centaines_en_lettres(q)
                parts.append("{} {}".format(mot, sing if q == 1 else plur))
    if reste > 0:
        parts.append(_centaines_en_lettres(reste))

    texte = " ".join(p for p in parts if p)
    if negatif:
        texte = "moins " + texte
    return (texte[0].upper() + texte[1:] + " " + pluriel) if texte else ""


def _generate_qr_image(data, box_size=4):
    """Genere une image QR (BytesIO PNG) a partir d'une chaine."""
    if not HAS_QRCODE or not data:
        return None
    try:
        qr = qrcode.QRCode(box_size=box_size, border=1)
        qr.add_data(data)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return buf
    except Exception as e:
        logger.warning("Erreur generation QR: %s", e)
        return None

def _decode_qr_image(data):
    """Decode un QR SFEC en image affichable (BytesIO PNG), sans le re-encoder.

    Cas 1 (courant) : data-URI 'data:image/png;base64,....' -> decode base64 -> PNG exact du SFEC.
    Cas 2 : base64 nu (sans prefixe 'data:') -> tentative de decode direct.
    Sinon : None (l'appelant bascule sur _generate_qr_image en repli texte court).
    """
    if not data or not isinstance(data, str):
        return None
    s = data.strip()
    try:
        if s.startswith("data:"):
            if "," not in s:
                return None
            header, _, b64 = s.partition(",")
            if "base64" not in header.lower() or not b64:
                return None
            raw = base64.b64decode(b64, validate=True)
        else:
            # base64 nu ? (doit ressembler a du base64 : longueur % 4 == 0, alphabet valide)
            if len(s) < 100 or len(s) % 4 != 0:
                return None
            raw = base64.b64decode(s, validate=True)
        if raw[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        buf = BytesIO(raw)
        buf.seek(0)
        return buf
    except Exception as e:
        logger.warning("QR SFEC non decodable en image: %s", e)
        return None


# ---------------------------------------------------------------------------
# Modele de facture FOMICO (unique modele : page navigateur ET PDF)
# ---------------------------------------------------------------------------
# Logo, titre "FACTURE N°", bloc Date / Editee par / Ref, cadre client,
# tableau a en-tete rouge (Item / Article / Qte / Unite / Prix Net HT /
# Montant Total Net HT), mentions parite euro + penalites, cadre des totaux
# (HT, TVA, CA, TTC), pied societe centre + "Page x sur N".
# Les textes sont surchargeables dans config.json (section company).

FOMICO_RED = "#d7261e"
FOMICO_RED_SOFT = "#fdecea"
FOMICO_INK = "#1f2328"
FOMICO_MUTED = "#6b7280"
FOMICO_LINE = "#c9ccd1"
EURO_PARITY = 655.957
CONVERSION_TEXT = (
    "Nos prix sont établis à partir d'une valeur de conversion € / CFA, 1 euro = 655,957 FCFA. "
    "Toute modification de cette parité entrainera une modification de la facture sans préavis "
    "au nouveau taux en vigueur. Cette modification sera également faite pour les factures en-cours."
)
PENALTY_TEXT = "Pénalités de retard: 1,5% / mois"
CGV_LABEL = "Voir les conditions générales de ventes"


def frn_amount(val, decimals=0):
    """Montant au format francais : milliers = espace, virgule decimale."""
    try:
        x = float(val or 0)
    except (TypeError, ValueError):
        x = 0.0
    return "{:,.{}f}".format(x, decimals).replace(",", " ").replace(".", ",")


def smart_amount(val):
    """91000 -> '91 000' ; 2.5 -> '2,50' (pas de ',00' sur les entiers)."""
    x = _as_float(val)
    return frn_amount(x, 0 if abs(x - round(x)) < 0.005 else 2)


def montant_en_lettres(amount):
    """Montant TTC en toutes lettres (alias public de _montant_en_lettres)."""
    return _montant_en_lettres(amount)


def _as_float(val, default=0.0):
    if val in (None, ""):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        try:
            return float(str(val).replace("%", "").replace(",", ".").strip())
        except (TypeError, ValueError):
            return default


def fr_date_long(raw):
    """'2026-08-25T10:42:11' -> '25/08/2026'."""
    s = (raw or "").strip().replace("T", " ")[:10]
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return "{}/{}/{}".format(s[8:10], s[5:7], s[0:4])
    return s


def fmt_rate(pct):
    """18 -> '18%', 0.9 -> '0,9%'."""
    x = _as_float(pct)
    if abs(x - round(x)) < 0.05:
        return "{}%".format(int(round(x)))
    return "{}%".format(frn_amount(x, 1))


def _fmt_dec(val, decimals=2):
    return frn_amount(val, decimals)


def _fmt_int(val):
    return frn_amount(val, 0)


# Logos livres avec l'application (suivis par Git) : app/web/static/branding/
BRANDING_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "static", "branding")
_DEFAULT_IMAGES = {
    "logo_file_name": "fomico_logo.jpg",   # logo d'en-tete (facture + ticket)
}


def company_image_path(company, key):
    """Chemin d'une image societe (logo d'en-tete).

    Le chemin de config.json est prioritaire (relatif = depuis le dossier de
    l'application) ; sinon on prend le fichier par defaut de BRANDING_DIR.
    """
    path = (company.get(key) or "").strip()
    if path and not os.path.isabs(path):
        from app.core.paths import base_dir
        candidates = [
            os.path.join(base_dir(), path),
            os.path.join(base_dir(), "app", "web", "static", os.path.basename(path)),
        ]
        path = next((c for c in candidates if os.path.exists(c)), candidates[0])
    if path and os.path.exists(path):
        return path
    default = os.path.join(BRANDING_DIR, _DEFAULT_IMAGES.get(key, ""))
    return default if _DEFAULT_IMAGES.get(key) and os.path.exists(default) else ""


def image_data_uri(path):
    """Image locale en data-URI (impression navigateur)."""
    if not path or not os.path.exists(path):
        return ""
    ext = os.path.splitext(path)[1].lstrip(".").lower() or "png"
    mime = {"jpg": "jpeg", "jpeg": "jpeg", "svg": "svg+xml"}.get(ext, ext)
    try:
        with open(path, "rb") as fh:
            return "data:image/{};base64,{}".format(mime, base64.b64encode(fh.read()).decode("ascii"))
    except Exception as e:
        logger.warning("Image %s illisible: %s", path, e)
        return ""


def invoice_operator(invoice):
    """Operateur imprime sur la facture ("Editee par") : vendeur de la piece."""
    invoice = invoice or {}
    name = (invoice.get("operateur") or "").strip()
    if name or not invoice.get("vendeur_id"):
        return name
    try:
        from app.storage.db import get_cursor
        with get_cursor() as cur:
            cur.execute("SELECT prenom, nom FROM vendeurs WHERE id = ?", (invoice["vendeur_id"],))
            row = cur.fetchone()
        if row:
            return " ".join(str(p) for p in (row[0], row[1]) if p).strip()
    except Exception as e:
        logger.warning("Vendeur %s introuvable: %s", invoice.get("vendeur_id"), e)
    return ""


def doc_label(is_avoir):
    return "AVOIR" if is_avoir else "FACTURE"


def invoice_totals_rows(devise, total_ht, total_ttc, tva18=0, tva5=0, exonere=0,
                        centime=0, timbre=0, montant_tva=0):
    """Cadre des totaux : [{label, value, hl, ttc}] (hl = cellule rouge)."""
    devise = (devise or "XAF").upper()
    cur_lbl = "FCFA" if devise in ("XAF", "XOF") else devise

    def money(x):
        return "{} {}".format(frn_amount(x, 2), devise)

    rows = [{"label": "Prix Total H.T {}".format(cur_lbl), "value": money(total_ht), "hl": True}]
    if tva18:
        rows.append({"label": "TVA (18%)", "value": money(tva18)})
    if tva5:
        rows.append({"label": "TVA (5%)", "value": money(tva5)})
    if exonere:
        rows.append({"label": "Exonéré", "value": money(exonere)})
    if centime:
        base_ca = montant_tva or (tva18 + tva5)
        rows.append({"label": "CA ({})".format(fmt_rate(centime / base_ca * 100)) if base_ca else "CA",
                     "value": money(centime)})
    if timbre:
        rows.append({"label": "Timbre", "value": money(timbre)})
    rows.append({"label": "Prix Total TTC {}".format(cur_lbl), "value": money(total_ttc),
                 "hl": True, "ttc": True})
    for r in rows:
        r.setdefault("hl", False)
        r.setdefault("ttc", False)
    return rows


def invoice_footer_lines(company):
    """Pied de page : (lignes gauche = tel + ville, lignes centre = mentions legales)."""
    phones = [p.strip() for p in (company.get("phone") or "").split("/") if p.strip()]
    left = ["Tel : {}".format(p) for p in phones]
    city_country = " ".join(p for p in (company.get("city", ""), company.get("country", "")) if p)
    if city_country:
        left.append(city_country)
    legal = " - ".join(p for p in (
        company.get("name", ""),
        "RCCM: {}".format(company["rc_number"]) if company.get("rc_number") else "",
    ) if p)
    if company.get("tax_number"):
        legal = (legal + " " if legal else "") + "NUI : {}".format(company["tax_number"])
    bank = " : ".join(p for p in (company.get("bank_name", ""), company.get("bank_account", "")) if p)
    mid = [l for l in (
        legal,
        "CNSS:{}".format(company["cnss_number"]) if company.get("cnss_number") else "",
        "Compte Bancaire: {}".format(bank) if bank else "",
        company.get("website", ""),
    ) if l]
    return left, mid


def invoice_table_notes(company):
    """Mentions en bas du tableau des lignes (parite euro, penalites)."""
    notes = [company.get("invoice_conversion_text") or CONVERSION_TEXT,
             company.get("invoice_penalty_text") or PENALTY_TEXT]
    return [n for n in notes if n]


def invoice_cgv_label(company):
    footer_txt = (company.get("invoice_footer") or "").strip()
    return footer_txt or company.get("invoice_cgv_label") or CGV_LABEL


def _fit_image(path, max_w, max_h):
    """Image reportlab redimensionnee en conservant ses proportions."""
    try:
        from reportlab.lib.utils import ImageReader
        iw, ih = ImageReader(path).getSize()
        ratio = min(max_w / float(iw), max_h / float(ih))
        return Image(path, width=iw * ratio, height=ih * ratio)
    except Exception as e:
        logger.warning("Image %s illisible: %s", path, e)
        return None


def _draw_non_conforme_watermark(canv, doc):
    """Filigrane diagonal pour une copie non certifiee SFEC."""
    try:
        canv.saveState()
        canv.setFillColorRGB(0.85, 0.1, 0.1, alpha=0.18)
        canv.translate(doc.pagesize[0] / 2.0, doc.pagesize[1] / 2.0)
        canv.rotate(35)
        canv.setFont("Helvetica-Bold", 44)
        canv.drawCentredString(0, 10, "COPIE NON CERTIFIEE")
        canv.setFont("Helvetica-Bold", 16)
        canv.drawCentredString(0, -20, "NON CONFORME")
        canv.restoreState()
    except Exception as e:  # noqa: BLE001
        logger.warning("Filigrane non conforme impossible: %s", e)


class _PageShim:
    """Mimique l'objet doc de reportlab pour les peintures on-page."""
    def __init__(self, pagesize):
        self.pagesize = pagesize
        self.leftMargin = 12*mm


def _fomico_canvas(company, mention, non_conforme):
    """Canvas qui dessine sur chaque page : pied societe (filet rouge),
    "Page x sur N", pastille Original/Duplicata et filigrane eventuel."""
    left, mid = invoice_footer_lines(company)
    red = colors.HexColor(FOMICO_RED)
    grey = colors.HexColor(FOMICO_MUTED)

    class _FomicoCanvas(_rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._tc_states = []

        def showPage(self):
            self._tc_states.append(dict(self.__dict__))
            self._startPage()

        def _paint(self, idx, total):
            pw, ph = self._pagesize
            x0, x1 = 12*mm + 6, pw - 12*mm - 6
            lh = 3.4*mm
            n = max(len(left), len(mid), 1)
            top = 8*mm + n * lh + 1.5*mm
            self.saveState()
            self.setStrokeColor(red)
            self.setLineWidth(0.8)
            self.line(x0, top, x1, top)
            self.setFillColor(colors.HexColor("#374151"))
            self.setFont("Helvetica", 7.5)
            y = top - 2.5*mm - 1
            for i, text in enumerate(left):
                self.drawString(x0, y - i * lh, text)
            for i, text in enumerate(mid):
                self.setFont("Helvetica-Bold" if i == 0 else "Helvetica", 7.5)
                self.drawCentredString(pw / 2.0, y - i * lh, text)
            self.setFont("Helvetica", 7.5)
            self.drawRightString(x1, y, "Page {} sur {}".format(idx, total))
            if mention:
                label = mention.upper()
                self.setFont("Helvetica-Bold", 7.5)
                w = self.stringWidth(label, "Helvetica-Bold", 7.5) + 6*mm
                self.setStrokeColor(colors.HexColor(FOMICO_LINE))
                self.setLineWidth(0.8)
                self.roundRect(x1 - w, ph - 15*mm, w, 5*mm, 2*mm, stroke=1, fill=0)
                self.setFillColor(grey)
                self.drawCentredString(x1 - w / 2.0, ph - 15*mm + 1.6*mm, label)
            self.restoreState()
            if non_conforme:
                _draw_non_conforme_watermark(self, _PageShim(self._pagesize))

        def save(self):
            total = len(self._tc_states)
            for idx, state in enumerate(self._tc_states, 1):
                self.__dict__.update(state)
                try:
                    self._paint(idx, total)
                except Exception as e:  # noqa: BLE001
                    logger.warning("Pied de page %d impossible: %s", idx, e)
                super().showPage()
            super().save()

    return _FomicoCanvas


def _fomico_styles():
    base = getSampleStyleSheet()["Normal"]
    ink = colors.HexColor(FOMICO_INK)
    muted = colors.HexColor(FOMICO_MUTED)

    def ps(name, **kw):
        kw.setdefault("fontName", "Helvetica")
        kw.setdefault("fontSize", 8.5)
        kw.setdefault("leading", kw["fontSize"] * 1.3)
        kw.setdefault("textColor", ink)
        return ParagraphStyle(name, parent=base, **kw)

    return {
        "kind": ps("FmKind", fontName="Helvetica-Bold", fontSize=22, leading=24, alignment=TA_RIGHT,
                   textColor=colors.HexColor(FOMICO_RED)),
        "num": ps("FmNum", fontName="Helvetica-Bold", fontSize=12, leading=15, alignment=TA_RIGHT),
        "meta_k": ps("FmMetaK", fontSize=7, textColor=muted),
        "meta_v": ps("FmMetaV", fontName="Helvetica-Bold", fontSize=9),
        "avoir": ps("FmAvoir", fontName="Helvetica-Bold", textColor=colors.HexColor(FOMICO_RED)),
        "box_lbl": ps("FmBoxLbl", fontSize=7, textColor=muted),
        "box_name": ps("FmBoxName", fontName="Helvetica-Bold", fontSize=12, leading=15),
        "box_city": ps("FmBoxCity", fontName="Helvetica-Bold", fontSize=9.5),
        "box_ref": ps("FmBoxRef", fontName="Helvetica-BoldOblique"),
        "box_small": ps("FmBoxSmall", fontSize=8, textColor=muted),
        "head": ps("FmHead", fontName="Helvetica-Bold", alignment=TA_CENTER, textColor=colors.white),
        "cell": ps("FmCell"),
        "cell_b": ps("FmCellB", fontName="Helvetica-Bold"),
        "cell_c": ps("FmCellC", alignment=TA_CENTER),
        "cell_r": ps("FmCellR", alignment=TA_RIGHT),
        "cell_rb": ps("FmCellRB", fontName="Helvetica-Bold", alignment=TA_RIGHT),
        "note": ps("FmNote", fontName="Helvetica-Oblique", fontSize=7.3, alignment=TA_CENTER,
                   textColor=colors.HexColor("#374151")),
        "note_b": ps("FmNoteB", fontName="Helvetica-BoldOblique", fontSize=7.3, alignment=TA_CENTER),
        "cgv": ps("FmCgv", fontName="Helvetica-BoldOblique", fontSize=9),
        "sfec_t": ps("FmSfecT", fontName="Helvetica-Bold", fontSize=8, textColor=colors.HexColor(FOMICO_RED)),
        "sfec": ps("FmSfec", fontSize=7.5, leading=11),
        "tot_l": ps("FmTotL", fontName="Helvetica-Bold"),
        "tot_v": ps("FmTotV", fontName="Helvetica-Bold", alignment=TA_RIGHT),
        "ttc_l": ps("FmTtcL", fontName="Helvetica-Bold", fontSize=10.5, textColor=colors.white),
        "ttc_v": ps("FmTtcV", fontName="Helvetica-Bold", fontSize=10.5, alignment=TA_RIGHT,
                    textColor=colors.white),
        "lettres": ps("FmLettres", fontSize=7.8, alignment=TA_RIGHT, textColor=colors.HexColor("#374151")),
    }


def generate_invoice_pdf(invoice, output_path=None, non_conforme=False, mention=""):
    """Facture A4 au modele FOMICO (voir l'en-tete de cette section).

    invoice : facture enrichie (app.domain.invoice_print_data.enrich_invoice_for_print).
    mention : "Original" ou "Duplicata" (voir app.domain.print_copies).
    """
    if not HAS_REPORTLAB:
        logger.error("reportlab non disponible")
        return None

    company = _get_company()
    st = _fomico_styles()
    red = colors.HexColor(FOMICO_RED)
    red_soft = colors.HexColor(FOMICO_RED_SOFT)
    ink = colors.HexColor(FOMICO_INK)
    line = colors.HexColor(FOMICO_LINE)
    sep = colors.HexColor("#e5e7eb")
    is_avoir = invoice.get("type_doc", "vente") == "avoir"
    numero = invoice.get("numero", "") or ""
    devise = (invoice.get("devise") or "XAF").upper()
    esc = lambda v: _xml_escape(str(v if v is not None else ""))  # noqa: E731
    pad0 = [("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]

    W = A4[0] - 24*mm - 12  # le cadre reportlab garde 6 pt de marge de chaque cote
    target = output_path or BytesIO()
    doc = SimpleDocTemplate(target, pagesize=A4, leftMargin=12*mm, rightMargin=12*mm,
                            topMargin=10*mm, bottomMargin=26*mm,
                            title="{} {}".format(doc_label(is_avoir), numero))
    elements = []

    # ---- En-tete : logo / "FACTURE" + numero, filet rouge
    logo_path = company_image_path(company, "logo_file_name")
    logo = _fit_image(logo_path, 40*mm, 32*mm) if logo_path else None
    if logo is not None:
        logo.hAlign = "LEFT"
    title = [Spacer(1, 6*mm), Paragraph(doc_label(is_avoir), st["kind"]), Spacer(1, 2*mm),
             Paragraph("N° {}".format(esc(numero)), st["num"])]
    head = Table([[logo or Paragraph("<b>{}</b>".format(esc(company.get("name", ""))), st["meta_v"]),
                   title]], colWidths=[52*mm, W - 52*mm])
    head.setStyle(TableStyle(pad0 + [("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    rule = Table([[""]], colWidths=[W], rowHeights=[1.2*mm])
    rule.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), red)]))
    elements += [head, Spacer(1, 4*mm), rule, Spacer(1, 6*mm)]

    # ---- Date / Editee par / Ref  +  cadre client (barre rouge a gauche)
    doc_ref = invoice.get("reference_client") or ""  # champ Reference de la piece Sage (DO_Ref)
    meta_w = 82*mm
    meta = Table([[Paragraph(k, st["meta_k"]), Paragraph(esc(v), st["meta_v"])] for k, v in (
        ("DATE", fr_date_long(invoice.get("date_facture", ""))),
        ("EDITÉE PAR", invoice_operator(invoice)),
        ("RÉF.", "N° {}".format(doc_ref) if doc_ref else ""),
    )], colWidths=[28*mm, meta_w - 28*mm])
    meta.setStyle(TableStyle(pad0 + [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.4*mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.4*mm),
        ("LINEBELOW", (0, 0), (-1, -2), 0.5, sep),
    ]))
    meta_cell = [meta]
    if is_avoir and invoice.get("reference_invoice_id"):
        meta_cell += [Spacer(1, 2*mm), Paragraph(
            "Avoir sur facture n° {}".format(esc(invoice["reference_invoice_id"])), st["avoir"])]

    client_ref = invoice.get("reference_client") or ""
    box_content = [Paragraph("CLIENT", st["box_lbl"]), Spacer(1, 1*mm),
                   Paragraph(esc(invoice.get("tiers_nom", "") or "-"), st["box_name"])]
    if invoice.get("tiers_ville"):
        box_content.append(Paragraph(esc(invoice["tiers_ville"].upper()), st["box_city"]))
    box_content += [Spacer(1, 3*mm), Paragraph(
        "Référence Client : <u>{}</u>".format(esc(client_ref)), st["box_ref"])]
    if invoice.get("tiers_niu"):
        box_content.append(Paragraph("NIU : {}".format(esc(invoice["tiers_niu"])), st["box_small"]))
    gap = 6*mm
    box_w = W - meta_w - gap
    box = Table([["", box_content]], colWidths=[2.2*mm, box_w - 2.2*mm])
    box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), red),
        ("BOX", (0, 0), (-1, -1), 0.8, ink),
        ("LEFTPADDING", (1, 0), (1, 0), 4*mm), ("RIGHTPADDING", (1, 0), (1, 0), 4*mm),
        ("TOPPADDING", (1, 0), (1, 0), 3*mm), ("BOTTOMPADDING", (1, 0), (1, 0), 3*mm),
    ]))
    info = Table([[meta_cell, "", box]], colWidths=[meta_w, gap, box_w])
    info.setStyle(TableStyle(pad0 + [("VALIGN", (0, 0), (-1, -1), "TOP")]))
    elements += [info, Spacer(1, 7*mm)]

    # ---- Tableau des lignes
    lignes = invoice.get("lignes") or []
    rows = [[Paragraph(h, st["head"]) for h in
             ("Item", "Article", "Qté", "Unité", "Prix Net HT", "Montant Total Net HT")]]
    for i, l in enumerate(lignes, 1):
        qte = _as_float(l.get("quantite", 1), 1)
        montant = _as_float(l.get("montant_ht", 0))
        if not montant:
            brut = _as_float(l.get("subtotal", 0)) or qte * _as_float(l.get("prix_unitaire", 0))
            montant = brut - (_as_float(l.get("discount_amount", 0))
                              or _as_float(l.get("remise_montant", 0)))
        pu_net = (montant / qte) if qte else _as_float(l.get("prix_unitaire", 0))
        rows.append([
            Paragraph(str(i), st["cell_c"]),
            Paragraph(esc(l.get("designation", "") or l.get("description", "") or ""), st["cell_b"]),
            Paragraph(smart_amount(qte), st["cell_c"]),
            Paragraph(esc(l.get("unite", "") or "Unité"), st["cell_c"]),
            Paragraph(smart_amount(pu_net), st["cell_r"]),
            Paragraph(smart_amount(montant), st["cell_rb"]),
        ])
    if not lignes:
        montant = _as_float(invoice.get("montant_ht", 0))
        rows.append([Paragraph("1", st["cell_c"]), Paragraph("Facture", st["cell_b"]),
                     Paragraph("1", st["cell_c"]), Paragraph("Unité", st["cell_c"]),
                     Paragraph(smart_amount(montant), st["cell_r"]),
                     Paragraph(smart_amount(montant), st["cell_rb"])])
    n_items = len(rows) - 1
    rows.append([""] * 6)  # remplissage : le cadre descend comme sur le modele
    notes = invoice_table_notes(company)
    for k, note in enumerate(notes):
        rows.append([Paragraph(esc(note), st["note_b"] if k else st["note"]), "", "", "", "", ""])

    filler_h = max(8*mm, 80*mm - n_items * 8*mm)
    heights = [9*mm] + [None] * n_items + [filler_h] + [None] * len(notes)
    col_w = [W * p for p in (0.06, 0.45, 0.07, 0.08, 0.14, 0.20)]
    table = Table(rows, colWidths=col_w, rowHeights=heights, repeatRows=1)
    filler_row = n_items + 1
    style = [
        ("BOX", (0, 0), (-1, -1), 0.8, ink),
        ("BACKGROUND", (0, 0), (-1, 0), red),
        ("LINEAFTER", (0, 0), (-2, 0), 0.6, colors.HexColor("#f3a29d")),
        ("LINEAFTER", (0, 1), (-2, filler_row), 0.6, line),
        ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
        ("VALIGN", (0, 1), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 1), (-1, n_items), 2*mm), ("BOTTOMPADDING", (0, 1), (-1, n_items), 2*mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 2*mm), ("RIGHTPADDING", (0, 0), (-1, -1), 2*mm),
    ]
    if n_items:
        style.append(("LINEBELOW", (0, 1), (-1, n_items), 0.5, line, None, (1, 2)))
    for r in range(filler_row + 1, len(rows)):
        style += [("SPAN", (0, r), (-1, r)), ("BACKGROUND", (0, r), (-1, r), colors.HexColor("#fafafa")),
                  ("LINEABOVE", (0, r), (-1, r), 0.8 if r == filler_row + 1 else 0.5,
                   ink if r == filler_row + 1 else line),
                  ("TOPPADDING", (0, r), (-1, r), 1.2*mm), ("BOTTOMPADDING", (0, r), (-1, r), 1.2*mm)]
    table.setStyle(TableStyle(style))
    elements += [table, Spacer(1, 5*mm)]

    # ---- CGV + SFEC (gauche) / totaux (droite)
    tva18 = _as_float(invoice.get("total_tax_t_amount", 0))
    tva5 = _as_float(invoice.get("total_tax_r_amount", 0))
    montant_tva = _as_float(invoice.get("montant_tva", 0)) or (tva18 + tva5)
    if not tva18 and not tva5:
        tva18 = montant_tva
    montant_ttc = _as_float(invoice.get("montant_ttc", 0))
    totals = invoice_totals_rows(
        devise, _as_float(invoice.get("montant_ht", 0)), montant_ttc, tva18=tva18, tva5=tva5,
        exonere=_as_float(invoice.get("total_exempt_amount", 0)),
        centime=_as_float(invoice.get("additional_cent_tax", 0)),
        timbre=_as_float(invoice.get("electronic_stamp_duty", 0)), montant_tva=montant_tva)
    tot_w = 76*mm
    tot = Table([[Paragraph(esc(t["label"]), st["ttc_l"] if t["ttc"] else st["tot_l"]),
                  Paragraph(esc(t["value"]), st["ttc_v"] if t["ttc"] else st["tot_v"])]
                 for t in totals], colWidths=[tot_w - 34*mm, 34*mm])
    tot_style = [("BOX", (0, 0), (-1, -1), 0.8, ink), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                 ("LINEBELOW", (0, 0), (-1, -2), 0.5, line),
                 ("LEFTPADDING", (0, 0), (-1, -1), 2.5*mm), ("RIGHTPADDING", (0, 0), (-1, -1), 2.5*mm),
                 ("TOPPADDING", (0, 0), (-1, -1), 1.6*mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8*mm)]
    for i, t in enumerate(totals):
        if t["ttc"]:
            tot_style += [("BACKGROUND", (0, i), (-1, i), red), ("LINEABOVE", (0, i), (-1, i), 0.8, ink),
                          ("TOPPADDING", (0, i), (-1, i), 2.4*mm), ("BOTTOMPADDING", (0, i), (-1, i), 2.6*mm)]
        elif t["hl"]:
            tot_style.append(("BACKGROUND", (0, i), (-1, i), red_soft))
    tot.setStyle(TableStyle(tot_style))
    tot.hAlign = "RIGHT"
    right = [tot, Spacer(1, 2.5*mm), Paragraph(
        "Arrêtée à la somme de <i>{}</i>".format(esc(_montant_en_lettres(montant_ttc, devise))),
        st["lettres"])]

    left_w = W - tot_w - 4*mm
    left = [Paragraph(esc(invoice_cgv_label(company)), st["cgv"])]
    sfec_num = invoice.get("sfec_num_certif") or invoice.get("sfec_certification_number", "")
    sfec_date = invoice.get("sfec_date_certif") or invoice.get("sfec_certification_date", "")
    sfec_qr = invoice.get("sfec_qr_code", "")
    if sfec_num or sfec_qr:
        qr_buf = _decode_qr_image(sfec_qr) if sfec_qr else None
        if qr_buf is not None:
            qr_cell = Image(qr_buf, width=21*mm, height=21*mm)
        elif sfec_qr:
            # Ne JAMAIS regenerer un QR local a la place du QR SFEC officiel (BL-62).
            qr_cell = Paragraph("QR SFEC original non disponible — verifier sur le portail SFEC",
                                st["sfec"])
        else:
            qr_cell = None
        txt = [Paragraph("FACTURE CERTIFIÉE SFEC", st["sfec_t"]),
               Paragraph("Date : <b>{}</b><br/>N° : <b>{}</b>".format(
                   esc(fr_date_long(sfec_date)), esc(sfec_num)), st["sfec"])]
        box_w = min(left_w, 92*mm)
        if qr_cell is not None:
            sfec_t = Table([[qr_cell, txt]], colWidths=[24*mm, box_w - 24*mm])
        else:
            sfec_t = Table([[txt]], colWidths=[box_w])
        sfec_t.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.6, line), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2*mm), ("RIGHTPADDING", (0, 0), (-1, -1), 2*mm),
            ("TOPPADDING", (0, 0), (-1, -1), 2*mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 2*mm),
        ]))
        sfec_t.hAlign = "LEFT"
        left += [Spacer(1, 4*mm), sfec_t]
    if invoice.get("notes"):
        left += [Spacer(1, 2*mm), Paragraph("<b>Notes :</b> {}".format(esc(invoice["notes"])), st["sfec"])]

    bottom = Table([[left, right]], colWidths=[W - tot_w - 2*mm, tot_w + 2*mm])
    bottom.setStyle(TableStyle(pad0 + [("VALIGN", (0, 0), (-1, -1), "TOP")]))
    elements.append(bottom)

    doc.build(elements, canvasmaker=_fomico_canvas(company, mention, non_conforme))
    if output_path:
        return output_path
    target.seek(0)
    return target.read()



# ---------------------------------------------------------------------------
# Ticket de caisse (modele Sage : en-tete etoile, lignes "qte x PU = total")
# ---------------------------------------------------------------------------

_PAIEMENT_LABELS = {
    "especes": "Espèces", "mobile_money": "Mobile Money", "virement": "Virement",
    "carte": "Carte", "cheque": "Chèque", "mixte": "Mixte",
}
TICKET_STARS = "*" * 33


def _fmt_date_parts(raw):
    """'2026-08-25 08:52:55' -> ('25/08/26', '08:52:55')."""
    raw = (raw or "").strip().replace("T", " ")
    if not raw:
        return "", ""
    parts = raw.split()
    jour = parts[0]
    if len(jour) == 10 and jour[4] == "-":
        jour = "{}/{}/{}".format(jour[8:10], jour[5:7], jour[2:4])
    heure = parts[1][:8] if len(parts) > 1 else ""
    return jour, heure


def _fmt_cert_date(raw):
    s = (raw or "").strip()
    if not s:
        return ""
    return s.replace("T", " ").replace("Z", "").strip()[:19]


def _ticket_sfec(invoice_id):
    """Bloc SFEC (numero facture, certification, QR) de la facture liee au ticket."""
    if not invoice_id:
        return {}
    try:
        from app.domain import invoices as invoice_engine
        inv = invoice_engine.get_invoice(invoice_id) or {}
    except Exception as e:
        logger.warning("Ticket: facture %s illisible: %s", invoice_id, e)
        return {}
    return {
        "facture": inv.get("numero") or "",
        "numero": inv.get("sfec_num_certif") or "",
        "date": inv.get("sfec_date_certif") or "",
        "qr": inv.get("sfec_qr_code") or "",
        "statut": inv.get("sfec_statut") or "",
    }


def ticket_header_lines(company):
    """Lignes centrees sous le nom societe (modele : site, adresse, tel, regime)."""
    custom = (company.get("ticket_header") or "").strip()
    if custom:
        return [l.strip() for l in custom.splitlines() if l.strip()]
    addr = ", ".join(p for p in (company.get("address", ""), company.get("city", "")) if p)
    legal = []
    if company.get("tax_regime") or company.get("legal_form"):
        legal.append("REGIME {}".format(company.get("tax_regime") or company.get("legal_form")))
    if company.get("tax_number"):
        legal.append("NIU N° {}".format(company["tax_number"]))
    lines = [company.get("website", ""), addr, company.get("phone", ""), " -".join(legal)]
    return [l for l in lines if l]


def ticket_message():
    message = ""
    try:
        from app.storage import db as sqlite_db
        message = sqlite_db.get_setting("ticket_message", "")
    except Exception:
        pass
    return message or "Merci pour votre achat !"


def ticket_view(ticket):
    """Donnees d'impression d'un ticket, communes au HTML et au PDF."""
    company = _get_company()
    jour, heure = _fmt_date_parts(ticket.get("date_ticket"))
    lignes = []
    for l in ticket.get("lignes") or []:
        qte = _as_float(l.get("quantite", 1), 1)
        total = _as_float(l.get("montant_ttc", 0))
        pu = (total / qte) if qte else _as_float(l.get("prix_unitaire", 0))
        lignes.append({
            "designation": str(l.get("designation", "") or ""),
            "qte": frn_amount(qte, 2),
            "pu": frn_amount(pu, 3),
            "total": frn_amount(total, 0),
        })
    mode = ticket.get("mode_paiement", "") or ""
    recu = _as_float(ticket.get("montant_recu", 0))
    sfec = _ticket_sfec(ticket.get("invoice_id"))
    return {
        "company_name": company.get("name", "") or "Mon Entreprise",
        "logo_path": company_image_path(company, "logo_file_name"),
        "header_lines": ticket_header_lines(company),
        "date": jour,
        "heure": heure,
        "numero": ticket.get("numero", "") or "",
        "facture": sfec.get("facture", ""),
        "lignes": lignes,
        "sous_total": frn_amount(ticket.get("montant_ttc", 0)),
        "total": frn_amount(ticket.get("montant_ttc", 0)),
        "dont_tva": frn_amount(ticket.get("montant_tva", 0)),
        "paiement": _PAIEMENT_LABELS.get(mode, mode.capitalize()),
        "recu": frn_amount(recu) if recu else "",
        "rendu": frn_amount(ticket.get("monnaie_rendue", 0)),
        "sfec_num": sfec.get("numero", ""),
        "sfec_date": _fmt_cert_date(sfec.get("date", "")),
        "sfec_qr": sfec.get("qr", ""),
        "sfec_statut": sfec.get("statut", ""),
        "message": ticket_message(),
    }


def generate_ticket_pdf(ticket, output_path=None):
    """Ticket pour imprimante thermique 80 mm (zone imprimable ~72 mm), modele Sage."""
    if not HAS_REPORTLAB:
        return None

    v = ticket_view(ticket)
    width = 80*mm
    margin = 4*mm
    cw = width - 2 * margin - 12  # marge interne du cadre reportlab

    base = getSampleStyleSheet()["Normal"]
    mono = ParagraphStyle("TkMono", parent=base, fontName="Courier", fontSize=8, leading=10)
    sans_c = ParagraphStyle("TkSansC", parent=base, fontName="Helvetica", fontSize=7, leading=8.5,
                            alignment=TA_CENTER)
    st = {
        "mono": mono,
        "mono_r": ParagraphStyle("TkMonoR", parent=mono, alignment=TA_RIGHT),
        "mono_c": ParagraphStyle("TkMonoC", parent=mono, alignment=TA_CENTER),
        "stars": ParagraphStyle("TkStars", parent=mono, fontSize=7.5),
        "company": ParagraphStyle("TkCompany", parent=sans_c, fontName="Helvetica-Bold",
                                  fontSize=8, leading=10),
        "sans_c": sans_c,
        "sans_c_bold": ParagraphStyle("TkSansCB", parent=sans_c, fontName="Helvetica-Bold"),
        "total": ParagraphStyle("TkTotal", parent=mono, fontName="Courier-Bold", fontSize=10, leading=13),
        "total_r": ParagraphStyle("TkTotalR", parent=mono, fontName="Courier-Bold", fontSize=11,
                                  leading=13, alignment=TA_RIGHT),
    }

    def p(text, style):
        return Paragraph(_xml_escape(str(text or "")), st[style])

    def row(left, right, ls="mono", rs="mono_r", split=0.5):
        t = Table([[p(left, ls), p(right, rs)]], colWidths=[cw * split, cw * (1 - split)])
        t.setStyle(TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5),
            ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ]))
        return t

    def rule(space=1.5*mm):
        return HRFlowable(width="100%", thickness=0.7, color=colors.black,
                          spaceBefore=space, spaceAfter=space)

    el = [p(TICKET_STARS, "stars")]
    logo = _fit_image(v["logo_path"], cw, 22*mm) if v["logo_path"] else None
    if logo is not None:
        logo.hAlign = "CENTER"
        el += [Spacer(1, 1.5*mm), logo, Spacer(1, 1.5*mm)]
    else:
        el += [p(v["company_name"], "company"), Spacer(1, 1.5*mm)]
    for line in v["header_lines"]:
        el.append(p(line, "sans_c"))
    el += [Spacer(1, 1*mm), p(TICKET_STARS, "stars"),
           row("Le      {}".format(v["date"]), "à {}".format(v["heure"]), split=0.6),
           Spacer(1, 3*mm),
           row("Ticket N°", v["numero"], rs="mono", split=0.32)]
    if v["facture"] and v["facture"] != v["numero"]:
        el.append(row("Facture N°", v["facture"], rs="mono", split=0.32))
    el.append(rule())

    for l in v["lignes"]:
        el.append(p(l["designation"], "mono"))
        calc = Table([[p(l["qte"], "mono_r"), p("x", "mono_c"), p(l["pu"], "mono_r"),
                       p("=", "mono_c"), p(l["total"], "mono_r")]],
                     colWidths=[cw * 0.24, cw * 0.06, cw * 0.28, cw * 0.06, cw * 0.36])
        calc.setStyle(TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
        ]))
        el.append(calc)

    el += [rule(),
           row("Sous-Total", v["sous_total"]),
           Spacer(1, 2*mm),
           row("TOTAL", v["total"], ls="total", rs="total_r"),
           row("Dont TVA", v["dont_tva"]),
           rule(),
           row("Règlement", " ".join(x for x in (v["paiement"], v["recu"]) if x)),
           Spacer(1, 1.5*mm),
           row("Rendu", v["rendu"]),
           rule()]

    if v["sfec_num"]:
        el.append(p("CERTIFIE SFEC", "sans_c_bold"))
        el.append(p("N° {}".format(v["sfec_num"]), "sans_c"))
        if v["sfec_date"]:
            el.append(p("Date : {}".format(v["sfec_date"]), "sans_c"))
        qr_buf = _decode_qr_image(v["sfec_qr"])
        if qr_buf is not None:
            qr_img = Image(qr_buf, width=20*mm, height=20*mm)
            qr_img.hAlign = "CENTER"
            el += [Spacer(1, 1*mm), qr_img]
        elif v["sfec_qr"]:
            # Ne JAMAIS regenerer un QR local a la place du QR SFEC officiel
            # (BL-62) : on signale l'indisponibilite a la place.
            el.append(p("QR SFEC original non disponible - verifier sur le portail SFEC", "sans_c"))
        el.append(Spacer(1, 2*mm))

    el.append(Paragraph("<br/>".join(_xml_escape(l) for l in v["message"].splitlines()), st["sans_c"]))

    # Hauteur de page = hauteur reelle du contenu (rouleau : pas de papier perdu)
    frame_pad = 6  # marges internes du cadre reportlab (pt)
    height = 8*mm + 2 * frame_pad + 2*mm
    for f in el:
        height += f.wrap(cw, 10000)[1] + f.getSpaceBefore() + f.getSpaceAfter()

    target = output_path or BytesIO()
    doc = SimpleDocTemplate(target, pagesize=(width, height),
                            leftMargin=margin, rightMargin=margin,
                            topMargin=4*mm, bottomMargin=4*mm,
                            title="Ticket {}".format(v["numero"]))
    doc.build(el)

    if output_path:
        return output_path
    target.seek(0)
    return target.read()
