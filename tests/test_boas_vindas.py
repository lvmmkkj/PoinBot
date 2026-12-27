"""Rodar na raiz: python -m unittest tests.test_boas_vindas"""
import asyncio
import io
import unittest
from unittest.mock import MagicMock

from PIL import Image

from cogs.config import boas_vindas as bv


def _membro():
    m = MagicMock(display_name="Lia", mention="<@1>")
    m.name = "lia"
    m.guild.name, m.guild.member_count = "Toca", 42
    m.display_avatar.url = "https://cdn.example/a.png"
    return m


class BoasVindas(unittest.TestCase):
    def test_mensagem_so_menciona_quem_entrou(self):
        m = _membro()
        k = asyncio.run(bv.montar(m, "entrada", {"mensagem": "@everyone {mention} em {server} ({membros})"}))
        self.assertEqual(k["content"], "@everyone <@1> em Toca (42)")
        self.assertFalse(k["allowed_mentions"].everyone)
        self.assertEqual(k["allowed_mentions"].users, [m])
        self.assertNotIn("file", k)

    def test_embed_e_moderno_levam_os_campos_e_a_imagem(self):
        m = _membro()
        cfg = {"estilo": "embed", "e_titulo": "Oi {display_name}", "fora": "{mention}", "miniatura": "{avatar}",
               "cartao": False, "imagem": "javascript:alert(1)", "campos": [{"name": "N", "value": "{membros}"}]}
        k = asyncio.run(bv.montar(m, "entrada", cfg))
        self.assertEqual((k["embed"].title, k["embed"].fields[0].value, k["content"]), ("Oi Lia", "42", "<@1>"))
        self.assertIsNone(k["embed"].image.url)
        k = asyncio.run(bv.montar(m, "entrada", {**cfg, "estilo": "moderno"}))
        self.assertNotIn("content", k)
        self.assertTrue(k["view"].children)

    def test_fundo_animado_e_premium(self):
        gif = io.BytesIO()
        quadros = [Image.new("RGB", (50, 20), c) for c in ("red", "blue")]
        quadros[0].save(gif, "GIF", save_all=True, append_images=quadros[1:])
        saida = bv.desenhar_cartao(None, "a", "b", "#F08742", Image.open(gif))
        self.assertEqual(Image.open(io.BytesIO(saida)).n_frames, 2)
        cfg = {"entrada": {"fundo": "https://x/a.gif", "on": True}}
        self.assertEqual(bv.sem_premium(cfg)["entrada"], {"fundo": "", "on": True})

    def test_cartao_aguenta_avatar_quebrado_cor_ruim_e_texto_enorme(self):
        png = bv.desenhar_cartao(b"lixo", "x" * 500, "", "nao-e-cor")
        self.assertEqual(Image.open(io.BytesIO(png)).size, (1000, 400))


if __name__ == "__main__":
    unittest.main()
