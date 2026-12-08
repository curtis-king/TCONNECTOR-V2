"""Carte « Profil Sage » de /config : API de lecture et de sélection.

La base Sage de test pointe vers un port mort : l'API doit rester lisible
(`ok: true`) et remonter l'erreur de connexion dans le diagnostic, sans 500.
"""
def _csrf(client):
    return client.get("/api/csrf").get_json()["token"]


def test_etat_profil_est_lisible_sans_sage(client):
    response = client.get("/api/config/profile")
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["active"]["name"] in data["profiles"]
    assert "sage_core" in data["profiles"]
    assert "fomico" in data["profiles"]
    # Sage injoignable en test : le diagnostic est renseigne, pas silencieux.
    assert data["inspect"]["error"] or data["inspect"]["fields"]


def test_carte_profil_presente_sur_config(client):
    page = client.get("/config")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Profil de schema Sage" in html
    assert 'id="profile-select"' in html
    assert "loadProfile()" in html


def test_profil_inconnu_refuse(client):
    token = _csrf(client)
    response = client.post(
        "/api/config/profile",
        json={"profile": "inexistant"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 400
    assert response.get_json()["ok"] is False


def test_selection_profil_persistee(client):
    from app.config.manager import get_config
    from app.integration.sage.profiles import refresh_profiles

    token = _csrf(client)
    try:
        response = client.post(
            "/api/config/profile",
            json={"profile": "fomico"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 200
        assert response.get_json()["profile"] == "fomico"
        assert (get_config().get("db") or {}).get("profile") == "fomico"
    finally:
        client.post(
            "/api/config/profile",
            json={"profile": "auto"},
            headers={"X-CSRF-Token": token},
        )
        refresh_profiles()
