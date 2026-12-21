"""Rodar na raiz: python -m unittest tests.test_engajamento"""
import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs import destaques, missoes, prestigio, sorteios
from cogs.commands.leaderboard import LeaderboardCog
from cogs.config.logs import LoggingCog
from shared.constants import level_from_exp
from shared.importar_niveis import ErroImportacao, ler_arquivo, planejar, xp_do_nivel

A, B, C = "100000000000000001", "100000000000000002", "100000000000000003"


def banco(*respostas):
    """bot falso: cada execute() devolve a próxima resposta."""
    bot = MagicMock()
    t = bot.supabase.table.return_value
    for m in ("select", "insert", "update", "upsert", "delete", "eq", "lte", "in_", "order", "limit", "range"):
        getattr(t, m).return_value = t
    t.execute.side_effect = [NS(data=r) for r in respostas]
    bot.db._run = AsyncMock(side_effect=lambda f: f())
    return bot, t


class Importacao(unittest.TestCase):
    def test_nivel_igual_ao_do_outro_bot(self):
        for nivel in (0, 1, 50, 101, 4000):
            for fracao in (0, 0.65, 1, 5):
                self.assertEqual(level_from_exp(xp_do_nivel(nivel, fracao)), nivel)

    def test_formatos(self):
        esperado = {A: xp_do_nivel(7)}
        for texto in (
            f"\ufeffuser_id,level\n{A},7", f"User_ID;Level\r\n{A};7\r\n",
            json.dumps([{"id": A, "level": 7}]), json.dumps({"levels": [{"userId": int(A), "level": 7}]}),
            json.dumps({A: {"level": 7}}),
        ):
            self.assertEqual(ler_arquivo(texto.encode())[0], esperado, texto)
        self.assertEqual(ler_arquivo(f"user_id,level\n{A},7\n1.0E+17,9\n{B},-3".encode())[1], 2)
        for ruim in (b"", b"[", b"[1,2]", b"\xff\xfe", b"{}", b"nome,level\nana,3"):
            with self.assertRaises(ErroImportacao):
                ler_arquivo(ruim)

    def test_so_sobe_e_nao_conta_na_temporada(self):
        atuais = {A: {"exp": 500, "season_base": 400}, B: {"exp": 10**6}, C: {"exp": 0, "prestige": 1}}
        linhas = planejar({A: 1500, B: 1500, C: 1500, "9": 1500}, atuais, "1", {A, B, C})
        self.assertEqual([r["user_id"] for r in linhas], [A])
        self.assertEqual(linhas[0]["exp"] - linhas[0]["season_base"], 100)


class Prestigio(unittest.IsolatedAsyncioTestCase):
    async def test_zera_sem_perder_temporada(self):
        bot, t = banco([{"ok": 1}], [])
        bot.db.get_user_level = AsyncMock(return_value={"exp": 9000, "level": 7, "season_base": 8800, "prestige": 1})
        cog, membro = prestigio.Prestigio(bot), NS(id=1, guild=NS(id=2))
        self.assertIsNone(await cog.subir(membro, 8))
        t.update.assert_not_called()
        self.assertEqual(await cog.subir(membro, 7), 2)
        salvo = t.update.call_args.args[0]
        self.assertEqual((salvo["exp"], salvo["level"], salvo["exp"] - salvo["season_base"]), (0, 0, 200))
        t.eq.assert_any_call("exp", 9000)
        self.assertIsNone(await cog.subir(membro, 7))  # XP mudou no meio: nada gravado


class Sorteio(unittest.IsolatedAsyncioTestCase):
    def test_duracao_e_escolha(self):
        self.assertEqual(sorteios.ler_duracao("1d 12h"), timedelta(hours=36))
        for ruim in ("", "0m", "abc", "2x", "99999d", "10"):
            self.assertIsNone(sorteios.ler_duracao(ruim), ruim)
        self.assertEqual(sorted(sorteios.sortear(["1", "2", "3"], 5, {"2"})), ["1", "3"])
        self.assertEqual(sorteios.sortear([], 1), [])

    def cog(self, *respostas):
        bot, t = banco(*respostas)
        with patch.object(sorteios.tasks.Loop, "start"):
            return sorteios.Sorteios(bot), bot, t

    async def test_nivel_minimo(self):
        s = {"id": 1, "ended": False, "min_level": 10, "ends_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
        for dados, entra in (({"level": 9}, False), ({"level": 10}, True), ({"level": 0, "prestige": 1}, True)):
            cog, bot, t = self.cog([s], [], [])
            bot.db.get_user_level = AsyncMock(return_value=dados)
            await cog.participar(1, NS(id=5, guild=NS(id=2)))
            self.assertEqual(t.upsert.called, entra)
        cog, _, t = self.cog([{**s, "ends_at": "2020-01-01T00:00:00+00:00"}])
        await cog.participar(1, NS(id=5, guild=NS(id=2)))
        t.upsert.assert_not_called()

    async def test_sorteia_uma_vez_so_entre_quem_esta_no_servidor(self):
        s = {"id": 1, "guild_id": "2", "channel_id": "3", "message_id": None, "prize": "X", "winners": 2, "min_level": 0,
             "host_id": "4", "ends_at": "2026-01-01T00:00:00+00:00"}
        cog, bot, t = self.cog([{"user_id": "7"}, {"user_id": "8"}], [s], [{"user_id": "7"}], [])
        guild = bot.get_guild.return_value
        guild.unavailable, guild.get_member = False, lambda i: i == 7
        canal = guild.get_channel_or_thread.return_value = AsyncMock()
        self.assertTrue(await cog.encerrar(s))
        self.assertEqual(t.update.call_args.args[0]["winner_ids"], ["7"])
        self.assertFalse(await cog.encerrar(s))  # já encerrado por outro caminho
        canal.send.assert_awaited_once()


class Destaque(unittest.IsolatedAsyncioTestCase):
    def test_nao_revela_canal_restrito(self):
        def canal(vistos, nsfw=False):
            c = MagicMock()
            c.is_nsfw.return_value = nsfw
            c.permissions_for = lambda r: NS(view_channel=r in vistos)
            return c
        mural = canal({"todos", "staff"})
        mural.guild.roles = ["todos", "staff"]
        self.assertTrue(destaques.pode_mostrar(canal({"todos", "staff"}), mural))
        self.assertFalse(destaques.pode_mostrar(canal({"staff"}), mural))
        self.assertFalse(destaques.pode_mostrar(canal({"todos", "staff"}, nsfw=True), mural))

    async def test_publica_no_minimo_e_paga_uma_vez(self):
        autor = MagicMock(spec=discord.Member, id=1, bot=False)
        autor.display_name, autor.display_avatar.url = "Ana", "https://x/a.png"
        autor.guild.id = 9

        def msg(ids):
            async def users(limit=None):
                for i in ids:
                    yield NS(id=i, bot=i == 99)
            reacao = NS(emoji="⭐", count=len(ids), users=users)
            m = MagicMock(id=5, author=autor, content="oi", reactions=[reacao], attachments=[],
                          jump_url="https://discord.com/x", created_at=datetime.now(timezone.utc))
            m.guild.id = 9
            return m

        bot, t = banco([], [], [], [], [{"board_channel_id": "3", "board_message_id": "4"}])
        bot.db.increment_xp = AsyncMock(return_value={"leveled_up": False, "level": 1})
        cog, mural = destaques.Destaques(bot), MagicMock(id=3, send=AsyncMock(return_value=NS(id=4)))
        await cog._atualizar(msg([1, 99, 2]), mural, 2)  # autor e bot não contam: só 1 estrela
        mural.send.assert_not_awaited()
        await cog._atualizar(msg([1, 2, 3]), mural, 2)
        m = msg([2, 3, 4])
        parcial = m.guild.get_channel.return_value.get_partial_message.return_value
        parcial.edit = AsyncMock()
        await cog._atualizar(m, mural, 2)
        self.assertEqual((mural.send.await_count, bot.db.increment_xp.await_count), (1, 1))
        self.assertIn("**3**", parcial.edit.call_args.kwargs["content"])


class SemanaETemporada(unittest.IsolatedAsyncioTestCase):
    async def test_semanal_vale_cinco_vezes(self):
        bot = MagicMock()
        cog = missoes.Missoes(bot)
        bot.db._run = AsyncMock(side_effect=lambda f: f())
        bot.db.increment_xp = AsyncMock(return_value={"leveled_up": False, "level": 1})
        bot.supabase.rpc.return_value.execute.return_value = NS(data={"done": True, "completed_now": True})
        cog.service.get_config = AsyncMock(return_value={"mission_coins": 50})
        cog.service._track_coins = AsyncMock()
        cog._do_dia = AsyncMock(return_value=["s_jogos"])
        await cog._avancar(MagicMock(roles=[]), None, "jogos")
        pedido = bot.supabase.rpc.call_args.args[1]
        self.assertEqual((pedido["p_mission_id"], pedido["p_coins"], pedido["p_day"]), ("s_jogos", 250, missoes.segunda().isoformat()))
        self.assertEqual(bot.db.increment_xp.call_args.kwargs["exp"], 250)

    async def test_cargo_passa_para_o_novo_top3(self):
        antigo, novo = MagicMock(id=1, remove_roles=AsyncMock()), MagicMock(id=2, add_roles=AsyncMock(), roles=[])
        cargo = NS(members=[antigo])
        cog = NS(bot=MagicMock(), db=NS(get_guild_settings=AsyncMock(return_value={"season_role_id": "7"})))
        cog.bot.get_cog.return_value.verificar = AsyncMock()
        guild = cog.bot.get_guild.return_value
        guild.get_role, guild.get_member = (lambda i: cargo), {2: novo}.get
        await LeaderboardCog._premiar_campeoes(cog, "9", [{"user_id": "2"}])
        antigo.remove_roles.assert_awaited_once()
        novo.add_roles.assert_awaited_once()


class LogExclusao(unittest.TestCase):
    def test_so_culpa_moderador_se_o_contador_subiu(self):
        cog = NS(_exclusoes_vistas={})

        def entrada(total, canal=5):
            return NS(id=1, extra=NS(count=total, channel=NS(id=canal)))
        for total, canal, esperado in ((1, 5, True), (1, 5, False), (2, 6, False), (2, 5, True)):
            self.assertEqual(LoggingCog._exclusao_nova(cog, entrada(total, canal), 5), esperado)


if __name__ == "__main__":
    unittest.main()
