# Remédiation des 124 factures `A_SURVEILLER` — état et plan

> **Statut : bloqué sur arbitrage comptable**
> Diagnostic initial : 2026-11-27. Action de diagnostic livrée le 2026-12-01.
> Aucune écriture Sage/SFEC n'a été faite dans le cadre de ce plan.

## 1. Point de départ

124 factures de vente sont en statut `A_SURVEILLER`. Le diagnostic hors
ligne (miroir SQLite + validateurs SFEC) donne la répartition suivante :

| Cause | Factures concernées |
|---|---:|
| Échec `recipient_name requis` | 124 |
| Lignes à 0 (prix ou total) | 94 |
| TTC incohérent | 59 |
| `amount_due > total_amount` | 11 |

Ces causes se cumulent :

| Combinaison | Factures |
|---|---:|
| Nom seul, corrigeable directement | 4 |
| Nom + lignes à 0 | 61 |
| Nom + lignes à 0 + TTC | 33 |
| Nom + TTC | 26 |

Parmi les TTC incohérents :

- 14 cas de **remise de ligne ignorée** dans le calcul du net ;
- 45 cas de **TVA sur les lignes** (9 % ou 18 %) avec un en-tête Sage
  `DO_Taxe1..3 = 0`.

## 2. Décisions déjà prises

| Sujet | Décision |
|---|---|
| Remédiation TVA | **Rapport d'abord**, décision comptable au cas par cas |
| Écritures | Aucune écriture Sage/SFEC tant que l'arbitrage n'est pas rendu |
| Source de vérité | `validate_sfec_payload` + `check_sage_totals` via l'action « Contraintes SFEC » |
| Script de seed | Retiré du dépôt (déplacé hors arborescence, réversible) |

## 3. Utilisation de l'action « Contraintes SFEC »

Pour chaque facture :

1. ouvrir `/pending` ou `/invoices` ;
2. cliquer sur **« Contraintes SFEC »** ;
3. lire d'abord la section **Messages bloquants** ;
4. corriger dans Sage **uniquement** le champ signalé ;
5. relancer la certification.

Le rapport est en lecture seule : il ne certifie pas, ne modifie pas Sage et
ne modifie pas le miroir SQLite. Il indique aussi la source de la facture
(`cache` = objet réellement utilisé par la certification, `sqlite` = repli
sur le miroir) et les avertissements de lecture (lignes ou tiers
indisponibles).

## 4. Catégories de correction

### 4.1 Nom du destinataire (4 factures sans autre blocage)

Vérifier `F_COMPTET.CT_Intitule` pour le code tiers, puis relancer. Ces
4 factures sont les seules qui devraient passer sans autre correction.

### 4.2 Lignes à 0 (94 factures)

Identifier les lignes dont `DL_Qte = 0`, `DL_PrixUnitaire = 0` ou
`DL_MontantHT = 0`. Deux cas :

- ligne légitime de taxe / centime : elle ne doit pas être un article SFEC ;
- ligne d'article à 0 : corriger la quantité ou le prix dans Sage.

Le diagnostic affiche le numéro de ligne (`Ligne n - Prix unitaire`,
`Ligne n - Total`).

### 4.3 Remises de ligne (14 factures)

Le net HT Sage (`DL_MontantHT`) diffère de `DL_Qte × DL_PrixUnitaire`.
Le connecteur dérive déjà la remise du net réel ; le diagnostic permet de
vérifier que le payload reconstruit est cohérent. Si l'écart persiste,
corriger la remise dans Sage.

### 4.4 TVA d'en-tête à 0 avec TVA sur lignes (45 factures)

**Arbitrage comptable requis.** Deux hypothèses possibles :

- facture réellement exonérée : l'en-tête est correct, mais les lignes
  portent une TVA à tort ;
- facture taxable : l'en-tête `DO_Taxe1..3` est incomplet et doit être
  corrigé.

Aucun choix automatique n'est fait par le connecteur. Pour chaque facture,
le diagnostic affiche les taux de ligne et le TTC Sage ; la décision
(exonéré ou taxable) doit être validée par le comptable avant toute
écriture.

### 4.5 `amount_due > total_amount` (11 factures)

Vérifier `DO_MontantRestant` / le reste à payer dans Sage. Le diagnostic
signale le champ `amount_due` et la valeur attendue.

## 5. Ordre de traitement proposé

1. Les 4 factures « nom seul » : correction rapide, relance immédiate.
2. Les 61 factures « nom + lignes à 0 » : corriger les lignes, puis relancer.
3. Les 14 factures « remise de ligne » : vérifier le net, corriger si besoin.
4. Les 45 factures TVA : **attendre l'arbitrage comptable**, puis appliquer
   la décision au cas par cas.
5. Les 26 + 33 factures restantes : traiter après les lots précédents, en
   relisant le rapport à chaque itération.

## 6. Garde-fous

- Ne jamais certifier une facture dont le rapport contient encore un
  `ko` sur `recipient_name`, `items[n].unit_price`, `items[n].total_amount`
  ou `sage.montant_ttc`.
- Ne jamais modifier `DO_Taxe1..3` sans décision comptable documentée.
- Ne pas utiliser l'ancienne base ni générer de données dans
  `STE FOMICO SARLU TEST`.
- Sauvegardes disponibles avant toute correction :
  `C:\temp\STE_FOMICO_SARLU_TEST.bak` (2026-11-26 22:28) et
  `C:\temp\fomico_structure.bak`.

## 7. Suivi

| Étape | État |
|---|---|
| Diagnostic des 124 | fait |
| Action « Contraintes SFEC » | livrée le 2026-12-01 |
| Correction des noms | à faire |
| Correction des lignes à 0 | à faire |
| Vérification des remises | à faire |
| Arbitrage TVA (45 factures) | **en attente** |
| Relance des 124 | après corrections |

---

## 8. Mise à jour du 2026-12-01 — analyse comptable (lecture seule)

> Analyse faite sans appel SFEC et sans écriture Sage/SQLite. Source de
> vérité utilisée : `F_ECRITUREC` (comptabilité), recoupée avec
> `F_DOCENTETE` / `F_DOCLIGNE`.

### 8.1 Verdict sur la facture 230636

| Élément | Valeur |
|---|---|
| En-tête `DO_TotalHT` | 1 218 368 |
| Lignes article | 1 207 500 HT, `DL_Taxe1 = 9`, `DL_CodeTaxe1 = CAD1` |
| Ligne `CAD` | 10 868 HT, 0 % |
| Comptabilité | 411 débit 1 218 368 = 706160 1 207 500 + 70627 10 868 |
| TVA / centime comptabilisés | **aucun** (pas de 443, pas de 446) |

Conclusion : la facture est **exonérée**. Le taux de ligne `9 %` est un
artefact de paramétrage Sage (`F_TAXE.CAD1.TA_Taux = 9`) qui n'a jamais été
comptabilisé. La ligne `CAD` est du **revenu** (compte 70627), pas une taxe.

- `9 % → VAT_NORMAL` est **rejeté** : le payload produirait 1 332 477 FCFA
  (HT + 9 % + centime) au lieu de 1 218 368.
- `9 % → EXEMPT` donne le bon total **pour cette facture** : 9 lignes à 0 %,
  sous-total 1 218 368, total 1 218 368.
- Mais ce mapping **ne doit pas être appliqué globalement** : 30 factures du
  lot sont réellement taxables à 18 %, et 3 portent une taxe non-TVA à 9 %.

**Décision de plan** : ne pas modifier `classify_line_rate(9)` globalement.
Le taux SFEC doit être déduit de la comptabilité, pas du code de ligne Sage.

### 8.2 Classification réelle des 124 `A_SURVEILLER`

Pour chaque facture : `ttc = 411 débit`, `ht = 70x crédit`,
`tva = 443 crédit`, `centime = 446 crédit` (446000 + 446010), en excluant
les écritures de paiement (compte 521). Contrôle :
`ttc = ht + tva + centime ± 1 FCFA`.

| Groupe | Nb | Signature comptable | Traitement SFEC proposé |
|---|---:|---|---|
| **A — exonéré** | 64 | `411 = 70x`, `443 = 446 = 0` | articles à 0 %, total = `70x` |
| **B — TVA 18 %** | 30 | `411 = 70x + 443 (18 %) + 446 (0,9 %)` | articles à 18 %, TVA = 443, centime = 446 |
| **C — taxe non-TVA** | 21 | `411 = 70x + 446`, `443 = 0` | articles à 0 %, taxe = 446 (0,9 % ou 9 %) |
| **D — sans comptabilité** | 7 | aucune écriture | repli lignes, arbitrage requis |
| **E — incohérent** | 2 | `411 ≠ 70x + taxes` | arbitrage comptable requis |

Détail des sous-groupes :

- **A** : 45 `sans_taxe` + 14 `TX18` + 5 `CAD1`. Les 19 factures `TX18`/`CAD1`
  ont une taxe de ligne que la comptabilité n'a pas retenue.
- **B** : 21 `sans_taxe` (TVA présente uniquement en comptabilité) +
  7 `TX18` + 2 `CAD1`.
- **C** : 18 à 0,9 % + 3 à 9 % (`102306113`, `102408350`, `112408350`).
- **D** : `100260740`, `2310316`, `231211`, `240547`, `2502401A`,
  `2507359`, `2508333`.
- **E** : `100231124` (446 sur-comptabilisé de 3 403) et `220904`
  (411 seul, sans produit ni taxe).

### 8.3 Causes racines confirmées

1. **En-tête Sage à 0** : tous les documents de vente FOMICO ont
   `DO_Taxe1..3 = 0`, donc le miroir calcule `montant_ttc = montant_ht`.
   Ce n'est pas la vérité : la comptabilité et/ou `DL_MontantTTC` portent la
   TVA.
2. **Codes de ligne non fiables** : `TX18` et `CAD1` ont `TA_Taux = 0` et `9`
   dans `F_TAXE` ; le taux réel varie selon la facture. `CAD1` peut être :
   - une TVA réelle à 18 % (comptabilisée en 443) ;
   - un centime à 0,9 % (446) ;
   - une taxe à 9 % (446010) ;
   - un artefact ignoré (aucune taxe comptabilisée).
3. **Lignes pseudo-taxes** : certains documents portent des lignes article
   `TVA` et `CAD`. Elles sont parfois du revenu (70627) et parfois des taxes
   (443/446). La seule distinction fiable est comptable.
4. **Miroir `montant_ttc` faux** : `check_sage_totals` compare le payload à
   cette valeur fausse, ce qui bloque à tort des payloads corrects (groupe B)
   ou masque des payloads faux (groupe A).
5. **Régression nom du tiers** : `read_invoices_from_sage` teste
   `expr_col.upper() in ct_cols` alors que `ct_cols` contient les noms de
   colonnes en casse mixte (`CT_Intitule`). Résultat : `tiers_nom = ''` pour
   les 486 factures. Correctif : normaliser `ct_cols` en majuscules.
6. **Lignes à 0** : 93 factures ont au moins une ligne à 0 (75 certificats
   d'origine, 12 lignes vides, 2 transports, 1 emballage). Elles sont
   légitimes mais refusées par `unit_price >= 1`.

### 8.4 Algorithme de correction proposé

1. **Lire la comptabilité** (nouveau module lecture seule) :
   `ttc = 411 débit`, `ht = 70x crédit`, `tva = 443 crédit`,
   `centime = 446 crédit`, `payé = 411 crédit des écritures de paiement`.
2. **Contrôler** `ttc = ht + tva + centime ± 1`. Sinon → groupe E.
3. **Construire les items** :
   - si `somme(lignes) = ht` → toutes les lignes (y compris `CAD`/`TVA`
     lorsqu'ils sont du revenu) ;
   - sinon → exclure les lignes `TVA`/`CAD`/`CENTIMES` ;
   - si `somme > ht` → remise globale de l'écart ;
   - si `somme < ht` → anomalie, ne pas certifier.
4. **Taux** : `0` si `tva = 0` ; sinon `18` (ou taux implicite
   `tva / ht`). Ne jamais utiliser le `9` de `CAD1` comme taux SFEC.
5. **Taxes** : `TVA = tva`, `additional_cent_tax = centime` pour 0,9 % ;
   pour les 3 factures à 9 %, arbitrage `additional_taxes` (code à valider).
6. **Totaux** : `total_amount = ttc`, `amount_due = ttc - payé`.
7. **Repli** sans comptabilité : lignes + `DL_MontantTTC`, avec drapeau
   « à arbitrer » ; ne pas certifier automatiquement.

### 8.5 Plan d'implémentation (à valider)

| Étape | Contenu | Écriture |
|---|---|---|
| 1 | Corriger `_ct` (casse `CT_Intitule`) et couvrir par un test | code |
| 2 | Ajouter le lecteur comptable lecture seule + tests unitaires | code |
| 3 | Ancrer le payload SFEC sur la comptabilité, derrière un flag | code |
| 4 | Exclure les lignes gratuites des items, signaler les autres lignes à 0 | code |
| 5 | Rapport de dry-run sur les 124 : attendu vs payload vs comptabilité | lecture |
| 6 | Backfill du miroir `montant_ttc` / `montant_restant` (dry-run puis apply, sauvegarde) | SQLite |
| 7 | Certification par lots : A (64), B (30), C0,9 % (18) | SFEC sandbox puis prod |
| 8 | Audit des 380 `CERTIFIE` pour le même défaut de TTC | lecture |

### 8.6 Décisions ouvertes

1. La comptabilité (`411` / `70x` / `443` / `446`) est-elle la source de
   vérité officielle pour le payload SFEC ? **Recommandé : oui.**
2. Les 3 factures à 9 % (`102306113`, `102408350`, `112408350`) : taxe
   supplémentaire `additional_taxes` (quel code SFEC ?) ou centime ?
3. Les 7 factures sans comptabilité : certifier depuis les lignes ou attendre
   la comptabilisation ?
4. Les 2 factures incohérentes : corriger la comptabilité avant toute
   certification ?
5. Le backfill du miroir porte-t-il sur les 124 ou sur les 486 ?
   **Recommandé : les 486, en dry-run d'abord.**
6. L'audit des 380 `CERTIFIE` est-il lancé maintenant ou après les 124 ?

## 9. Solution détaillée (2026-12-02)

La règle métier validée (clients exonérés de TVA mais redevables du centime sur
le HT), la vérification du 9 % dans le droit congolais (Constitution, CGI,
LF 2026, configuration SFEC, `F_TAXE`), le mapping payload par groupe, l'état
de l'implémentation et le plan de déploiement sont dans
`2026-12-02-solution-remediation-124-a-surveiller.md`.

Résumé du dry-run du 2026-12-02 sur les 124 : 18 `prete`, 89 `a_revoir`
(lignes à 0 retirées), 0 `erreur`, 17 `bloquee` (3 × 9 %, 3 écarts de lignes,
2 A, 7 D, 2 E).

Décisions du 2026-12-02 : le centime des exonérés est confirmé à 0,9 % du HT ;
les 9 % sont des **taxes additionnelles** (décision client) et non le centime.
La configuration SFEC live ne contient aucun code à 9 % : les 3 factures
(`102306113`, `102408350`, `112408350`) restent bloquées jusqu'à l'obtention
d'un code SFEC à 9 % (ou d'un texte justificatif). `230636` et `102306113`
doivent être reclassés de `70627` vers `446010` avant certification.
