# Action « Contraintes SFEC » — diagnostic lisible en lecture seule

> **Statut global : implémenté**
> Démarré le 2026-12-01, branche `feat/diagnostic-contraintes-sfec`.
> Objectif : expliquer, pour une facture donnée, **quels champs SFEC sont
> valides et lesquels bloquent la certification**, sans appeler SFEC ni
> écrire dans Sage ou SQLite.

## 1. Décisions validées

| Sujet | Choix |
|---|---|
| Emplacement | Bouton **« Contraintes SFEC »** dans « Factures à surveiller » et dans `/invoices` |
| Contenu | Tableau des contrôles + **payload SFEC brut repliable** |
| Échec de relance | Ouverture **automatique** du diagnostic sur la facture concernée |
| Source de vérité | Réutilisation stricte de `validate_sfec_payload` + `check_sage_totals` |

Le rapport ne réimplémente aucune règle métier : il rejoue les deux
validateurs utilisés par la certification, puis rattache chaque message au
champ qui l'a produit.

## 2. Contrat de l'API

```
GET /api/sfec/constraints?numero=<numero>
```

- Authentification : session obligatoire (`_login_required`).
- Permission : `factures.voir` pour un `GET` (les autres routes
  `/api/sfec/*` restent sous `sfec.certifier`).
- Aucun appel HTTP SFEC, aucune écriture Sage ou SQLite.
- Résolution de la facture : cache Sage (source exacte de la certification),
  puis miroir SQLite en repli.
- Lignes : lues en direct dans Sage via `fetch_doc_lines` si absentes du
  miroir. Tiers : complété via `fetch_contact_by_code` si `CT_Intitule`
  n'est pas déjà connu.
- Codes de retour : `200` rapport, `400` numéro manquant, `404` facture
  introuvable, `500` diagnostic impossible.

Réponse (extrait) :

```json
{
  "numero": "2410302",
  "global_status": "ko",
  "summary": {"ok": 448, "ko": 1, "warn": 0, "na": 9},
  "error_count": 1,
  "errors": ["TTC Sage=... != TTC calcule=..."],
  "blocking": ["TTC Sage=... != TTC calcule=..."],
  "sections": [
    {
      "id": "sage",
      "label": "Controles Sage",
      "checks": [
        {
          "field": "montant_ttc",
          "label": "TTC Sage = TTC calcule",
          "status": "ko",
          "actual": "Sage=2220400.0 / calcule=2620210.6",
          "expected": "ecart <= tolerance",
          "message": "TTC Sage=... ",
          "group": null,
          "line": null
        }
      ]
    }
  ],
  "payload": {"...": "payload SFEC exact"},
  "warnings": [],
  "source": "sqlite",
  "lines_count": 32
}
```

## 3. Fonctionnement du rapport

1. `normalize_invoice()` uniformise les alias (`nom_tiers` → `tiers_nom`,
   `recipient_*` → `tiers_*`, etc.).
2. `sqlite_invoice_to_sfec()` reconstruit exactement le payload envoyé à
   SFEC, avec les lignes Sage et la ventilation fiscale existantes.
3. `validate_sfec_payload()` et `check_sage_totals()` produisent la liste
   **exacte** des erreurs.
4. Chaque message est rattaché à un champ par une expression régulière
   (`invoice`, `recipient`, `items[n].…`, `totals`, `sage`, `credit_note`).
   Un message non reconnu apparaît dans la section `other` : c'est le signal
   qu'une nouvelle règle doit être ajoutée au catalogue.
5. Les champs sont classés `ko`, `ok` ou `na`. L'interface montre d'abord
   les échecs ; les champs valides / non applicables sont repliés.

Vérification hors ligne sur les 486 factures du miroir : `blocking` est
identique aux validateurs pour 486/486, et aucun message ne tombe dans
`other`.

## 4. Interface

- `pending.html` : bouton « Contraintes SFEC » à côté de « Relancer ».
- `invoices.html` : colonne « Action » pour les ventes et avoirs.
- `app.js` : `sfecConstraints(numero)` construit la modale, affiche le
  résumé, les sections, les avertissements de lecture, le payload brut et
  un bouton « Copier le rapport ».
- Après un échec de « Relancer », la modale s'ouvre automatiquement sur la
  facture concernée (le toast d'erreur reste affiché).
- Styles : `.sfec-dialog`, `.sfec-table`, `.sfec-blockers`, etc. dans
  `app.css`.

## 5. Fichiers touchés

| Fichier | Rôle |
|---|---|
| `app/integration/sfec/constraints.py` | Catalogue des champs + `sfec_constraint_report()` |
| `app/web/routes/dashboard.py` | Endpoint `GET /api/sfec/constraints` + chargement lecture seule |
| `app/web/auth/security.py` | Permission `factures.voir` pour le diagnostic GET |
| `app/web/templates/dashboard/pending.html` | Bouton + auto-ouverture après échec de relance |
| `app/web/templates/dashboard/invoices.html` | Colonne « Action » |
| `app/web/static/js/app.js` | Modale et rendu du rapport |
| `app/web/static/css/app.css` | Styles de la modale |
| `tests/test_sfec_constraints.py` | Équivalence rapport ↔ validateurs, champs, API, boutons |

## 6. Tests

```bash
cd connecteur-python
.venv/bin/python -m pytest tests/test_sfec_constraints.py -q
.venv/bin/python -m pytest -q
```

Couverture des cas :

- le rapport reprend mot pour mot les messages des validateurs ;
- `recipient_name`, `items[n].unit_price` et les contrôles Sage sont
  identifiés avec leur numéro de ligne ;
- une facture conforme produit `global_status = "ok"` ;
- l'API répond `400` sans numéro, `404` sur facture inconnue, `200` sur une
  facture existante ;
- un profil `caissiere` (sans `sfec.certifier`) obtient `factures.voir` ;
- les pages `/pending` et `/invoices` exposent le bouton.

## 7. Limites et suites

- Le diagnostic explique les **124 `A_SURVEILLER`** mais ne les corrige pas.
  La remédiation reste un workstream séparé : nom de tiers, lignes à 0,
  remises de ligne, en-tête TVA à 0.
- Si Sage est indisponible, le rapport reste disponible mais signale
  « Lignes Sage introuvables » dans `warnings` ; le payload est alors
  reconstruit depuis l'en-tête.
- `BAYO.png`, `essai/result-for-request` et l'ancien
  `scripts/seed_sage_invoices.py` sont hors périmètre de cette action. Le
  script de seed a été retiré du dépôt (déplacé hors arborescence pour
  rester réversible).
