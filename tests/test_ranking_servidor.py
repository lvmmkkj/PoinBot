"""Ranking global: mostra o servidor de mais XP em que o bot ainda está."""
from types import SimpleNamespace as N

from bot import web


class _Q:
    def __init__(self, dados):
        self.dados = dados

    def __getattr__(self, _):
        return lambda *a, **k: self

    def execute(self):
        return N(data=self.dados)


def main():
    servidores = {"1": [{"guild_id": "9"}, {"guild_id": "5"}], "2": [{"guild_id": "9"}], "3": []}

    class Levels(_Q):
        def eq(self, _, uid):
            return _Q(servidores[uid])

    ranking = [{"user_id": u, "total_xp": 100} for u in servidores]
    bot = N(supabase=N(table=lambda t: Levels([]) if t == "user_levels" else _Q(ranking if t == "global_ranking" else [])),
            get_guild=lambda i: N(name="Vivo", icon=None) if i == 5 else None, guilds=[])
    web._resolver_usuarios_ranking = lambda bot, ids: {}
    top = web._montar_ranking(bot)["top_users"]
    assert [u["guild_name"] for u in top] == ["Vivo", "Servidor sem o Poin", "—"], top
    print("ok")


main()
