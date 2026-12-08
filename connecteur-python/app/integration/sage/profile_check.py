"""Diagnostic des profils de schéma Sage (lecture seule).

Ce module alimente deux consommateurs :

- `scripts/sage_profile.py --inspect` / `--check` (CLI, CI) ;
- la carte « Profil Sage » de `/config` (API JSON).

Il ne modifie jamais Sage : aucune écriture, aucune migration SFEC. Seules
des requêtes `INFORMATION_SCHEMA` et des agrégats `F_DOCENTETE` / `F_COMPTET`
sont exécutées.

Documentation : `docs/checking/suivi/2026-11-27-profils-schema-sage.md`.
"""
from __future__ import annotations

import os

from app.config.manager import get_db_config
from app.integration.sage.profiles import (
    CORE_PROFILE, describe, list_profiles, load_profile_file, resolve_profile,
)

CORE_FIELDS = ("montant_ttc", "montant_tva", "montant_restant")

# Types Sage 100 : 0-4 = devis/commandes/bons (hors facturation), 5+ = factures.
INVOICE_TYPE_MIN = 5


def _bracket(name):
    return "[{}]".format(str(name).replace("]", "]]"))


def _find_table(cur, pattern):
    cur.execute("""
        SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_TYPE = 'BASE TABLE' AND TABLE_NAME LIKE ?
        ORDER BY TABLE_NAME
    """, pattern)
    rows = [str(row[0]) for row in cur.fetchall()]
    return rows[0] if rows else None


def _columns(cur, table):
    """Colonnes d'une table : nom upper -> métadonnées."""
    cur.execute("""
        SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH,
               IS_NULLABLE, COLUMN_DEFAULT
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME = ?
        ORDER BY ORDINAL_POSITION
    """, table)
    result = {}
    for row in cur.fetchall():
        result[str(row[0]).upper()] = {
            "name": str(row[0]),
            "type": str(row[1]),
            "length": row[2],
            "nullable": str(row[3]).upper() == "YES",
            "default": row[4],
        }
    return result


def _type_stats(cur, table):
    """Compte les documents de vente par type, avec le signe des montants."""
    cur.execute("""
        SELECT DO_Type,
               COUNT(*) AS total,
               SUM(CASE WHEN DO_TotalHT < 0 THEN 1 ELSE 0 END) AS negatifs
        FROM {} WHERE DO_Domaine = 0
        GROUP BY DO_Type ORDER BY DO_Type
    """.format(_bracket(table)))
    stats = {}
    for row in cur.fetchall():
        stats[int(row[0])] = {
            "total": int(row[1]),
            "negatifs": int(row[2] or 0),
            "positifs": int(row[1]) - int(row[2] or 0),
        }
    return stats


def _account_defaults(cur, table, columns):
    """Compte général le plus fréquent par rôle, si la colonne est NOT NULL."""
    info = columns.get("CG_NUMPRINC")
    if not info or info["nullable"]:
        return {}
    defaults = {}
    for role, ctype in (("client", 0), ("fournisseur", 1)):
        cur.execute("""
            SELECT TOP 1 CG_NumPrinc, COUNT(*) AS n
            FROM {} WHERE CT_Type = ? AND ISNULL(CG_NumPrinc, '') <> ''
            GROUP BY CG_NumPrinc ORDER BY n DESC
        """.format(_bracket(table)), ctype)
        row = cur.fetchone()
        if row and row[0]:
            defaults[role] = str(row[0]).strip()
    return defaults


def resolve_chain(chain, columns):
    """Premier repli satisfait par les colonnes réelles, avec libellé lisible."""
    for item in chain:
        item = str(item).strip()
        if item.startswith("@"):
            return item, "référence {}".format(item)
        if item.startswith("sum:"):
            names = [part.strip() for part in item[4:].split(",")]
            if all(name.upper() in columns for name in names):
                return item, "somme de {}".format(", ".join(names))
        elif item.startswith("sub:"):
            names = [part.strip() for part in item[4:].split(",")]
            if len(names) == 2 and all(n.upper() in columns for n in names):
                return item, "{} - {}".format(names[0], names[1])
        elif item.upper() in columns:
            return item, "colonne {}".format(item)
    return None, "aucun repli applicable"


def _slug(value):
    cleaned = "".join(ch.lower() if ch.isalnum() else "-" for ch in str(value))
    return "-".join(part for part in cleaned.split("-") if part) or "custom"


def inspect_database(profile_name=None):
    """Introspecte la base configurée et propose un profil candidat.

    Retourne un dict sérialisable JSON ; ne lève pas si Sage est indisponible
    (la clé `error` est renseignée).
    """
    from app.integration.sage.connection import get_cursor

    database = str(get_db_config().get("database") or "")
    result = {
        "database": database,
        "active_profile": describe(profile_name)["name"] if profile_name else describe()["name"],
        "tables": {},
        "columns": {},
        "fields": {},
        "types": {},
        "missing_columns": [],
        "candidate": None,
        "error": "",
    }
    try:
        with get_cursor() as cur:
            doc_table = _find_table(cur, "%DOCENTETE%")
            tp_table = _find_table(cur, "%COMPTET%")
            if not doc_table:
                result["error"] = "F_DOCENTETE introuvable"
                return result
            doc_cols = _columns(cur, doc_table)
            tp_cols = _columns(cur, tp_table) if tp_table else {}
            types = _type_stats(cur, doc_table)
            account_defaults = (
                _account_defaults(cur, tp_table, tp_cols) if tp_table else {})
    except Exception as exc:  # noqa: BLE001
        result["error"] = "Connexion Sage impossible: {}".format(exc)
        return result

    result["tables"] = {"documents": doc_table, "third_party": tp_table or ""}
    result["columns"] = {
        "documents": len(doc_cols),
        "third_party": len(tp_cols),
    }
    result["types"] = types

    core = resolve_profile(CORE_PROFILE)
    core_fields = ((core.get("documents") or {}).get("fields") or {})
    for field in CORE_FIELDS:
        chain = ((core_fields.get(field) or {}).get("fallback") or [])
        chosen, label = resolve_chain(chain, doc_cols)
        result["fields"][field] = {
            "chosen": chosen or "",
            "label": label,
            "ok": bool(chosen),
        }
    result["missing_columns"] = [
        name for name in ("DO_TOTALTTC", "DO_NETAPAYER") if name not in doc_cols]

    intitule = tp_cols.get("CT_INTITULE")
    candidate = {
        "name": _slug(database),
        "extends": CORE_PROFILE,
        "match": {"database": database},
        "documents": {
            "types": {
                "facture": [6],
                "avoir": [7],
                "retour": [8],
                "credit_requires_negative": _needs_sign(types),
            },
            "fields": {
                field: {"fallback": list(
                    (core_fields.get(field) or {}).get("fallback") or [])}
                for field in CORE_FIELDS
            },
        },
    }
    third_party = {}
    if account_defaults:
        third_party["required_defaults"] = {"CG_NumPrinc": account_defaults}
    if intitule and intitule["length"] and intitule["length"] < 69:
        third_party["max_lengths"] = {"CT_Intitule": int(intitule["length"])}
    if third_party:
        candidate["third_party"] = third_party
    result["candidate"] = candidate
    return result


def _needs_sign(types):
    for do_type, stat in types.items():
        if do_type in (7, 8) and stat["negatifs"] and stat["positifs"]:
            return True
    return False


def _load_target(target):
    """Résout un nom de profil ou un chemin YAML."""
    if target and os.path.isfile(target):
        data = load_profile_file(target)
        name = os.path.splitext(os.path.basename(target))[0]
        try:
            return name, resolve_profile(name)
        except Exception:  # noqa: BLE001
            return name, data
    return target, resolve_profile(target)


def check_profile(target=None, strict=False):
    """Valide un profil contre la base réelle.

    Retourne ``{"ok", "name", "chain", "database", "errors", "warnings"}``.
    ``strict`` convertit les avertissements en erreurs (mode CI).
    """
    name = target or describe()["name"]
    errors = []
    warnings = []
    result = {
        "ok": False,
        "name": name,
        "chain": [],
        "database": str(get_db_config().get("database") or ""),
        "errors": errors,
        "warnings": warnings,
        "detected": {},
        "error": "",
    }

    try:
        name, profile = _load_target(target) if target else (name, resolve_profile(name))
    except Exception as exc:  # noqa: BLE001
        result["error"] = "Profil invalide: {}".format(exc)
        return result

    result["name"] = name
    result["chain"] = list(profile.get("_chain") or [name])

    from app.integration.sage.connection import get_cursor

    try:
        with get_cursor() as cur:
            doc_table = _find_table(cur, "%DOCENTETE%")
            tp_table = _find_table(cur, "%COMPTET%")
            if not doc_table:
                result["error"] = "F_DOCENTETE introuvable"
                return result
            doc_cols = _columns(cur, doc_table)
            tp_cols = _columns(cur, tp_table) if tp_table else {}
            types = _type_stats(cur, doc_table)
    except Exception as exc:  # noqa: BLE001
        result["error"] = "Connexion Sage impossible: {}".format(exc)
        return result

    result["detected"] = {
        "documents": doc_table,
        "third_party": tp_table or "",
        "document_columns": len(doc_cols),
        "types": types,
    }

    documents = profile.get("documents") or {}
    fields = documents.get("fields") or {}
    for field in CORE_FIELDS:
        chain = ((fields.get(field) or {}).get("fallback") or [])
        if not chain:
            warnings.append("champ '{}' sans repli déclaré".format(field))
            continue
        chosen, _label = resolve_chain(chain, doc_cols)
        if not chosen:
            errors.append("champ '{}' : aucun repli applicable ({})".format(
                field, ", ".join(map(str, chain))))

    type_cfg = documents.get("types") or {}
    credit_types = list(type_cfg.get("avoir") or []) + list(
        type_cfg.get("retour") or [])
    sign_required = bool(type_cfg.get("credit_requires_negative"))
    for do_type in credit_types:
        stat = types.get(do_type)
        if not stat or not stat["total"]:
            continue
        if stat["positifs"] and not sign_required:
            warnings.append(
                "type {} déclaré avoir mais contient {} document(s) positif(s) "
                "sur {} : activer credit_requires_negative".format(
                    do_type, stat["positifs"], stat["total"]))
    covered = set(type_cfg.get("facture") or []) | set(credit_types)
    for do_type, stat in types.items():
        if do_type >= INVOICE_TYPE_MIN and do_type not in covered:
            warnings.append(
                "type {} présent ({} doc) mais non déclaré dans le profil"
                .format(do_type, stat["total"]))

    third_party = profile.get("third_party") or {}
    for column, value in (third_party.get("required_defaults") or {}).items():
        info = tp_cols.get(str(column).upper())
        if not info:
            errors.append("défaut '{}' : colonne absente de F_COMPTET".format(column))
            continue
        if info["nullable"]:
            warnings.append("défaut '{}' sur une colonne nullable (inutile)".format(column))
        values = [value] if not isinstance(value, dict) else list(value.values())
        length = info.get("length")
        for item in values:
            if length and len(str(item)) > int(length):
                errors.append("défaut '{}' = '{}' dépasse {} caractères".format(
                    column, item, length))
    for column, declared in (third_party.get("max_lengths") or {}).items():
        info = tp_cols.get(str(column).upper())
        if not info:
            warnings.append("longueur '{}' : colonne absente de F_COMPTET".format(column))
            continue
        actual = info.get("length")
        if actual and int(declared) > int(actual):
            warnings.append("longueur '{}' = {} alors que la base limite à {}".format(
                column, declared, actual))

    if strict:
        errors.extend(warnings)
        warnings = []
    result["ok"] = not errors
    return result


def overview():
    """État complet pour l'API `/api/config/profile` et la carte `/config`."""
    active = describe()
    return {
        "active": active,
        "profiles": list_profiles(),
        "check": check_profile(active["name"]),
        "inspect": inspect_database(active["name"]),
    }
