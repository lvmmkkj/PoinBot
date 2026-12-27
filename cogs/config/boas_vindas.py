# cogs/config/boas_vindas.py
"""Mensagens de entrada e saída, cartão com o avatar e DM de boas-vindas (configurados no site)."""
from __future__ import annotations

import asyncio
import io
import logging
from pathlib import Path

import aiohttp
import discord
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont, ImageOps

from cogs.leveling.rewards import _format_template, _url_final
from utils import components as comp
from utils.imagem_url import baixar_imagem
from utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)

_DESENHOS = asyncio.Semaphore(2)  # numa enxurrada de entradas, o resto do bot continua respondendo
_FONTE = str(Path(__file__).resolve().parents[2] / "fonts" / "Baloo2-Bold.ttf")
PADRAO = {
    "entrada": "Boas-vindas, {mention}! Você é a pessoa número {membros} do **{server}**.",
    "saida": "**{display_name}** saiu do servidor.",
    "dm": "Oi, {display_name}! Que bom ter você no **{server}**.",
    "titulo": "Boas-vindas, {display_name}!",
    "subtitulo": "Membro número {membros}",
    "cor": "#F08742",
}
ESTILOS = ("texto", "embed", "moderno")


def _texto(modelo: str, membro) -> str:
    return _format_template(modelo, membro, membro.guild, 0)


def _ajustar(draw: ImageDraw.ImageDraw, texto: str, tamanho: int, largura: int):
    """Diminui a fonte (e por fim corta o texto) até caber na largura."""
    fonte = ImageFont.truetype(_FONTE, tamanho)
    while tamanho > 22 and draw.textlength(texto, font=fonte) > largura:
        tamanho -= 2
        fonte = ImageFont.truetype(_FONTE, tamanho)
    while len(texto) > 1 and draw.textlength(texto, font=fonte) > largura:
        texto = texto[:-2] + "…"
    return texto, fonte


def desenhar_cartao(avatar: bytes | None, titulo: str, subtitulo: str, cor: str,
                    fundo: Image.Image | None = None, lado: bool = False) -> bytes:
    """PNG 1000x400: fundo, avatar redondo e duas linhas; `lado` põe o avatar à esquerda.

    Fundo animado (GIF, Premium) devolve um GIF menor, com no máximo 15 quadros.
    """
    if getattr(fundo, "is_animated", False):
        quadros, tempos = [], []
        passo = max(1, -(-fundo.n_frames // 15))
        for i in range(0, fundo.n_frames, passo):
            fundo.seek(i)
            tempos.append(int(fundo.info.get("duration") or 100) * passo)
            png = desenhar_cartao(avatar, titulo, subtitulo, cor, fundo.convert("RGBA"), lado)
            quadros.append(Image.open(io.BytesIO(png)).resize((600, 240)))
        saida = io.BytesIO()
        quadros[0].save(saida, "GIF", save_all=True, append_images=quadros[1:], duration=tempos, loop=0, optimize=True)
        return saida.getvalue()
    L, A, D = 1000, 400, 180
    try:
        base = Image.new("RGBA", (L, A), cor)
    except ValueError:
        cor = PADRAO["cor"]
        base = Image.new("RGBA", (L, A), cor)
    if fundo is None:
        img = Image.alpha_composite(base, Image.new("RGBA", (L, A), (20, 14, 10, 225)))
    else:
        img = Image.alpha_composite(ImageOps.fit(fundo, (L, A)), Image.new("RGBA", (L, A), (0, 0, 0, 130)))
    draw = ImageDraw.Draw(img)
    x, y = (60, (A - D) // 2) if lado else ((L - D) // 2, 35)
    draw.ellipse((x - 7, y - 7, x + D + 7, y + D + 7), fill=cor)
    try:
        foto = Image.open(io.BytesIO(avatar or b"")).convert("RGBA")
    except Exception:
        foto = Image.new("RGBA", (D, D), (80, 70, 62, 255))
    mascara = Image.new("L", (D * 4, D * 4), 0)
    ImageDraw.Draw(mascara).ellipse((0, 0, D * 4, D * 4), fill=255)
    img.paste(ImageOps.fit(foto, (D, D)), (x, y), mascara.resize((D, D)))
    centro, ancora, largura = (x + D + 45, "lm", L - D - 145) if lado else (L // 2, "mm", L - 80)
    linhas = ((titulo, 52, 170 if lado else 275, "white"), (subtitulo, 32, 240 if lado else 340, "#E7D9CC"))
    for texto, tamanho, altura, tinta in linhas:
        texto, fonte = _ajustar(draw, texto, tamanho, largura)
        draw.text((centro, altura), texto, font=fonte, fill=tinta, anchor=ancora)
    saida = io.BytesIO()
    img.convert("RGB").save(saida, "PNG")
    return saida.getvalue()


async def cartao_de(membro, cfg: dict) -> bytes:
    """Baixa avatar e fundo e desenha o cartão de `membro` com a configuração de entrada."""
    avatar = fundo = None
    try:
        avatar = await membro.display_avatar.with_size(256).read()
    except discord.DiscordException:
        pass
    if cfg.get("fundo"):
        try:
            async with aiohttp.ClientSession() as sessao:
                fundo = await baixar_imagem(sessao, cfg["fundo"], animada=True)
        except Exception as e:
            logger.warning("[boas-vindas] fundo não baixou: %s", e)
    async with _DESENHOS:
        return await asyncio.to_thread(
            desenhar_cartao, avatar,
            _texto(cfg.get("titulo") or PADRAO["titulo"], membro),
            _texto(cfg.get("subtitulo") or PADRAO["subtitulo"], membro),
            cfg.get("cor") or PADRAO["cor"], fundo, cfg.get("layout") == "esquerda",
        )


def _cor(cfg: dict) -> int:
    try:
        return int(str(cfg.get("e_cor") or PADRAO["cor"]).lstrip("#"), 16)
    except ValueError:
        return int(PADRAO["cor"][1:], 16)


async def montar(membro, tipo: str, cfg: dict) -> dict:
    """Kwargs de envio para "entrada", "saida" ou "dm", no estilo texto, embed ou moderno."""
    mensagem = _texto(cfg.get("mensagem") or PADRAO[tipo], membro)
    estilo = cfg.get("estilo") or "texto"
    titulo = _texto(cfg.get("e_titulo"), membro)[:256]
    rodape = _texto(cfg.get("rodape"), membro)[:300]
    fora = _texto(cfg.get("fora"), membro)[:1000]  # fora do embed a menção notifica
    cartao = tipo == "entrada" and cfg.get("cartao")
    arquivo = None
    if cartao:
        dados = await cartao_de(membro, cfg)
        arquivo = "boas-vindas.gif" if dados[:3] == b"GIF" else "boas-vindas.png"
    imagem = f"attachment://{arquivo}" if cartao else _url_final(cfg.get("imagem"), membro)
    miniatura = _url_final(cfg.get("miniatura"), membro)
    campos = [(_texto(f.get("name"), membro)[:256], _texto(f.get("value"), membro)[:1024], bool(f.get("inline")))
              for f in (cfg.get("campos") or [])[:10] if f.get("name") and f.get("value")]
    # só a própria pessoa pode ser mencionada: nada de @everyone nem cargos
    kwargs = {"allowed_mentions": discord.AllowedMentions(everyone=False, roles=False, users=[membro])}

    if estilo == "embed":
        emb = discord.Embed(title=titulo or None, description=mensagem[:4000], color=_cor(cfg))
        if autor := _texto(cfg.get("autor"), membro)[:256]:
            emb.set_author(name=autor, icon_url=_url_final(cfg.get("autor_icone"), membro))
        if miniatura:
            emb.set_thumbnail(url=miniatura)
        if imagem:
            emb.set_image(url=imagem)
        for nome, valor, lado in campos:
            emb.add_field(name=nome, value=valor, inline=lado)
        if rodape:
            emb.set_footer(text=rodape, icon_url=_url_final(cfg.get("rodape_icone"), membro))
        kwargs["embed"] = emb
        if fora:
            kwargs["content"] = fora
    elif estilo == "moderno":
        caixa = comp.container(accent=_cor(cfg))
        corpo = (f"## {titulo}\n" if titulo else "") + mensagem
        corpo += "".join(f"\n**{n}**\n{v}" for n, v, _ in campos)
        caixa.add_item(comp.section(corpo[:3500], accessory=comp.thumb(miniatura) if miniatura else None))
        if imagem:
            caixa.add_item(comp.gallery(imagem))
        if rodape:
            caixa.add_item(comp.separator())
            caixa.add_item(comp.text(f"-# {rodape}"))
        view = discord.ui.LayoutView()
        if fora:  # o modo moderno não aceita `content`
            view.add_item(comp.text(fora))
        view.add_item(caixa)
        kwargs["view"] = view
    else:
        kwargs["content"] = mensagem[:2000]

    if cartao:
        kwargs["file"] = discord.File(io.BytesIO(dados), arquivo)
    return kwargs


def sem_premium(cfg: dict) -> dict:
    """Fundo próprio (parado ou animado) é do Premium: sem ele, o cartão sai no fundo padrão."""
    return {**cfg, "entrada": {**(cfg.get("entrada") or {}), "fundo": ""}}


class BoasVindasCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _config(self, guild_id: int) -> dict:
        try:
            cfg = (await self.bot.db.get_guild_settings(str(guild_id))).get("boas_vindas") or {}
            if (cfg.get("entrada") or {}).get("fundo") and not await self.bot.db.is_premium(str(guild_id)):
                return sem_premium(cfg)
            return cfg
        except Exception as e:
            logger.warning("[boas-vindas] sem configuração guild=%s: %s", guild_id, e)
            return {}

    async def _no_canal(self, membro, tipo: str, cfg: dict) -> None:
        if not cfg.get("on"):
            return
        canal = membro.guild.get_channel(int(cfg.get("canal") or 0))
        if canal is None:
            return
        try:
            await rate_limiter.send(canal, **await montar(membro, tipo, cfg))
        except Exception as e:
            logger.warning("[boas-vindas] %s não enviada guild=%s: %s", tipo, membro.guild.id, e)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        cfg = await self._config(member.guild.id)
        await self._no_canal(member, "entrada", cfg.get("entrada") or {})
        dm = cfg.get("dm") or {}
        if dm.get("on"):
            try:
                await member.send(**await montar(member, "dm", dm))
            except discord.HTTPException:
                pass  # DM fechada

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if member.bot:
            return
        cfg = await self._config(member.guild.id)
        await self._no_canal(member, "saida", cfg.get("saida") or {})


async def setup(bot: commands.Bot):
    await bot.add_cog(BoasVindasCog(bot))
