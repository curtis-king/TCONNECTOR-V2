"""Profils de schéma Sage (YAML) : chargement, fusion et validation.

Un profil décrit **ce qui varie d'une installation Sage 100 à l'autre** sans
contenir de SQL libre :

- chaînes de repli pour les champs calculés (`montant_ttc`, `montant_tva`,
  `montant_restant`) ;
- sémantique des types de pièces (`facture`, `avoir`, `retour`) et règle
  « un avoir est-il obligatoirement négatif ? » ;
- défauts d'écriture pour les colonnes obligatoires (`CG_NumPrinc`) ;
- longueurs maximales de repli quand la métadonnée SQL est absente.

L'existence réelle des colonnes reste détectée via `INFORMATION_SCHEMA`
(`app/integration/sage/schema.py`) : le profil ne remplace jamais la base,
il l'explique.

Priorité de résolution ::

    sage_core.yaml  →  extends  →  <profil>.yaml  →  config.json  →  SQL

Documentation : `docs/checking/suivi/2026-11-27-profils-schema-sage.md`.
"""
from __future__ import annotations

import copy
import logging
import os

import yaml

from app.core.paths import base_dir, bundle_dir

logger = logging.getLogger("t-connector.sage.profile")

CORE_PROFILE = "sage_core"
PROFILE_DIRNAME = "profiles"

_ALLOWED_TOP = {"name", "description", "extends", "match", "documents", "third_party"}
_ALLOWED_MATCH = {"database", "server"}
_ALLOWED_DOCUMENTS = {"types", "fields"}
_ALLOWED_TYPES = {"facture", "avoir", "retour", "credit_requires_negative"}
_ALLOWED_FIELD = {"fallback", "default"}
_ALLOWED_THIRD_PARTY = {"required_defaults", "max_lengths"}

_FALLBACK_PREFIXES = ("sum:", "sub:", "@")


class ProfileError(ValueError):
    """Profil invalide (clé inconnue, cycle d'héritage, type incorrect)."""


# Cache des profils résolus, indexé par (nom, base, serveur).
_CACHE: dict[tuple[str, str, str], dict] = {}


def profile_dirs():
    """Répertoires de recherche, dans l'ordre de priorité.

    En mode figé (PyInstaller), le dossier à côté de l'exécutable est prioritaire
    pour qu'un client puisse ajouter un profil sans reconstruire le binaire.
    """
    dirs = [os.path.join(base_dir(), PROFILE_DIRNAME)]
    bundled = bundle_dir()
    if bundled:
        candidate = os.path.join(bundled, PROFILE_DIRNAME)
        if candidate not in dirs:
            dirs.append(candidate)
    return dirs


def _find_file(name):
    if not name:
        return None
    for directory in profile_dirs():
        for ext in (".yaml", ".yml"):
            path = os.path.join(directory, name + ext)
            if os.path.isfile(path):
                return path
    return None


def _read_raw(name):
    path = _find_file(name)
    if not path:
        raise ProfileError(
            "Profil '{}' introuvable (dossiers: {})".format(
                name, ", ".join(profile_dirs()))
        )
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise ProfileError("YAML invalide dans {}: {}".format(path, exc))
    except OSError as exc:
        raise ProfileError("Lecture impossible de {}: {}".format(path, exc))
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ProfileError("{} doit contenir un objet YAML".format(path))
    _validate(data, path)
    return data, path


def _check_unknown(value, allowed, where):
    if not isinstance(value, dict):
        raise ProfileError("{} doit être un objet".format(where))
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        raise ProfileError("{} : clés inconnues {}".format(where, unknown))


def _validate(data, source):
    _check_unknown(data, _ALLOWED_TOP, source)

    for key in ("name", "description", "extends"):
        if key in data and not isinstance(data[key], str):
            raise ProfileError("{}.{} doit être une chaîne".format(source, key))

    if "match" in data:
        _check_unknown(data["match"], _ALLOWED_MATCH, source + ".match")
        for key, value in data["match"].items():
            if not isinstance(value, str):
                raise ProfileError(
                    "{}.match.{} doit être une chaîne".format(source, key))

    documents = data.get("documents")
    if documents is not None:
        _check_unknown(documents, _ALLOWED_DOCUMENTS, source + ".documents")

        types = documents.get("types")
        if types is not None:
            _check_unknown(types, _ALLOWED_TYPES, source + ".documents.types")
            for key in ("facture", "avoir", "retour"):
                if key not in types:
                    continue
                value = types[key]
                if not isinstance(value, list) or not all(
                        isinstance(item, int) for item in value):
                    raise ProfileError(
                        "{}.documents.types.{} doit être une liste d'entiers"
                        .format(source, key))
            if "credit_requires_negative" in types and not isinstance(
                    types["credit_requires_negative"], bool):
                raise ProfileError(
                    "{}.documents.types.credit_requires_negative doit être "
                    "un booléen".format(source))

        fields = documents.get("fields")
        if fields is not None:
            if not isinstance(fields, dict):
                raise ProfileError(source + ".documents.fields doit être un objet")
            for field_name, node in fields.items():
                where = "{}.documents.fields.{}".format(source, field_name)
                _check_unknown(node, _ALLOWED_FIELD, where)
                chain = node.get("fallback")
                if chain is not None:
                    if not isinstance(chain, list) or not all(
                            isinstance(item, str) for item in chain):
                        raise ProfileError(
                            where + ".fallback doit être une liste de chaînes")
                    for item in chain:
                        _validate_fallback_item(item, where)

    third_party = data.get("third_party")
    if third_party is not None:
        _check_unknown(
            third_party, _ALLOWED_THIRD_PARTY, source + ".third_party")
        defaults = third_party.get("required_defaults")
        if defaults is not None:
            if not isinstance(defaults, dict):
                raise ProfileError(
                    source + ".third_party.required_defaults doit être un objet")
            for column, value in defaults.items():
                if not isinstance(value, (str, dict)):
                    raise ProfileError(
                        "{}.third_party.required_defaults.{} doit être une "
                        "chaîne ou un objet".format(source, column))
        lengths = third_party.get("max_lengths")
        if lengths is not None:
            if not isinstance(lengths, dict):
                raise ProfileError(
                    source + ".third_party.max_lengths doit être un objet")
            for column, value in lengths.items():
                if not isinstance(value, int) or value <= 0:
                    raise ProfileError(
                        "{}.third_party.max_lengths.{} doit être un entier "
                        "positif".format(source, column))


def _validate_fallback_item(item, where):
    item = item.strip()
    if not item:
        raise ProfileError(where + " : repli vide")
    if item.startswith("sum:") or item.startswith("sub:"):
        parts = [part.strip() for part in item.split(":", 1)[1].split(",")]
        if not parts or not all(parts):
            raise ProfileError(where + " : opérateur sans colonne")
        if item.startswith("sub:") and len(parts) != 2:
            raise ProfileError(where + " : sub attend exactement deux colonnes")
    elif item.startswith("@"):
        if len(item) < 2:
            raise ProfileError(where + " : référence @champ vide")


def _merge(base, override):
    """Fusion récursive : les dictionnaires se complètent, le reste remplace."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def resolve_profile(name):
    """Charge un profil et toute sa chaîne `extends` (socle inclus)."""
    if not name:
        name = CORE_PROFILE

    chain = []
    seen = set()
    current = name
    sources = {}
    while current:
        if current in seen:
            raise ProfileError(
                "Héritage circulaire détecté: {}".format(
                    " -> ".join(list(seen) + [current])))
        seen.add(current)
        data, path = _read_raw(current)
        chain.append((current, data))
        sources[current] = path
        current = data.get("extends")

    if CORE_PROFILE not in seen:
        data, path = _read_raw(CORE_PROFILE)
        chain.insert(0, (CORE_PROFILE, data))
        sources[CORE_PROFILE] = path

    merged = {}
    for _, data in reversed(chain):
        merged = _merge(merged, data)

    merged["name"] = name
    merged["_chain"] = [item[0] for item in chain]
    merged["_source"] = sources.get(name, "")
    merged["_sources"] = sources
    return merged


def load_profile_file(path):
    """Charge et valide un fichier de profil explicite (CLI `--check`)."""
    if not path or not os.path.isfile(path):
        raise ProfileError("Fichier de profil introuvable: {}".format(path))
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise ProfileError("YAML invalide dans {}: {}".format(path, exc))
    except OSError as exc:
        raise ProfileError("Lecture impossible de {}: {}".format(path, exc))
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ProfileError("{} doit contenir un objet YAML".format(path))
    _validate(data, path)
    return data


def list_profiles():
    """Noms de profils disponibles, `sage_core` en tête."""
    names = set()
    for directory in profile_dirs():
        if not os.path.isdir(directory):
            continue
        for entry in os.listdir(directory):
            stem, ext = os.path.splitext(entry)
            if ext.lower() in (".yaml", ".yml") and not entry.startswith("."):
                names.add(stem)
    ordered = sorted(names)
    if CORE_PROFILE in ordered:
        ordered.remove(CORE_PROFILE)
        ordered.insert(0, CORE_PROFILE)
    return ordered


def _match_profile(db_config):
    database = str(db_config.get("database") or "").strip().lower()
    server = str((db_config.get("server") or "") + ":" +
                 str(db_config.get("port") or "")).strip().lower()
    for name in list_profiles():
        if name == CORE_PROFILE:
            continue
        try:
            data, _ = _read_raw(name)
        except ProfileError as exc:
            logger.warning("Profil %s ignoré: %s", name, exc)
            continue
        match = data.get("match") or {}
        expected_db = str(match.get("database") or "").strip().lower()
        expected_server = str(match.get("server") or "").strip().lower()
        if expected_db and expected_db != database:
            continue
        if expected_server and expected_server not in server:
            continue
        if expected_db or expected_server:
            return name
    return None


def get_active_profile(force=False):
    """Profil effectif pour la base configurée (cache court)."""
    from app.config.manager import get_config

    db_config = (get_config().get("db") or {})
    requested = str(db_config.get("profile") or "auto").strip()
    name = requested
    if requested in ("", "auto"):
        name = _match_profile(db_config) or CORE_PROFILE
    key = (name, str(db_config.get("database") or ""),
           str(db_config.get("server") or ""))
    if not force and key in _CACHE:
        return _CACHE[key]
    try:
        profile = resolve_profile(name)
    except ProfileError as exc:
        logger.error("Profil Sage '%s' invalide: %s — repli sur %s",
                     name, exc, CORE_PROFILE)
        profile = resolve_profile(CORE_PROFILE)
    _CACHE[key] = profile
    return profile


def refresh_profiles():
    """Vide le cache (après modification de config.json ou d'un fichier YAML)."""
    _CACHE.clear()


def _as_profile(profile):
    """Accepte un dict de profil, un nom de profil ou None (profil actif)."""
    if isinstance(profile, str):
        return resolve_profile(profile)
    return profile or get_active_profile()


def profile_types(profile=None):
    """Types de pièces déclarés par le profil."""
    data = _as_profile(profile)
    types = ((data.get("documents") or {}).get("types") or {})
    return {
        "facture": list(types.get("facture") or []),
        "avoir": list(types.get("avoir") or []),
        "retour": list(types.get("retour") or []),
        "credit_requires_negative": bool(
            types.get("credit_requires_negative", False)),
    }


def field_chain(field, profile=None):
    """Chaîne de repli déclarée pour un champ calculé."""
    data = _as_profile(profile)
    node = (((data.get("documents") or {}).get("fields") or {}).get(field) or {})
    return list(node.get("fallback") or [])


def required_defaults(profile=None):
    """Défauts d'écriture de `F_COMPTET` (colonne -> valeur ou rôle -> valeur)."""
    data = _as_profile(profile)
    return dict(((data.get("third_party") or {}).get("required_defaults") or {}))


def max_lengths(profile=None):
    """Longueurs de repli déclarées pour `F_COMPTET`."""
    data = _as_profile(profile)
    return dict(((data.get("third_party") or {}).get("max_lengths") or {}))


def _display_path(path):
    """Chemin de profil lisible (relatif a `profiles/` quand c'est possible)."""
    if not path:
        return ""
    for directory in profile_dirs():
        try:
            rel = os.path.relpath(path, directory)
        except ValueError:
            continue
        if not rel.startswith(".." + os.sep) and rel != "..":
            return "{}/{}".format(PROFILE_DIRNAME, rel.replace(os.sep, "/"))
    return path


def describe(profile=None):
    """Résumé sérialisable pour le diagnostic (/config et CLI)."""
    data = _as_profile(profile)
    try:
        from app.config.manager import get_config
        requested = str(((get_config().get("db") or {}).get("profile")
                         or "auto")).strip()
    except Exception:  # noqa: BLE001
        requested = "auto"
    return {
        "name": data.get("name", CORE_PROFILE),
        "requested": requested or "auto",
        "chain": list(data.get("_chain") or []),
        "source": _display_path(data.get("_source", "")),
        "sources": {key: _display_path(value) for key, value
                    in (data.get("_sources") or {}).items()},
        "match": dict(data.get("match") or {}),
        "types": profile_types(data),
        "fields": {
            field: field_chain(field, data)
            for field in ("montant_ttc", "montant_tva", "montant_restant")
        },
        "required_defaults": required_defaults(data),
        "max_lengths": max_lengths(data),
    }
