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
        self.assertEqual((bv.sem_premium(cfg)["entrada"]["fundo"], bv.sem_premium(cfg)["entrada"]["on"]), ("", True))

    def test_cartao_aguenta_avatar_quebrado_cor_ruim_e_texto_enorme(self):
        png = bv.desenhar_cartao(b"lixo", "x" * 500, "", "nao-e-cor")
        self.assertEqual(Image.open(io.BytesIO(png)).size, (1000, 400))


class Salvar(unittest.TestCase):
    def test_salvar_volta_para_a_propria_pagina(self):
        from unittest import mock
        import flask
        from bot import web_boas_vindas as w
        app = flask.Flask("t")
        app.secret_key = "t"
        with app.test_request_context("/", method="POST", data={"cartao": "1"}), \
             mock.patch.object(w, "_dashboard_ctx", return_value=({}, None)), \
             mock.patch.object(w, "_get_bot", return_value=mock.MagicMock()), \
             mock.patch.object(w, "_check_csrf", return_value=True), \
             mock.patch.object(w, "_get_settings_cached", return_value={}):
            resposta = w.dashboard_boas_vindas("9")
        self.assertEqual(resposta.location, "/dashboard/9/boas-vindas")


class Arte(unittest.TestCase):
    def test_valores_de_fora_sao_presos_ou_ignorados(self):
        from cogs.config.boas_vindas import ler_arte
        lido = ler_arte({"av_tam": "99999", "av_x": "-5", "ti_tam": "nan", "su_x": "inf",
                         "cor_fundo": "red", "fonte": "../x", "forma": "hexagono"})
        self.assertEqual(lido, {"av_tam": 360, "av_x": 0, "forma": "hexagono"})

    def test_modelos_sao_validos_e_desenham(self):
        from cogs.config.boas_vindas import PREDEFINICOES, desenhar_cartao, ler_arte
        for m in PREDEFINICOES.values():
            self.assertEqual(ler_arte(m["arte"]), m["arte"])
            desenhar_cartao(None, "Oi", "Dois", m["cor"], lado=m["layout"] == "esquerda", arte=m["arte"])

    def test_imagem_aparece_e_sai_sem_premium(self):
        import io
        from PIL import Image
        from cogs.config.boas_vindas import desenhar_cartao, ler_arte, sem_premium
        png = desenhar_cartao(None, "", "", "#000000", arte={"img1_x": 10, "img1_y": 50},
                              imagens={"img1": Image.new("RGBA", (50, 50), "#00ff00")})
        self.assertEqual(Image.open(io.BytesIO(png)).getpixel((100, 200)), (0, 255, 0))
        arte = ler_arte({"img1": "https://i.imgur.com/a.png", "img2": "javascript:alert(1)"})
        self.assertEqual(list(arte), ["img1"])
        limpo = sem_premium({"entrada": {"arte": arte, "rodape": "meu"}})["entrada"]
        self.assertEqual((limpo["arte"], limpo["rodape"]), ({}, "Poin • Boas-vindas"))

    def test_cartao_com_tudo_ligado_e_gradiente(self):
        import io
        from PIL import Image
        from cogs.config.boas_vindas import FONTES, FORMAS, desenhar_cartao
        for fonte in FONTES:
            for forma in FORMAS:
                png = desenhar_cartao(None, "Oi", "Dois", "#F08742", arte={
                    "cor_fundo": "#ff0000", "cor_fundo2": "#0000ff", "fonte": fonte, "forma": forma,
                    "extra": "Três", "sombra": True, "av_x": 0, "av_y": 100, "ti_x": 100, "ti_y": 0})
        img = Image.open(io.BytesIO(png)).convert("RGB")
        esquerda, direita = img.getpixel((5, 200)), img.getpixel((994, 200))
        self.assertGreater(esquerda[0], esquerda[2])
        self.assertGreater(direita[2], direita[0])


if __name__ == "__main__":
    unittest.main()
