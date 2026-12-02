import logging
from datetime import datetime, timedelta
from app.core.timeutil import utcnow_naive
from app.storage.db import (
    get_cursor as get_sqlite_cursor,
    get_pending_sfec_write,
    log_sync,
)

logger = logging.getLogger("t-connector.sage")

_sage_pool = None
_sage_lock = None


def _get_sage_cursor():
    try:
        from app.integration.sage.database import get_cursor as get_sage_cursor
        return get_sage_cursor()
    except Exception as e:
        logger.warning("SQL Server Sage indisponible: %s", e)
        return None


def _get_sage_domaine_type():
    """Types de documents Sage (vente 6, avoir 7, retour 8).

    Delegue a `app.integration.sage.database.get_domain_config`, qui peut etre
    surcharge via `config.json` (`db.sage_facture_type`, `db.sage_avoir_type`,
    `db.sage_retour_type`). La cle `vente_type` est conservee pour la
    retro-compatibilite.
    """
    from app.integration.sage.database import get_domain_config as _get_domain_config

    dc = _get_domain_config()
    return {
        "vente_domaine": dc.get("vente_domain", 0),
        "vente_type": dc.get("facture_type", 6),
        "facture_type": dc.get("facture_type", 6),
        "avoir_type": dc.get("avoir_type", 7),
        "retour_type": dc.get("retour_type", 8),
        "achat_domaine": dc.get("achat_domain", 1),
    }


_CONTACT_TYPE_MAP = {"client": 0, "fournisseur": 1}


def _trunc(val, length):
    return str(val or "").strip()[:length]


def _contact_field_len(column, default):
    """Longueur d'écriture d'un champ tiers (surcharge de profil prioritaire)."""
    try:
        from app.integration.sage.profiles import max_lengths
        value = max_lengths().get(column)
        if isinstance(value, int) and value > 0:
            return value
    except Exception:  # noqa: BLE001
        pass
    return default


def _contact_required_defaults(ctype):
    """Valeurs par defaut des colonnes obligatoires de F_COMPTET.

    Exemple FOMICO : `CG_NumPrinc` est NOT NULL ; le profil fournit
    `411000` pour un client et `401000` pour un fournisseur.
    """
    try:
        from app.integration.sage.profiles import required_defaults
        defaults = required_defaults()
    except Exception:  # noqa: BLE001
        return {}
    role = "client" if ctype == 0 else "fournisseur"
    result = {}
    for column, value in defaults.items():
        if isinstance(value, dict):
            value = (value.get(role) or value.get("client")
                     or value.get("fournisseur") or "")
        value = str(value or "")
        if value:
            result[str(column)] = value
    return result


def write_contact_to_sage(contact):
    """Cree le tiers dans Sage F_COMPTET (idempotent).

    Le trigger TG_INS_CPTAF_DOCENTETE (erreur 82019) exige que toute piece
    de vente reference un F_COMPTET existant avec CT_Type=0. Sans ce push
    prealable, toutes les ecritures de factures echouent.
    Colonnes minimales uniquement : CT_Raccourci/CT_NumPayeur/CG_NumPrinc/
    CO_No restent vides pour ne pas declencher les controles TG_INS_F_COMPTET.
    """
    code = _trunc(contact.get("code", ""), 17)
    if not code:
        return {"success": False, "error": "code contact vide"}
    nom = _trunc(contact.get("nom", "") or code, _contact_field_len("CT_Intitule", 69))
    ctype = _CONTACT_TYPE_MAP.get(str(contact.get("type", "client")).lower(), 0)

    cursor_ctx = _get_sage_cursor()
    if cursor_ctx is None:
        try:
            log_sync("sage_contact", contact.get("id", 0), code, "write", "sqlite_to_sage",
                     status="error", error="SQL Server indisponible")
        except Exception:
            pass
        return {"success": False, "error": "SQL Server indisponible"}

    try:
        with cursor_ctx as cur:
            cur.execute("SELECT CT_Num, CT_Type FROM F_COMPTET WHERE CT_Num = ?", code)
            existing = cur.fetchone()
            if existing:
                try:
                    existing_type = int(float(str(existing[1])))
                except (ValueError, TypeError):
                    existing_type = -1
                if existing_type != ctype:
                    msg = "CT_Num '{}' existe avec CT_Type={} (attendu {})".format(code, existing_type, ctype)
                    logger.warning(msg)
                    return {"success": False, "error": msg}
            else:
                columns = [
                    "CT_Num", "CT_Intitule", "CT_Type", "CT_Identifiant",
                    "CT_Telephone", "CT_EMail", "CT_Adresse", "CT_Ville", "CT_Pays",
                ]
                values = [
                    code, nom, ctype,
                    _trunc(contact.get("niu", ""), 25),
                    _trunc(contact.get("telephone", ""), 21),
                    _trunc(contact.get("email", ""), 69),
                    _trunc(contact.get("adresse", ""), 35),
                    _trunc(contact.get("ville", ""), 35),
                    _trunc(contact.get("pays", "") or "CG", 35),
                ]
                # Colonnes obligatoires declarees par le profil (FOMICO :
                # CG_NumPrinc NOT NULL). Verifiees dans INFORMATION_SCHEMA
                # pour ne rien casser sur une base ou elles n'existent pas.
                from app.integration.sage.schema import _has_col
                for column, value in _contact_required_defaults(ctype).items():
                    if column in columns:
                        continue
                    if not _has_col("third_party", column):
                        continue
                    columns.append(column)
                    values.append(value)
                placeholders = ", ".join("?" for _ in columns)
                cur.execute(
                    "INSERT INTO F_COMPTET ({}) VALUES ({})".format(
                        ", ".join(columns), placeholders),
                    tuple(values),
                )

        with get_sqlite_cursor() as cur:
            cur.execute("""
                UPDATE contacts SET synced_sage = 1, sage_ct_num = ?, updated_at = datetime('now')
                WHERE code = ?
            """, (code, code))

        log_sync("sage_contact", contact.get("id", 0), code, "write", "sqlite_to_sage", status="ok")
        logger.info("Contact ecrit dans Sage: %s (type=%d)", code, ctype)
        return {"success": True, "ct_num": code}
    except Exception as e:
        try:
            log_sync("sage_contact", contact.get("id", 0), code, "write", "sqlite_to_sage",
                     status="error", error=str(e)[:200])
        except Exception:
            pass
        logger.error("Ecriture contact Sage echouee pour %s: %s", code, e)
        return {"success": False, "error": str(e)[:200]}


def ensure_contact_in_sage(tiers_code):
    """Retourne le CT_Num Sage pour un code contact local (creation si besoin)."""
    code = str(tiers_code or "").strip()
    if not code:
        return {"success": False, "error": "tiers_code vide"}
    contact = None
    with get_sqlite_cursor() as cur:
        cur.execute("SELECT * FROM contacts WHERE code = ?", (code,))
        row = cur.fetchone()
        if row is None:
            return {"success": False, "error": "contact '{}' inconnu (table contacts)".format(code)}
        try:
            contact = {k: row[k] for k in row.keys()}
        except Exception:
            contact = dict(row)
        if contact.get("synced_sage") and (contact.get("sage_ct_num") or ""):
            return {"success": True, "ct_num": contact["sage_ct_num"]}
    result = write_contact_to_sage(contact)
    if result.get("success"):
        return {"success": True, "ct_num": result["ct_num"]}
    return result

def _code_taxe(taux):
    t = float(taux or 0)
    if abs(t-18) < 0.01: return 'C18'
    if abs(t-5)  < 0.01: return 'C05'
    if abs(t-0)  < 0.01: return 'C00'
    if abs(t-20) < 0.01: return 'C20'
    return 'C18' if t>10 else 'C00'


def write_invoice_to_sage(invoice):
    cursor_ctx = _get_sage_cursor()
    if cursor_ctx is None:
        log_sync("sage_invoice", invoice["id"], invoice["numero"], "write", "sqlite_to_sage",
                 status="error", error="SQL Server indisponible")
        return {"success": False, "error": "SQL Server indisponible"}

    dc = _get_sage_domaine_type()
    numero = invoice["numero"]
    date_str = invoice.get("date_facture", "")
    try:
        date_val = datetime.strptime(date_str[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        date_val = utcnow_naive()

    is_avoir = invoice.get("type_doc") == "avoir"
    doc_type = dc["avoir_type"] if is_avoir else dc["vente_type"]
    sign = -1 if is_avoir else 1

    sage_tiers = ensure_contact_in_sage(invoice.get("tiers_code", ""))
    if not sage_tiers.get("success"):
        err = sage_tiers.get("error", "tiers non resolu")
        log_sync("sage_invoice", invoice["id"], numero, "write", "sqlite_to_sage",
                 status="error", error=err[:200])
        logger.error("Ecriture Sage annulee pour %s: %s", numero, err)
        return {"success": False, "error": err[:200]}
    tiers_val = sage_tiers["ct_num"]

    taux_entete = (invoice.get("lignes") or [{}])[0].get("taux_tva", 18)
    code_entete = _code_taxe(taux_entete)

    try:
        with cursor_ctx as cur:
            from app.integration.sage.schema import _get_tiers_col, _has_col
            tiers_col = _get_tiers_col() or "DO_Tiers"
            columns = [
                "DO_Domaine", "DO_Type", "DO_Piece", "DO_Date",
                tiers_col, "DO_Ref", "DO_TotalHT", "DO_CodeTaxe1", "DO_Taxe1",
            ]
            values = [
                dc["vente_domaine"], doc_type, numero, date_val,
                tiers_val, invoice.get("reference", ""),
                sign * invoice.get("montant_ht", 0),
                code_entete,
                sign * invoice.get("montant_tva", 0),
            ]
            # Colonnes optionnelles selon la generation Sage : FOMICO ne
            # possede ni DO_TotalTTC ni DO_NetAPayer.
            for column, value in (
                ("DO_TotalTTC", sign * invoice.get("montant_ttc", 0)),
                ("DO_NetAPayer", sign * invoice.get("montant_ttc", 0)),
                ("DO_Statut", 2),
                ("DO_Valide", 1),
            ):
                if _has_col("documents", column):
                    columns.append(column)
                    values.append(value)

            placeholders = ", ".join("?" for _ in columns)
            cur.execute(
                "INSERT INTO F_DOCENTETE ({}) VALUES ({})".format(
                    ", ".join(columns), placeholders),
                tuple(values),
            )

            lignes = invoice.get("lignes", [])
            for ligne in lignes:
                cur.execute("""
                    INSERT INTO F_DOCLIGNE (
                        DO_Domaine, DO_Type, DO_Piece, DL_Ligne,
                        DL_Design, DL_Qte, DL_PrixUnitaire, DL_MontantHT,
                        DL_CodeTaxe1, DL_Taxe1, DL_MontantTTC, CO_No, AR_Ref
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    dc["vente_domaine"], doc_type, numero,
                    ligne.get("numero_ligne", 1),
                    ligne.get("designation", ""),
                    sign * ligne.get("quantite", 1),
                    ligne.get("prix_unitaire", 0),
                    sign * ligne.get("montant_ht", 0),
                    _code_taxe(ligne.get("taux_tva", 18)),
                    ligne.get("taux_tva", 18),
                    sign * ligne.get("montant_ttc", 0),
                    ligne.get("code_compte", ""),
                    ligne.get("code_article", "")
                ))

        with get_sqlite_cursor() as cur:
            cur.execute("""
                UPDATE invoices SET synced_sage = 1, sage_piece = ?, updated_at = datetime('now')
                WHERE id = ?
            """, (numero, invoice["id"]))

        log_sync("sage_invoice", invoice["id"], numero, "write", "sqlite_to_sage", status="ok")
        logger.info("Facture ecrite dans Sage: %s", numero)
        return {"success": True, "numero": numero}

    except Exception as e:
        log_sync("sage_invoice", invoice["id"], numero, "write", "sqlite_to_sage",
                 status="error", error=str(e)[:200])
        logger.error("Ecriture Sage echouee pour %s: %s", numero, e)
        return {"success": False, "error": str(e)[:200]}


def read_invoices_from_sage(sage_pull_days=None, force_all=False):
    cursor_ctx = _get_sage_cursor()
    if cursor_ctx is None:
        return []

    try:
        from app.integration.sage.schema import (
            credit_type_case, get_table_map, resolve_doc_field,
            sales_doc_types,
        )

        # Peuple le cache de colonnes utilise par le profil (idempotent).
        get_table_map()
        doc_types = sales_doc_types()
        types_in = ", ".join(str(item) for item in doc_types) or "6, 7, 8"
        # Replis adaptatifs : DO_TotalTTC / DO_NetAPayer sont absents chez
        # FOMICO, le profil fournit HT + taxes et TTC comme reste a payer.
        ttc_expr = resolve_doc_field("montant_ttc") or "ISNULL(d.DO_TotalHT, 0)"
        restant_expr = resolve_doc_field("montant_restant") or ttc_expr
        type_doc_case = credit_type_case("d")

        with cursor_ctx as cur:
            # I3 : détection dynamique des colonnes SFEC_* — la migration
            # n'a jamais été lancée sur BIJOU, donc on ne peut pas les
            # coder en dur sous peine de faire planter toute la lecture.
            # cbModification sert a rapatrier une ancienne facture modifiee
            # recemment sans elargir toute la fenetre de pull.
            cur.execute("""
                SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_NAME = 'F_DOCENTETE'
                  AND (COLUMN_NAME LIKE 'SFEC%' OR LOWER(COLUMN_NAME) = 'cbmodification')
            """)
            doc_cols = {str(row[0]) for row in cur.fetchall()}
            doc_cols_lower = {col.lower(): col for col in doc_cols}
            sfec_cols_present = {
                col for lower, col in doc_cols_lower.items() if lower.startswith("sfec")
            }
            has_cb_modification = "cbmodification" in doc_cols_lower

            sfec_fields = ["SFEC_STATUT", "SFEC_NUM_CERTIF", "SFEC_SIGNATURE", "SFEC_QR_CODE"]
            sfec_select = ",\n                    ".join(
                f"ISNULL(d.{col}, '') AS {col.lower()}" if col in sfec_cols_present
                else f"'' AS {col.lower()}"
                for col in sfec_fields
            )

            # Jointure tiers (F_COMPTET) : nom/NIU/adresse/tel pour completer
            # le bloc client de la facture (tiers_* injectes en SQLite).
            cur.execute("""
                SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_NAME = 'F_COMPTET' AND COLUMN_NAME IN
                    ('CT_Num','CT_Intitule','CT_NIU','CT_Identifiant','CT_Telephone',
                     'CT_Adresse','CT_Ville','CT_Pays','CT_CodePostal','CT_EMail')
            """)
            # INFORMATION_SCHEMA renvoie les noms en casse mixte (CT_Intitule) :
            # on compare en majuscules des deux cotes, sinon aucune colonne n'est
            # reconnue et tiers_nom reste vide.
            ct_cols = {str(row[0]).upper() for row in cur.fetchall()}

            def _ct(expr_col, fallback="''"):
                # expr_col: nom de colonne F_COMPTET attendu
                if expr_col.upper() in ct_cols:
                    return f"ISNULL(c.{expr_col}, '')"
                return fallback

            join_tiers = "LEFT JOIN F_COMPTET c ON d.DO_Tiers = c.CT_Num" if "CT_NUM" in ct_cols else ""

            # Fenetre glissante : le pull automatique ne relit que les
            # factures recentes. force_all=True (sync complete manuelle)
            # ignore cette limite pour le backfill initial.
            date_filter = ""
            params = []
            if not force_all and sage_pull_days is not None:
                try:
                    days = int(sage_pull_days)
                except (TypeError, ValueError):
                    days = 7
                if days < 0:
                    days = 7
                if days > 0:
                    since = datetime.now() - timedelta(days=days)
                    if has_cb_modification:
                        date_filter = " AND (d.DO_Date >= ? OR d.cbModification >= ?)"
                        params = [since, since]
                    else:
                        date_filter = " AND d.DO_Date >= ?"
                        params = [since]

            # I2 : DO_Type IN (6,7) pour lire aussi les avoirs.
            # I1 : DO_Ref n'est JAMAIS utilisé comme lien avoir->facture,
            # c'est une référence externe (n° commande). reference_invoice_id
            # reste vide et doit être complété manuellement côté connecteur.
            query = f"""
                SELECT
                    CAST(d.DO_Domaine AS VARCHAR) + '-' + CAST(d.DO_Type AS VARCHAR) + '-' + d.DO_Piece AS id,
                    d.DO_Piece AS numero,
                    d.DO_Domaine AS sage_domaine,
                    d.DO_Type AS sage_type,
                    d.DO_Piece AS sage_piece,
                    {type_doc_case} AS type_doc,
                    '' AS reference_invoice_id,
                    ISNULL(TRY_CONVERT(VARCHAR(10), d.DO_Date, 120), '') AS date_facture,
                    ISNULL(d.DO_Tiers, '') AS tiers_code,
                    {_ct('CT_Intitule')} AS tiers_nom,
                    CASE
                        WHEN {_ct('CT_NIU')} <> '' THEN {_ct('CT_NIU')}
                        ELSE {_ct('CT_Identifiant')}
                    END AS tiers_niu,
                    {_ct('CT_Adresse')} AS tiers_adresse,
                    {_ct('CT_Telephone')} AS tiers_telephone,
                    {_ct('CT_EMail')} AS tiers_email,
                    {_ct('CT_Ville')} AS tiers_ville,
                    {_ct('CT_Pays')} AS tiers_pays,
                    ISNULL(d.DO_Ref, '') AS reference,
                    ISNULL(d.DO_TotalHT, 0) AS montant_ht,
                    {ttc_expr} AS montant_ttc,
                    {restant_expr} AS montant_restant,
                    d.DO_Statut AS statut_code,
                    ISNULL(d.DO_Valide, 0) AS valide,
                    CASE
                        WHEN d.DO_Statut = 0 THEN 'SAISI'
                        WHEN d.DO_Statut = 2 THEN 'A COMPTABILISER'
                        WHEN d.DO_Statut = 3 THEN 'COMPTABILISE'
                        ELSE 'AUTRE'
                    END AS statut,
                    {sfec_select}
                FROM F_DOCENTETE d
                {join_tiers}
                WHERE d.DO_Domaine = 0 AND d.DO_Type IN ({types_in})
                {date_filter}
                ORDER BY d.DO_Date DESC
            """
            cur.execute(query, params)

            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

            invoices = []
            for row in rows:
                inv = dict(zip(columns, [str(v) if v is not None else "" for v in row]))
                try:
                    inv["montant_ht"] = float(str(inv["montant_ht"]).replace(",", "."))
                except (ValueError, TypeError):
                    inv["montant_ht"] = 0
                try:
                    inv["montant_ttc"] = float(str(inv["montant_ttc"]).replace(",", "."))
                except (ValueError, TypeError):
                    inv["montant_ttc"] = 0
                try:
                    inv["montant_restant"] = float(str(inv["montant_restant"]).replace(",", "."))
                except (ValueError, TypeError):
                    inv["montant_restant"] = 0
                try:
                    inv["statut_code"] = int(float(str(inv["statut_code"])))
                except (ValueError, TypeError):
                    inv["statut_code"] = 0
                try:
                    inv["sage_type"] = int(float(str(inv["sage_type"])))
                except (ValueError, TypeError):
                    inv["sage_type"] = 0
                from app.integration.sage.schema import is_credit_document
                if (is_credit_document(inv["sage_type"],
                                       inv.get("montant_ht", 0))
                        or inv.get("montant_ttc", 0) < 0):
                    # Avoir selon le profil actif : type + signe (FOMICO)
                    # ou type seul (BIJOU) ; un montant negatif reste un
                    # avoir meme sur un type neutre. Le miroir doit le
                    # distinguer d'une vente.
                    inv["type_doc"] = "avoir"
                try:
                    inv["valide"] = 1 if int(float(str(inv.get("valide", 0) or 0))) == 1 else 0
                except (ValueError, TypeError):
                    inv["valide"] = 0
                invoices.append(inv)

            # La ventilation fiscale du miroir a besoin des lignes (TVA
            # reelle, remises, centimes). Sans elles, on retomberait sur le
            # delta TTC-HT, qui melange TVA et taxes additionnelles.
            try:
                from app.integration.sage.database import fetch_doc_lines_batch
                keys = []
                for inv in invoices:
                    try:
                        do_type = int(float(inv.get("sage_type") or 6))
                    except (TypeError, ValueError):
                        do_type = 6
                    keys.append((do_type, inv.get("numero", "")))
                lines_map = fetch_doc_lines_batch(0, keys, cursor=cur)
                for inv in invoices:
                    try:
                        do_type = int(float(inv.get("sage_type") or 6))
                    except (TypeError, ValueError):
                        do_type = 6
                    inv["lignes"] = lines_map.get(
                        (do_type, inv.get("numero", "")), [])
            except Exception as exc:  # noqa: BLE001
                logger.warning("Lignes Sage indisponibles pour le miroir: %s", exc)
                for inv in invoices:
                    inv.setdefault("lignes", [])

            logger.info(
                "Factures/avoirs Sage lus: %d (SFEC cols detectees: %s)",
                len(invoices), sorted(sfec_cols_present) or "aucune"
            )
            return invoices

    except Exception as e:
        logger.error("Lecture Sage echouee: %s", e)
        return []


def _resolve_sfec_state(existing, sage_inv, pending):
    """Choisit l'etat SFEC a persister dans SQLite.

    Un pull Sage peut arriver avant que l'ecriture SFEC ne soit validee dans
    Sage (verrou SQL Server). Dans ce cas, les colonnes SFEC lues sont vides
    ou encore `A_SURVEILLER` : il ne faut pas ecraser une certification
    connue localement ni une certification en file d'ecriture.
    """
    incoming_cert = str(sage_inv.get("sfec_num_certif") or "").strip()
    if incoming_cert:
        return {
            "statut": str(sage_inv.get("sfec_statut") or "CERTIFIE"),
            "certification_number": incoming_cert,
            "signature": str(sage_inv.get("sfec_signature") or ""),
            "qr_code": str(sage_inv.get("sfec_qr_code") or ""),
            "certification_date": str(sage_inv.get("sfec_date_certif") or ""),
            "pending": bool(pending),
        }

    local_cert = str(existing["sfec_num_certif"] or "").strip()
    local_proof = bool(
        local_cert
        or str(existing["sfec_id"] or "").strip()
        or str(existing["sfec_date_certif"] or "").strip()
    )
    if not (local_proof or pending):
        return {
            "statut": str(sage_inv.get("sfec_statut") or ""),
            "certification_number": "",
            "signature": str(sage_inv.get("sfec_signature") or ""),
            "qr_code": str(sage_inv.get("sfec_qr_code") or ""),
            "certification_date": "",
            "pending": False,
        }

    cert_number = local_cert or str(
        (pending or {}).get("certification_number") or ""
    )
    return {
        "statut": (
            "CERTIFIE" if cert_number
            else str(existing["sfec_statut"] or "EN_COURS")
        ),
        "certification_number": cert_number,
        "signature": (
            str(existing["sfec_signature"] or "")
            or str((pending or {}).get("signature") or "")
        ),
        "qr_code": (
            str(existing["sfec_qr_code"] or "")
            or str((pending or {}).get("qr_code") or "")
        ),
        "certification_date": (
            str(existing["sfec_date_certif"] or "")
            or str((pending or {}).get("certification_date") or "")
        ),
        "pending": bool(pending),
    }


def sync_sage_invoice_to_sqlite(sage_inv):
    numero = sage_inv.get("numero", "")
    if not numero:
        return None

    # Import local : bidirectional importe deja ce module au niveau global.
    from app.sync.bidirectional import _mirror_fields

    montant_ht = sage_inv.get("montant_ht", 0) or 0
    montant_ttc = sage_inv.get("montant_ttc", 0) or 0
    m = _mirror_fields(sage_inv)
    if m.get("_suspect_reason"):
        logger.debug("Miroir fiscal non fiable pour %s: %s",
                     numero, m["_suspect_reason"])
    type_doc = m["type_doc"]
    sage_type = m["sage_type"]
    sage_domaine = m["sage_domaine"]
    sage_piece = m["sage_piece"]

    pending = get_pending_sfec_write(numero=numero)

    with get_sqlite_cursor() as cur:
        cur.execute("""
            SELECT id, sfec_statut, sfec_num_certif, sfec_signature,
                   sfec_qr_code, sfec_date_certif, sfec_id
            FROM invoices
            WHERE numero = ? AND source = 'sage'
            ORDER BY id DESC
            LIMIT 1
        """, (numero,))
        existing = cur.fetchone()

        if existing:
            sfec = _resolve_sfec_state(existing, sage_inv, pending)
            cur.execute("""
                UPDATE invoices SET
                    tiers_code = ?, montant_ht = ?, montant_tva = ?,
                    montant_ttc = ?, montant_restant = ?, montant_ht_brut = ?,
                    total_tax_t_amount = ?, total_tax_r_amount = ?,
                    total_exempt_amount = ?, discount_amount = ?,
                    total_line_discount_amount = ?, additional_cent_tax = ?,
                    electronic_stamp_duty = ?,
                    type_doc = ?, sage_domaine = ?, sage_type = ?, sage_piece = ?,
                    tiers_nom = CASE WHEN ? <> '' THEN ? ELSE tiers_nom END,
                    tiers_niu = CASE WHEN ? <> '' THEN ? ELSE tiers_niu END,
                    tiers_adresse = CASE WHEN ? <> '' THEN ? ELSE tiers_adresse END,
                    tiers_telephone = CASE WHEN ? <> '' THEN ? ELSE tiers_telephone END,
                    tiers_email = CASE WHEN ? <> '' THEN ? ELSE tiers_email END,
                    valide = ?,
                    sfec_statut = ?, sfec_num_certif = ?, sfec_signature = ?, sfec_qr_code = ?,
                    updated_at = datetime('now')
                WHERE id = ?
            """, (
                sage_inv.get("tiers_code", ""),
                montant_ht, m["montant_tva"], montant_ttc,
                sage_inv.get("montant_restant", 0), m["montant_ht_brut"],
                m["total_tax_t_amount"], m["total_tax_r_amount"],
                m["total_exempt_amount"], m["discount_amount"],
                m["total_line_discount_amount"], m["additional_cent_tax"],
                m["electronic_stamp_duty"],
                type_doc, sage_domaine, sage_type, sage_piece,
                sage_inv.get("tiers_nom", ""), sage_inv.get("tiers_nom", ""),
                sage_inv.get("tiers_niu", ""), sage_inv.get("tiers_niu", ""),
                sage_inv.get("tiers_adresse", ""), sage_inv.get("tiers_adresse", ""),
                sage_inv.get("tiers_telephone", ""), sage_inv.get("tiers_telephone", ""),
                sage_inv.get("tiers_email", ""), sage_inv.get("tiers_email", ""),
                1 if sage_inv.get("valide") else 0,
                sfec["statut"],
                sfec["certification_number"],
                sfec["signature"],
                sfec["qr_code"],
                existing["id"]
            ))
            return existing["id"]
        else:
            sfec = _resolve_sfec_state({
                "sfec_statut": "",
                "sfec_num_certif": "",
                "sfec_signature": "",
                "sfec_qr_code": "",
                "sfec_date_certif": "",
                "sfec_id": "",
            }, sage_inv, pending)
            statut_map = {
                "SAISI": "brouillon",
                "A COMPTABILISER": "a_comptabiliser",
                "COMPTABILISE": "valide",
            }
            statut = statut_map.get(sage_inv.get("statut", ""), "brouillon")

            cur.execute("""
                INSERT INTO invoices (
                    numero, date_facture, tiers_code, reference,
                    tiers_nom, tiers_niu, tiers_adresse, tiers_telephone, tiers_email,
                    montant_ht, montant_tva, montant_ttc, montant_restant,
                    montant_ht_brut, total_tax_t_amount, total_tax_r_amount,
                    total_exempt_amount, discount_amount, total_line_discount_amount,
                    additional_cent_tax, electronic_stamp_duty,
                    type_doc, statut, valide, source, sfec_statut, sfec_num_certif,
                    sfec_signature, sfec_qr_code, synced_sage,
                    sage_domaine, sage_type, sage_piece
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                          ?, ?, ?, ?, ?, 'sage', ?, ?, ?, ?, 1, ?, ?, ?)
            """, (
                numero, sage_inv.get("date_facture", ""),
                sage_inv.get("tiers_code", ""), sage_inv.get("reference", ""),
                sage_inv.get("tiers_nom", ""), sage_inv.get("tiers_niu", ""),
                sage_inv.get("tiers_adresse", ""), sage_inv.get("tiers_telephone", ""),
                sage_inv.get("tiers_email", ""),
                montant_ht, m["montant_tva"], montant_ttc,
                sage_inv.get("montant_restant", 0), m["montant_ht_brut"],
                m["total_tax_t_amount"], m["total_tax_r_amount"],
                m["total_exempt_amount"], m["discount_amount"],
                m["total_line_discount_amount"], m["additional_cent_tax"],
                m["electronic_stamp_duty"],
                type_doc, statut,
                1 if sage_inv.get("valide") else 0,
                sfec["statut"], sfec["certification_number"],
                sfec["signature"], sfec["qr_code"],
                sage_domaine, sage_type, sage_piece
            ))
            invoice_id = cur.lastrowid
            log_sync("invoices", invoice_id, numero, "sync_from_sage", "sage_to_sqlite", status="ok")
            return invoice_id
