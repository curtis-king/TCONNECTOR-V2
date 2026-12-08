# Pied de page des factures modifiable depuis /config

Date : 2026-12-01 · Branche : `feat/diagnostic-contraintes-sfec`

## Demande

Remarque du client FOMICO (`TOPINFO/remarques du clients/fomico.txt`) :
« Certaines mentions de la facture doivent être modifiables, surtout le pied de page. »
Le pied de page doit être synchronisé avec les informations de la page `/config`.

## Constat

Le bandeau de bas de facture était écrit en dur dans `app/domain/pdf.py`
(`FOOTER_SLOGAN`, `FOOTER_SITES`, `FOOTER_LEGAL`, `FOOTER_BANKS`) et reprenait les
données d'Alucongo Bernabé. Rien ne permettait de le changer sans toucher au code.
Seul `company.invoice_footer` existait dans `/config`, et il alimente uniquement les
lignes CGV du gabarit d'impression, pas le bandeau.

## Modifications

| Fichier | Changement |
|---|---|
| `app/domain/pdf.py` | `footer_texts(company)` lit `company.footer_slogan / footer_sites / footer_legal / footer_banks`. `invoice_footer(company)` s'appuie dessus. Helpers `footer_sites_to_text` / `footer_sites_from_text`. |
| `app/web/routes/config.py` | Les 4 clés sont acceptées par `POST /api/config/company`, et leurs valeurs sont fournies au gabarit. Ajout de la valeur `website` (le champ existait en config mais pas dans le formulaire). |
| `app/web/templates/config/index.html` | Section « Pied de page des factures » (slogan, mentions légales, banques, sites), champ « Site web », bouton « Remplir depuis les informations société ». |

`invoice_footer()` est la source unique du bandeau : le PDF (reportlab) et l'impression
navigateur (`dashboard/print.html`) en bénéficient sans autre changement.

## Règles de comportement

- Clé `footer_*` **absente** de `config.json` : bloc dérivé des informations société de `/config` (nom, NIU, RCCM, régime, banque, téléphone, adresse, site web). **Aucun texte n'est écrit en dur** (voir « Erreur corrigée » ci-dessous).
- Clé présente mais **vide** : le bloc correspondant est masqué.
- Mentions légales et banques : une entrée par ligne ; `**texte**` met en gras.
- Sites : une ligne par site, `Nom | téléphone | email | adresse | site web` (champs vides ignorés).
- Le bouton « Remplir depuis les informations société » recopie nom, NIU, RCCM, régime,
  banque, téléphone, email et adresse dans les champs du pied de page. La synchronisation
  est donc à la demande, pas automatique, pour ne jamais écraser une saisie.

## Vérification

- `pytest` complet : tous les tests passent.
- Contrôle direct de `invoice_footer()` : config vide = 2 sites / 3 lignes légales /
  3 banques (Bernabé) ; config FOMICO = slogan et sites masqués, légales et banque repris.
- **Non vérifié** : affichage de `/config` et PDF généré depuis l'interface. Le serveur du
  port 3000 tournait encore avec l'ancien code ; il doit être redémarré.

## Reste à faire

- Configurer FOMICO dans `/config` (bouton de remplissage, puis saisir le CNSS à la main :
  il n'y a pas de champ dédié).
- Logo du groupe en bas à droite : `footer_logo` retombe sur `yeshi.png` par défaut, et il
  n'existe aucun réglage pour le retirer.
- Mention « Nos prix sont établis à partir d'une valeur de conversion… / Pénalités de
  retard » : sur les factures FOMICO elle est au-dessus des totaux, pas dans le pied de
  page. À rattacher à « Notes facture » ou à un champ dédié (non vérifié).
- Disposition FOMICO (pied centré, « Tél / adresse » à gauche) différente du bandeau
  Bernabé : seuls les textes changent pour l'instant.

## Reporté

Factures sans TVA mais avec centime additionnel (même fichier de remarques) : à traiter
plus tard. État actuel : le centime vaut 5 % de la TVA collectée
(`app/domain/taxes.py`, `compute_tax_breakdown`), donc il est nul sur une facture exonérée.
La règle exacte reste à confirmer avec le client.

## Erreur corrigée (même jour, après retour de l'utilisateur)

La première version gardait comme valeurs par défaut le texte en dur d'Alucongo Bernabé
(`FOOTER_SLOGAN / SITES / LEGAL / BANKS`), pour ne pas changer le rendu d'une installation
existante. Conséquence sur l'installation FOMICO : `/config` affichait les adresses, e-mails,
NIU, RCCM et banques de Bernabé dans les champs, et l'enregistrement du formulaire les avait
**écrites dans `config.json`**. Corrigé :

- constantes `FOOTER_*` supprimées de `app/domain/pdf.py` ; le défaut est dérivé de la config société ;
- les valeurs Bernabé enregistrées dans `config.json` ont été remplacées par celles de FOMICO ;
- tests de non-régression (`tests/test_invoice_layout_classique.py`) : aucune marque d'une autre
  société ne doit apparaître dans le pied de page, le logo ou le PDF par défaut.

Leçon : un défaut ne doit jamais contenir de données d'un client précis.
