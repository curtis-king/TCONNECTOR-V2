"""Certification par lot : selection des lignes (/pending, /billing) et mode manuel.

`sfec.auto_certify = false` : rien n'est certifie tout seul, on certifie a la demande en
cochant des lignes. Le lanceur JavaScript (un par un, sans s'arreter sur une erreur) est
execute par `node`.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from app.config import manager as config_manager
from app.config.manager import auto_certify_enabled, get_config, save_config
from app.sync import engine
from app.web.routes import dashboard

APP_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "app", "web", "static", "js", "app.js")
NODE = shutil.which("node")


@pytest.fixture
def sfec_backup():
    original = dict(get_config().get("sfec", {}))
    yield
    cfg = get_config()
    cfg["sfec"] = original
    save_config(cfg)


def _set_sfec(**values):
    cfg = get_config()
    sfec = dict(cfg.get("sfec", {}))
    sfec.update(values)
    cfg["sfec"] = sfec
    save_config(cfg)


# ---------------------------------------------------------------------------
# Lanceur JavaScript (execute par node)
# ---------------------------------------------------------------------------
def _run_node(script):
    source = open(APP_JS, encoding="utf-8").read()
    start = source.index("/* BATCH-RUNNER-START */")
    end = source.index("/* BATCH-RUNNER-END */")
    code = source[start:end] + "\n" + script
    result = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(NODE is None, reason="node indisponible")
def test_lanceur_un_par_un_dans_l_ordre_et_continue_apres_une_erreur():
    out = _run_node("""
    var order = [], active = 0, maxActive = 0;
    var items = [{label:'A'},{label:'B'},{label:'C'},{label:'D'}];
    var run = batchRunSequential(items, function (it) {
      active++; maxActive = Math.max(maxActive, active); order.push(it.label);
      return new Promise(function (resolve, reject) {
        setTimeout(function () {
          active--;
          if (it.label === 'B') resolve({ok:false, message:'SFEC 422'});
          else if (it.label === 'C') reject(new Error('reseau'));
          else resolve({ok:true});
        }, 5);
      });
    });
    run.promise.then(function (st) {
      console.log(JSON.stringify({order: order, maxActive: maxActive, ok: st.ok, done: st.done,
        failed: st.failed.map(function (f) { return [f.item.label, f.message]; })}));
    });
    """)
    assert out["order"] == ["A", "B", "C", "D"]
    assert out["maxActive"] == 1  # jamais deux certifications en parallele
    assert out["ok"] == 2 and out["done"] == 4
    assert out["failed"] == [["B", "SFEC 422"], ["C", "reseau"]]


@pytest.mark.skipif(NODE is None, reason="node indisponible")
def test_lanceur_arret_apres_l_element_en_cours():
    out = _run_node("""
    var seen = [];
    var items = [{label:'A'},{label:'B'},{label:'C'}];
    var run = batchRunSequential(items, function (it) {
      seen.push(it.label);
      if (it.label === 'A') run.state.cancel();
      return Promise.resolve({ok:true});
    });
    run.promise.then(function (st) {
      console.log(JSON.stringify({seen: seen, done: st.done, stop: st.stop, total: st.total}));
    });
    """)
    assert out == {"seen": ["A"], "done": 1, "stop": True, "total": 3}


@pytest.mark.skipif(NODE is None, reason="node indisponible")
def test_lanceur_liste_vide_et_crochets():
    out = _run_node("""
    var events = [];
    var run = batchRunSequential([], function () { return Promise.resolve({ok:true}); },
      {onStart: function () { events.push('start'); }, onFinish: function (st) { events.push('finish:' + st.total); }});
    run.promise.then(function () { console.log(JSON.stringify(events)); });
    """)
    assert out == ["finish:0"]


def test_app_js_est_syntaxiquement_valide():
    if NODE is None:
        pytest.skip("node indisponible")
    subprocess.run([NODE, "-e", "new Function(require('fs').readFileSync(%r,'utf8'))" % APP_JS],
                   check=True, timeout=30)


# ---------------------------------------------------------------------------
# Reglage sfec.auto_certify
# ---------------------------------------------------------------------------
def test_auto_certify_actif_par_defaut_et_lecture_des_booleens():
    assert auto_certify_enabled({}) is True
    assert auto_certify_enabled({"auto_certify": True}) is True
    assert auto_certify_enabled({"auto_certify": False}) is False
    assert auto_certify_enabled({"auto_certify": "false"}) is False
    assert auto_certify_enabled({"auto_certify": "true"}) is True


def test_moteur_ne_certifie_rien_en_mode_manuel(monkeypatch, sfec_backup):
    class Reached(Exception):
        pass

    def boom():
        raise Reached()

    monkeypatch.setattr(engine, "_flush_pending_writes", lambda: None)
    monkeypatch.setattr(engine, "is_online", lambda: True)
    monkeypatch.setattr(engine, "_build_sfec_lookup", boom)

    _set_sfec(enabled=True, auto_certify=False)
    engine._auto_certify_invoices_locked()  # rendu avant toute recherche SFEC : pas d'exception

    _set_sfec(enabled=True, auto_certify=True)
    with pytest.raises(Reached):  # actif : la passe va bien jusqu'a la recherche SFEC
        engine._auto_certify_invoices_locked()


def test_reprise_des_factures_pos_ignoree_en_mode_manuel(monkeypatch, sfec_backup):
    from app.sync import bidirectional
    _set_sfec(enabled=True, auto_certify=False)
    monkeypatch.setattr("app.sync.connectivity.is_online", lambda: True)
    monkeypatch.setattr("app.integration.sfec.endpoints.certify_sqlite_invoice",
                        lambda inv: pytest.fail("aucune certification automatique en mode manuel"))
    assert bidirectional.certify_pending_pos_invoices() == {"certified": 0, "errors": 0}


def test_config_enregistre_auto_certify(client, sfec_backup):
    token = client.get("/api/csrf").get_json()["token"]
    for value, expected in (("false", False), ("true", True)):
        res = client.post("/api/config/sfec", json={"auto_certify": value},
                          headers={"X-CSRF-Token": token})
        assert res.get_json()["ok"] is True
        assert get_config()["sfec"]["auto_certify"] is expected
    html = client.get("/config").get_data(as_text=True)
    assert 'name="auto_certify"' in html


# ---------------------------------------------------------------------------
# Page /pending : lignes selectionnables
# ---------------------------------------------------------------------------
def _cache(numero="FA0001"):
    return {
        "sales_invoices": [{
            "id": "0-6-" + numero, "numero": numero, "statut_code": 2, "sfec_statut": "",
            "date_facture": "2026-11-01", "nom_tiers": "CLIENT TEST", "montant_ttc": 1000,
            "type_doc": "vente"}],
        "sfec_invoices": [], "pending_reasons": {},
    }


def _pending_html(client, monkeypatch, monitor=()):
    monkeypatch.setattr(dashboard, "get_cache", lambda: _cache())
    monkeypatch.setattr(dashboard.sqlite_db, "fetch_sfec_monitor_items", lambda: list(monitor))
    res = client.get("/pending")
    assert res.status_code == 200
    return res.get_data(as_text=True)


def test_pending_lignes_selectionnables(client, monkeypatch, sfec_backup):
    _set_sfec(enabled=True, use_sandbox=True, sandbox_api_key="cle-test", auto_certify=False)
    html = _pending_html(client, monkeypatch)
    assert 'id="tbl-pending"' in html
    assert re.search(r"<input type='checkbox' class='batch-cb' value='0-6-FA0001' "
                     r"data-numero='FA0001'[^>]*>", html)
    assert "disabled" not in re.search(r"<input type='checkbox' class='batch-cb'[^>]*>", html).group(0)
    assert 'class="batch-master"' in html
    assert "Certifier la selection" in html and "certifySelection()" in html
    assert "Certification automatique : desactivee" in html
    assert "Sandbox (test)" in html


def test_pending_certification_automatique_active_affichee(client, monkeypatch, sfec_backup):
    _set_sfec(enabled=True, use_sandbox=True, sandbox_api_key="cle-test", auto_certify=True)
    html = _pending_html(client, monkeypatch)
    assert "Certification automatique : activee" in html
    assert "batch-cb" in html  # la selection reste disponible


def test_pending_cases_inactives_si_sfec_inutilisable(client, monkeypatch, sfec_backup):
    _set_sfec(enabled=False)
    html = _pending_html(client, monkeypatch)
    box = re.search(r"<input type='checkbox' class='batch-cb'[^>]*>", html).group(0)
    assert "disabled" in box


def test_pending_tableau_a_surveiller_selectionnable(client, monkeypatch, sfec_backup):
    _set_sfec(enabled=True, use_sandbox=True, sandbox_api_key="cle-test")
    monitor = [{"numero": "FA0099", "motif": "Montant nul", "detected_at": "2026-11-02",
                "montant_ttc": 10, "tiers_nom": "X", "date_facture": "2026-11-01"}]
    html = _pending_html(client, monkeypatch, monitor)
    assert 'id="tbl-monitor"' in html
    assert re.search(r"class='batch-cb' value='FA0099' data-numero='FA0099'", html)
    assert "relancerSelection()" in html


def test_pending_echappe_les_numeros(client, monkeypatch, sfec_backup):
    _set_sfec(enabled=True, use_sandbox=True, sandbox_api_key="cle-test")
    cache = _cache("A'><script>x</script>")
    monkeypatch.setattr(dashboard, "get_cache", lambda: cache)
    monkeypatch.setattr(dashboard.sqlite_db, "fetch_sfec_monitor_items", lambda: [])
    html = client.get("/pending").get_data(as_text=True)
    assert "<script>x</script>" not in html


# ---------------------------------------------------------------------------
# Page /billing : lignes selectionnables
# ---------------------------------------------------------------------------
def test_billing_barre_et_colonne_de_selection(client, sfec_backup):
    _set_sfec(enabled=True, use_sandbox=True, sandbox_api_key="cle-test", auto_certify=False)
    html = client.get("/billing").get_data(as_text=True)
    assert 'id="bill-master"' in html and 'id="bill-go"' in html
    assert "certifyBillingSelection()" in html
    assert "Certification automatique : desactivee" in html
    assert "var BILL_READY=true;" in html
    assert 'colspan="14"' in html


def test_billing_sfec_inutilisable(client, sfec_backup):
    _set_sfec(enabled=False)
    html = client.get("/billing").get_data(as_text=True)
    assert "var BILL_READY=false;" in html
    assert "SFEC non utilisable" in html


def test_billing_regles_d_eligibilite_et_selection_entre_pages(client, sfec_backup):
    """Garde-fous du JS de la page : statuts non certifiables exclus, selection conservee."""
    _set_sfec(enabled=True, use_sandbox=True, sandbox_api_key="cle-test")
    html = client.get("/billing").get_data(as_text=True)
    for status in ("CERTIFIE", "DEJA_CERTIFIE", "A_SURVEILLER", "EN_COURS"):
        assert 'ss==="{}"'.format(status) in html
    assert 'sfec_pending_sage' in html and 'statut!=="brouillon"' in html
    # selection indexee par identifiant, hors du DOM : survit a la pagination et aux filtres
    assert "var billSel={}" in html
    # les avoirs sont certifies apres les ventes
    assert 'type_doc==="avoir"?1:0' in html


@pytest.mark.skipif(NODE is None, reason="node indisponible")
@pytest.mark.parametrize("url", ["/pending", "/billing"])
def test_scripts_incrustes_des_pages_sont_du_javascript_valide(client, monkeypatch, sfec_backup, url):
    _set_sfec(enabled=True, use_sandbox=True, sandbox_api_key="cle-test", auto_certify=False)
    monkeypatch.setattr(dashboard, "get_cache", lambda: _cache())
    monkeypatch.setattr(dashboard.sqlite_db, "fetch_sfec_monitor_items", lambda: [])
    html = client.get(url).get_data(as_text=True)
    scripts = [s for s in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S) if s.strip()]
    assert scripts
    for index, code in enumerate(scripts):
        result = subprocess.run([NODE, "-e", "new Function(require('fs').readFileSync(0,'utf8'))"],
                                input=code, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, "script #{} de {} invalide: {}".format(index, url, result.stderr[:400])


# ---------------------------------------------------------------------------
# Scenario reel dans un navigateur (Chromium sans interface) avec une API factice
# ---------------------------------------------------------------------------
CHROMIUM = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")

_FAKE_API = """<script>
window.__calls=[];window.confirm=function(m){window.__confirmMsg=m;return true;};window.alert=function(){};
var DATA=[
{id:1,numero:"FA1",source:"sage",statut:"valide",type_doc:"vente",sfec_statut:"",tiers_nom:"A",date_facture:"2026-11-01"},
{id:2,numero:"FA2",source:"sage",statut:"valide",type_doc:"vente",sfec_statut:"CERTIFIE",tiers_nom:"B",date_facture:"2026-11-02"},
{id:3,numero:"AV3",source:"sage",statut:"valide",type_doc:"avoir",sfec_statut:"",tiers_nom:"C",date_facture:"2026-11-03"},
{id:4,numero:"FA4",source:"web",statut:"valide",type_doc:"vente",sfec_statut:"ERREUR",tiers_nom:"D",date_facture:"2026-11-04"},
{id:5,numero:"FA5",source:"sage",statut:"brouillon",type_doc:"vente",sfec_statut:"",tiers_nom:"E",date_facture:"2026-11-05"}];
window.api=function(m,u,b){
 if(u.indexOf("/api/invoices/list")===0){return Promise.resolve({invoices:DATA,total:5,page:1,pages:1,limit:25,stats:null});}
 if(u==="/api/sfec/certify"){window.__calls.push(JSON.stringify(b));
   if(b.invoice_id==="INV-4"){return Promise.resolve({success:false,error:"recipient_name requis"});}
   return Promise.resolve({success:true,certification_number:"CERT"});}
 return Promise.resolve({});};
</script>"""

_DRIVE = """<script>
setTimeout(function(){
 var out={};
 var cbs=document.querySelectorAll("#inv-body input.batch-cb");
 out.selectables=cbs.length;
 out.disabled=document.querySelectorAll("#inv-body input[type=checkbox][disabled]").length;
 out.goDisabledAtStart=document.getElementById("bill-go").disabled;
 document.getElementById("bill-master").click();
 out.countAfterMaster=document.getElementById("bill-count").textContent;
 certifyBillingSelection();
 setTimeout(function(){
   out.calls=window.__calls;
   out.failures=document.getElementById("batch-status-billing").textContent.replace(/\\s+/g," ");
   out.selAfter=Object.keys(billSel);
   var pre=document.createElement("pre");pre.id="out";pre.textContent=JSON.stringify(out);document.body.appendChild(pre);
 },1500);
},500);
</script>"""


@pytest.mark.skipif(CHROMIUM is None or NODE is None, reason="chromium indisponible")
def test_billing_scenario_navigateur_selection_et_lot(client, tmp_path, sfec_backup):
    _set_sfec(enabled=True, use_sandbox=True, sandbox_api_key="cle-test", auto_certify=False)
    html = client.get("/billing").get_data(as_text=True)
    static = os.path.join(os.path.dirname(APP_JS), "..")
    html = html.replace('"/static/', '"file://{}/'.format(os.path.abspath(static)))
    marker = "<script>\nwindow.NATIVE_ALERTS = true;"
    assert marker in html
    html = html.replace(marker, _FAKE_API + marker, 1).replace("</body>", _DRIVE + "</body>")
    page = tmp_path / "billing.html"
    page.write_text(html, encoding="utf-8")

    dom = subprocess.run(
        [CHROMIUM, "--headless", "--disable-gpu", "--no-sandbox", "--virtual-time-budget=6000",
         "--dump-dom", "file://{}".format(page)],
        capture_output=True, text=True, timeout=60).stdout
    match = re.search(r'<pre id="out">(.*?)</pre>', dom, re.S)
    assert match, "le scenario n'a pas abouti"
    out = json.loads(re.sub(r"&quot;", '"', match.group(1)).replace("&amp;", "&"))

    assert out["selectables"] == 3 and out["disabled"] == 2  # certifiee et brouillon : non cochables
    assert out["goDisabledAtStart"] is True
    # « tout selectionner » retient bien TOUTES les lignes cochables (regression : n'en gardait qu'une)
    assert out["countAfterMaster"] == "3"
    # ventes d'abord, avoir a la fin ; Sage par numero, facture web par INV-<id>
    assert out["calls"] == ['{"invoice_id":"FA1","by":"numero"}', '{"invoice_id":"INV-4"}',
                            '{"invoice_id":"AV3","by":"numero"}']
    assert "2 reussie(s)" in out["failures"] and "1 en echec" in out["failures"]
    assert "recipient_name requis" in out["failures"]
    assert out["selAfter"] == ["4"]  # seule la facture en echec reste selectionnee
