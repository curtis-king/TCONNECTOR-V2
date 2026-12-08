# Vérification du diagnostic « 124 `A_SURVEILLER` »

Date : 2026-12-01 · Document vérifié :
`docs/checking/suivi/2026-12-01-remediation-124-a-surveiller.md`
Base utilisée : Sage de test `STE FOMICO SARLU TEST` (SQL Server 2022, 127.0.0.1:1444), connexion
fournie par l'utilisateur. **Lecture seule** : uniquement des `SELECT` sur Sage et le miroir SQLite
ouvert en `mode=ro`. Aucune écriture, aucun appel SFEC.

## Résultat : le diagnostic est confirmé

| Affirmation du diagnostic | Vérification | Résultat |
|---|---|---|
| 124 factures `A_SURVEILLER` | miroir SQLite : `sfec_statut = 'A_SURVEILLER'` | **124** ✔ |
| `tiers_nom` vide pour les 486 factures | miroir : 486 factures, 486 sans nom | **486 / 486** ✔ |
| Facture 230636 : HT 1 218 368, lignes à 9 % `CAD1` (1 207 500), ligne `CAD` 10 868 à 0 % | `F_DOCENTETE` / `F_DOCLIGNE` | **identique** ✔ |
| Comptabilité 230636 : 411 D 1 218 368 = 706160 C 1 207 500 + 70627 C 10 868, ni 443 ni 446 | `F_ECRITUREC` | **identique** ✔ |
| En-tête `DO_Taxe1..3 = 0` | `F_DOCENTETE` | ✔ (0 sur 230636) |
| Régression de casse `expr_col.upper() in ct_cols` | `app/integration/sage/writer.py:365-370` + `INFORMATION_SCHEMA` | **confirmée** (voir ci-dessous) |
| Classification A 64 / B 30 / C 21 / D 7 / E 2 | recalcul sur les 124 depuis la comptabilité (411 D, 70x C, 443 C, 446 C, tolérance 1 FCFA) | **64 / 30 / 21 / 7 / 2** ✔ |
| Pièces du groupe D et du groupe E | idem | **mêmes numéros** ✔ |

### Bug de casse (cause racine n° 5)
`ct_cols` est lu depuis `INFORMATION_SCHEMA` et contient `CT_Intitule` (casse mixte). `_ct()` teste
`expr_col.upper() in ct_cols`, soit `'CT_INTITULE' in {'CT_Intitule', …}` : toujours faux, donc
la fonction renvoie la valeur de repli `''`. Les noms de tiers ne sont jamais lus. Le correctif
proposé (étape 1 du plan, normaliser `ct_cols` en majuscules) est le bon. **Non appliqué.**

## Écarts et points nouveaux

1. **380 `CERTIFIE` ou 362 ?** Le diagnostic (§8.6 point 6, étape 8) parle de 380 `CERTIFIE` ;
   le miroir en contient **362** (486 − 124). À réconcilier avant l'audit (peut-être 18 factures
   présentes côté SFEC et absentes du miroir, ou un autre périmètre).
2. **Groupe A (« exonéré » selon la comptabilité) : 21 factures sur 64 ont des lignes Sage dont le
   `DL_MontantTTC` n'égale ni le HT ni le TTC comptable.** Ratio TTC lignes / HT lignes :
   **1,189 pour 6 factures** (= TVA 18 % + centime 0,9 %, exactement le profil d'une facture
   taxable), environ 1,09 (9 %) pour une dizaine d'autres, quelques cas isolés. Le diagnostic
   compte 19 factures `TX18`/`CAD1` dont la taxe de ligne n'est pas comptabilisée ; ce contrôle
   en trouve 21 avec un TTC de ligne différent du HT.
   Conséquence : faire de la comptabilité la source de vérité (décision 8.6 n° 1) revient à
   certifier **exonérées** des factures dont les lignes Sage affichent une taxe. Pour ces cas,
   l'arbitrage comptable (taxable ou exonérée ?) doit précéder la certification, pas seulement pour
   les 3 factures à 9 %. Exemples : `100230116` (HT 1 054 544, TTC lignes 1 253 853, TTC compta
   1 054 544), `100230119`, `100230970`.
3. L'en-tête Sage n'a pas de colonne TTC (`F_DOCENTETE` ne porte que `DO_TotalHT`) : la source
   « lignes » est donc `DL_MontantTTC`, pas l'en-tête.

## Ce qui n'a pas été fait
- Au moment de cette vérification, aucune étape du plan (§8.5) n'était appliquée, le plan étant « à valider » (l'étape 1 a été faite ensuite : voir la dernière section).
- Les groupes A/B/C n'ont pas été comparés au payload SFEC réellement construit (dry-run, étape 5).
- La définition « 411 débit » compte toute écriture portant la pièce en `EC_Piece` ou `EC_RefPiece`;
  les règlements (411 crédit / 521) sont exclus par construction, mais un avoir lettré sur la même
  pièce pourrait fausser un cas isolé (non observé : les 124 sont cohérents).

---

## Étape 1 du plan réalisée : bug de casse `CT_Intitule` corrigé

Demande : « Vas y » (étape 1 de §8.5 du diagnostic, qui ne dépend d'aucun arbitrage comptable).

### Correction
`app/integration/sage/writer.py` (`read_invoices_from_sage`) : `ct_cols` est désormais construit en
majuscules (`str(row[0]).upper()`), et le test de la jointure vérifie `"CT_NUM"`. `_ct()` comparait
déjà `expr_col.upper()`, ce qui ne pouvait jamais correspondre à un nom en casse mixte.
Le SQL généré garde les noms d'origine (`c.CT_Intitule`) ; SQL Server est insensible à la casse.

### Tests (`tests/test_sage_tiers_columns.py`, 4 tests)
- écrits **avant** le correctif : 3 sur 4 échouaient (nom, colonnes adresse/téléphone/e-mail/ville/pays) ;
- après : la suite complète passe (542 réussis, 1 ignoré) ;
- cas couverts : casse mixte, colonnes présentes, colonne absente (repli `''`), table tiers absente
  (pas de jointure).

### Contrôle sur la base de test (lecture seule)
`read_invoices_from_sage(force_all=True)` sur `STE FOMICO SARLU TEST` :

| | avant | après |
|---|---:|---:|
| factures lues | 486 | 486 |
| sans `tiers_nom` | 486 | **0** |

Exemples : `100260741` MORPHEUS GROUPE, `100211214` IFO INTERHOLCO, `10` MB CONSULTING.

### Ce qui n'est pas fait
- **Le miroir SQLite n'a pas été modifié** : il contient toujours 486 noms vides. Les noms y arriveront
  à la prochaine synchronisation Sage ; je ne l'ai pas lancée (elle écrit dans SQLite et peut
  déclencher des appels SFEC).
- À vérifier après cette synchronisation : le motif `recipient_name requis` doit disparaître des
  124 factures ; les 4 factures « nom seul » (§4.1) doivent alors passer sans autre correction.
- Étapes 2 à 8 du plan (lecteur comptable, payload ancré sur la comptabilité, lignes à 0, dry-run,
  backfill, certification par lots, audit) : non commencées, en attente de validation et des
  arbitrages comptables (§8.6).

---

## Étape 2 du plan réalisée : lecteur comptable en lecture seule

Demande : « continue » (étape 2 de §8.5 : lecteur comptable + tests unitaires).

### Livré
| Fichier | Rôle |
|---|---|
| `app/integration/sage/accounting.py` (nouveau) | `read_accounting(pieces)` → `{pièce: AccountingSummary}` (TTC = 411 débit, HT = 70x crédit, TVA = 443 crédit, centime = 446 crédit, payé = 411 crédit) ; `classify()` → groupes A à E ; `amount_due` = TTC − payé. Un seul `SELECT` paramétré par lot de 500 pièces (limite SQL Server de 2100 paramètres), table passée par `quote_ident`. |
| `tests/test_sage_accounting.py` (nouveau, 9 tests) | comptabilité réelle de 230636 (groupe A), groupes B, C, D, E, tolérance de 1 FCFA, règlement via `EC_RefPiece` (payé / reste dû), dédoublonnage et lots, requête en lecture seule et paramétrée. |
| `scripts/rapport_comptable_factures.py` (nouveau) | rapport par groupe sur le miroir (ouvert en `mode=ro`) ; options `--statut`, `--tous`, `--out` (CSV UTF-8 avec BOM). |

Règle de rattachement : une écriture compte pour une pièce si `EC_Piece` **ou** `EC_RefPiece` la désigne
(même règle que la vérification précédente). Le nom de la table des écritures (`F_ECRITUREC`) est
standard Sage 100 ; il n'est pas dans le profil de schéma.

### Contrôle sur la base de test (lecture seule)
`rapport_comptable_factures.py` sur les 124 `A_SURVEILLER` : **A 64, B 30, C 21, D 7, E 2**, mêmes pièces
pour D (`100260740, 2310316, 231211, 240547, 2502401A, 2507359, 2508333`) et E (`100231124, 220904`).
Le module donne donc le même résultat que l'analyse faite à la main avec `sqlcmd`.

### Aperçu pour l'étape 8 (non interprété)
Même rapport sur les 362 `CERTIFIE` du miroir : A 131, B 76, C 131, D 18, E 6.
Ces chiffres classent la **comptabilité**, pas le payload SFEC envoyé. Ils ne disent pas encore
combien de factures certifiées ont un TTC faux : il faudra pour cela comparer, facture par facture, le
TTC certifié (SFEC) au TTC comptable (étape 8). Les groupes D (18) et E (6) sont les premiers à examiner.

### Pas fait
- **Rien n'utilise encore le lecteur** : le payload SFEC et la certification sont inchangés (étape 3).
- Étape 3 (ancrer le payload sur la comptabilité, derrière un drapeau) : dépend de la décision
  §8.6 n° 1 (comptabilité = source de vérité), recommandée « oui » mais non validée, et de
  l'arbitrage sur les 21 factures du groupe A dont les lignes montrent une taxe.
- Suite de la suite : la suite complète de tests passe (voir plus haut).

---

## Décision 8.6 n° 1 validée, étape 3 réalisée : ancrage comptable derrière un drapeau

**Décision (utilisateur, 2026-12-01)** : la comptabilité Sage (`411` / `70x` / `443` / `446`) est la source
de vérité du payload SFEC. Les autres décisions de §8.6 (2 à 6) restent ouvertes.

### Livré
| Fichier | Changement |
|---|---|
| `app/domain/accounting_anchor.py` (nouveau) | `anchor(invoice)` : reconstruit une facture de **vente d'origine Sage** à partir de la comptabilité (copie, l'original n'est jamais modifié, idempotent) ; `blockers(invoice)` : motifs d'arbitrage. |
| `app/integration/sfec/endpoints.py` | `db_invoice_to_sfec` applique l'ancrage ; `check_sage_totals` renvoie les blocages d'arbitrage puis compare au TTC comptable. Ces deux fonctions sont déjà utilisées par les 3 chemins de certification et par le diagnostic « Contraintes SFEC » : aucun autre appelant à modifier. `sqlite_invoice_to_sfec` transmet l'origine Sage par une clé dédiée `accounting_origin`. |
| `app/domain/taxes.py` | `compute_tax_breakdown(..., forced_centime=None, forced_vat=None)` : centime et TVA imposés quand l'ancrage les fournit. Sans ces paramètres, comportement inchangé. |
| `tests/test_accounting_anchor.py` (nouveau, 15 tests) | drapeau éteint, hors périmètre (avoirs, factures locales), 230636 (groupe A), groupes B et C, TVA 1 705 246 imposée (cas 240210), taxe à 9 % à arbitrer, groupes D/E non certifiés, comptabilité indisponible, lignes pseudo-taxes, tolérance du centime, original non modifié. |

### Drapeau : désactivé par défaut
`config.json` → `sfec.accounting_anchor` (absent = `false`). **Je ne l'ai pas activé** dans le `config.json` de
l'installation. Sans le drapeau, `anchor()` retourne la facture telle quelle et ne lit pas la comptabilité
(testé). Il n'y a pas de case dans `/config` pour l'instant.

### Règles appliquées (drapeau actif, facture de vente d'origine Sage)
- TTC / HT / TVA / centime / reste dû = comptabilité ; arrondi des taxes au franc (comme Sage).
- Taux des lignes : **0** si aucune TVA comptabilisée, sinon le taux implicite (18 %) ; jamais le 9 de `CAD1`.
- Lignes `TVA` / `CAD` / `CENTIMES` : gardées si la somme de toutes les lignes égale le HT comptable
  (revenu, cas 230636), sinon exclues.
- Centime : valeur comptabilisée (446), tolérance 0,5 % de « 5 % de la TVA » (Sage arrondit : 85 270
  comptabilisés pour 85 262,3 attendus).
- **Bloquée avec motif lisible, jamais certifiée** : groupe D (aucune écriture), groupe E (comptabilité
  incohérente), taxe non-TVA autre que le centime 0,9 %, somme des lignes ≠ HT comptable, comptabilité
  Sage indisponible (on ne retombe pas silencieusement sur l'ancien calcul).

### Essai sur les 124 `A_SURVEILLER` (lecture seule, drapeau activé dans le processus d'essai seulement)
Factures lues dans Sage avec leurs lignes, payload reconstruit, puis `validate_sfec_payload` +
`check_sage_totals` (erreurs sur le destinataire écartées) :

| Groupe | prête | bloquée (arbitrage) | seules erreurs : lignes à 0 |
|---|---:|---:|---:|
| A (64) | 6 | 2 | 56 |
| B (30) | 3 | 0 | 27 |
| C (21) | 9 | 6 | 6 |
| D (7) | 0 | 7 | 0 |
| E (2) | 0 | 2 | 0 |
| **124** | **18** | **17** | **89** |

**Résultat clé : sur les 107 factures A/B/C non bloquées, plus aucune erreur de totaux ni de taxes.**
Les 89 qui ne passent pas échouent uniquement sur `items[n].unit_price >= 1` / `total_amount > 0`
(lignes à 0 : certificats, lignes vides, transport) : c'est l'**étape 4**, non faite.

Factures A/B/C bloquées pour arbitrage (motif) :
- somme des lignes ≠ HT comptable : `2404312` (283 500 / 256 500), `11` (720 972 000 / 805 620 512),
  `2409340` (503 000 / 772 700), `240135B` (330 000 / 316 000), `2410303` (1 038 011 / 1 038 000) ;
- taxe non-TVA à environ 9 % (`additional_taxes`, code SFEC à valider) : `102408350` (9,9 %),
  `112408350` (9,9 %), `102306113` (8,92 %).

### Erreurs corrigées en route
1. **Changement d'arrondi involontaire.** Premier jet : `sqlite_invoice_to_sfec` transmettait la clé `source`.
   Or `taxes.tax_decimals` lit `source == "sage"` pour arrondir au franc : cela aurait changé les
   arrondis du chemin SQLite **même drapeau éteint**. Retiré, remplacé par `accounting_origin` ; l'arrondi
   au franc n'est imposé que dans la copie ancrée.
2. **Écart d'un franc (facture 240210).** La TVA recalculée (18 % arrondi = 1 705 245) différait de la
   comptabilité (1 705 246), d'où `amount_due > total_amount`. Corrigé en imposant la TVA comptabilisée
   (`forced_vat`) quand toutes les lignes ont le même taux.
3. **Tolérance du centime trop stricte** : 2 factures bloquées à tort pour 7,7 et 1,25 FCFA d'écart. Tolérance
   rendue proportionnelle (0,5 %).
4. **Classement de mes propres erreurs d'essai** : `items[n].total_amount doit etre > 0` était rangé en
   « totaux » à cause d'un motif `total`. Reclassé par préfixe `items[`.

### Constats à noter (non traités)
- **Incohérence d'arrondi existante** : sur le chemin SQLite, les factures d'origine Sage n'ont pas
  `source`, donc les taxes sont arrondies au centime ; sur le chemin Sage direct, au franc.
  Non modifié (hors périmètre, risque de régression) ; l'ancrage l'évite en imposant le franc.
- **Deux lectures comptables par certification** (une dans `db_invoice_to_sfec`, une dans
  `check_sage_totals`) : un `SELECT` chacune, sans cache.
- Le log `Ventilation fiscale impossible (230612A): ... ecart 1.0 FCFA` apparaît encore pour des écarts d'un
  franc ; ce n'est qu'un avertissement journalisé, la validation passe (tolérance 1 FCFA).

### Reste à faire
- **Étape 4** : lignes à 0 (89 factures bloquées uniquement par cela) : exclure les lignes gratuites des
  items et signaler les autres.
- Arbitrages : 8 factures A/C bloquées ci-dessus (+ 7 groupe D, 2 groupe E, + décisions 8.6 n° 2 à 4).
- **Les 21 factures du groupe A dont les lignes montrent une taxe** (voir plus haut) : certifiées
  « exonérées » dès l'activation du drapeau, sauf arbitrage préalable. Ne pas activer le drapeau en
  production avant cet arbitrage.
- Étapes 5 à 8 (dry-run formalisé, backfill du miroir, certification par lots, audit des 362 `CERTIFIE`).

---

## Étapes 4 et 5 réalisées : lignes à 0 signalées au comptable, puis dry-run

Demande : « pour l'étape 4, on doit signaler pour permettre au comptable de revoir la facture, tu peux
continuer jusqu'à l'étape 5 ».

### Étape 4 : lignes à 0 (sous l'ancrage, donc drapeau actif)
Constat sur les 124 factures (lecture Sage) : **93 factures** ont au moins une ligne à 0, toutes avec un
**montant net de 0** (donc sans effet fiscal) : certificats « inclus » `FOM-CER001` / `FOM-CER002`
(80 lignes environ), lignes vides (25), transport `FOM-ALL001/005`, emballage `FOM-BAZ016`.

Règle :
- ligne à montant net 0 : **retirée des items SFEC** (SFEC exige prix et total > 0) **et signalée**, jamais
  silencieuse ; deux types : `gratuite` (désignation ou code) et `vide` (ni désignation, ni code, ni
  quantité, ni prix) ;
- ligne à montant > 0 mais quantité ou prix à 0 : **incohérente, facture bloquée** (on ne devine pas) ;
- le signalement est **non bloquant** : il n'empêche pas la certification, il demande une revue.
  (Si vous voulez qu'une revue du comptable soit un préalable bloquant, c'est un changement d'une ligne.)

Où le comptable le voit :
- diagnostic « Contraintes SFEC » : nouvelle section **« A revoir par le comptable »**, une ligne par
  ligne retirée, statut « Attention » (`warn`), avec le message « Ligne N « désignation » (code) à 0
  retirée de la facture SFEC … : à revoir par le comptable » ; badge « à revoir » dans le résumé ;
  statut global `warn` (« Aucun blocage - à revoir par le comptable ») quand il n'y a que des
  signalements ;
- rapport du dry-run (CSV, colonnes `a_revoir` et `lignes_retirees`).

Fichiers : `app/domain/accounting_anchor.py` (`_zero_kind`, `_review_item`, `review_items`, méta
`review` / `accounting`), `app/integration/sfec/constraints.py` (section `review`, `global_status`),
`app/web/static/js/app.js` (affichage du statut `warn`).

### Étape 5 : dry-run attendu vs payload vs comptabilité
- `app/domain/anchor_dry_run.py` : `dry_run_invoice()` applique l'ancrage (même drapeau éteint), construit
  et valide le payload, et rend une ligne à plat : comptabilité (TTC, HT, TVA, centime), payload (total,
  sous-total, TVA, centime, nombre d'items), écart, lignes retirées, blocages, erreurs. Statuts :
  `prete` / `a_revoir` / `erreur` / `bloquee`. Il n'écrit rien et n'appelle pas SFEC.
- `scripts/dry_run_ancrage_comptable.py` : lit Sage (factures + lignes), applique le dry-run au miroir
  (ouvert en lecture seule), affiche le tableau groupe × statut et écrit le CSV (`--out`, UTF-8 avec BOM,
  séparateur `;`). Options `--statut`, `--tous`.
- CSV du jour : `data/exports/dry-run-ancrage-124-2026-12-01.csv` (dossier ignoré par Git : il contient
  des noms de clients).

Résultat sur les **124 `A_SURVEILLER`** :

| Groupe | prête | à revoir | erreur | bloquée | total |
|---|---:|---:|---:|---:|---:|
| A exonéré | 6 | 56 | 0 | 2 | 64 |
| B TVA 18 % | 3 | 27 | 0 | 0 | 30 |
| C taxe non-TVA | 9 | 6 | 0 | 6 | 21 |
| D sans comptabilité | 0 | 0 | 0 | 7 | 7 |
| E incohérent | 0 | 0 | 0 | 2 | 2 |
| **Total** | **18** | **89** | **0** | **17** | **124** |

- **107 factures sur 124 produisent un payload valide** (18 prêtes + 89 à revoir) ; **plus aucune erreur
  de calcul** (colonne `erreur` à 0).
- Écart maximal payload − TTC comptable : **1 FCFA**, sur une seule facture (`230612A` : le HT des lignes
  Sage vaut 1 FCFA de plus que le 70x comptabilisé ; dans la tolérance de 1 FCFA). Les autres écarts non
  nuls du CSV concernent uniquement des factures **bloquées** (le payload y est reconstruit sur les lignes,
  à titre de comparaison, et ne sera pas certifié).
- 17 bloquées : 7 D, 2 E, 5 « somme des lignes ≠ HT comptable » (`2404312`, `11`, `2409340`, `240135B`,
  `2410303`), 3 taxes à environ 9 % (`102408350`, `112408350`, `102306113`).

### Erreurs corrigées en route
1. **Faux message « Certification bloquée » dans la modale.** Le statut global `warn` n'était pas géré par
   `_sfecRender` (tout ce qui n'est pas `ok` s'affichait en rouge « Certification bloquée »). Corrigé :
   badge jaune « Aucun blocage - à revoir par le comptable » et compteur « à revoir ». Repéré en relisant
   le JS avant livraison ; vérifié par `node` (syntaxe), **pas dans un navigateur**.
2. **Résumé comptable absent des méta d'ancrage** : le dry-run ne pouvait pas comparer au TTC comptable
   pour les factures bloquées D/E. Ajouté (`accounting`) dans tous les cas.

### Vérification
- 577 tests réussis, 1 ignoré (11 nouveaux : lignes à 0, section « A revoir », dry-run).
- Dry-run exécuté sur la base de test, en lecture seule ; drapeau `sfec.accounting_anchor` **toujours
  désactivé** dans `config.json`.

### Reste à faire
- **Revue du comptable** : 89 factures « à revoir » (lignes à 0 retirées) et 17 « bloquées » (liste ci-dessus).
- **Les 21 factures du groupe A dont les lignes montrent une taxe** : arbitrage toujours nécessaire avant
  d'activer le drapeau en production (elles sortent « prêtes » ou « à revoir » comme exonérées).
- Décisions §8.6 n° 2 à 4 (taxes à 9 %, factures sans comptabilité, factures incohérentes).
- Étapes 6 à 8 : backfill du miroir (`montant_ttc` / `montant_restant`), certification par lots (A, B, C à
  0,9 %) sandbox puis production, audit des 362 `CERTIFIE`. Non commencées.
