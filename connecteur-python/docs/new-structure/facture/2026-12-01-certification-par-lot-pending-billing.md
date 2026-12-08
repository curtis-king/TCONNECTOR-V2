# Certification par lot : lignes sélectionnables sur /pending et /billing

Date : 2026-12-01 · Branche : `feat/diagnostic-contraintes-sfec`

## Demande
« Pour les étapes 6 et 8, la certification par lot au niveau `/pending` et `/billing`. Fais en sorte que les
lignes soient sélectionnables afin de certifier à souhait quand la certification automatique est désactivée. »

**Interprétation retenue** : l'outil de certification par lots du plan (étape 7), côté interface. Les étapes 6
(backfill du miroir) et 8 (audit des 362 `CERTIFIE`) **ne sont pas faites** ; seule la capacité de certifier une
sélection à la main est livrée.

## Constat de départ
- Il n'existait **aucun réglage** « certification automatique » : la passe automatique tourne dès que SFEC est actif.
  Deux endroits certifient sans action de l'utilisateur : `engine._auto_certify_invoices_locked` (factures Sage) et
  `bidirectional.certify_pending_pos_invoices` (reprise des factures POS en attente).
- `/pending` : un bouton « Certifier » par ligne, sans sélection. `/billing` : idem, liste chargée en JavaScript.

## Livré

### 1. Réglage `sfec.auto_certify` (défaut : activé, donc rien ne change pour l'existant)
- `app/config/manager.py` : `auto_certify_enabled()` (absent = vrai ; accepte les booléens et `"false"`).
- `app/sync/engine.py` : la passe automatique s'arrête **avant toute recherche SFEC** quand le réglage est faux.
- `app/sync/bidirectional.py` : la reprise automatique des factures POS est ignorée dans le même cas.
- `/config` onglet SFEC : liste « Certification automatique » (Oui / Non, à la demande), enregistrée par `/api/config/sfec`.

### 2. Sélection et lot (JavaScript partagé, `app/web/static/js/app.js`)
- `batchRunSequential` : traite les éléments **un par un**, dans l'ordre, **sans s'arrêter sur une erreur** ; bouton
  « Arrêter » (arrêt après la facture en cours).
- `batchLaunch` : confirmation (nombre, **environnement Sandbox ou Production**), progression « Certification 3 / 12 : FA0003 »,
  résumé final (réussies / échecs avec le **motif de chaque échec**).
- Une seule requête à la fois, via l'endpoint existant `/api/sfec/certify` : **aucune nouvelle route, aucun nouveau droit**
  (le droit `sfec.certifier` s'applique comme pour le bouton « Certifier » d'une ligne).

### 3. `/pending` (`dashboard.py`, `pending.html`)
- Case à cocher sur chaque ligne + case « tout sélectionner » (état partiel géré), compteur, « Effacer la sélection ».
- Tableau « en attente » : **Certifier la sélection**. Tableau « à surveiller » : **Relancer la sélection**
  (`/api/sfec/relancer`).
- Badge « Certification automatique : activée / désactivée » et environnement SFEC affichés.
- Cases inactives si SFEC est désactivé ou sans clé API.

### 4. `/billing` (`billing.py`, `billing/list.html`)
- Colonne de cases à cocher ; **cochable seulement** si la facture est certifiable (ni `CERTIFIE`/`DEJA_CERTIFIE`, ni
  `A_SURVEILLER`, ni `EN_COURS`, ni « Sage en attente », ni brouillon) ; les autres ont une case grisée avec une info-bulle.
- La sélection est conservée **entre les pages et les filtres** (stockée par identifiant, hors du DOM).
- Certification : Sage par numéro (`by: numero`), facture locale par `INV-<id>` ; **les avoirs passent après les ventes**.
- Après le lot : les factures certifiées sortent de la sélection ; **les échecs et les non traitées restent cochées**.

## Erreurs rencontrées et corrigées
1. **« Tout sélectionner » ne retenait qu'une facture sur /billing.** Trouvé par le test navigateur : le rafraîchissement du
   compteur, appelé dans la boucle, recalculait (et décochait) la case maître, donc les cases suivantes se décochaient.
   Corrigé : l'état de la case est lu avant la boucle et le rafraîchissement n'a lieu qu'une fois à la fin.
2. **Faille d'injection préexistante sur /pending.** Les boutons « Certifier » et « Surveiller » de chaque ligne insèrent
   l'identifiant de la facture, issu de Sage, **sans échappement** dans un `onclick`. Un numéro de pièce contenant du HTML
   aurait injecté du code dans la page. Détecté par mon test d'échappement ; corrigé avec le même procédé que « Relancer »
   (`_esc(json.dumps(...))`).
3. **Mon premier jet de /pending** avait perdu les balises `<tr>` / `</tr>` et laissé une ligne inutile ; relu et nettoyé avant
   les tests.
4. **Rechargement automatique qui effaçait les échecs.** La page se rechargeait 4 s après le lot, ce qui supprimait le
   tableau des motifs. Désormais elle ne se recharge seule que si **tout** a réussi ; sinon un bouton « Recharger la liste »
   apparaît.
5. **Compteur affiché « ( 2 ) »** à cause de l'espacement des boutons ; libellé regroupé dans un seul `<span>`.

## Vérification
- 596 tests réussis, 1 ignoré (19 nouveaux : `tests/test_batch_certification_ui.py`).
- Lanceur JavaScript exécuté par `node` : ordre conservé, **jamais deux certifications en parallèle**, poursuite après erreur
  ou exception réseau, arrêt, liste vide.
- Scénario réel dans **Chromium sans interface** avec une API factice : 3 cases cochables / 2 grisées, « tout sélectionner » = 3,
  appels dans l'ordre `FA1` (Sage), `INV-4` (web), `AV3` (avoir), échec signalé avec son motif, seule la facture en échec reste
  sélectionnée.
- `/pending` : capture d'écran vérifiée (cases, case maître partielle, compteur, badge).
- Les scripts incrustés de `/pending` et `/billing` sont validés comme JavaScript correct (test permanent).
- **Non vérifié** : le serveur du port 3000 tourne avec l'ancien code (à redémarrer) ; aucune certification SFEC réelle n'a été
  lancée ; `/billing` n'a pas été testée avec le vrai serveur et la vraie base.

## À savoir avant de s'en servir
- Pour passer en mode manuel : **/config → SFEC → Certification automatique : Non**, puis Sauvegarder. Le réglage n'a pas
  été modifié dans le `config.json` de l'installation (défaut : automatique).
- **Ce lot certifie avec les règles actuelles.** L'ancrage comptable (`sfec.accounting_anchor`) est toujours désactivé : les 124
  factures `A_SURVEILLER` continueront d'être refusées par la validation (nom, TTC, lignes à 0). Ne pas les certifier en lot
  avant l'arbitrage du comptable et l'activation de l'ancrage ; le bouton « Contraintes SFEC » de chaque ligne en donne le motif.
- Une certification SFEC est **définitive** : la confirmation affiche le nombre de factures et l'environnement (Sandbox / Production).
- En mode manuel, la passe automatique ne vérifie plus non plus, d'elle-même, si une facture a été certifiée directement sur SFEC ;
  cette vérification a toujours lieu au moment où on certifie une facture (`certify_single`).
- **La certification d'un ticket POS au moment de la vente n'est pas concernée** par ce réglage (certification en temps réel
  à l'encaissement) ; seule sa reprise automatique en cas d'échec est désactivée.
- Un utilisateur sans le droit `sfec.certifier` voit chaque ligne échouer avec un refus d'accès (même comportement que le
  bouton « Certifier » d'une ligne).

## Reste à faire
- Étape 6 (backfill de `montant_ttc` / `montant_restant` du miroir) et étape 8 (audit des 362 `CERTIFIE`) : non commencées.
- Éventuel : une sélection « tout » sur plusieurs pages de `/pending` (aujourd'hui, par page de 100).
