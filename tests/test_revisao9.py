"""Calculadora aguenta entrada maluca; perfil de ID inventado não consulta o Discord."""
from unittest.mock import MagicMock, patch

import flask

import bot.web as web

fake = MagicMock()
fake.get_user.return_value = None
tabela = fake.supabase.table.return_value
tabela.select.return_value = tabela
tabela.eq.return_value = tabela
tabela.execute.return_value.data = []
app = flask.Flask("x")
app.secret_key = "k"
app.discord_bot = fake
app.register_blueprint(web.web_bp)
c = app.test_client()

for corpo in ([1], {"modo": "para_nivel", "nivel_alvo": "9" * 400}, {"modo": "por_total", "xp_total": 1e300}):
    r = c.post("/api/calc", json=corpo)
    assert r.status_code == 200, (corpo, r.status_code)

with patch.object(web, "render_template", lambda *a, **k: "ok"), patch.object(web, "_run_async", return_value=None) as discord_api:
    assert c.get("/perfil/123456789012345678").status_code == 200
    discord_api.assert_not_called()
    tabela.execute.return_value.data = [{"total_xp": 10}]
    c.get("/perfil/123456789012345678")
    discord_api.assert_called_once()
print("ok")
