# Solution de remédiation des 124 factures `A_SURVEILLER`

> Document de décision **validé le 2026-12-02**. Il complète
> `2026-12-01-remediation-124-a-surveiller.md` (diagnostic) et fige les règles
> métier suivantes :
>
> - **certains clients sont exonérés de TVA mais restent redevables du centime
>   additionnel, calculé sur le HT** (0,9 % du HT) ;
> - **les 9 % sont des taxes additionnelles** (décision client du 2026-12-02),
>   distinctes du centime ; elles doivent aller dans `additional_taxes`, pas
>   dans `additional_cent_tax` et pas dans la TVA.
>
> Aucun appel SFEC, aucune écriture Sage ni SQLite n'a été fait pour produire
> ce document. Les chiffres viennent de la comptabilité Sage en lecture seule
> et du dry-run `scripts/dry_run_ancrage_comptable.py`.

## 1. Règle métier retenue

Pour une facture de vente :

| Cas | TVA | Centime | Taxe additionnelle | Payload SFEC |
|---|---|---|---|---|
| Client assujetti | 18 % du HT | 5 % de la TVA, soit 0,9 % du HT | selon contrat | `total_tax_t_amount` + `additional_cent_tax` (+ `additional_taxes`) |
| Client exonéré de TVA, redevable du centime | 0 | **0,9 % du HT** | 0 | `total_tax_t_amount = 0`, `additional_cent_tax = 0,9 % × HT` |
| Client exonéré, avec taxe additionnelle de 9 % | 0 | **0,9 % du HT** | **9 % du HT** | `total_tax_t_amount = 0`, `additional_cent_tax = 0,9 % × HT`, `additional_taxes = [{tax_rate: 9, tax_amount: 9 % × HT, tax_code: <code SFEC>}]` |
| Client exonéré total | 0 | 0 | 0 | facture exonérée, `total = HT` |

Le centime n'est donc **pas** « 5 % du HT » : il vaut 5 % de la TVA. Pour un
client exonéré, il n'y a pas de TVA, mais la pratique FOMICO/le client est de
facturer un centime forfaitaire de **0,9 % du HT**. C'est cette valeur que la
comptabilité porte en `446000` / `446010` sur 18 factures du lot.

Les **9 %** ne sont ni la TVA ni le centime : c'est une **taxe additionnelle
autonome**, décidée par le client. Elle s'ajoute au centime (total 9,9 % du HT
sur les 3 factures concernées). Le connecteur sait désormais la porter dans
`additional_taxes`, mais **aucun code SFEC à 9 % n'existe dans la configuration
live** : sans code, la facture reste bloquée (voir §2.7).

## 2. Vérification du 9 % dans le droit congolais

La demande était : « ce sont des taxes additionnelles, vérifier au niveau du
code de la taxe par rapport à la constitution congolaise ». Voici le résultat,
texte par texte.

### 2.1 Constitution du 25 octobre 2015

- **Article 124** : « Le Parlement vote seul la loi. Il consent l'impôt, vote
  le budget de l'État et en contrôle l'exécution. »
- **Article 125** : sont du domaine de la loi « l'assiette, le taux et les
  modalités de recouvrement des impositions de toute nature ».

Autrement dit, **aucune taxe ne peut exister sans une loi qui fixe son
assiette et son taux**. Une ligne à 9 % doit donc pouvoir être rattachée à un
texte légal.

### 2.2 Code général des impôts (CGI 2012, base codifiée)

- **Article 36 B** (Chapitre 9 — Centimes additionnels) :
  - « Les centimes additionnels sont applicables aux opérations soumises à la
    TVA. »
  - « La base d'imposition aux centimes additionnels est le **montant de la TVA
    collectée**. »
  - « Le taux applicable aux centimes additionnels est de **5 %**. »
- **Section 8 — Taxe additionnelle au chiffre d'affaires** : « **Abrogée** »
  (articles 328 à 330 abrogés). La « taxe additionnelle au chiffre d'affaires »
  n'existe donc plus.
- **Articles 368-369** : les centimes des Chambres de commerce portent sur les
  **patentes et licences**, avec un maximum de **7 % du principal** — jamais sur
  les ventes.
- **Article 8 bis** : centimes de 5 % sur la taxe sur les jeux de hasard.
- Aucune occurrence de « 9 % » dans le CGI 2012.

### 2.3 Loi de finances 2026 (Loi n° 42-2025)

- « les centimes additionnels à la TVA, **fixés à 5 % du montant de la TVA** » ;
- « un précompte à la source de la TVA et des centimes additionnels, au **taux
  cumulé de 18,9 %** » ;
- le seul taux de 9 % est l'**impôt sur les revenus locatifs** (art. 110 et
  suivants : « 9 % pour les revenus locatifs »), sans rapport avec une vente de
  matériel.

### 2.4 Instruction LF 2025

Les centimes additionnels à la **patente** sont fixés à **5 % du montant
principal de la patente**. Ce n'est pas une taxe sur les ventes.

### 2.5 Configuration fiscale SFEC (vérifiée en direct le 2026-12-02)

`GET https://api.sfec.gouv.cg/api/v1/tax-configuration` renvoie **17 secteurs et
21 lignes de taxe** ; la sandbox en renvoie **8**. **Aucune ligne n'est à 9 %** :

| Code | Taux / montant | Secteur(s) |
|---|---|---|
| `ASDI` | 3 % | commerce, industrie, forestier, agro-alimentaire… |
| `DROIT_AC` | 25 %, 10 % ou 3 % selon secteur | agro-industrie, forestier, brasserie |
| `TSCA` | 15 % | assurance |
| `TAX_TOUR` / `TAXE_TOURISTIQUE` | 10 % | hôtellerie |
| `TAX_MUNI` / `TAXE_MUNICIPALE` | 1 000 FCFA | hôtellerie |
| `TAR` | 10 % | télécoms |
| `IRVM` | 1,55 % | pétrolier |
| `IS` | 7,26 % | pétrolier |
| `TTCE` | 0 | télécommunications |
| `TAP` | montant manuel | vente de billets d'avion |

La documentation SFEC est explicite : chaque `tax_code` doit être **connu, actif
et en vigueur**, sinon la facture est refusée en `400`. Le champ
`additional_cent_tax` est un **montant**, pas un taux. Un 9 % ne peut donc pas
être déclaré comme `additional_taxes` tant que SFEC n'a pas créé un code dédié.

### 2.6 Ce que dit Sage

`F_TAXE` :

| Code | Libellé | `TA_Taux` | `TA_Type` | Compte |
|---|---|---:|---:|---|
| `TX18` | TVA COLLECTEE | 0 | 2 | 443000 |
| `CAD` | CENTIMES ADDITIONNEL | 0 | 2 | 446000 |
| `CAD1` | **CENTIMES ADD SUR HT** | **9** | 2 | 446010 |
| `TXD18` | TVA DEDUCTIBLE | 0 | 0 | 445000 |

`CAD1` est bien le code du **centime**, mais son taux est paramétré à **9**.
Preuve que Sage applique réellement 9 % : sur `230636`, une ligne de
140 000 HT à `DL_Taxe1 = 9` / `CAD1` a `DL_MontantTTC = 152 600`, soit
`140 000 × 1,09`.

En comptabilité, le centime réellement constaté est une **ligne manuelle `CAD`
à 0,9 % du revenu** (10 868 = 0,9 % × 1 207 500 sur `230636`). Sur 20 des 23
factures `CAD1`, le 9 % n'est jamais comptabilisé ; seules 3 factures le
portent, et de trois façons différentes.

### 2.7 Conclusion sur le 9 %

- La ligne est bien une **taxe additionnelle au sens du logiciel** (un code de
  taxe distinct de la TVA) ; le client a confirmé le 2026-12-02 que les 9 %
  sont des taxes additionnelles.
- **Aucune « taxe additionnelle au chiffre d'affaires » à 9 % n'existe dans le
  droit congolais codifié** : elle est abrogée depuis le CGI, et les centimes
  additionnels actuels sont à 5 % de la TVA (0,9 % du HT). Le seul 9 % légal
  est l'IRL sur les revenus locatifs, hors ventes.
- La base légale du 9 % reste donc à documenter : texte sectoriel, convention
  d'établissement ou contrat. Ce texte est nécessaire pour demander à SFEC la
  création d'un code à 9 %.
- En attendant, **le connecteur ne peut pas certifier les 3 factures** : SFEC
  refuse un `tax_code` inconnu. Le code est configurable
  (`validation.additional_tax_codes["9"]`) ; sans code, l'ancrage bloque avec
  un motif lisible.

**Décision retenue** : traiter les 9 % comme des taxes additionnelles, les
porter dans `additional_taxes` dès qu'un code SFEC est disponible, et **ne pas
les certifier en l'état**. Deux actions sont nécessaires :

1. fournir le texte qui justifie le 9 % (contrat, convention, texte sectoriel) ;
2. demander à SFEC l'ajout d'un code à 9 % pour le secteur de FOMICO, puis le
   renseigner dans `validation.additional_tax_codes` (`{"9": "<code>"}`).

## 3. Vérité comptable et groupes de factures

La source de vérité du payload est la comptabilité (`F_ECRITUREC`), pas
l'en-tête Sage (`DO_Taxe1..3 = 0` sur les 486 documents) ni le code de ligne.

Pour chaque pièce :

```
ttc     = 411 au débit
ht      = 70x au crédit
tva     = 443 au crédit
centime = 446 au crédit (446000 + 446010)
payé    = 411 au crédit (règlements / avoirs)
```

Contrôle : `ttc = ht + tva + centime ± 1 FCFA`.

| Groupe | Nb | Signature comptable | Traitement SFEC |
|---|---:|---|---|
| **A — exonéré** | 64 | `411 = 70x`, `443 = 446 = 0` | articles à 0 %, TVA 0, centime 0, total = HT |
| **B — TVA 18 %** | 30 | `411 = 70x + 443 + 446` | articles à 18 %, TVA = 443, centime = 446, total = TTC |
| **C — taxe non-TVA** | 21 | `411 = 70x + 446`, `443 = 0` | articles à 0 %, TVA 0, centime = 0,9 % × HT, taxe additionnelle = surplus 446, total = TTC |
| **D — sans comptabilité** | 7 | aucune écriture | bloqué : arbitrage requis |
| **E — incohérent** | 2 | `411 ≠ 70x + taxes` | bloqué : corriger la comptabilité |

Détail :

- **C** : 18 factures à 0,9 % (règle client, valides) + 3 à 9 %
  (`102306113`, `102408350`, `112408350`). Sur ces 3, le centime 0,9 % et la
  taxe additionnelle 9 % sont tous deux dus (9,9 % du HT).
- **D** : `100260740`, `2310316`, `231211`, `240547`, `2502401A`, `2507359`,
  `2508333`.
- **E** : `100231124` (446 sur-comptabilisé de 3 403) et `220904` (411 seul,
  sans produit ni taxe).

### 3.1 Les 3 factures à 9 %

| Pièce | Client | HT | Centime 0,9 % | Taxe 9 % | TTC | Comptabilité |
|---|---|---:|---:|---:|---:|---|
| `102306113` | CIB | 966 250 | 8 696 | 86 963 | 1 061 909 | 446 86 963 ; 8 696 en `70627` (à reclasser) |
| `102408350` | IFO | 2 130 000 | 19 170 | 191 700 | 2 340 870 | 446 210 870 (9 % + 0,9 %) |
| `112408350` | IFO | 120 000 | 1 080 | 10 800 | 131 880 | 446 11 880 (9 % + 0,9 %) |

`102408350` et `112408350` sont déjà comptablement propres : le centime et la
taxe sont tous deux en `446010`. `102306113` doit subir la même correction que
`230636` : **reclasser 8 696 de `70627` vers `446010`** pour que la
comptabilité sépare le centime (0,9 %) de la taxe additionnelle (9 %). Sans
cette correction, l'ancrage voit 8,0 % au lieu de 9 % et bloque avec un motif
demandant de vérifier le compte du centime.

## 4. Cas `230636`

| Élément | Valeur |
|---|---:|
| `DO_TotalHT` | 1 218 368 |
| Lignes article | 1 207 500 HT, `DL_Taxe1 = 9` / `CAD1` |
| Ligne `CAD` | 10 868 HT, 0 % |
| Comptabilité | 411 1 218 368 = 706160 1 207 500 + 70627 10 868 |
| 443 / 446 | aucun |

Les 10 868 valent exactement 0,9 % × 1 207 500 : c'est le centime, mais il est
booké en **revenu** (`70627`) au lieu de `446010`.

Deux traitements possibles :

- **(a) Statu quo comptable** : groupe A, facture exonérée, `HT = TTC =
  1 218 368`, centime absent du document fiscal. Simple, mais le client paie un
  centime qui n'apparaît pas.
- **(b) Reclasser 10 868 de `70627` vers `446010`** : la facture devient groupe
  C, `HT = 1 207 500`, `additional_cent_tax = 10 868`, `total = 1 218 368`.
  C'est la seule option cohérente avec la règle du client.

**Décision validée : (b)**, avec une écriture de correction (journal OD) avant
certification. L'ancrage exclura alors la ligne `CAD` des items (pseudo-taxe)
et gardera les 3 lignes article, dont la somme vaut le HT comptable.

## 5. Implémentation

Les modules suivants sont dans l'arbre de travail (commit local à faire, non
poussé) :

| Fichier | Rôle |
|---|---|
| `app/integration/sage/accounting.py` | lecture seule de `F_ECRITUREC`, totaux par pièce, groupes A–E |
| `app/domain/accounting_anchor.py` | ancrage du payload sur la comptabilité, blocages D/E, taxe additionnelle sans code, lignes ≠ HT, lignes à 0 |
| `app/domain/anchor_dry_run.py` | dry-run : attendu vs payload vs comptabilité, statuts `prete` / `a_revoir` / `erreur` / `bloquee` |
| `app/domain/taxes.py` | `forced_centime` et `forced_vat` dans `compute_tax_breakdown` |
| `app/integration/sfec/endpoints.py` | ancrage dans `db_invoice_to_sfec` et `check_sage_totals`, passage de `anchor_centime` / `anchor_tva` |
| `app/integration/sage/writer.py` | correctif `_ct` (casse `CT_Intitule`) |
| `app/integration/sfec/constraints.py` | section « À revoir par le comptable » |
| `scripts/rapport_comptable_factures.py` | rapport de classification A–E |
| `scripts/dry_run_ancrage_comptable.py` | dry-run CSV des 124 |
| `tests/test_accounting_anchor.py`, `tests/test_sage_accounting.py`, `tests/test_sage_tiers_columns.py` | couverture |

### 5.1 Traitement de la taxe additionnelle

L'ancrage distingue désormais, dans `446` :

- le **centime** = 0,9 % du HT (tolérance de taux de Sage : ±0,1 point) ;
- le **surplus** = taxe additionnelle (ex. 9 %).

Le payload est construit avec :

```
subtotal            = HT comptable
total_tax_amount    = 0 (pas de TVA)
additional_cent_tax = 0,9 % × HT
additional_taxes    = [{tax_code, tax_label, tax_rate: 9, tax_amount: 9 % × HT}]
total_amount        = TTC comptable
```

Le code SFEC est lu dans `validation.additional_tax_codes` (clé = taux) et le
libellé dans `validation.additional_tax_labels`. **Sans code configuré**,
l'ancrage bloque la facture avec un message qui demande soit de renseigner la
configuration, soit d'obtenir le code auprès du support SFEC. Aucun code
`AUTRE` n'est jamais envoyé à SFEC.

### 5.2 Ce qui reste à faire

1. **Ajouter `accounting_anchor: false` aux valeurs par défaut** de
   `app/config/manager.py` — fait.
2. **Décider du sort des lignes à 0** : elles sont retirées des items et
   signalées. Pour les 75 certificats d'origine « inclus », c'est correct. Pour
   les 12 lignes vides, les nettoyer. Pour les 2 transports et 1 emballage à 0,
   confirmer qu'ils sont bien inclus dans le prix.
3. **Obtenir le code SFEC à 9 %** (ou le texte légal) et le configurer dans
   `validation.additional_tax_codes` ; sans cela, les 3 factures restent
   bloquées.
4. **Corriger `230636` et `102306113`** : reclasser le centime de `70627` vers
   `446010` (OD), puis relancer le dry-run.
5. **Trancher les 3 factures dont la somme des lignes diffère du HT** :
   - `240135B` : lignes 330 000 vs HT 316 000 → remise globale de 14 000 ;
   - `2409340` : lignes 503 000 vs HT 772 700 → lignes manquantes à identifier ;
   - `2410303` : lignes 1 038 011 vs HT 1 038 000 → écart de 11 FCFA, à
     traiter comme arrondi ou à corriger.
6. **Trancher les 2 factures A bloquées** :
   - `11` : lignes 720 972 000 vs HT 805 620 512 ;
   - `2404312` : lignes 283 500 vs HT 256 500 (remise de 27 000 ?).
7. **Trancher les 7 factures D** (certifier depuis les lignes ou attendre la
   comptabilisation) et les 2 factures E (corriger la comptabilité).
8. **Backfill du miroir** `montant_ttc` / `montant_restant` : l'ancrage lit la
   comptabilité en direct, mais l'UI et `billing` lisent encore le miroir.
   Recommandation : backfill des 486 en dry-run puis apply, avec sauvegarde
   SQLite.
9. **Audit des 380 factures déjà `CERTIFIE`** avec le même défaut de TTC.

## 6. Résultat du dry-run du 2026-12-02

Commande :

```bash
.venv/bin/python scripts/dry_run_ancrage_comptable.py \
  --statut A_SURVEILLER --out /tmp/dry_run_124.csv
```

| Groupe | prête | à revoir | erreur | bloquée | total |
|---|---:|---:|---:|---:|---:|
| A | 6 | 56 | 0 | 2 | 64 |
| B | 3 | 27 | 0 | 0 | 30 |
| C | 9 | 6 | 0 | 6 | 21 |
| D | 0 | 0 | 0 | 7 | 7 |
| E | 0 | 0 | 0 | 2 | 2 |
| **Total** | **18** | **89** | **0** | **17** | **124** |

Écart maximum payload − TTC comptable sur les factures `prete` / `a_revoir` :
**1 FCFA**.

Lecture :

- **107 factures** (18 prêtes + 89 à revoir) produisent un payload valide et
  égal au TTC comptable. Les 89 « à revoir » le sont uniquement parce que des
  lignes à 0 ont été retirées : le comptable doit confirmer, mais il n'y a pas
  d'erreur fiscale.
- **17 factures** sont bloquées : 3 à 9 % (code SFEC absent), 3 dont les lignes
  ne totalisent pas le HT, 2 A dans le même cas, 7 D, 2 E.
- Les 3 factures à 9 % sont bloquées par le message « aucun code SFEC
  configuré pour ce taux (additional_taxes) ». `102306113` affiche en plus un
  taux de 8,0 % tant que les 8 696 ne sont pas reclassés en `446010`.

### 6.1 Dry-run des 485 factures du miroir

Le même script, lancé avec `--tous` (lecture seule), analyse **485 factures**
(une pièce du miroir n'est pas une vente ou n'a pas de lignes) :

| Groupe | prête | à revoir | erreur | bloquée | total |
|---|---:|---:|---:|---:|---:|
| A | 127 | 56 | 0 | 11 | 194 |
| B | 75 | 27 | 0 | 4 | 106 |
| C | 134 | 6 | 0 | 12 | 152 |
| D | 0 | 0 | 0 | 25 | 25 |
| E | 0 | 0 | 0 | 8 | 8 |
| **Total** | **336** | **89** | **0** | **60** | **485** |

Écart maximum payload − TTC comptable : **1 FCFA**. Les 60 bloquées se
répartissent ainsi :

| Statut SFEC | Bloquées | Nature |
|---|---:|---|
| `A_SURVEILLER` | **17** | le lot à traiter (§6) : 3 × 9 %, 3 écarts C, 2 A, 7 D, 2 E |
| `CERTIFIE` | **43** | déjà certifiées : audit à faire, **ne pas re-certifier** |

Les 43 `CERTIFIE` bloquées sont le premier lot de l'audit des 380 : 9 A et 2 B
dont les lignes ne totalisent pas le HT, 2 B à taux de TVA inhabituel
(`10` : 3,15 % ; `2408326` : 9 %), 5 C avec écarts de lignes, 1 C à centime
0,5 % (`2505420`), 18 D sans comptabilité et 6 E incohérentes. Elles ne
bloquent pas la remédiation des 124 ; elles relèvent de la phase 8.

### 6.2 Nouvelle règle SFEC du 2026-12-04 : contact `business` obligatoire

Le sandbox exige désormais, pour un destinataire `business`, le NIU, le nom,
le téléphone **et** un email au format valide. Les 124 factures concernent
13 clients `business` ; leurs emails/téléphones sont vides dans le miroir
SQLite. La vérité est dans Sage `F_COMPTET` (`CT_EMail`, `CT_Telephone`).

Conséquences pour le plan :

- le diagnostic « Contraintes SFEC » affiche désormais `recipient_phone` et
  `recipient_email` en `ko` si l'un des deux manque : l'échec est visible
  avant le POST, plus seulement au retour SFEC ;
- le dry-run local ne suffit pas : `sqlite_invoice_to_sfec` force
  `individual` quand le miroir n'a pas le NIU, alors que le chemin réel
  (`db_invoice_to_sfec`, cache Sage) conserve `business` si `CT_NIU` existe ;
- un audit lecture seule de `F_COMPTET` pour les 13 clients est nécessaire
  avant toute certification. Aucune coordonnée ne doit être inventée : un
  client sans email restera bloqué jusqu'à fourniture d'une adresse valide ;
- le correctif est purement logiciel (validation + affichage + tests), sans
  écriture Sage/SQLite et sans migration.

Détail, preuve sandbox et procédure :
`docs/checking/suivi/2026-12-04-contact-business-obligatoire-sfec.md`.

## 7. Plan de déploiement

| Phase | Contenu | Écriture |
|---|---|---|
| 0 | Sauvegardes Sage (`C:\temp\...bak`) et SQLite ; `auto_certify = false` | ops |
| 1 | Commit des modules d'ancrage + tests ; drapeau `accounting_anchor = false` | code |
| 2 | Dry-run sur les 124 et les 486 ; comparaison avec la comptabilité | lecture |
| 2 bis | Audit lecture seule `F_COMPTET` des 13 clients `business` : email + téléphone ; compléter les données manquantes dans Sage après sauvegarde | lecture puis Sage |
| 3 | Corrections comptables : `230636`, `102306113`, 3 écarts de lignes, 2 A, 2 E | Sage |
| 4 | Demande du code SFEC à 9 % + configuration `validation.additional_tax_codes` | SFEC / config |
| 5 | Nouveau dry-run : objectif 0 bloquée hors D et hors 9 % sans code | lecture |
| 6 | Activation du drapeau en sandbox ; certification par lots A, B, C 0,9 % | SFEC sandbox |
| 7 | Activation en production ; certification par lots ; surveillance | SFEC prod |
| 8 | Backfill du miroir ; audit des 380 `CERTIFIE` (commencer par les 43 bloquées du dry-run 485) | SQLite / lecture |

Chaque lot est certifié séparément, avec le bouton « Contraintes SFEC » pour
relire le payload avant envoi. En cas d'échec, le drapeau repasse à `false` :
le comportement revient à l'état antérieur, sans migration destructive.

## 8. Garde-fous et critères d'acceptation

- Aucun appel SFEC, aucune écriture Sage/SQLite pendant le dry-run.
- Drapeau `accounting_anchor` désactivé par défaut ; activation explicite.
- Blocage systématique : groupe D, groupe E, taxe non-TVA sans code SFEC,
  somme des lignes ≠ HT, ligne à montant > 0 avec quantité ou prix à 0,
  comptabilité indisponible.
- Tolérance de 1 FCFA sur `ttc = ht + tva + centime`.
- Le payload d'une facture du groupe C 0,9 % doit vérifier :
  `subtotal = HT`, `total_tax_amount = 0`, `additional_cent_tax = 446`,
  `total_amount = TTC`.
- Le payload d'une facture du groupe C 9 % doit vérifier :
  `subtotal = HT`, `total_tax_amount = 0`,
  `additional_cent_tax = 0,9 % × HT`,
  `additional_taxes = [{tax_rate: 9, tax_amount: 9 % × HT, tax_code: <code>}]`,
  `total_amount = TTC`.
- Le payload d'une facture du groupe B doit vérifier :
  `total_tax_amount = 443`, `additional_cent_tax = 446`,
  `total_amount = TTC`.
- Les 3 factures à 9 % ne doivent **jamais** être certifiées sans code SFEC
  à 9 % : aucun code `AUTRE` ne doit être envoyé.
- Aucun mot de passe en dur ; aucune écriture dans l'ancienne base.
- Depuis le 2026-12-04, aucune facture `business` sans email/téléphone valides
  ne doit être envoyée : le diagnostic « Contraintes SFEC » doit afficher les
  deux champs en `ok` avant certification.
- Le NIU absent reste traité comme `individual` (règle existante) : ce cas ne
  déclenche pas l'exigence de contact, mais doit être signalé dans l'audit.

## 9. Décisions validées le 2026-12-02

1. **Taux du centime pour les exonérés** : 0,9 % du HT (et non 9 %). —
   **Confirmé.**
2. **`230636`** : reclasser 10 868 de `70627` vers `446010` (option b). —
   **Validé** (le reste du plan est validé).
3. **3 factures à 9 %** : les 9 % sont des **taxes additionnelles**. —
   **Décision client.** Elles iront dans `additional_taxes` dès qu'un code SFEC
   à 9 % existera ; en attendant, elles restent bloquées. Le texte justificatif
   et le code SFEC restent à fournir.
4. **3 écarts de lignes + 2 A** : remise globale, lignes manquantes ou
   correction comptable ? — À arbitrer au cas par cas.
5. **7 factures D** : attendre la comptabilisation, sauf urgence documentée. —
   **Validé** (recommandation acceptée).
6. **2 factures E** : corriger la comptabilité avant certification. —
   **Validé** (recommandation acceptée).
7. **Backfill du miroir** : 486, en dry-run d'abord. — **Validé**
   (recommandation acceptée).
8. **Audit des 380 `CERTIFIE`** : après la stabilisation des 124. — **Validé**
   (recommandation acceptée). Le dry-run 485 a déjà identifié **43 `CERTIFIE`
   bloquées** ; elles constituent le premier lot de cet audit.
9. **Contact `business` obligatoire chez SFEC** : email + téléphone requis
   depuis le 2026-12-04. — **Correctif local livré** (validation, diagnostic,
   tests, documentation). L'audit des 13 clients dans `F_COMPTET` reste à
   faire sur la base du client ; aucune coordonnée ne sera inventée.

La phase 1 (commit des modules, drapeau off) et la phase 2 (dry-run) peuvent
démarrer sans toucher à la production. Les corrections Sage de la phase 3
attendent la confirmation des sauvegardes et l'ordre d'exécution.
