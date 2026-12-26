"""/retrospectiva: imagem com o ano do membro no servidor. Aberta em dezembro e janeiro.

Os totais do banco são acumulados. Na virada, retro_congelar guarda a foto do ano que acabou:
em janeiro o comando mostra essa foto e, no dezembro seguinte, só o que veio depois dela.
"""
from __future__ import annotations

import asyncio
import io
import logging
import unicodedata
from datetime import date
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from cogs.missoes import hoje
from utils import embeds

logger = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parent.parent
W, H = 1080, 1350
LARANJA, CREME, SUAVE = (240, 135, 66), (255, 244, 230), (222, 200, 182)
ACUMULADOS = ("message_count", "voice_seconds", "wins")


def ano_aberto(dia: date) -> int | None:
    """Ano que a retrospectiva mostra hoje, ou None fora de dezembro e janeiro."""
    return {12: dia.year, 1: dia.year - 1}.get(dia.month)


def descontar(atual: dict, base: dict | None) -> dict:
    """O que foi feito só neste ano. XP e nível podem cair (prestígio), então nunca ficam negativos."""
    d = dict(atual)
    for campo in ACUMULADOS:
        d[campo] = max(0, int(atual.get(campo) or 0) - int((base or {}).get(campo) or 0))
    mesmo_ciclo = base and int(base.get("prestige") or 0) == int(atual.get("prestige") or 0)
    d["exp"] = max(0, int(atual.get("exp") or 0) - (int(base.get("exp") or 0) if mesmo_ciclo else 0))
    return d


def num(n) -> str:
    return f"{int(n or 0):,}".replace(",", ".")


def titulo_do_ano(d: dict) -> str:
    """Uma frase conforme o que mais marcou o ano."""
    if d.get("posicao") == 1:
        return "A lenda do servidor"
    if (d.get("posicao") or 99) <= 3:
        return "Pódio garantido"
    if int(d.get("voice_seconds") or 0) >= 50 * 3600:
        return "Morador da call"
    if int(d.get("message_count") or 0) >= 5000:
        return "Teclado em chamas"
    if int(d.get("wins") or 0) >= 25:
        return "Rei dos mini-games"
    if int(d.get("streak") or 0) >= 15:
        return "Presença confirmada"
    return "Parte do bando"


def _fonte(nome: str, tam: int):
    try:
        fonte = ImageFont.truetype(str(RAIZ / "fonts" / nome), tam)
    except OSError:
        return ImageFont.load_default(tam)
    if nome.startswith("Baloo2"):  # fonte variável: sem isso sai no peso fino
        try:
            fonte.set_variation_by_axes([800])
        except (OSError, NotImplementedError):
            pass
    return fonte


def _legivel(texto: str, fonte) -> str:
    """Tira o que a fonte não desenha (emoji, símbolos), que sairia como quadradinho."""
    def glifo(c):
        m = fonte.getmask(c)
        return m.size, bytes(m)

    vazio = glifo("\U0010ffff")  # sem glifo na fonte
    # NFKC: letras "estilizadas" (𝓐, Ａ) viram letras comuns em vez de sumir
    texto = "".join(c for c in unicodedata.normalize("NFKC", texto) if glifo(c) != vazio)
    return " ".join(texto.split())


def _caber(draw, texto: str, nome: str, tam: int, largura: int):
    """(texto, fonte) que cabem na largura: diminui até 60% e depois corta."""
    minimo = int(tam * .6)
    while tam > minimo and draw.textlength(texto, font=_fonte(nome, tam)) > largura:
        tam -= 2
    fonte = _fonte(nome, tam)
    if draw.textlength(texto, font=fonte) > largura:
        while texto and draw.textlength(texto + "...", font=fonte) > largura:
            texto = texto[:-1]
        texto = texto.rstrip() + "..."
    return texto, fonte


def desenhar(ano: int, nome: str, servidor: str, d: dict, avatar: bytes | None) -> io.BytesIO:
    """Pillow puro (rode em thread)."""
    with Image.open(RAIZ / "static/img/backgrounds/default_5.jpg") as bg:
        img = ImageOps.fit(bg.convert("RGB"), (W, H)).filter(ImageFilter.GaussianBlur(14)).convert("RGBA")
    img = Image.alpha_composite(img, Image.new("RGBA", (W, H), (38, 20, 12, 190)))
    camada = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(camada)

    horas = int(d.get("voice_seconds") or 0) // 3600
    blocos = [
        (num(d.get("message_count")), "mensagens"),
        (num(d.get("exp")), "XP"),
        (num(d.get("level")), "nível"),
        (f"{num(horas)}h", "em call") if horas else (num(d.get("streak")), "dias de sequência"),
        (num(d.get("conquistas")), "conquistas"),
        (num(d.get("wins")), "jogos vencidos"),
    ]
    caixas = []
    for i in range(6):
        x, y = 70 + (i % 2) * 480, 690 + (i // 2) * 170
        caixas.append((x, y))
        cd.rounded_rectangle((x, y, x + 460, y + 150), 28, fill=(20, 10, 6, 165))
    cd.rounded_rectangle((70, 535, 1010, 665), 28, fill=(*LARANJA, 255))
    img = Image.alpha_composite(img, camada)
    draw = ImageDraw.Draw(img)

    titulo, texto = "Baloo2-Bold.ttf", "Fredoka-Medium.ttf"
    draw.text((70, 58), "Retrospectiva", font=_fonte(texto, 50), fill=SUAVE)
    draw.text((64, 92), str(ano), font=_fonte(titulo, 170), fill=LARANJA)

    foto = None
    if avatar:
        try:
            foto = Image.open(io.BytesIO(avatar)).convert("RGBA")
        except Exception:
            logger.warning("[retrospectiva] avatar ilegível")
    fundo = Image.new("RGBA", (180, 180), (90, 60, 45, 255))  # aparece em avatar transparente
    foto = Image.alpha_composite(fundo, ImageOps.fit(foto, (180, 180))) if foto else fundo
    mascara = Image.new("L", (720, 720), 0)
    ImageDraw.Draw(mascara).ellipse((0, 0, 719, 719), fill=255)
    mascara = mascara.resize((180, 180), Image.Resampling.LANCZOS)
    img.paste(foto, (70, 325), mascara)
    t, f = _caber(draw, _legivel(nome, _fonte(titulo, 72)) or "Membro", titulo, 72, 730)
    draw.text((280, 402), t, font=f, fill=CREME, anchor="lm")
    t, f = _caber(draw, _legivel(servidor, _fonte(texto, 38)), texto, 38, 730)
    draw.text((280, 466), t, font=f, fill=SUAVE, anchor="lm")

    with Image.open(RAIZ / "static/img/otters/star.png") as lontra:
        lontra = lontra.convert("RGBA").resize((290, 290), Image.Resampling.LANCZOS)
        img.alpha_composite(lontra, (730, 40))

    escuro = (56, 26, 10)
    t, f = _caber(draw, titulo_do_ano(d), titulo, 58, 560)
    draw.text((110, 602), t, font=f, fill=escuro, anchor="lm")
    if d.get("posicao"):
        draw.text((970, 580), f"#{num(d['posicao'])}", font=_fonte(titulo, 66), fill=escuro, anchor="rm")
        draw.text((970, 633), f"de {num(d.get('membros'))} em XP", font=_fonte(texto, 28), fill=escuro, anchor="rm")

    for (x, y), (valor, rotulo) in zip(caixas, blocos):
        t, f = _caber(draw, valor, titulo, 72, 400)
        draw.text((x + 30, y + 58), t, font=f, fill=CREME, anchor="lm")
        draw.text((x + 30, y + 116), rotulo, font=_fonte(texto, 32), fill=SUAVE, anchor="lm")

    draw.text((W // 2, 1265), "poin.yngs.dev", font=_fonte(texto, 34), fill=SUAVE, anchor="mm")
    saida = io.BytesIO()
    img.convert("RGB").save(saida, "PNG")
    saida.seek(0)
    return saida


class Retrospectiva(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self._congelado: int | None = None
        self.congelar.start()

    def cog_unload(self):
        self.congelar.cancel()

    @tasks.loop(minutes=15)
    async def congelar(self):
        """Em janeiro, guarda a foto do ano que acabou. O banco só aceita uma por ano."""
        dia = hoje()
        if dia.month != 1 or self._congelado == dia.year - 1:
            return
        try:
            res = await self.db._run(
                lambda: self.bot.supabase.rpc("retro_congelar", {"p_ano": dia.year - 1}).execute())
            self._congelado = dia.year - 1
            if res.data:
                logger.info("[retrospectiva] %s guardado: %s membros", dia.year - 1, res.data)
        except Exception as e:
            logger.exception("[retrospectiva] congelar: %s", e)

    @congelar.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    async def _foto(self, ano: int, gid: str, uid: str) -> dict | None:
        res = await self.db._run(
            lambda: self.bot.supabase.table("retrospectivas").select("*")
            .eq("ano", ano).eq("guild_id", gid).eq("user_id", uid).execute())
        return res.data[0] if res.data else None

    async def _contar(self, tabela: str, gid: str, exp_maior: int | None, ano: int | None = None) -> int:
        def _q():
            q = self.bot.supabase.table(tabela).select("user_id", count="exact").eq("guild_id", gid)
            q = q.gt("exp", exp_maior or 0)
            if ano is not None:
                q = q.eq("ano", ano)
            return q.limit(1).execute().count or 0
        return await self.db._run(_q)

    async def dados(self, ano: int, gid: str, uid: str, dia: date) -> dict | None:
        sb = self.bot.supabase
        if dia.year > ano:  # janeiro: o ano já fechou
            atual, tabela, filtro = await self._foto(ano, gid, uid), "retrospectivas", ano
        else:
            atual, tabela, filtro = await self.db.get_user_level(gid, uid), "user_levels", None
            if atual:
                jogos = await self.db._run(lambda: sb.table("minigame_stats").select("wins")
                                           .eq("guild_id", gid).eq("user_id", uid).execute())
                atual = {**atual, "wins": jogos.data[0]["wins"] if jogos.data else 0}
        if not atual:
            return None
        exp_total = int(atual.get("exp") or 0)
        d = descontar(atual, await self._foto(ano - 1, gid, uid))
        # dia 1º em Brasília = 03:00 UTC
        conquistas = await self.db._run(
            lambda: sb.table("user_achievements").select("ach_id", count="exact").eq("guild_id", gid)
            .eq("user_id", uid).gte("unlocked_at", f"{ano}-01-01T03:00:00+00:00")
            .lt("unlocked_at", f"{ano + 1}-01-01T03:00:00+00:00").limit(1).execute())
        d["conquistas"] = conquistas.count or 0
        if exp_total > 0:
            d["posicao"] = 1 + await self._contar(tabela, gid, exp_total, filtro)
            d["membros"] = await self._contar(tabela, gid, 0, filtro)
        return d

    @app_commands.command(name="retrospectiva",
                          description="[Todos] Seu ano neste servidor em uma imagem (dezembro e janeiro).")
    @app_commands.guild_only()
    @app_commands.describe(membro="De quem ver (padrão: você)")
    @app_commands.checks.cooldown(1, 15.0, key=lambda i: (i.guild_id, i.user.id))
    async def retrospectiva(self, interaction: discord.Interaction, membro: discord.Member | None = None):
        membro = membro or interaction.user
        dia = hoje()
        ano = ano_aberto(dia)
        if ano is None:
            return await interaction.response.send_message(
                embed=embeds.info("A retrospectiva abre em 1º de dezembro e fica até 31 de janeiro.",
                                  title="🎆 Ainda não é hora"), ephemeral=True)
        await interaction.response.defer()
        d = await self.dados(ano, str(interaction.guild_id), str(membro.id), dia)
        if not d or not any(int(d.get(c) or 0) for c in ("exp", "message_count", "voice_seconds")):
            return await interaction.followup.send(embed=embeds.info(
                f"{membro.mention} não tem atividade registrada em {ano} neste servidor.", title="🎆 Sem retrospectiva"))
        try:
            avatar = await membro.display_avatar.replace(size=256, static_format="png").read()
        except (discord.HTTPException, ValueError):
            avatar = None
        img = await asyncio.to_thread(desenhar, ano, membro.display_name, interaction.guild.name, d, avatar)
        await interaction.followup.send(file=discord.File(img, filename=f"retrospectiva-{ano}.png"))


async def setup(bot):
    await bot.add_cog(Retrospectiva(bot))
