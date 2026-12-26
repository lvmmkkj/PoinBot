"""Ícone e banner do bot por data comemorativa.

As imagens ficam em aparencia/<data>/icone.* e banner.*; as datas, em aparencia/datas.json.
Data sem imagem é ignorada, e fora das datas vale a pasta padrao.
"""
import hashlib
import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import discord
from discord.ext import commands, tasks

logger = logging.getLogger("bot.aparencia")

PASTA = Path(__file__).resolve().parent.parent / "aparencia"
BRT = timezone(timedelta(hours=-3))
TIPOS = {"icone": "avatar", "banner": "banner"}  # nome do arquivo -> campo do Discord
EXTENSOES = (".png", ".gif", ".jpg", ".jpeg", ".webp")


def pascoa(ano: int) -> date:
    """Domingo de Páscoa (algoritmo gregoriano)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return date(ano, f // 31, f % 31 + 1)


def vale_hoje(regra: dict, hoje: date) -> bool:
    if "pascoa" in regra:  # dias em relação ao domingo de Páscoa
        ini, fim = regra["pascoa"]
        return ini <= (hoje - pascoa(hoje.year)).days <= fim
    dia, ini, fim = hoje.strftime("%m-%d"), regra["de"], regra["ate"]
    return ini <= dia <= fim if ini <= fim else dia >= ini or dia <= fim  # pode virar o ano


def imagem(data: str, tipo: str) -> Path | None:
    return next((p for ext in EXTENSOES if (p := PASTA / data / f"{tipo}{ext}").is_file()), None)


def data_ativa(cfg: dict, tipo: str, hoje: date) -> str | None:
    """Primeira data do arquivo que vale hoje e tem a imagem; "testar" passa na frente."""
    if cfg.get("testar"):
        return cfg["testar"] if imagem(cfg["testar"], tipo) else None
    for nome, regra in cfg.get("datas", {}).items():
        try:
            if vale_hoje(regra, hoje) and imagem(nome, tipo):
                return nome
        except (KeyError, TypeError, ValueError):
            logger.warning("Data '%s' escrita errada em datas.json, ignorada", nome)
    return None


class Aparencia(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.verificar.start()

    async def cog_unload(self):
        self.verificar.cancel()

    @tasks.loop(hours=1)
    async def verificar(self):
        try:
            cfg = json.loads((PASTA / "datas.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            logger.warning("aparencia/datas.json não pôde ser lido: %s", e)
            return
        for tipo in TIPOS:
            try:
                await self._aplicar(cfg, tipo)
            except (discord.HTTPException, OSError, ValueError) as e:
                logger.warning("Não troquei o %s, tento de novo em 1 hora: %s", tipo, e)

    @verificar.before_loop
    async def _esperar(self):
        await self.bot.wait_until_ready()

    async def _aplicar(self, cfg: dict, tipo: str):
        estado = self._estado()
        data = data_ativa(cfg, tipo, datetime.now(BRT).date())
        padrao = imagem("padrao", tipo)
        if not padrao and f"sem_{tipo}" not in estado:
            if data:  # sem saber o normal, não haveria como voltar depois
                logger.warning("Falta aparencia/padrao/%s.png; não vou usar o de '%s'", tipo, data)
            else:
                await self._guardar_atual(tipo, estado)
            return
        arquivo = imagem(data, tipo) if data else padrao
        conteudo = arquivo.read_bytes() if arquivo else None
        marca = hashlib.sha256(conteudo).hexdigest() if conteudo else "nenhum"
        if estado.get(tipo) == marca:
            return  # já está no ar: o Discord limita trocas seguidas
        await self.bot.user.edit(**{TIPOS[tipo]: conteudo})
        self._salvar({**estado, tipo: marca})
        logger.info("%s trocado para '%s'", tipo.capitalize(), data or "padrao")

    async def _guardar_atual(self, tipo: str, estado: dict):
        """Primeira vez sem imagem padrão: guarda a que o bot já usa no Discord."""
        eu = await self.bot.fetch_user(self.bot.user.id)  # o banner só vem por aqui
        atual = getattr(eu, TIPOS[tipo])
        if atual is None:
            self._salvar({**estado, f"sem_{tipo}": True, tipo: "nenhum"})
            return
        atual = atual.with_size(1024) if atual.is_animated() else atual.replace(size=1024, format="png")
        conteudo = await atual.read()
        destino = PASTA / "padrao" / f"{tipo}{'.gif' if atual.is_animated() else '.png'}"
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(conteudo)
        self._salvar({**estado, tipo: hashlib.sha256(conteudo).hexdigest()})
        logger.info("%s atual guardado em aparencia/padrao", tipo.capitalize())

    @staticmethod
    def _estado() -> dict:
        try:
            return json.loads((PASTA / "estado.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _salvar(estado: dict):
        (PASTA / "estado.json").write_text(json.dumps(estado), encoding="utf-8")


async def setup(bot):
    await bot.add_cog(Aparencia(bot))
