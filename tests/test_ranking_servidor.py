"""Ranking global: só quem tem XP em servidor com o bot, mostrando o de mais XP entre eles."""
from types import SimpleNamespace as N

from shared.ranking import lideres_ativos


class _Q:
    def __init__(self, dados):
        self.dados, self.filtros = dados, {}

    def __getattr__(self, _):
        return lambda *a, **k: self

    def in_(self, campo, valores):
        self.filtros[campo] = valores
        return self

    def execute(self):
        return N(data=[d for d in self.dados if all(d[c] in v for c, v in self.filtros.items())])


def main():
    ranking = [{"user_id": u, "total_xp": x} for u, x in (("1", 300), ("2", 200), ("3", 100))]
    niveis = [{"user_id": "1", "guild_id": "9"}, {"user_id": "1", "guild_id": "5"}, {"user_id": "2", "guild_id": "9"}]
    supabase = N(table=lambda t: _Q(ranking if t == "global_ranking" else niveis))
    vivo = N(id=5)
    bot = N(guilds=[vivo], get_guild=lambda i: vivo if i == 5 else None)
    assert lideres_ativos(supabase, bot) == [(ranking[0], vivo)]
    assert lideres_ativos(supabase, N(guilds=[])) == []
    print("ok")


main()
