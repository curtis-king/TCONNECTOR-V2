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
