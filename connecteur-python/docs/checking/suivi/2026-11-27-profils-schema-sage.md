# Profils de schéma Sage — support multi-bases (BIJOU / FOMICO)

> **Statut global : en cours**
> Démarré le 2026-11-27.
> Objectif : remplacer les colonnes Sage codées en dur par des **profils YAML**
> versionnés, afin que le connecteur lise et écrive correctement sur plusieurs
> bases Sage de générations différentes.

## 1. Symptômes à l'origine

Après bascule du connecteur sur `STE FOMICO SARLU TEST` :

| Symptôme | Cause |
|---|---|
| `/billing` affiche 0 partout | `read_invoices_from_sage()` échoue : `Invalid column name 'DO_TotalTTC'` |
| 14 erreurs de push contact par cycle | `INSERT F_COMPTET` n'écrit pas `CG_NumPrinc` (NOT NULL chez FOMICO) |
| 464 « avoirs » positifs attendus après correction | `DO_Type = 7` = facture comptabilisée chez FOMICO, avoir chez BIJOU |
| Noms de tiers tronqués / erreurs potentielles | `CT_Intitule` : 69 chez BIJOU, 35 chez FOMICO |

Diagnostic complet : `docs/corrections/comparaison-schema-bijou-fomico.md`.

## 2. Décision

Introduire un **profil de schéma déclaratif** (YAML), et non un moteur de
templates SQL :

- pas de SQL brut dans les profils (uniquement des chaînes de repli) ;
- l'existence réelle des colonnes reste détectée via `INFORMATION_SCHEMA` ;
- un profil décrit uniquement : replis de champs, sémantique des types,
  défauts d'écriture, longueurs maximales ;
- profils versionnés dans le dépôt, validés en CI.

Choix validés avec l'utilisateur :

| Sujet | Choix |
|---|---|
| Format | **YAML** |
| Périmètre du premier lot | **Lecture + écriture** |
| Diagnostic | **CLI + carte en lecture seule sur `/config`** |

## 3. Architecture

```
connecteur-python/profiles/
  sage_core.yaml     # socle portable (comportement historique)
  bijou.yaml         # surcharges BIJOU
  fomico.yaml        # surcharges STE FOMICO SARLU TEST
```

Priorité de résolution :

```
sage_core.yaml
    ↓ extends (chaîne)
profiles/<client>.yaml
    ↓ surcharge
config.json  (db.sage_* — conservés, dépréciés)
    ↓
INFORMATION_SCHEMA  (vérité finale : colonne présente ou non)
```

Sélection : `db.profile` vaut `auto` (match sur `database`/`server`), un nom
de profil, ou est absent (repli sur `sage_core` = comportement actuel).

### Format

```yaml
name: fomico
extends: sage_core

match:
  database: "STE FOMICO SARLU TEST"

documents:
  types:
    facture: [6]
    avoir: [7]
    retour: [8]
    credit_requires_negative: true

  fields:
    montant_ttc:
      fallback: [DO_TotalTTC, "sum:DO_TotalHT,DO_Taxe1,DO_Taxe2,DO_Taxe3"]
    montant_tva:
      fallback: ["sub:DO_TotalTTC,DO_TotalHT", "sum:DO_Taxe1,DO_Taxe2,DO_Taxe3"]
    montant_restant:
      fallback: [DO_NetAPayer, "@montant_ttc"]

third_party:
  required_defaults:
    CG_NumPrinc:
      client: "411000"
      fournisseur: "401000"
  max_lengths:
    CT_Intitule: 35
```

Opérateurs de repli autorisés :

| Forme | Sens |
|---|---|
| `COLONNE` | utilise la colonne si elle existe |
| `sum:A,B,C` | somme de colonnes existantes |
| `sub:A,B` | `A - B` |
| `@champ` | référence à un autre champ déjà résolu |

## 4. Lots de travail

- [x] **Lot 0** — Documentation de suivi (ce fichier)
- [x] **Lot 1** — PyYAML + chargeur `profiles.py` + `sage_core.yaml`
- [x] **Lot 2** — `scripts/sage_profile.py --inspect` + profils `bijou` / `fomico`
- [x] **Lot 3** — Constructeur SELECT unique (lecture) + classification type/signe
- [x] **Lot 4** — Écriture : colonnes dynamiques, défauts, longueurs
- [x] **Lot 5** — `--check` + tests golden par profil
- [x] **Lot 6** — Carte « Profil Sage » sur `/config`
- [x] **Lot 7** — Vérification réelle (sync complète FOMICO)

## 5. Journal d'avancement

### 2026-11-27 — Lot 0

- Rédaction de ce document.
- Décisions figées : YAML, lecture + écriture, CLI + UI `/config`.
- Points d'attention relevés :
  - PyYAML n'est pas installé dans le venv ;
  - aucun spec PyInstaller dans le dépôt : l'empaquetage Windows devra inclure
    le module et le dossier `profiles/`.

### 2026-11-27 — Lot 1 : chargeur de profils

Fichiers :

- `profiles/sage_core.yaml` — socle (types 6/7/8, replis `DO_TotalTTC` →
  `HT + taxes`, `DO_NetAPayer` → TTC, `credit_requires_negative: false`) ;
- `profiles/bijou.yaml` — héritage pur (aucune surcharge) + `match.database` ;
- `profiles/fomico.yaml` — `credit_requires_negative: true`,
  `CG_NumPrinc` (411100 / 401000), `CT_Intitule: 35` ;
- `app/integration/sage/profiles.py` — lecture `yaml.safe_load`, validation
  stricte (clé inconnue = erreur), héritage `extends` avec détection de cycle,
  fusion récursive, cache par (profil, base, serveur), sélection `auto` par
  `match.database` ;
- `requirements.txt` — `pyyaml>=6.0`.

API du chargeur : `resolve_profile`, `get_active_profile`, `profile_types`,
`field_chain`, `required_defaults`, `max_lengths`, `describe`,
`list_profiles`, `refresh_profiles`.

### 2026-11-27 — Lot 2 : CLI et profils réels

- `app/integration/sage/profile_check.py` — introspection **lecture seule**
  (`INFORMATION_SCHEMA`, agrégats `F_DOCENTETE`/`F_COMPTET`), résolution des
  replis, contrôle d'un profil, génération d'un profil candidat ;
- `scripts/sage_profile.py` — `--list`, `--inspect [--out]`, `--check
  <nom|chemin>` et `--strict` ;
- profils générés/validés sur les deux bases :

| Base | TTC | TVA | Reste dû | Sémantique type 7 |
|---|---|---|---|---|
| BIJOU | `DO_TotalTTC` | `TTC - HT` | `DO_NetAPayer` | avoir |
| FOMICO | `HT + Taxe1+2+3` | `Taxe1+2+3` | TTC | 463 positifs / 1 négatif → type + signe |

`--check profiles/fomico.yaml --strict` → **aucune anomalie**.

### 2026-11-27 — Lot 3 : lecture adaptative

- `schema.resolve_doc_field(field)` traduit les chaînes YAML en SQL en
  vérifiant chaque colonne dans les métadonnées réelles
  (`COLONNE`, `sum:`, `sub:`, `@champ`) ;
- `schema.credit_type_case()` construit le `CASE` type/signe ;
- `schema.is_credit_document(doc_type, montant)` — équivalent Python pour le
  miroir SQLite ;
- `queries/invoices.py` : ventes et achats (requête principale **et** repli)
  utilisent ces deux helpers — plus de `DO_TotalTTC` codé en dur ;
- `writer.read_invoices_from_sage()` : `WHERE DO_Type IN (...)` vient du
  profil, TTC/reste dû adaptatifs, classification type/signe ;
- `sync/bidirectional._mirror_fields()` : ne reclasse plus tout `DO_Type=7`
  en avoir ; `writer.sync_sage_invoice_to_sqlite()` idem.

### 2026-11-27 — Lot 4 : écriture adaptative

- `write_contact_to_sage()` : `INSERT F_COMPTET` construit dynamiquement ;
  ajoute les colonnes de `third_party.required_defaults` seulement si elles
  existent dans `INFORMATION_SCHEMA` (FOMICO : `CG_NumPrinc`) ; longueurs
  pilotées par `third_party.max_lengths` (`CT_Intitule` 35) ;
- `write_invoice_to_sage()` : `INSERT F_DOCENTETE` n'écrit `DO_TotalTTC`,
  `DO_NetAPayer`, `DO_Statut`, `DO_Valide` que si présents ; détection du
  champ tiers via `_get_tiers_col()`.

### 2026-11-27 — Lot 5 : tests

- `tests/test_sage_profiles.py` (13 tests) : héritage, clés inconnues, cycle,
  replis BIJOU/FOMICO, `CASE` type/signe, classification Python, miroir,
  `INSERT F_COMPTET` avec/sans `CG_NumPrinc`, `INSERT F_DOCENTETE` sans
  colonnes absentes ;
- `tests/test_config_profile_api.py` (3 tests) : lecture de l'état sans Sage,
  refus d'un profil inconnu, persistance de la sélection ;
- `tests/test_smoke.py` : compteur de routes 102 → 104.

### 2026-11-27 — Lot 6 : carte `/config`

- `GET /api/config/profile` — état complet : profil actif, chaîne, sources,
  profils disponibles, diagnostic live (replis, colonnes absentes, types,
  erreurs/avertissements) ;
- `POST /api/config/profile` — écrit uniquement `db.profile` (`auto` ou nom
  versionné), puis vide le cache ;
- carte « Profil de schéma Sage » dans l'onglet Base de données : profil
  actif, base/tables détectées, replis réellement utilisés, badges
  d'erreur/avertissement, boutons **Appliquer** et **Revalider**.
- **Aucune édition YAML dans le navigateur** (les profils restent versionnés
  et validés en CI).

### 2026-11-27 — Lot 7 : vérification réelle FOMICO

Pull manuel **complet** (`force_all=True`, pull seul, sans push contact) :

```
Pull Sage: 486 nouvelles, 0 mises a jour
```

Après correction de la classification dans le miroir :

| Contrôle | Résultat |
|---|---|
| Factures importées | **486** |
| Ventes | **485** — CA TTC 2 854 276 316 FCFA |
| Avoirs | **1** — pièce `2402310`, −275 053 FCFA |
| `/billing` (`count_invoices`) | total 486, `ca_total` ≈ 2 854 551 369, impayés ≈ 2 854 276 316 |
| Certifications SFEC importées | 362 |
| `--check profiles/fomico.yaml --strict` | OK |

Anomalies constatées pendant la campagne, puis **corrigées** :

- `tests/perf/conftest.py` démarrait des patches globaux (`SfecClient`,
  `engine.is_online`) en fixture **de session** : les tests unitaires exécutés
  après `tests/perf` échouaient (18 échecs). Fixture passée en portée
  `package` : les mocks sont retirés dès la fin de `tests/perf` ;
- `tests/test_sfec_pending_config.py::test_defauts_reprise_sfec` lisait le
  `config.json` local (non versionné, `sfec.lookup_ttl_s: 7200`) : le test est
  désormais isolé par `monkeypatch` et vérifie réellement les défauts.

Limite acceptée (hors périmètre) :

- `invoice_lines` reste vide : le pull Sage alimente l'en-tête et le miroir
  fiscal, pas les lignes locales (comportement antérieur).

## 6. Vérification attendue

| Contrôle | Attendu | Résultat |
|---|---|---|
| `scripts/sage_profile.py --check profiles/fomico.yaml` | vert | **OK** |
| Sync complète FOMICO | 486 documents (485 ventes + 1 avoir) | **OK** |
| Avoir attendu | pièce `2402310`, -275 053 | **OK** |
| `/billing` | CA non nul | **OK** (≈ 2,85 Md FCFA) |
| `/config` | carte profil sans avertissement bloquant | **OK** |
| BIJOU | comportement inchangé (`DO_TotalTTC`) | **couvert par les tests** |

## 7. Suites possibles (hors périmètre validé)

1. **SFEC** : relever le plafond TTL au-delà de 3 600 s et persister le cache
   en SQLite (le `7200` de `config.json` est aujourd'hui ramené à 1 h, et le
   listing complet repart à chaque redémarrage).
2. **Lignes de facture** : importer `F_DOCLIGNE` dans `invoice_lines` pour que
   l'impression d'une facture Sage ne dépende pas d'un appel live.
3. **Empaquetage Windows** : ajouter `profiles/` (ou documenter le dossier à
   côté de l'exécutable) et `pyyaml` au build PyInstaller/installeur.

## 8. État final de la vérification

- `pytest tests` (perf inclus) : **vert**, 0 échec ;
- `pytest tests --ignore=tests/perf` : **vert** ;
- `ruff check` sur les fichiers ajoutés/modifiés : propre ; les avertissements
  restants de `app/web/routes/config.py` (imports historiques redondants) sont
  antérieurs à ce lot ;
- aucune écriture dans `STE FOMICO SARLU TEST` : la synchro est un pull
  (`force_all`), aucun contact ni document n'a été créé ;
- BIJOU : profil `bijou` inchangé (socle `DO_TotalTTC`), couvert par
  `tests/test_sage_profiles.py`.
