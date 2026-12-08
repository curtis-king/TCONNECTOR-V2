# Modèle de facture « classique » (FOMICO) et logo téléversable

Date : 2026-12-01 · Branche : `feat/diagnostic-contraintes-sfec`
Suite de [2026-12-01-pied-de-page-modifiable.md](2026-12-01-pied-de-page-modifiable.md).

## Demande

Le format des factures du connecteur (modèle Sage « Facture cpta », hérité du client
Bernabé) est éloigné de celui du client actuel FOMICO
(`TOPINFO/remarques du clients/.../FACTURE N100240779 Congo Terminal.pdf`).
Il faut aussi un champ pour que le client remplace son logo par une image de son choix.

## Écart constaté (modèle Sage vs modèle FOMICO)

| Élément | Modèle Sage (avant) | Modèle FOMICO |
|---|---|---|
| Titre | « Facture cpta » + code-barres + bandeau Numéro/Date/Compte/Référence | « FACTURE N° … » souligné, sans code-barres |
| Infos | dans le bandeau | Date / Editée par / Réf à gauche |
| Client | texte aligné à droite | bloc encadré : nom, ville, « Référence Client : … » |
| Tableau | 11 colonnes (réf, nb, cond, poids, remise…) | 6 colonnes : Item, Article, Qté, Unité, Prix Net HT, Montant Total Net HT, en-tête rouge |
| Mentions | CGV en bas | lignes encadrées sous le tableau (parité €/CFA, pénalités) + « Voir les conditions générales de ventes » |
| Totaux | tableau fiscal à codes (1, 202, 203) + NET A PAYER | encadré : Prix Total H.T / TVA (18%) / CA (5%) / Prix Total TTC, libellés sur fond rouge |
| Signatures, euro, conditions de règlement | oui | non |
| Pied de page | bandeau Bernabé | texte centré (RCCM, NUI, CNSS, banque) + téléphone/adresse à gauche + « Page x sur y » |

## Ce qui a été fait

Un second modèle, **classique**, s'ajoute au modèle Sage. Le choix se fait dans `/config`
(`company.invoice_layout` : `sage` par défaut, `classique`). Le modèle Sage n'a pas changé.

| Fichier | Rôle |
|---|---|
| `app/domain/invoice_classique.py` (nouveau) | Réglages et calculs partagés : choix du modèle, couleur d'accent (`#rrggbb`, rouge par défaut), mentions, lignes de totaux. |
| `app/domain/pdf.py` | `_generate_invoice_pdf_classique()` (PDF reportlab), `classique_footer_data()`, pied de page du modèle ; `generate_invoice_pdf()` aiguille vers le bon modèle ; le canvas numéroté accepte un libellé de page et une position. |
| `app/web/templates/dashboard/print_classique.html` (nouveau) | Même modèle pour l'impression navigateur. |
| `app/web/routes/dashboard.py` | `print_certified` choisit le gabarit selon le modèle configuré. |
| `app/web/routes/config.py` | `POST /api/config/logo`, `POST /api/config/logo/reset`, `GET /config/logo` ; validation de `invoice_layout` et `invoice_accent_color`. |
| `app/web/templates/config/index.html` | Section « Logo et modèle de facture » : envoi / retrait du logo avec aperçu, choix du modèle, couleur, mentions. |
| `tests/test_invoice_layout_classique.py` (nouveau) | 11 tests (modèle, couleur, totaux, PDF des deux modèles, logo, impression navigateur, page `/config`). |

### Choix de conception

- **Certification SFEC conservée** : date, numéro et QR restent sur la facture (en bas à gauche),
  car ils sont obligatoires sur une facture certifiée. Leur modèle d'origine ne les montrait pas
  (facture antérieure à la certification).
- **Totaux** : TVA 18 % et 5 % affichées seulement si non nulles ; « CA (5%) » est le centime
  additionnel (taux lu par `cent_tax_rate()`, réglage `cent_tax_rate` de la base) ; timbre électronique si présent. Toute
  différence entre le TTC et HT + taxes connues apparaît en « Autres taxes », pour que l'encadré
  retombe toujours sur le TTC imprimé (cas de la taxe supplémentaire 3 %).
- **Mentions** : champ libre `invoice_mentions` (une par ligne), car la mention FOMICO sur la
  parité €/CFA et les pénalités est propre au client.
- **Logo** : le fichier envoyé est contrôlé avec Pillow (vrai format image PNG/JPEG/WEBP/GIF, 5 Mo
  maximum), réduit à 1200 px et enregistré en PNG dans `data/branding/logo.png` ; `config.json` ne
  garde que le chemin (`company.logo_file_name`). « Retirer » supprime le fichier et revient au
  logo livré avec l'application. Le logo sert aux deux modèles et aux tickets.

## Erreurs rencontrées et corrigées

1. **Titre « Facture cpta N° … » sur le nouveau modèle.** Premier aperçu PDF : le titre reprenait
   `DOC_TITLE_FACTURE`, qui est le nom du modèle Sage. Corrigé : le modèle classique écrit
   « FACTURE » / « AVOIR ».
2. **Test de contrôle du nombre de routes en échec** (`tests/test_smoke.py`, 105 attendues, 108
   trouvées) : les 3 routes de logo sont nouvelles. Compteur mis à 108.
3. **Divergence logo PDF / HTML (risque évité).** L'impression navigateur donne la priorité à
   `company.logo_base64`, le PDF l'ignore. Un logo envoyé vide donc `logo_base64`, sinon les deux
   sorties auraient affiché des logos différents.
4. **Test du logo qui aurait écrit dans le vrai dossier `data/`.** Les tests utilisent une copie
   isolée de `config.json`, mais `data_dir()` pointe sur le projet. Le test redirige `_logo_dir`
   vers un dossier temporaire.
5. **Outils de la machine.** `python` n'existe pas (seulement `python3` et `.venv/bin/python`) :
   un premier script de modification n'a rien appliqué et a été relancé avec `python3`.

6. **Restes d'un autre client (Bernabé / Alucongo / Mr.B).** Signalé par l'utilisateur : le pied de
   page affichait des coordonnées Bernabé. Recherche dans tout le code : le logo livré par défaut
   (`static/branding/logo.png`) était celui de Bernabé / Alucongo / Mr.B et s'imprimait dès qu'aucun
   logo n'était configuré ; le logo de groupe `yeshi.png` ; le slogan, les sites, les mentions légales
   et les banques en dur ; les couleurs marine et rouge du pied du modèle Sage. Tout est retiré :
   plus aucun logo livré par défaut (sans logo configuré, la facture affiche le nom de la société),
   pied dérivé de `/config`, couleur du filet = couleur d'accent de la société.
   Les fichiers `static/branding/logo.png` et `yeshi.png` restent dans Git mais ne sont plus utilisés :
   à supprimer si le dépôt ne doit plus contenir les logos de l'autre client.

## Données FOMICO enregistrées dans `config.json` (relevées sur leurs factures)

Section `company`, fichier local (ignoré par Git) : nom FOMICO, adresse 1 Rue de la Piscine (Diata),
Brazzaville, Congo, téléphones 05 683 47 47 / 06 406 33 44, RCCM CG-BZV-01-2021-B13-00240, régime
réel (résidence fiscale Makélékélé), site www.fomico-industries.com, e-mail
contact@fomico-industries.com (site web), modèle « classique », logo FOMICO (`data/branding/logo.png`),
mentions (parité €/CFA, pénalités), pied de page (RCCM, NUI, CNSS). `tax_number` n'a **pas** été
touché : il alimente `taxpayer_niu` vers SFEC.
Non renseigné : le compte bancaire (les 3 factures en montrent 3 différents : BCH, UBA, BPC, et la
lecture des chiffres n'est pas assez sûre pour les recopier).
Le site fomico-industries.com ne publie ni RCCM, NIU, capital, ni forme juridique ; son téléphone
(06 467 1313) diffère de celui des factures, ce sont les factures qui ont été retenues.

## Vérification

- `pytest` complet : tous les tests passent.
- Aperçus générés avec la vraie facture FOMICO N100240779 et leur logo : PDF reportlab et
  impression navigateur (Chromium headless). Ils reprennent la structure de leur modèle.
- Non vérifié : affichage de `/config` dans un navigateur (le serveur du port 3000 tourne avec
  l'ancien code et n'a pas été redémarré) ; impression papier réelle.

## Limites connues / reste à faire

- **Configuration FOMICO** : choisir « Classique » dans `/config`, envoyer le logo
  (`WhatsApp Image 2026-12-01 at 1.09.29 PM.jpeg`), saisir les mentions, remplir le pied de page
  (le CNSS se saisit à la main).
- **Pagination HTML** : « Page x sur y » utilise `@page` ; Chromium/Chrome l'affiche, Firefox
  ne l'affiche pas encore. Le PDF reportlab est exact.
- **Facture sur plusieurs pages** : le tableau se répète avec son en-tête (PDF), mais la mise en
  page n'a été validée que sur une page.
- **Factures sans TVA mais avec centime additionnel** : reporté (voir le premier document).
- **Date au format long** (`19/12/2024`) comme dans le modèle FOMICO ; le modèle Sage garde le
  format court.

## Évolution : TVA et CA toujours affichés, même à 0 (demande client)

Un client exonéré doit voir explicitement « TVA (18%) 0,00 XAF » et « CA (5%) 0,00 XAF » dans
l'encadré de totaux (mettre en évidence l'exonération). `total_rows()`
(`app/domain/invoice_classique.py`) imprime désormais ces deux lignes en permanence ; « TVA (5%) »,
« Timbre électronique » et « Autres taxes » restent conditionnelles (affichées seulement si non nulles).

- Portée : modèle classique uniquement (PDF et impression navigateur, qui partagent `total_rows()`).
  Le modèle Sage garde son tableau fiscal par codes.
- Affichage seulement : aucun calcul ni payload SFEC n'est modifié.
- Tests : `test_client_exonere_affiche_tva_et_ca_a_zero`, `test_pdf_client_exonere_imprime_tva_et_ca_a_zero`.
- Le sujet « centime additionnel sans TVA » (calcul, pas affichage) reste reporté : le centime vaut
  toujours 5 % de la TVA collectée, donc 0 pour une facture exonérée.

## Évolution : bas de facture collé à la ligne du pied (demande client)

Modèle de référence fourni : `MODELE FACTURE .pdf`. Tout ce qui suit le tableau, à partir de
« Voir les conditions générales de ventes » inclus (mentions, certification/QR, totaux, montant en
lettres), doit être contre la ligne rouge du pied de page, au lieu de suivre le tableau en laissant
un vide en bas.

- **PDF** (`_generate_invoice_pdf_classique`) : le tableau est construit en dernier. On mesure la hauteur
  de tout le reste de la page, et la ligne de remplissage du tableau absorbe l'espace libre, de sorte
  que le bloc du bas finit à ~2 mm du pied. Le résultat est identique avec 1 ou 12 lignes.
- **Impression navigateur** (`print_classique.html`) : le tableau est dans un conteneur flexible qui
  occupe l'espace libre ; l'ancien espaceur avant le pied est supprimé.
- Marges réduites entre le bloc du bas et le pied (2 à 3 mm).
- Test : `test_bas_de_facture_colle_au_pied_de_page` (position verticale du bas identique à 1 et à 12 lignes).

### Erreur corrigée en route
Premier essai HTML : le bloc du bas était bien ancré, mais le cadre du tableau ne s'étirait pas
(filets verticaux arrêtés après la dernière ligne), car `height:100%` sur un tableau dans un
conteneur flex n'est pas pris en compte. Corrigé en passant le conteneur en `flex` colonne et le
tableau en `flex: 1 1 auto`.

### Limites
- Facture de plusieurs pages : l'ancrage vaut pour la dernière page seulement ; le bloc du bas suit
  le tableau (comportement normal d'un document multi-pages).
- Le modèle de référence a d'autres différences de style, non reprises (titre « FACTURE » rouge en
  grand à droite, ligne rouge sous l'en-tête, bloc client avec liseré rouge, lignes grises sans
  filets verticaux, encadré « Exonéré » à la place de TVA/CA à 0). À traiter si le client veut ce
  modèle exactement.

## Évolution : numéro de facture à la hauteur du logo, lignes TVA / CA à 0 neutres (demande client)

### Demandes
1. « FACTURE N° 100211214 » doit être **à la même ligne que le logo**.
2. Les lignes « TVA (18%) 0,00 XAF » et « CA (5%) 0,00 XAF » doivent avoir un **fond blanc** et un texte **noir gras**.
3. Question : le rectangle client prend-il en compte le NIU, le RCCM, etc. ?

### Réponse à la question 3 (rectangle client du modèle classique)
Affichés : **nom, adresse, NIU, téléphone, « Référence Client » (code tiers)**.
**Non affichés : RCCM, e-mail, ville.**
- NIU : lu dans Sage via `CT_NIU` s'il existe, sinon `CT_Identifiant`. Sur la base de test, `CT_NIU` n'existe pas et
  11 clients sur 44 ont `CT_Identifiant` renseigné.
- RCCM : **aucune source de données**. `CT_Siret` est vide pour tous les clients de test ; le champ `recipient_rccm`
  existe côté SFEC (SQLite et payload) mais n'est jamais rempli depuis Sage. L'afficher demande d'abord de choisir
  dans quelle colonne Sage le client saisit le RCCM.
- E-mail et ville : disponibles dans Sage et lus, mais pas imprimés dans le rectangle (non demandés).

### Réalisé
- **Titre** : centré verticalement sur la hauteur du logo (PDF : cellule en `VALIGN MIDDLE`, espaceur de 12 mm supprimé ;
  impression navigateur : `.head-row td { vertical-align: middle }`). Avant, le titre était posé à environ 3 mm au-dessus du milieu.
- **Lignes neutres** : `total_rows()` renvoie maintenant des 4-uplets `(libellé, montant, est_total, neutre)`. « TVA (18%) » et « CA »
  sont `neutre` quand leur montant vaut 0 : libellé en fond blanc, texte noir gras (le montant l'était déjà). **Choix** : quand la taxe
  n'est pas nulle, le libellé garde la couleur d'accent (comme sur le modèle FOMICO) ; si le client veut toujours le blanc, c'est un
  changement d'une ligne.
- Fichiers : `app/domain/invoice_classique.py`, `app/domain/pdf.py`, `app/web/templates/dashboard/print_classique.html`.

### Erreur corrigée en route
**Test « bas de facture collé au pied » (étape précédente) non probant.** La fonction de test `_y_of` lisait seulement la matrice
de texte locale `tm` et non la position absolue `cm + tm` : le test pouvait passer sans rien prouver. Découvert en écrivant le test
de position du titre. Corrigé (position absolue) et revérifié : « Voir les conditions » à 157,4 pt et « Prix Total TTC » à 82,5 pt
du bas de page, **identiques avec 1 ou 12 lignes** ; l'ancrage est donc bien réel.

### Vérification
- Suite complète : tous les tests passent (2 nouveaux : titre à la hauteur du logo, TVA/CA neutres ; 3 tests de totaux adaptés
  aux 4-uplets).
- Rendu vérifié visuellement en PDF (facture exonérée avec le logo FOMICO) et en impression navigateur (Chromium).
- Non vérifié : impression papier réelle ; serveur du port 3000 à redémarrer.
