# Comparaison de structure — `BIJOU` vs `STE FOMICO SARLU TEST`

> Rapport généré le 2026-11-27 à partir des métadonnées SQL Server (`sys.tables`, `sys.columns`, `sys.indexes`, `sys.foreign_keys`, `sys.triggers`, `sys.procedures`).
> Objectif : identifier les écarts de schéma à corriger dans le connecteur avant l'intégration du dossier client FOMICO.

## 1. Synthèse

Les deux bases partagent le **même socle Sage 100**, mais **ne sont pas structurellement identiques** :

- `BIJOU` est une base Sage plus récente/plus complète (modules supplémentaires, colonnes élargies) ;
- `STE FOMICO SARLU TEST` est la base client à intégrer : 285 tables, dont 282 communes avec BIJOU ;
- sur ces 282 tables communes, **88 ont une structure de colonnes strictement identique** et **194 diffèrent**.

## 2. Volumétrie

| Objet | BIJOU | STE FOMICO SARLU TEST | Communs |
|---|---:|---:|---:|
| Tables | 388 | 285 | 282 |
| Colonnes | 10854 | 8102 | 7488 |
| Index | 1631 | 1202 | 1195 |
| Clés étrangères | 493 | 290 | 289 |
| Triggers | 1582 | 1116 | 1110 |
| Vues | 0 | 0 | 0 |
| Procédures | 6343 | 4660 | 4646 |

## 3. Tables

- **106 tables uniquement dans BIJOU**
- **3 tables uniquement dans FOMICO**
- **282 tables communes**

### 3.1 Tables uniquement dans BIJOU

Deux ne sont pas des tables Sage (`cbase.authorizedApplications`, `dbo.DocumentFiles`). Les autres correspondent à des modules ou objets absents du dossier FOMICO (immobilisations, lots, cessions, échéances, etc.).

| # | Table |
|---:|---|
| 1 | `cbase.authorizedApplications` |
| 2 | `dbo.DocumentFiles` |
| 3 | `dbo.F_AUDITCPTA` |
| 4 | `dbo.F_CESSION` |
| 5 | `dbo.F_COEFFICIENT` |
| 6 | `dbo.F_COMPTETNOTE` |
| 7 | `dbo.F_CREGLEMENTHASHHISTO` |
| 8 | `dbo.F_CTRLFIELDECRITUREC` |
| 9 | `dbo.F_CTRLFIELDECRITURECJNL` |
| 10 | `dbo.F_CTRLFIELDTIERS` |
| 11 | `dbo.F_CTRLSAISIEDOCENTETE` |
| 12 | `dbo.F_CTRLSAISIEDOCLIGNE` |
| 13 | `dbo.F_DOCENTETEGRILLE` |
| 14 | `dbo.F_DOCENTETEHASHHISTO` |
| 15 | `dbo.F_DOCLIGNEHASHHISTO` |
| 16 | `dbo.F_DOCREGLHASHHISTO` |
| 17 | `dbo.F_DOTATION` |
| 18 | `dbo.F_ECARTREGLEMENT` |
| 19 | `dbo.F_ECHEANCES` |
| 20 | `dbo.F_ECRITURECHASHHISTO` |
| 21 | `dbo.F_EEXTRAITMCF` |
| 22 | `dbo.F_EINTERBANCAIRE` |
| 23 | `dbo.F_ELOTS` |
| 24 | `dbo.F_EMODELEAT` |
| 25 | `dbo.F_ENTETES` |
| 26 | `dbo.F_ENUMLIBREIMMO` |
| 27 | `dbo.F_ENUMSTATIMMO` |
| 28 | `dbo.F_ENUMSTATTP` |
| 29 | `dbo.F_EPROTECTIONIMMO` |
| 30 | `dbo.F_EPROTECTIONTRES` |
| 31 | `dbo.F_EREGROUPEMENT` |
| 32 | `dbo.F_ERELEVEOP` |
| 33 | `dbo.F_ERELEVEOPECART` |
| 34 | `dbo.F_ERELEVEOPECH` |
| 35 | `dbo.F_ESCOMPTES` |
| 36 | `dbo.F_EUNION` |
| 37 | `dbo.F_EXPEDITIONGRILLE` |
| 38 | `dbo.F_EXTRAITMCF` |
| 39 | `dbo.F_FAMAMORT` |
| 40 | `dbo.F_FAMANAL` |
| 41 | `dbo.F_FAMILLEIMMO` |
| 42 | `dbo.F_HISTOMANDATS` |
| 43 | `dbo.F_HISTOOPCVM` |
| 44 | `dbo.F_HISTOTAUXREFERENCE` |
| 45 | `dbo.F_HISTOVENTEOPCVM` |
| 46 | `dbo.F_IMMOAMORT` |
| 47 | `dbo.F_IMMOANAL` |
| 48 | `dbo.F_IMMOBILISATION` |
| 49 | `dbo.F_IMMOBILISATIONMEDIA` |
| 50 | `dbo.F_IMMOHISTO` |
| 51 | `dbo.F_IMMONOTE` |
| 52 | `dbo.F_IMMOSERIE` |
| 53 | `dbo.F_LECRITURES` |
| 54 | `dbo.F_LIEU` |
| 55 | `dbo.F_LIEUCONTACT` |
| 56 | `dbo.F_LOTS` |
| 57 | `dbo.F_LOYER` |
| 58 | `dbo.F_LRELEVELCR` |
| 59 | `dbo.F_MODELEAT` |
| 60 | `dbo.F_MONTANTS` |
| 61 | `dbo.F_MOTIFECO` |
| 62 | `dbo.F_MOTIFREJET` |
| 63 | `dbo.F_MOTIFREJETSEPA` |
| 64 | `dbo.F_NATFINANCEMENT` |
| 65 | `dbo.F_NATPLACEMENT` |
| 66 | `dbo.F_OPCVM` |
| 67 | `dbo.F_OPCVMEBANQUE` |
| 68 | `dbo.F_OPFINANCEMENT` |
| 69 | `dbo.F_OPPLACEMENT` |
| 70 | `dbo.F_PREVTRESO` |
| 71 | `dbo.F_PROTECTIONIMMO` |
| 72 | `dbo.F_PROTECTIONTRES` |
| 73 | `dbo.F_REGLAGE` |
| 74 | `dbo.F_REGROUPEMENT` |
| 75 | `dbo.F_REGTAXEHASHHISTO` |
| 76 | `dbo.F_REGTAXEMDP` |
| 77 | `dbo.F_RELEVELCR` |
| 78 | `dbo.F_RELEVEOP` |
| 79 | `dbo.F_TAUXREFERENCE` |
| 80 | `dbo.F_TRANSACTIONOPCVM` |
| 81 | `dbo.F_TREMISES` |
| 82 | `dbo.F_UNION` |
| 83 | `dbo.F_VIREMENTPOSTE` |
| 84 | `dbo.P_CATEGORIETP` |
| 85 | `dbo.P_COLONNTRES` |
| 86 | `dbo.P_CONVEUROIMMO` |
| 87 | `dbo.P_CONVEUROTRES` |
| 88 | `dbo.P_DOSSIERFTRS` |
| 89 | `dbo.P_DOSSIERIMMO` |
| 90 | `dbo.P_ESERVICES` |
| 91 | `dbo.P_MOTIFDEVIS` |
| 92 | `dbo.P_NATUREACQ` |
| 93 | `dbo.P_NATUREBIEN` |
| 94 | `dbo.P_NATUREFISC` |
| 95 | `dbo.P_NATURESORTIE` |
| 96 | `dbo.P_PARAMETREIMMO` |
| 97 | `dbo.P_PREFERENCESIMMO` |
| 98 | `dbo.P_REGLAGES` |
| 99 | `dbo.P_SECURITYSTRATEGYIMMO` |
| 100 | `dbo.P_SECURITYSTRATEGYTRES` |
| 101 | `dbo.P_STATIMMO` |
| 102 | `dbo.P_TDOSSIER` |
| 103 | `dbo.P_TFRAIS` |
| 104 | `dbo.P_TSCHEMAS` |
| 105 | `dbo.SocieteFiles` |
| 106 | `dbo.cbSysAudit` |

### 3.2 Tables uniquement dans FOMICO

| Table | Commentaire |
|---|---|
| `dbo.P_ECHANGE` | table EDI |
| `dbo.P_REJET` | table EDI |
| `dbo.sysdiagrams` | diagramme utilisateur, sans impact métier |

## 4. Colonnes des tables communes

| Indicateur | Valeur |
|---|---:|
| Tables communes | 282 |
| Structure de colonnes identique | 88 |
| Structure de colonnes différente | 194 |
| Colonnes présentes seulement dans BIJOU | 543 |
| Colonnes présentes seulement dans FOMICO | 22 |
| Colonnes communes de type/taille différent | 250 |

Tables communes **strictement identiques** :

`dbo.P_ABOCLI`, `dbo.P_ABOFOUR`, `dbo.P_ABOINT`, `dbo.P_ACTIONDOC`, `dbo.P_AFFAIRE`, `dbo.P_ANALYSE`, `dbo.P_ANALYTIQUE`, `dbo.P_ARRONDI`, `dbo.P_AVANCEMENT`, `dbo.P_BANQUESTRUCT`, `dbo.P_BONAPAYER`, `dbo.P_CATCOMPTA`, `dbo.P_CATTARIF`, `dbo.P_CMDALIVRER`, `dbo.P_CMDARTICLES`, `dbo.P_CMDDETAIL`, `dbo.P_COMMUNICATION`, `dbo.P_COMPTOIR`, `dbo.P_CONDITIONNEMENT`, `dbo.P_CONDLIVR`, `dbo.P_CONTACT`, `dbo.P_CONTREMARQUECOM`, `dbo.P_CONTREMARQUELIV`, `dbo.P_CONVEUROCIAL`, `dbo.P_CONVEUROCPTA`, `dbo.P_CRISQUE`, `dbo.P_DOCAFFAIRE`, `dbo.P_ECHANGECIAL`, `dbo.P_FACTUREAFF`, `dbo.P_FILTREREV`, `dbo.P_FISCAL`, `dbo.P_GAMME`, `dbo.P_GENAUTO`, `dbo.P_INTERNE`, `dbo.P_INTERROCAISSE`, `dbo.P_INTERROCOMPTERESS`, `dbo.P_INTERRODOCREPRES`, `dbo.P_INTERRONOMENCL`, `dbo.P_INTERROREPRES`, `dbo.P_INTERRORESS`, `dbo.P_INTERROSTO`, `dbo.P_INTERROSTONOMENCL`, `dbo.P_INTERROTAR`, `dbo.P_INTERROTARNOMENCL`, `dbo.P_INTSTATART`, `dbo.P_LETTRAGE`, `dbo.P_LIBELLECPTA`, `dbo.P_LITIGE`, `dbo.P_ORGAART`, `dbo.P_ORGASTO`, `dbo.P_ORGATIERS`, `dbo.P_PARAMETRELIVR`, `dbo.P_PERIOD`, `dbo.P_PROJETAFF`, `dbo.P_PROJETFAB`, `dbo.P_RAPPEL`, `dbo.P_REAPPRO`, `dbo.P_RECHDOC`, `dbo.P_RECHLIG`, `dbo.P_REGISTRE`, `dbo.P_REGULINV`, `dbo.P_REGULR`, `dbo.P_REMISEBANQUE`, `dbo.P_RESILIATION`, `dbo.P_RESOLUTION`, `dbo.P_RESULTAT`, `dbo.P_SCDCLAVIER`, `dbo.P_SERVICECPTA`, `dbo.P_SOUCHEACHAT`, `dbo.P_SOUCHEINTERNE`, `dbo.P_SOUCHEVENTE`, `dbo.P_STATISTIQUE`, `dbo.P_TIERS`, `dbo.P_TRACABILITE`, `dbo.P_UNITE`, `dbo.P_VALIDPLGLOBALE`, `dbo.P_VALIDPLUNITAIRE`, `dbo.cbMessage`, `dbo.cbNotification`, `dbo.cbRegFile`, `dbo.cbRegMessage`, `dbo.cbRegUser`, `dbo.cbSysAbonnement`, `dbo.cbSysLibre`, `dbo.cbSysLink`, `dbo.cbSysLogRecord`, `dbo.cbSysSite`, `dbo.cbUserSession`

## 5. Tables métier clés

### `dbo.F_DOCENTETE`

- Colonnes BIJOU-only : **16**
- Colonnes FOMICO-only : **0**
- Colonnes de type différent : **5**
- BIJOU-only : `Commentaires`, `DO_AdressePaiement`, `DO_Conversion`, `DO_DocType`, `DO_FactureFile`, `DO_MontantRegle`, `DO_MotifDevis`, `DO_NetAPayer`, `DO_PaiementLigne`, `DO_RefPaiement`, `DO_TotalHTNet`, `DO_TotalTTC`, `DO_TypeCalcul`, `Divers`, `cbCreation`, `cbCreationUser`

| Colonne | BIJOU | FOMICO |
|---|---|---|
| `DO_Piece` | `varchar(13)` | `varchar(9)` |
| `DO_PieceOrig` | `varchar(13)` | `varchar(9)` |
| `cbDO_Piece` | `varbinary(14)` | `varbinary(10)` |
| `cbDO_PieceOrig` | `varbinary(14)` | `varbinary(10)` |
| `cbModification` | `datetime(8)` | `smalldatetime(4)` |

### `dbo.F_DOCLIGNE`

- Colonnes BIJOU-only : **6**
- Colonnes FOMICO-only : **0**
- Colonnes de type différent : **12**
- BIJOU-only : `Colisage`, `Commentaires`, `DO_DocType`, `Unit� de colisage`, `cbCreation`, `cbCreationUser`

| Colonne | BIJOU | FOMICO |
|---|---|---|
| `DL_PieceBC` | `varchar(13)` | `varchar(9)` |
| `DL_PieceBL` | `varchar(13)` | `varchar(9)` |
| `DL_PieceDE` | `varchar(13)` | `varchar(9)` |
| `DL_PiecePL` | `varchar(13)` | `varchar(9)` |
| `DO_Piece` | `varchar(13)` | `varchar(9)` |
| `EU_Enumere` | `varchar(35)` | `varchar(21)` |
| `cbDL_PieceBC` | `varbinary(14)` | `varbinary(10)` |
| `cbDL_PieceBL` | `varbinary(14)` | `varbinary(10)` |
| `cbDL_PieceDE` | `varbinary(14)` | `varbinary(10)` |
| `cbDL_PiecePL` | `varbinary(14)` | `varbinary(10)` |
| `cbDO_Piece` | `varbinary(14)` | `varbinary(10)` |
| `cbModification` | `datetime(8)` | `smalldatetime(4)` |

### `dbo.F_COMPTET`

- Colonnes BIJOU-only : **29**
- Colonnes FOMICO-only : **2**
- Colonnes de type différent : **3**
- BIJOU-only : `Actionnaire Pal`, `CAL_No`, `CT_DeliveryDay01`, `CT_DeliveryDay02`, `CT_DeliveryDay03`, `CT_DeliveryDay04`, `CT_DeliveryDay05`, `CT_DeliveryDay06`, `CT_DeliveryDay07`, `CT_ExclureTrait`, `CT_GDPR`, `CT_OrderDay01`, `CT_OrderDay02`, `CT_OrderDay03`, `CT_OrderDay04`, `CT_OrderDay05`, `CT_OrderDay06`, `CT_OrderDay07`, `CT_Prospect`, `Capital social`, `Date cr�ation soci�t�`, `Date n�gociation r�glement`, `Fin validit� carte fid�lit�`, `Points fid�lit� restants`, `Score Banque de France`, `Total points fid�lit�`, `cbCAL_No`, `cbCreation`, `cbCreationUser`
- FOMICO-only : `CT_CessionCreance`, `CT_DateCreate`

| Colonne | BIJOU | FOMICO |
|---|---|---|
| `CG_NumPrinc` | `varchar(13)` | `varchar(13)` |
| `CT_Intitule` | `varchar(69)` | `varchar(35)` |
| `cbModification` | `datetime(8)` | `smalldatetime(4)` |

### `dbo.F_ARTICLE`

- Colonnes BIJOU-only : **8**
- Colonnes FOMICO-only : **1**
- Colonnes de type différent : **1**
- BIJOU-only : `1�re commercialisation`, `AR_Exclure`, `AR_InterdireCommande`, `Marque commerciale`, `Objectif / Qt�s vendues`, `Pourcentage teneur en or`, `cbCreation`, `cbCreationUser`
- FOMICO-only : `AR_DateCreation`

| Colonne | BIJOU | FOMICO |
|---|---|---|
| `cbModification` | `datetime(8)` | `smalldatetime(4)` |

### `dbo.F_TAXE`

- Colonnes BIJOU-only : **2**
- Colonnes FOMICO-only : **0**
- Colonnes de type différent : **1**
- BIJOU-only : `cbCreation`, `cbCreationUser`

| Colonne | BIJOU | FOMICO |
|---|---|---|
| `cbModification` | `datetime(8)` | `smalldatetime(4)` |

### `dbo.F_COMPTEG`

- Colonnes BIJOU-only : **5**
- Colonnes FOMICO-only : **1**
- Colonnes de type différent : **1**
- BIJOU-only : `CG_LettrageSaisie`, `Derniere ecriture`, `Nb ecritures`, `cbCreation`, `cbCreationUser`
- FOMICO-only : `CG_DateCreate`

| Colonne | BIJOU | FOMICO |
|---|---|---|
| `cbModification` | `datetime(8)` | `smalldatetime(4)` |

### `dbo.P_PARAMETRECIAL`

- Colonnes BIJOU-only : **2**
- Colonnes FOMICO-only : **1**
- Colonnes de type différent : **0**
- BIJOU-only : `AR_Ref`, `P_Calendrier`
- FOMICO-only : `P_ImpressionValide`

### `dbo.F_JOURNAUX`

- Colonnes BIJOU-only : **4**
- Colonnes FOMICO-only : **0**
- Colonnes de type différent : **1**
- BIJOU-only : `JO_LettrageSaisie`, `JO_Protec`, `cbCreation`, `cbCreationUser`

| Colonne | BIJOU | FOMICO |
|---|---|---|
| `cbModification` | `datetime(8)` | `smalldatetime(4)` |

## 6. Écarts d'objets sur les tables communes

| Objet | BIJOU-only | FOMICO-only |
|---|---:|---:|
| Index | 12 | 3 |
| Clés étrangères | 11 | 1 |
| Triggers | 9 | 2 |

## 7. Impact sur le connecteur

### 7.1 Déjà tolérant aux écarts

Le code lit la liste réelle des colonnes avant de construire ses requêtes :

- `app/integration/sage/queries/invoices.py` : `DO_NetAPayer`, `cbCreation`, `cbModification`, `DO_TotalTTC`, `DO_Ref`, `DO_Valide`, `DO_ModeReglement`, `DO_Devise` sont testés via `_TABLE_COLUMNS` ;
- `app/integration/sage/queries/contacts.py` : `cbCreation` / `cbModification` testés via `tp_cols` ;
- `app/integration/sage/schema.py` et `writer.py` : découverte dynamique des colonnes `SFEC*`.

Ces lectures fonctionneront sur FOMICO.

### 7.2 À corriger

| Fichier | Ligne | Problème | Correctif |
|---|---|---|---|
| `app/integration/sage/writer.py` | ~194 | `INSERT INTO F_DOCENTETE` écrit `DO_NetAPayer` en dur, colonne absente dans FOMICO | construire la liste de colonnes dynamiquement (comme la lecture SFEC) |
| `scripts/seed_sage_invoices.py` | ~275, ~307 | `INSERT` écrit `DO_DocType`, `DO_TotalHTNet`, `DO_NetAPayer`, `DO_MontantRegle` en dur, absents dans FOMICO | filtrer les colonnes selon `INFORMATION_SCHEMA.COLUMNS` |

### 7.3 Contraintes de longueur

| Colonne | BIJOU | FOMICO | Conséquence |
|---|---|---|---|
| `F_DOCENTETE.DO_Piece` | `varchar(13)` | `varchar(9)` | numéros limités à 9 caractères côté FOMICO |
| `F_DOCENTETE.cbDO_Piece` | `varbinary(14)` | `varbinary(10)` | idem |
| `F_COMPTET.CT_Intitule` | `varchar(69)` | `varchar(35)` | noms de tiers tronqués à 35 |
| `F_DOCLIGNE.EU_Enumere` | `varchar(35)` | `varchar(21)` | unités limitées à 21 |
| `F_DOCENTETE.cbModification` | `datetime` | `smalldatetime` | granularité à la minute |

## 8. Recommandations

1. **Centraliser la détection de colonnes** dans un helper unique (`app/integration/sage/schema.py`) et l'utiliser dans `writer.py` et le script de seed.
2. **Rendre les `INSERT` adaptatifs** : ne jamais coder une colonne optionnelle en dur.
3. **Valider les longueurs** avant écriture (`DO_Piece` ≤ 9 sur FOMICO, `CT_Intitule` ≤ 35).
4. **Ajouter un test de non-régression** exécuté sur les deux schémas (fixture de colonnes réduite simulant FOMICO).
5. **Documenter les modules absents** (immobilisations, lots, cessions) pour éviter toute requête sur ces tables.

## 9. Annexe — méthode de reproduction

```sql
-- Volumétrie
SELECT 'T', s.name, t.name FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id;
SELECT 'C', s.name, t.name, c.column_id, c.name, ty.name, c.max_length,
       c.precision, c.scale, c.is_nullable, c.is_identity
FROM sys.tables t
JOIN sys.schemas s ON s.schema_id=t.schema_id
JOIN sys.columns c ON c.object_id=t.object_id
JOIN sys.types ty ON ty.user_type_id=c.user_type_id;
-- Index / FK / triggers : vues système équivalentes (sys.indexes, sys.foreign_keys, sys.triggers)
```

Les métadonnées ont été extraites via `sqlcmd` sur l'instance `WIN-LA0299HF4VL\SQLEXPRESS`, avec `COLLATE DATABASE_DEFAULT` pour neutraliser le conflit `Latin1_General_CI_AS_KS_WS` / `French_CI_AS`.

> Note : certains noms de colonnes accentués peuvent apparaître mal encodés dans l'extraction (`sqlcmd`/codepage), sans incidence sur la comparaison.
