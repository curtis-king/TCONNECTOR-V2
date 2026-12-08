# SFEC — email et téléphone obligatoires pour un destinataire `business`

**Date :** 2026-12-04  
**Environnement vérifié :** `https://sandbox.api.sfec.gouv.cg`  
**Déclencheur :** échec de certification chez le client sur des factures dont le
destinataire est une entreprise (`business`) sans email ou sans téléphone.  
**Portée :** validation locale, diagnostic « Contraintes SFEC », tests,
documentation. Aucune écriture Sage/SQLite et aucune certification de facture
du client ; seuls des payloads de test ont été envoyés au sandbox pour
constater la règle.

## 1. Règle observée

Pour un destinataire `business`, SFEC exige désormais :

| Champ | Règle observée le 2026-12-04 | Code d'erreur |
|---|---|---|
| `recipient_name` | requis | `REQUIRED` |
| `recipient_niu` | requis, 16 ou 17 caractères | `REQUIRED` |
| `recipient_phone` | requis, non vide | `REQUIRED` |
| `recipient_email` | requis, format email valide | `REQUIRED` / `INVALID_FORMAT` |
| `recipient_rccm` | optionnel | — |
| `recipient_address` | optionnel en pratique | — |

Pour `government` et `foreign` : `recipient_name`, `recipient_phone` et
`recipient_email` restent requis ; le NIU reste facultatif.  
Pour `individual` : ni NIU, ni email, ni téléphone ne sont exigés.

> Le fichier `openapiV3.yaml` fourni le 2026-12-04 indique encore que
> `recipient_phone` / `recipient_email` ne sont requis que pour
> `government` / `foreign`. Le sandbox applique déjà la règle aux `business`.
> **La validation locale suit le comportement observé**, pas la documentation,
> pour éviter qu'une facture passe le diagnostic puis échoue au POST.

## 2. Preuve sandbox (reproductible)

Payload de référence : facture de vente, `recipient_type=business`,
`is_recipient_taxable=true`, une ligne à 18 %.

| Cas envoyé | Résultat HTTP | Message |
|---|---:|---|
| email `""` | `400` | `Recipient email is required for recipient type business` |
| email absent / `null` | `400` | même message |
| email valide, téléphone absent | `400` | `Recipient phone is required for recipient type business` |
| email `pas-un-mail` | `400` | `invalid email format: pas-un-mail` |
| email valide + téléphone valide | `201` | certification acceptée |
| NIU absent | `400` | `Recipient NIU is required for recipient type business` |
| `individual` sans email | `201` | accepté |
| `government` / `foreign` sans email ou téléphone | `400` | `REQUIRED` |
| `government` / `foreign` sans adresse | `201` | adresse non exigée |

Un email entouré d'espaces est refusé (`INVALID_FORMAT`) : le connecteur
normalise donc avec `strip()` avant l'envoi.

## 3. Correctif local

### 3.1 `app/integration/sfec/endpoints.py`

- ajout de `_EMAIL_RE` (format minimal `local@domaine.tld`) ;
- `validate_sfec_payload` exige `recipient_phone` et `recipient_email` pour
  `business`, `government` et `foreign` ;
- validation du format et de la longueur (250 caractères) de l'email ;
- `recipient_niu` requis uniquement pour `business` (16/17 caractères) ;
- `recipient_address` et `recipient_rccm` limités à 250 / 100 caractères,
  mais restent optionnels.

Le message produit reste stable et exploitable :

```text
recipient_phone requis pour recipient_type=business
recipient_email requis pour recipient_type=business
recipient_email invalide: 'pas-un-mail'
```

### 3.2 `app/integration/sfec/constraints.py`

Le diagnostic affiche désormais ces deux champs en `ko` **avant** tout POST :

| Champ | Statut attendu si absent | Message |
|---|---|---|
| `recipient_phone` | `ko` | `recipient_phone requis pour recipient_type=business` |
| `recipient_email` | `ko` | `recipient_email requis pour recipient_type=business` |

Les règles restent dérivées de `validate_sfec_payload` : le rapport ne
duplique pas la logique et continue de garantir `blocking == validateurs`.

### 3.3 Tests

- nouveau fichier `tests/test_sfec_business_contact.py` : absent, vide,
  invalide, sans domaine, trop long, sans téléphone, sans NIU, `individual`,
  `government`, `foreign`, limites adresse/RCCM ;
- `tests/test_sfec_constraints.py` : nouveau cas « business sans contact »
  qui vérifie les deux champs en `ko` et le statut global ;
- fixtures `business` existantes complétées avec un email/téléphone valides
  pour ne pas confondre le test du contact avec les tests de totaux.

Commande de vérification :

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check app tests
```

## 4. Impact sur les 124 factures `A_SURVEILLER`

Les 124 factures concernent **13 clients**, tous de type `business` dans le
miroir :

| Client | Factures |
|---|---:|
| `411SPIE` | 30 |
| `411TOTAL` | 28 |
| `411CIB` | 18 |
| `411IFO` | 17 |
| `411CONGOTER` | 15 |
| `411BUROTEC` | 6 |
| `411SAIPEM` | 2 |
| `411RAZEL` | 2 |
| `411AVERDA` | 2 |
| `411MG` | 1 |
| `411MULTITECH` | 1 |
| `411AS` | 1 |
| `411E2C` | 1 |

Le miroir SQLite a `tiers_email` et `tiers_telephone` vides sur ces factures.
La source de vérité est Sage `F_COMPTET` (`CT_EMail`, `CT_Telephone`,
`CT_NIU`, `CT_Intitule`). Le tunnel SQL Server n'était pas disponible pendant
la rédaction : la lecture live reste à faire sur la base du client.

**Aucune donnée ne doit être inventée.** Si un client n'a réellement pas
d'email, sa facture restera bloquée jusqu'à ce que le client fournisse une
adresse valide (ou que SFEC publie une règle différente).

Le dry-run local ne suffit pas à détecter ce blocage : `sqlite_invoice_to_sfec`
force `individual` quand le NIU est absent, alors que le chemin de
certification réel (`db_invoice_to_sfec`, cache Sage) conserve `business`
lorsque `CT_NIU` est renseigné. L'audit doit donc être fait sur les données
Sage du client, pas uniquement sur le miroir.

## 5. Procédure d'audit et de reprise

1. **Lecture seule** de `F_COMPTET` pour les 13 codes :
   `CT_Num`, `CT_Intitule`, `CT_NIU` / `CT_Identifiant`, `CT_EMail`,
   `CT_Telephone`.
   Le script `scripts/audit_contacts_sfec.py` fait ce travail et produit un
   CSV ; `--mirror-only` limite l'audit au miroir SQLite quand Sage est
   indisponible :

   ```bash
   .venv/bin/python scripts/audit_contacts_sfec.py \
     --statut A_SURVEILLER --out /tmp/contacts_124.csv
   ```
2. Produire un CSV `client → email présent ? → téléphone présent ? →
   factures concernées`.
3. Faire compléter par le client les emails/téléphones manquants dans Sage.
   Toute écriture dans `F_COMPTET` exige une sauvegarde préalable et une
   validation explicite.
4. Resynchroniser le cache Sage, puis relancer
   `scripts/dry_run_ancrage_comptable.py --statut A_SURVEILLER`.
5. Avant chaque lot de certification, ouvrir « Contraintes SFEC » et vérifier
   que `recipient_email` et `recipient_phone` sont en `ok`.
6. Certifier en sandbox par petits lots, puis en production.

## 6. Rollback et sécurité

- Correctif **code uniquement** : aucun schéma, aucune migration, aucune
  écriture de données.
- En cas de problème, revenir au commit précédent : le comportement SFEC
  redevient l'ancien (échec tardif au POST), sans perte de données.
- La clé API sandbox n'est pas écrite dans le dépôt ; elle doit rester dans
  l'environnement ou la configuration locale.
- Le bouton « Contraintes SFEC » reste en lecture seule : aucun appel SFEC,
  aucune écriture Sage/SQLite.

## 7. Points de vigilance

- **Veille SFEC** : la règle a changé sans annonce. Ajouter un canary sandbox
  qui poste une facture `business` sans email et vérifie le `400` attendu
  permettrait de détecter la prochaine rupture de contrat.
- **OpenAPI** : `openapiV3.yaml` n'est pas encore aligné sur le comportement
  `business`. Ne pas s'y fier seul pour les champs conditionnels.
- **Adresse** : l'OpenAPI la dit requise pour `government`/`foreign`, le
  sandbox l'accepte vide. Le connecteur ne la bloque donc pas.
- **NIU absent** : le connecteur envoie `individual` (règle existante). Ce
  n'est pas modifié ici ; à revoir si le client veut que tout tiers identifié
  comme entreprise reste `business` même sans NIU.

## 8. Références

- `app/integration/sfec/endpoints.py`
- `app/integration/sfec/constraints.py`
- `tests/test_sfec_business_contact.py`
- `tests/test_sfec_constraints.py`
- `scripts/audit_contacts_sfec.py`
- `docs/checking/rapport-api-sfec-sandbox-2026-10-28.md`
- `docs/checking/suivi/2026-12-02-solution-remediation-124-a-surveiller.md`
- `openapiV3.yaml` (OpenAPI fourni le 2026-12-04)
