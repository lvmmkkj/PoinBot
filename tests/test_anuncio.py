"""Rodar na raiz: python -m unittest tests.test_anuncio"""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import discord

from cogs.config.settings import _campos_para_texto, _texto_para_campos
from cogs.leveling import rewards
from cogs.leveling.rewards import montar_anuncio, testar_anuncio, validar_anuncio

MEMBRO = NS(
    mention="<@1>", name="ana", display_name="{server}", guild=NS(name="Servidor", member_count=7, id=9),
    display_avatar=NS(url="https://exemplo.com/a.png"),
)


def erro_http(cls, status):
    return cls(NS(status=status, reason="x"), {"code": 0, "message": "Not a well formed URL."})


class TestarAnuncio(unittest.IsolatedAsyncioTestCase):
    async def test_cada_estilo(self):
        for tipo, chave in (("embed", "embed"), ("modern", "view"), ("text", "content"), ("xx", "view")):
            enviar = AsyncMock()
            self.assertIsNone(await testar_anuncio(enviar, MEMBRO, {"announce_type": tipo}))
            self.assertEqual(list(enviar.call_args.kwargs), [chave])

    async def test_variaveis_e_campos(self):
        enviar = AsyncMock()
        await testar_anuncio(enviar, MEMBRO, {
            "announce_type": "embed",
            "announce_message": "{name} {level} {server}",
            "announce_fields": [{"name": "N", "value": "{level}", "inline": True}],
        })
        emb = enviar.call_args.kwargs["embed"]
        self.assertEqual(emb.description, "ana 10 Servidor")
        self.assertEqual((emb.fields[0].value, emb.fields[0].inline), ("10", True))

    async def test_erros_legiveis(self):
        recusado = AsyncMock(side_effect=erro_http(discord.HTTPException, 400))
        self.assertIn("well formed", await testar_anuncio(recusado, MEMBRO, {}))
        fechada = AsyncMock(side_effect=erro_http(discord.Forbidden, 403))
        self.assertIn("DMs", await testar_anuncio(fechada, MEMBRO, {}))

    async def test_variaveis_novas_e_rodape(self):
        emb = montar_anuncio(MEMBRO, MEMBRO.guild, 10, {
            "announce_type": "embed",
            "announce_message": "{display_name} {xp} {membros}",  # o apelido é "{server}" e fica literal
            "announce_thumbnail": "{avatar}", "announce_image": "javascript:x", "announce_footer_text": "",
        })["embed"]
        self.assertEqual(emb.description, "{server} 16.000 7")
        self.assertEqual(emb.thumbnail.url, "https://exemplo.com/a.png")
        self.assertIsNone(emb.image.url)
        self.assertIsNone(emb.footer.text)
        self.assertEqual(montar_anuncio(MEMBRO, MEMBRO.guild, 1, {"announce_type": "embed"})["embed"].footer.text, rewards.DEFAULT_FOOTER)
        antigo = {"announce_type": "embed", "announce_title": rewards.DEFAULT_TITLE,
                  "announce_footer_text": "PoinBot • Sistema de Níveis"}
        emb = montar_anuncio(MEMBRO, MEMBRO.guild, 1, antigo)["embed"]
        self.assertEqual(emb.footer.text, rewards.DEFAULT_FOOTER)
        self.assertIn("y_parceiro", emb.title)

    def test_validacao(self):
        self.assertIsNone(validar_anuncio({"announce_image": "https://a.com/b.png", "announce_thumbnail": "{avatar}"}))
        for ruim in (
            {"announce_image": "ftp://a"}, {"announce_title": "x" * 257},
            {"announce_type": "text", "announce_message": "x" * 1950},
            {"announce_fields": [{"name": "a", "value": ""}]},
            {"announce_fields": [{"name": "a", "value": "b"}] * 26},
            {"announce_message": "x" * 4000, "announce_footer_text": "x" * 2048},
        ):
            self.assertTrue(validar_anuncio(ruim), ruim)

    def test_campos_ida_e_volta(self):
        campos = [
            {"name": "Nível", "value": "{level}", "inline": True},
            {"name": "Links", "value": "a | b", "inline": False},
        ]
        self.assertEqual(_texto_para_campos(_campos_para_texto(campos)), campos)

    async def _subir(self, nivel, modo, tem=()):
        cargos = {i: discord.Object(i) for i in (5, 10, 15)}
        guild = NS(id=9, name="S", member_count=1, get_role=cargos.get)
        m = NS(**{**vars(MEMBRO), "id": 1, "guild": guild, "roles": [cargos[i] for i in tem],
                  "add_roles": AsyncMock(), "remove_roles": AsyncMock()})
        db = NS(get_level_rewards=AsyncMock(return_value=[{"level_required": i, "role_id": str(i)} for i in cargos]))
        await rewards.processar_level_up(None, db, guild, m, None, nivel, {"announce_mode": "off", "stack_roles": modo})
        return ([c.args[0].id for c in m.add_roles.call_args_list], [c.args[0].id for c in m.remove_roles.call_args_list])

    async def test_nivel_pulado_nao_perde_cargo(self):
        self.assertEqual(await self._subir(12, "acumular"), ([5, 10], []))
        self.assertEqual(await self._subir(12, "substituir", tem=[5]), ([10], [5]))
        self.assertEqual(await self._subir(3, "acumular"), ([], []))

    async def test_visual_recusado_manda_o_simples(self):
        envio = AsyncMock(side_effect=[None, "ok"])
        with patch.object(rewards.rate_limiter, "send", envio):
            await rewards._enviar_no_canal("canal", MEMBRO, 3, {"embed": "ruim"})
        self.assertIn("nível 3", envio.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
