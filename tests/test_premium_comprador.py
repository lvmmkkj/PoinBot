"""Editor do card do servidor: quem pode editar e qual aviso aparece."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from flask import Flask  # noqa: E402
from bot import web, web_perfil  # noqa: E402
from cogs.owner import *  # noqa: E402,F401,F403
from cogs import owner  # noqa: E402
from shared.supabase_client import pode_personalizar  # noqa: E402

on = {"status": True, "expires_at": None}
assert pode_personalizar({**on, "user_id": 7}, "7", 1) and not pode_personalizar({**on, "user_id": 7}, "1", 1)
assert pode_personalizar({**on, "user_id": None}, "1", 1) and not pode_personalizar({**on, "user_id": None}, "2", 1)
assert not pode_personalizar({"status": False}, "1", 1) and not pode_personalizar(None, "None", None)

app = Flask("x", template_folder=str(RAIZ / "templates"), static_folder=str(RAIZ / "static"))
app.secret_key = "x"
app.register_blueprint(web.web_bp)


def pagina(info, dono=1, eu="1"):
    sb = MagicMock()
    for alvo in (sb.table().select().eq().eq().execute, sb.table().select().eq().execute):
        alvo.return_value = NS(data=[])
    bot = NS(supabase=sb, get_guild=lambda i: NS(id=5, name="A <b>", icon=None, owner_id=dono),
             db=NS(get_premium_info=lambda g: info, is_premium=lambda g: bool(info)))
    # só durante o pedido: trocar no módulo vazava para os outros testes da suíte
    with patch.multiple(web_perfil, _get_bot=lambda: bot, _run_async=lambda x, **k: x,
                        bloqueio=lambda *a: None, packs_publicados=lambda *a: []):
        c = app.test_client()
        with c.session_transaction() as s:
            s["discord_user"] = {"id": eu, "username": "u", "global_name": "u", "avatar": None}
        r = c.get("/meu-perfil?guild_id=5")
    assert r.status_code == 200
    return r.get_data(as_text=True)


assert 'id="profile-form"' in pagina({**on, "user_id": None})
assert 'id="profile-form"' in pagina({**on, "user_id": "1"})
h = pagina({**on, "user_id": "9"})
assert "Só para quem comprou" in h and "Ativar Premium" not in h and "A &lt;b&gt;" in h
assert "Recurso do Premium" in pagina({})


async def dar():
    cls = next(v for v in vars(owner).values() if hasattr(v, "set_premium"))
    db = NS(get_premium_info=AsyncMock(return_value=None), set_premium=AsyncMock())
    eu = NS(db=db, bot=NS(get_guild=lambda i: NS(owner_id=77)))
    inter = NS(response=NS(send_message=AsyncMock()), user=NS(id=1))
    await cls.set_premium.callback(eu, inter, "5")
    assert db.set_premium.await_args.args[1]["user_id"] == "77"
    db.get_premium_info.return_value = {"user_id": "8"}
    await cls.set_premium.callback(eu, inter, "5")
    assert "user_id" not in db.set_premium.await_args.args[1]  # não troca o comprador que já existe


class Banco:
    """Tabelas em memória com só o que o Premium usa."""
    def __init__(self): self.t = {"bot_premium": [], "user_badges": []}
    def table(self, n): return Consulta(self.t[n])


class Consulta:
    def __init__(self, linhas): self.l, self.f, self.op, self.v = linhas, [], "select", None
    def select(self, *a): return self
    def limit(self, *a): return self
    def eq(self, c, v): self.f.append((c, v)); return self
    def delete(self): self.op = "delete"; return self
    def upsert(self, v, on_conflict): self.op, self.v, self.k = "upsert", v, on_conflict.split(","); return self

    def execute(self):
        if self.op == "upsert":
            velho = next((x for x in self.l if all(x.get(k) == self.v[k] for k in self.k)), None)
            velho.update(self.v) if velho else self.l.append(dict(self.v))
            return NS(data=[self.v])
        achados = [x for x in self.l if all(str(x.get(c)) == str(v) for c, v in self.f)]
        if self.op == "delete":
            self.l[:] = [x for x in self.l if x not in achados]
        return NS(data=[dict(x) for x in achados])


async def compra_e_estorno():
    from bot.internal_api import revogar_premium
    from shared.supabase_client import Database
    b = Banco()
    db = Database(b)
    for g, p in (("1", "p1"), ("2", "p2")):
        await db.set_premium(g, {"status": True, "user_id": "9", "payment_id": p})
    assert b.t["user_badges"] == [{"user_id": "9", "badge_name": "Premium"}]  # pelo botão também ganha
    await revogar_premium(db, "p1")
    assert b.t["user_badges"] and len(b.t["bot_premium"]) == 1  # ainda tem outro servidor
    await revogar_premium(db, "p2")
    assert not b.t["user_badges"] and not b.t["bot_premium"]


asyncio.run(dar())
asyncio.run(compra_e_estorno())
print("ok")
