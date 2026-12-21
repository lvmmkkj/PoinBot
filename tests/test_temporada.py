"""Rodar na raiz: python -m unittest tests.test_temporada"""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs.commands import admin_xp, leaderboard
from cogs.moderation.automod import AutoMod


class Temporada(unittest.IsolatedAsyncioTestCase):
    async def test_anuncia_so_onde_tem_canal(self):
        canal = AsyncMock()
        cog = NS(bot=MagicMock(), db=NS(_run=AsyncMock(return_value=NS(data=[
            {"season": "2026-12", "guild_id": "1", "position": 1, "user_id": "7", "xp": 1500},
            {"season": "2026-12", "guild_id": "2", "position": 1, "user_id": "8", "xp": 10},
        ])), get_guild_settings=AsyncMock(side_effect=lambda g: {
            "announce_mode": "canal" if g == "1" else "atual", "announce_channel": "5",
        })))
        cog.bot.get_guild.return_value.get_channel = lambda i: canal
        cog._anunciar_campeoes = lambda *a: leaderboard.LeaderboardCog._anunciar_campeoes(cog, *a)
        await leaderboard.LeaderboardCog.virar_temporada.coro(cog)
        canal.send.assert_awaited_once()
        emb = canal.send.call_args.kwargs["embed"]
        self.assertIn("12/2026", emb.title)
        self.assertIn("<@7> — `1.500`", emb.description)

    async def test_fim_da_temporada_vira_o_ano(self):
        cog = NS(bot=MagicMock(), db=NS(_run=AsyncMock(return_value=NS(data=[]))))
        for mes, esperado in ((12, (2027, 1)), (11, (2026, 12))):
            with patch.object(leaderboard, "hoje", lambda m=mes: leaderboard.datetime(2026, m, 5).date()):
                texto = await leaderboard.LeaderboardCog._texto_temporada(cog, "1")
            fim = leaderboard.datetime.fromtimestamp(int(texto.split("<t:")[1].split(":")[0]), leaderboard.BRT)
            self.assertEqual((fim.year, fim.month, fim.day, fim.hour), (*esperado, 1, 0))

    async def test_xp_da_staff_nao_conta_na_temporada(self):
        db = NS(upsert_user_level=AsyncMock(), get_guild_settings=AsyncMock(return_value={}))
        membro = NS(id=1, guild=NS(id=9))
        dados = {"exp": 1000, "season_base": 800, "level": 1}  # 200 na temporada
        with patch.object(admin_xp, "entregar_cargos", AsyncMock()) as cargos:
            for exp, nivel in ((6000, 7), (300, 0)):
                await admin_xp.AdminXP._salvar_xp(NS(db=db), membro, dados, exp, nivel)
                salvo = db.upsert_user_level.call_args.args[2]
                self.assertEqual(salvo["exp"] - salvo["season_base"], 200)
            cargos.assert_awaited_once()  # só quando sobe


class AutoModEdicao(unittest.IsolatedAsyncioTestCase):
    async def test_editar_para_colocar_link_e_pego_mas_nao_vira_spam(self):
        cog = AutoMod(MagicMock())
        cog._get_config = AsyncMock(return_value={"enabled": True, "modules": {
            "spam": {"enabled": True, "threshold": 2, "timeframe": 5}, "link": {"enabled": True},
        }})
        cog._check_ignored = lambda *a: False
        cog._apply_punishment = AsyncMock()

        def msg(texto):
            autor = MagicMock(spec=discord.Member, id=1, bot=False)
            m = MagicMock(content=texto, author=autor)
            m.guild.id = 9
            return m

        for i in range(5):
            await cog.on_message_edit(msg("a"), msg(f"b{i}"))
        await cog.on_message_edit(msg("http://x.com"), msg("http://x.com"))  # só carregou a prévia
        cog._apply_punishment.assert_not_awaited()
        await cog.on_message_edit(msg("oi"), msg("http://x.com"))
        self.assertIn("Links", cog._apply_punishment.call_args.args[3])


if __name__ == "__main__":
    unittest.main()
