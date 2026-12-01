var _alertTimers = {};
function showToast(msg, type) {
  type = type || "ok";
  var scanFeed = (type === "err") && (msg.indexOf("Code-barres inconnu") === 0 || msg.indexOf("Erreur scan") === 0);
  if (window.NATIVE_ALERTS && !scanFeed) { alert(msg); return; }
  if (window.POS_DIALOG_ALERTS && type === "err" && !scanFeed) {
    showDialog(msg, "err");
    return;
  }
  var zone = document.getElementById("alert-zone");
  if (!zone) return;
  var key = type + "::" + msg;
  var prev = null;
  for (var i = 0; i < zone.children.length; i++) {
    if (zone.children[i].getAttribute("data-key") === key) { prev = zone.children[i]; break; }
  }
  if (prev) { clearTimeout(_alertTimers[key]); zone.removeChild(prev); }
  var card = document.createElement("div");
  card.className = "alert-card alert-" + type;
  card.setAttribute("data-key", key);
  var icon = "✔";
  if (type === "info") icon = "i";
  else if (type === "warn") icon = "!";
  else if (type === "err") icon = "✖";
  card.innerHTML = '<span class="alert-icon">' + icon + '</span><span class="alert-msg"></span><button class="alert-x" role="button" aria-label="Fermer">×</button>';
  card.querySelector(".alert-msg").textContent = msg;
  var close = card.querySelector(".alert-x");
  close.onclick = function() { dismissAlert(card, key); };
  zone.appendChild(card);
  var delay = type === "warn" ? 7000 : (type === "err" ? 12000 : 3800);
  _alertTimers[key] = setTimeout(function() { dismissAlert(card, key); }, delay);
  while (zone.children.length > 4) {
    var old = zone.children[0];
    dismissAlert(old, old.getAttribute("data-key"));
  }
}
function dismissAlert(card, key) {
  if (!card) return;
  if (_alertTimers[key]) clearTimeout(_alertTimers[key]);
  delete _alertTimers[key];
  card.classList.add("alert-out");
  setTimeout(function() { if (card.parentNode) card.parentNode.removeChild(card); }, 260);
}
function showDialog(msg, type, title) {
  type = type || "info";
  var root = document.getElementById("dialog-root");
  if (!root) { root = document.createElement("div"); root.id = "dialog-root"; document.body.appendChild(root); }
  var icons = {ok: "✔", info: "i", warn: "!", err: "✖"};
  var t = title || (type === "err" ? "Erreur" : type === "warn" ? "Attention" : type === "ok" ? "Succes" : "Information");
  root.innerHTML = '<div class="alert-overlay" id="dlg-overlay">'
    + '<div class="alert-dialog alert-' + type + '" role="dialog" aria-modal="true">'
    + '<div class="alert-dialog-head"><span class="alert-dialog-icon">' + (icons[type] || "i") + '</span><span class="alert-dialog-title"></span></div>'
    + '<div class="alert-dialog-msg"></div>'
    + '<div class="alert-dialog-actions"><button class="btn" id="dlg-ok">OK</button></div>'
    + '</div></div>';
  root.querySelector(".alert-dialog-title").textContent = t;
  root.querySelector(".alert-dialog-msg").textContent = msg;
  var overlay = root.querySelector("#dlg-overlay");
  var dialog = root.querySelector(".alert-dialog");
  function close() {
    if (document.getElementById("dlg-ok")) document.removeEventListener("keydown", onKey);
    overlay.classList.add("alert-out");
    dialog.classList.add("alert-out");
    setTimeout(function() { if (root.parentNode) root.parentNode.removeChild(root); }, 200);
  }
  function onKey(e) { if (e.key === "Escape") close(); }
  document.addEventListener("keydown", onKey);
  root.querySelector("#dlg-ok").onclick = close;
  overlay.addEventListener("click", function(e) { if (e.target === overlay) close(); });
  var ok = root.querySelector("#dlg-ok");
  if (ok) ok.focus();
}
function checkConnectivity() {
  fetch("/api/connectivity").then(function(r){return r.json()}).then(function(d){
    var dot = document.getElementById("net-dot");
    var lbl = document.getElementById("net-label");
    if (d.online) {
      dot.className = "net-dot on";
      lbl.textContent = "EN LIGNE";
    } else {
      dot.className = "net-dot off";
      lbl.textContent = "HORS LIGNE";
    }
  }).catch(function(){
    document.getElementById("net-dot").className = "net-dot off";
    document.getElementById("net-label").textContent = "HORS LIGNE";
  });
}
checkConnectivity();
setInterval(checkConnectivity, 15000);
function api(m,u,b){function call(t){var h={"Content-Type":"application/json"};if(t){window.CSRF_TOKEN=t;h["X-CSRF-Token"]=t}return fetch(u,{method:m,headers:h,body:b?JSON.stringify(b):undefined}).then(function(r){if(r.status===401&&u.indexOf("/api/")===0){location.href="/login";throw new Error("session expiree")}return r.json().then(function(d){if((r.status===400||r.status===403)&&d&&d.error&&d.error.indexOf("CSRF")>=0&&!t){return fetch("/api/csrf").then(function(r){return r.json()}).then(function(x){return call(x.token)})}return d})})}if(window.CSRF_TOKEN)return call(window.CSRF_TOKEN);return fetch("/api/csrf").then(function(r){return r.json()}).then(function(d){return call(d.token)})}
function syncNow(){
  showToast("Sync en cours...","info");
  api("GET","/api/metrics").then(function(before){
    var base=before&&before.last_sync_at;
    api("POST","/api/sync").then(function(d){
      if(d&&d.ok===false){showToast(d.error||"Sync impossible","err");return}
      var started=Date.now(),attempts=0;
      function poll(){
        attempts++;
        setTimeout(function(){
          api("GET","/api/metrics").then(function(m){
            if(m&&m.last_sync_at&&m.last_sync_at!==base){
              showToast("Sync terminee","ok");setTimeout(function(){location.reload()},600);return
            }
            if(attempts>=30){showToast("Sync toujours en cours, verifiez plus tard","warn");return}
            poll();
          }).catch(function(){
            if(attempts>=30){showToast("Sync: etat indisponible","warn");return}
            poll();
          });
        },2000);
      }
      poll();
    });
  });
}
function switchTab(id){document.querySelectorAll(".tab-btn").forEach(function(b){b.classList.remove("active")});document.querySelectorAll(".tab-content").forEach(function(c){c.classList.remove("active")});document.getElementById("tab-btn-"+id).classList.add("active");document.getElementById("tab-"+id).classList.add("active")}
function saveForm(formId, url, next){var f=document.getElementById(formId);var d=new FormData(f);var obj={};d.forEach(function(v,k){obj[k]=v});api("POST",url,obj).then(function(r){if(r.ok){showToast("Sauvegarde OK","ok");if(next)next()}else{showToast("Erreur: "+(r.error||"inconnue"),"err")}}).catch(function(e){showToast("Erreur reseau: "+e,"err")})}
function toggleSidebar(){var s=document.querySelector(".sidebar");if(!s)return;var c=s.classList.toggle("collapsed");try{localStorage.setItem("tconn_sidebar",c?"1":"0")}catch(e){}}
(function(){try{if(localStorage.getItem("tconn_sidebar")==="1"){var s=document.querySelector(".sidebar");if(s)s.classList.add("collapsed")}}catch(e){}})();

/* ── Diagnostic des contraintes SFEC (lecture seule) ─────────────────── */
var _sfecLastReport = null;
var _sfecKeyHandler = null;

function _sfecEsc(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function _sfecStatusMeta(status) {
  if (status === "ko") return {cls: "badge-err", txt: "À corriger"};
  if (status === "warn") return {cls: "badge-warn", txt: "Attention"};
  if (status === "na") return {cls: "badge-info", txt: "Non applicable"};
  return {cls: "badge-ok", txt: "Valide"};
}

function _sfecTable(checks) {
  var html = '<table class="sfec-table"><thead><tr><th>Statut</th>'
    + '<th>Champ</th><th>Valeur actuelle</th><th>Attendu</th>'
    + '<th>Message</th></tr></thead><tbody>';
  (checks || []).forEach(function (check) {
    var meta = _sfecStatusMeta(check.status);
    html += '<tr class="sfec-tr-' + _sfecEsc(check.status) + '">'
      + '<td><span class="badge ' + meta.cls + '">' + meta.txt + '</span></td>'
      + '<td>' + _sfecEsc(check.label) + '</td>'
      + '<td class="sfec-val">' + _sfecEsc(check.actual) + '</td>'
      + '<td class="sfec-val">' + _sfecEsc(check.expected) + '</td>'
      + '<td class="sfec-msg">' + _sfecEsc(check.message) + '</td></tr>';
  });
  return html + '</tbody></table>';
}

function _sfecSection(section) {
  var ko = [], rest = [];
  (section.checks || []).forEach(function (check) {
    if (check.status === "ko") ko.push(check); else rest.push(check);
  });
  var html = '<div class="sfec-section"><div class="sfec-section-title">'
    + _sfecEsc(section.label)
    + ' <span class="sfec-count">' + ko.length + ' échec(s)</span></div>';
  if (ko.length) html += _sfecTable(ko);
  else html += '<p class="sfec-section-ok">Aucun champ en échec.</p>';
  if (rest.length) {
    html += '<details class="sfec-okdetails"><summary>'
      + rest.length + ' champ(s) validé(s) ou non applicable(s)</summary>'
      + _sfecTable(rest) + '</details>';
  }
  return html + '</div>';
}

function _sfecMeta(facture) {
  var f = facture || {};
  function cell(label, value) {
    return '<div class="sfec-meta-item"><span>' + _sfecEsc(label)
      + '</span><b>' + _sfecEsc(value == null || value === "" ? "-" : value)
      + '</b></div>';
  }
  return '<div class="sfec-meta">'
    + cell("Numéro", f.numero) + cell("Type", f.type_doc)
    + cell("Tiers", (f.tiers_code ? f.tiers_code + " · " : "") + (f.tiers_nom || ""))
    + cell("Date", f.date_facture) + cell("HT Sage", f.montant_ht)
    + cell("TVA Sage", f.montant_tva) + cell("TTC Sage", f.montant_ttc)
    + cell("Pièce Sage", f.sage_piece) + '</div>';
}

function _sfecRender(report) {
  var root = document.getElementById("sfec-constraints-root");
  if (!root) return;
  _sfecLastReport = report;
  var body = root.querySelector(".sfec-body");
  var global = report.global_status === "ok"
    ? {cls: "badge-ok", txt: "Aucun blocage"}
    : {cls: "badge-err", txt: "Certification bloquée"};
  var summary = report.summary || {};
  var html = '<div class="sfec-summary">'
    + '<span class="badge ' + global.cls + '">' + global.txt + '</span>'
    + '<span class="badge badge-ok">' + (summary.ok || 0) + ' valides</span>'
    + '<span class="badge badge-err">' + (summary.ko || 0) + ' en échec</span>'
    + '<span class="badge badge-info">' + (summary.na || 0) + ' non applicables</span>'
    + '</div>' + _sfecMeta(report.facture);

  if (report.warnings && report.warnings.length) {
    html += '<div class="sfec-warning"><b>Lecture incomplète</b><ul>';
    report.warnings.forEach(function (w) {
      html += '<li>' + _sfecEsc(w) + '</li>';
    });
    html += '</ul></div>';
  }

  if (report.errors && report.errors.length) {
    html += '<div class="sfec-blockers"><div class="sfec-section-title">'
      + 'Messages bloquants (' + report.errors.length + ')</div><ul>';
    report.errors.forEach(function (err) {
      html += '<li>' + _sfecEsc(err) + '</li>';
    });
    html += '</ul></div>';
  }

  (report.sections || []).forEach(function (section) {
    html += _sfecSection(section);
  });

  if (report.payload) {
    html += '<details class="sfec-payload"><summary>Payload SFEC brut '
      + '(envoyé tel quel à l\'API)</summary><pre>'
      + _sfecEsc(JSON.stringify(report.payload, null, 2))
      + '</pre></details>';
  }

  var foot = [];
  if (report.source) foot.push("source: " + report.source);
  if (report.lines_count != null) foot.push(report.lines_count + " ligne(s)");
  if (foot.length) html += '<div class="sfec-foot">' + _sfecEsc(foot.join(" · ")) + '</div>';

  body.innerHTML = html;
}

function _sfecClose() {
  var root = document.getElementById("sfec-constraints-root");
  if (_sfecKeyHandler) {
    document.removeEventListener("keydown", _sfecKeyHandler);
    _sfecKeyHandler = null;
  }
  if (!root) return;
  var overlay = root.querySelector(".alert-overlay");
  if (overlay) overlay.classList.add("alert-out");
  setTimeout(function () { if (root.parentNode) root.parentNode.removeChild(root); }, 200);
}

function _sfecCopy() {
  if (!_sfecLastReport) return;
  var text = JSON.stringify(_sfecLastReport, null, 2);
  function done(ok) {
    showToast(ok ? "Rapport copié" : "Copie impossible", ok ? "ok" : "err");
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(function () { done(true); },
      function () { done(false); });
    return;
  }
  var area = document.createElement("textarea");
  area.value = text;
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  try { done(document.execCommand("copy")); } catch (e) { done(false); }
  document.body.removeChild(area);
}

function sfecConstraints(numero) {
  if (!numero) return;
  var root = document.getElementById("sfec-constraints-root");
  if (root && root.parentNode) root.parentNode.removeChild(root);
  root = document.createElement("div");
  root.id = "sfec-constraints-root";
  document.body.appendChild(root);
  root.innerHTML = '<div class="alert-overlay" id="sfc-overlay">'
    + '<div class="alert-dialog sfec-dialog" role="dialog" aria-modal="true">'
    + '<div class="sfec-head"><div><div class="sfec-title">Contraintes SFEC</div>'
    + '<div class="sfec-sub">' + _sfecEsc(numero) + ' · lecture seule</div></div>'
    + '<button class="alert-x" id="sfc-close" aria-label="Fermer">×</button></div>'
    + '<div class="sfec-body"><div class="sfec-loading">Analyse en cours…</div></div>'
    + '<div class="sfec-actions"><button class="btn btn-sm btn-ghost" id="sfc-copy">Copier le rapport</button>'
    + '<button class="btn btn-sm" id="sfc-ok">Fermer</button></div>'
    + '</div></div>';
  var overlay = root.querySelector("#sfc-overlay");
  root.querySelector("#sfc-close").onclick = _sfecClose;
  root.querySelector("#sfc-ok").onclick = _sfecClose;
  root.querySelector("#sfc-copy").onclick = _sfecCopy;
  overlay.addEventListener("click", function (event) {
    if (event.target === overlay) _sfecClose();
  });
  if (_sfecKeyHandler) document.removeEventListener("keydown", _sfecKeyHandler);
  _sfecKeyHandler = function (event) {
    if (event.key === "Escape") _sfecClose();
  };
  document.addEventListener("keydown", _sfecKeyHandler);

  api("GET", "/api/sfec/constraints?numero=" + encodeURIComponent(numero))
    .then(function (data) {
      if (!data || data.error) {
        var body = root.querySelector(".sfec-body");
        if (body) {
          body.innerHTML = '<div class="sfec-load-error">'
            + _sfecEsc((data && data.error) || "diagnostic indisponible")
            + '</div>';
        }
        return;
      }
      _sfecRender(data);
    })
    .catch(function (err) {
      var body = root.querySelector(".sfec-body");
      if (body) {
        body.innerHTML = '<div class="sfec-load-error">Erreur réseau : '
          + _sfecEsc(err) + '</div>';
      }
    });
}

