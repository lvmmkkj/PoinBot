"""Log único por punição, motivo destacado, GIFs por casal e telas novas."""
import os
import sys
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import discord

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.config.logs import LoggingCog, embed_auditoria  # noqa: E402
from cogs.fun import RetribuirView, _cartao_interacao, EscolherGenero  # noqa: E402
from cogs.moderation.moderation import ModeracaoCog  # noqa: E402
from cogs.sorteios import montar_embed, _view_publica  # noqa: E402
from shared.gifs import _GIFS, escolher_gif  # noqa: E402
from utils import components as comp, embeds  # noqa: E402


def _pessoa(uid, nome):
    return NS(id=uid, mention=f"<@{uid}>", display_avatar=NS(url="https://x/a.png"), __str__=lambda s: nome)


class Testes(unittest.IsolatedAsyncioTestCase):
    async def test_punicao_por_comando_nao_duplica_log(self):
        cog = LoggingCog(MagicMock())
        cog._enviar = AsyncMock()
        guild, user = MagicMock(id=1), MagicMock(id=2)
        cog.marcar_comando(1, 2, "BAN")
        await cog.on_member_ban(guild, user)
        await cog.on_member_remove(MagicMock(id=2, guild=guild))
        cog._enviar.assert_not_called()
        await cog.on_member_unban(guild, user)  # feito na mão: continua registrando
        cog._enviar.assert_awaited_once()

    def test_motivo_em_bloco_e_permissoes_detalhadas(self):
        emb = embeds.log("T", 0, [("📝", "Motivo", "spam ``` x"), ("🆔", "ID", "1")])
        self.assertTrue(emb.description.endswith("```"))
        self.assertLess(emb.description.index("ID"), emb.description.index("Motivo"))
        self.assertEqual(emb.description.count("```"), 2)
        entry = NS(action=discord.AuditLogAction.overwrite_update, user=None, extra=None, target=NS(id=7, name="geral"),
                   before={"allow": discord.Permissions.none(), "deny": discord.Permissions.none()}.items(),
                   after={"allow": discord.Permissions.none(), "deny": discord.Permissions(send_messages=True)}.items())
        self.assertIn("`send messages` ➖ → ❌", embed_auditoria(entry)[0].description)

    def test_gif_respeita_o_casal(self):
        for acao, (categoria, hm, mm, hh) in _GIFS.items():
            for a, b, pool in (("h", "m", hm), ("m", "h", hm), ("m", "m", mm), ("h", "h", hh)):
                url = escolher_gif(acao, a, b)
                if not pool:
                    self.assertIsNone(url)
                else:
                    self.assertIn(url.rsplit("/", 1)[1][:-4], pool.split())
            self.assertIsNotNone(escolher_gif(acao, "h", None))

    async def test_interacao_com_gif_e_botoes(self):
        bot = MagicMock()
        bot.db._run = AsyncMock(return_value=NS(data=[]))
        a, b = _pessoa(1, "a"), _pessoa(2, "b")
        view = RetribuirView(a, b, "abracar", await _cartao_interacao(bot, "t", "abracar", a, b))
        texto = str(view.to_components())
        for trecho in ("nekos.best", "Meu gênero", "Retribuir", "Quer GIFs"):
            self.assertIn(trecho, texto)
        self.assertEqual(len(EscolherGenero().children), 3)

    async def test_card_de_punicao(self):
        cog = ModeracaoCog(MagicMock())
        view = cog._card_punicao("## X", 0, _pessoa(1, "a"), _pessoa(2, "m"), "flood", caso=4,
                                 duracao="1min", fim=datetime.now(timezone.utc), dm=True)
        texto = str(view.to_components())
        for trecho in ("flood", "#4", "1min", "<@2>", "Termina", "DM"):
            self.assertIn(trecho, texto)

    async def test_sorteio(self):
        s = {"id": 3, "prize": "Nitro", "ends_at": "2026-12-27T10:00:00+00:00", "winners": 1,
             "host_id": "9", "min_level": 0, "options": {}}
        aberto, fim = montar_embed(s), montar_embed(s, ["5"], 2)
        self.assertEqual((aberto.title, aberto.footer.text, fim.footer.text), ("Nitro", "Termina em", "Terminado em"))
        self.assertIn("Vencedor: <@5>", fim.description)
        botoes = _view_publica(3, 2, encerrado=True).children
        self.assertEqual([b.custom_id for b in botoes], ["sorteio:3", "sorteio-lista:3"])
        self.assertTrue(botoes[0].item.disabled)


if __name__ == "__main__":
    unittest.main()
