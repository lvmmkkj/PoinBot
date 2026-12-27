"""Premium, download do fundo do card e limite de requisição."""
import asyncio
import io
import unittest
from unittest import mock

from PIL import Image

from cogs.commands import profile
from shared.supabase_client import premium_ativo


class _Resposta:
    def __init__(self, status, corpo=b"", headers=None):
        self.status, self.headers = status, headers or {}

        async def iter_chunked(_):
            yield corpo

        self.content = mock.Mock(iter_chunked=iter_chunked)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


def _png(lado):
    buf = io.BytesIO()
    Image.new("1", (lado, lado)).save(buf, "PNG")
    return buf.getvalue()


class Revisao(unittest.TestCase):
    def _baixar(self, *respostas, publico=lambda url: True):
        sessao = mock.Mock(get=mock.Mock(side_effect=respostas))
        with mock.patch("utils.imagem_url.host_publico", publico):
            img = asyncio.run(profile.ProfileCog._fetch_bg(None, sessao, "https://fora.example/a.png"))
        return img, sessao.get.call_count

    def test_premium(self):
        self.assertTrue(premium_ativo({"status": True, "expires_at": None}))
        self.assertTrue(premium_ativo({"status": True, "expires_at": "2999-01-01T00:00:00Z"}))
        for info in (None, {"status": False}, {"status": True, "expires_at": "2000-01-01"},
                     {"status": True, "expires_at": "lixo"}):
            self.assertFalse(premium_ativo(info), info)

    def test_fundo_normal(self):
        img, _ = self._baixar(_Resposta(200, _png(10)))
        self.assertEqual(img.size, (10, 10))

    def test_redirecionamento_para_rede_interna(self):
        img, pedidos = self._baixar(
            _Resposta(302, headers={"Location": "http://127.0.0.1/x"}),
            publico=lambda url: "127.0.0.1" not in url,
        )
        self.assertIsNone(img)
        self.assertEqual(pedidos, 1)

    def test_imagem_gigante(self):
        self.assertIsNone(self._baixar(_Resposta(200, _png(5000)))[0])


if __name__ == "__main__":
    unittest.main()
