#!/usr/bin/env python3
"""Inspection et validation des profils de schéma Sage.

Le connecteur décrit les écarts entre bases Sage dans `profiles/*.yaml`
(replis de colonnes, sémantique des types, colonnes obligatoires, longueurs).
Ce script fournit les deux outils qui rendent ces profils exploitables :

  --list
      Liste les profils disponibles et celui qui serait actif.

  --inspect
      Introspecte la base Sage configurée (LECTURE SEULE), compare au socle
      `sage_core` et affiche un rapport. Avec --out, écrit un squelette de
      profil YAML à relire et versionner.

  --check <profil>
      Valide un profil contre la base réelle : colonnes référencées,
      défauts obligatoires, longueurs et sémantique des types (un type
      « avoir » majoritairement positif est probablement une facture).
      Sortie 0 si aucun bloquant, 1 sinon. `--strict` transforme les
      avertissements en erreurs (utile en CI).

Le script ne modifie jamais Sage : aucune écriture, aucune migration SFEC.

Usage (depuis connecteur-python, avec le venv) :
    python scripts/sage_profile.py --list
    python scripts/sage_profile.py --inspect
    python scripts/sage_profile.py --inspect --out /tmp/fomico-candidat.yaml
    python scripts/sage_profile.py --check profiles/fomico.yaml
    python scripts/sage_profile.py --check fomico --strict
"""
from __future__ import annotations

import argparse
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import logging  # noqa: E402

import yaml  # noqa: E402

from app.integration.sage.profile_check import (  # noqa: E402
    check_profile, inspect_database,
)
from app.integration.sage.profiles import describe, list_profiles  # noqa: E402

logger = logging.getLogger("t-connector.sage.profile")


def _dump(obj):
    return yaml.safe_dump(obj, allow_unicode=True, sort_keys=False,
                          default_flow_style=False, width=88)


def inspect(out_path=None):
    """Rapporte les écarts de la base courante et génère un profil candidat."""
    data = inspect_database()
    if data["error"]:
        print("ERREUR : {}".format(data["error"]), file=sys.stderr)
        return 2

    print("Base inspectée : {}".format(data["database"]))
    print("Profil actif   : {}".format(data["active_profile"]))
    print()
    print("Tables : {} / {}".format(
        data["tables"]["documents"],
        data["tables"]["third_party"] or "(pas de F_COMPTET)"))
    print("Colonnes F_DOCENTETE : {}".format(
        data["columns"]["documents"]))
    print()

    print("Champs calculés (socle -> résolution réelle) :")
    for field, info in data["fields"].items():
        status = "OK " if info["ok"] else "!! "
        print("  {}{:<16} {}".format(status, field, info["label"]))
    print()

    print("Types de documents de vente :")
    for do_type, stat in sorted(data["types"].items()):
        flag = ""
        if stat["negatifs"] and stat["positifs"]:
            flag = "  <- mixte : type + signe requis"
        print("  type {:<3} {:>5} doc(s), {} positif(s), {} négatif(s){}"
              .format(do_type, stat["total"], stat["positifs"],
                      stat["negatifs"], flag))
    print()

    if data["missing_columns"]:
        print("Colonnes absentes : {}".format(
            ", ".join(data["missing_columns"])))
    if data["candidate"].get("third_party", {}).get("required_defaults"):
        print("F_COMPTET.CG_NumPrinc est NOT NULL (défauts requis).")
    print()

    text = _dump(data["candidate"])
    if out_path:
        with open(out_path, "w", encoding="utf-8") as handle:
            handle.write(text)
        print("Profil candidat écrit : {}".format(out_path))
    else:
        print("Profil candidat (relire avant de versionner) :")
        print(text)
    return 0


def check(target, strict=False):
    """Valide un profil contre la base réelle. Retourne un code de sortie."""
    data = check_profile(target, strict=strict)
    if data["error"]:
        print("ERREUR : {}".format(data["error"]), file=sys.stderr)
        return 2

    print("Profil : {} (chaîne: {})".format(
        data["name"], " -> ".join(data["chain"])))
    print("Base   : {}".format(data["database"]))
    for item in data["errors"]:
        print("  ERREUR   {}".format(item))
    for item in data["warnings"]:
        print("  AVERTISSEMENT {}".format(item))
    if not data["errors"] and not data["warnings"]:
        print("  OK : aucune anomalie détectée.")
    return 0 if data["ok"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Inspecte et valide les profils de schéma Sage.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true",
                       help="liste les profils disponibles")
    group.add_argument("--inspect", action="store_true",
                       help="introspecte la base (lecture seule)")
    group.add_argument("--check", metavar="PROFIL",
                       help="valide un profil (nom ou chemin YAML)")
    parser.add_argument("--out", metavar="FICHIER",
                        help="avec --inspect : écrit le profil candidat")
    parser.add_argument("--strict", action="store_true",
                        help="avec --check : avertissements = erreurs")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")

    if args.list:
        active = describe()["name"]
        for name in list_profiles():
            print("{}{}".format(name, "  (actif)" if name == active else ""))
        return 0
    if args.inspect:
        return inspect(args.out)
    return check(args.check, strict=args.strict)


if __name__ == "__main__":
    sys.exit(main())
