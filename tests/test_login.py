"""Login do site: cookie permanente de 7 dias e sem repetir a tela do Discord."""
import os
from types import SimpleNamespace as N

os.environ.update(FLASK_SECRET_KEY="x" * 40, DISCORD_CLIENT_ID="1", DISCORD_REDIRECT_URI="https://a/cb")

from bot import auth
from bot.internal_api import create_flask_app


def main():
    app = create_flask_app(N(guilds=[]))
    assert "prompt=none" in auth._oauth_url("s")

    respostas = iter([{"access_token": "t"}, {"id": "1", "username": "u", "avatar": None}])
    auth._run_async = lambda coro, **k: (coro.close(), next(respostas))[1]
    cliente = app.test_client()
    with cliente.session_transaction(base_url="https://localhost") as s:
        s["oauth_state"] = "s"
    r = cliente.get("/auth/discord/callback?state=s&code=c", base_url="https://localhost")
    cookie = r.headers["Set-Cookie"]
    assert r.status_code == 302 and "Expires=" in cookie, (r.status_code, cookie)
    assert app.permanent_session_lifetime.days == 7
    print("ok")


main()
