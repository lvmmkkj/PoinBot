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
from utils.imagem_url import baixar_imagem, formato_valido
from utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)

_PASTA_FONTES = Path(__file__).resolve().parents[2] / "fonts"
FONTES = {
    "baloo": ("Baloo (padrão)", "Baloo2-Bold.ttf"), "poppins": ("Poppins", "Poppins-Bold.ttf"),
    "fredoka": ("Fredoka", "Fredoka-Medium.ttf"), "montserrat": ("Montserrat", "Montserrat-Medium.ttf"),
    "rounded": ("Rounded", "MPLUSRounded1c-Bold.ttf"), "orbitron": ("Orbitron", "Orbitron-Black.ttf"),
    "playfair": ("Playfair", "PlayfairDisplay-Bold.ttf"), "cursiva": ("Cursiva", "DancingScript-Bold.ttf"),
    "gotica": ("Gótica", "UnifrakturCook-Bold.ttf"), "pixel": ("Pixel", "PressStart2P-Regular.ttf"),
    "minecraft": ("Minecraft", "Minecraftia-Regular.ttf"), "mono": ("Mono", "JetBrainsMono-Bold.ttf"),
}
FORMAS = {"circulo": "Círculo", "arredondado": "Arredondado", "quadrado": "Quadrado", "hexagono": "Hexágono"}
# ajustes do cartão: nome -> (mínimo, máximo). Posições são em % do cartão (centro do elemento).
NUMEROS = {
    "angulo": (0, 360), "escurecer": (0, 95), "av_x": (0, 100), "av_y": (0, 100), "av_tam": (60, 360),
    "borda": (0, 30), "ti_x": (0, 100), "ti_y": (0, 100), "ti_tam": (18, 110),
    "su_x": (0, 100), "su_y": (0, 100), "su_tam": (14, 80), "ex_x": (0, 100), "ex_y": (0, 100), "ex_tam": (14, 80),
}
IMAGENS = {"img1": (15, 22), "img2": (85, 22), "img3": (85, 78)}  # posição inicial (%)
for _n in IMAGENS:
    NUMEROS.update({f"{_n}_x": (0, 100), f"{_n}_y": (0, 100), f"{_n}_tam": (20, 1000)})
# modelos de um clique: só ajustes de desenho, os textos continuam os da pessoa
PREDEFINICOES = {
    "lontra": {"nome": "🦦 Lontra", "layout": "centro", "cor": "#F08742", "arte": {
        "cor_fundo": "#3b2214", "cor_fundo2": "#c8662b", "angulo": 25, "su_cor": "#FFE3CC", "fonte": "fredoka"}},
    "noite": {"nome": "🌌 Noite", "layout": "esquerda", "cor": "#7C6CF2", "arte": {
        "cor_fundo": "#0d1030", "cor_fundo2": "#4b2a8a", "angulo": 40, "forma": "hexagono", "borda": 8,
        "fonte": "poppins", "su_cor": "#C9C4FF", "av_tam": 220}},
    "neon": {"nome": "⚡ Neon", "layout": "centro", "cor": "#22E6C8", "arte": {
        "cor_fundo": "#05070d", "cor_fundo2": "#10233a", "angulo": 90, "forma": "arredondado", "borda": 6,
        "fonte": "orbitron", "ti_cor": "#22E6C8", "ti_tam": 46, "su_cor": "#FF5FD2", "su_tam": 26}},
}
CORES = ("cor_fundo", "cor_fundo2", "borda_cor", "ti_cor", "su_cor", "ex_cor")


def ler_arte(dados) -> dict:
    """Só o que for válido; o que faltar usa o desenho padrão. `dados` é o formulário ou o que está salvo."""
    arte = {}
    for nome, (menor, maior) in NUMEROS.items():
        try:
            arte[nome] = min(maior, max(menor, round(float(str(dados.get(nome) or "").replace(",", ".")))))
        except (ValueError, OverflowError):
            pass
    for nome in CORES:
        valor = str(dados.get(nome) or "")
        if len(valor) == 7 and valor[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in valor[1:]):
            arte[nome] = valor
    for nome, opcoes in (("fonte", FONTES), ("forma", FORMAS)):
        if dados.get(nome) in opcoes:
            arte[nome] = dados.get(nome)
    for nome in IMAGENS:
        url = str(dados.get(nome) or "").strip()[:500]
        if url and formato_valido(url):
            arte[nome] = url
    if texto := str(dados.get("extra") or "").strip()[:100]:
        arte["extra"] = texto
    if str(dados.get("sombra") or "") in ("1", "True"):
        arte["sombra"] = True
    return arte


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


def _ajustar(draw: ImageDraw.ImageDraw, texto: str, tamanho: int, largura: int, arquivo: str):
    """Diminui a fonte (e por fim corta o texto) até caber na largura."""
    caminho = str(_PASTA_FONTES / arquivo)
    fonte = ImageFont.truetype(caminho, tamanho)
    while tamanho > 14 and draw.textlength(texto, font=fonte) > largura:
        tamanho -= 2
        fonte = ImageFont.truetype(caminho, tamanho)
    while len(texto) > 1 and draw.textlength(texto, font=fonte) > largura:
        texto = texto[:-2] + "…"
    return texto, fonte


def _mascara(forma: str, lado: int) -> Image.Image:
    """Recorte do avatar, desenhado 4x maior para a borda sair lisa."""
    g = lado * 4
    mascara = Image.new("L", (g, g), 0)
    d = ImageDraw.Draw(mascara)
    if forma == "quadrado":
        d.rectangle((0, 0, g, g), fill=255)
    elif forma == "arredondado":
        d.rounded_rectangle((0, 0, g, g), radius=g // 5, fill=255)
    elif forma == "hexagono":
        d.polygon([(g * x, g * y) for x, y in ((.5, 0), (1, .25), (1, .75), (.5, 1), (0, .75), (0, .25))], fill=255)
    else:
        d.ellipse((0, 0, g, g), fill=255)
    return mascara.resize((lado, lado), Image.LANCZOS)


def _degrade(tamanho: tuple[int, int], cor1: str, cor2: str, angulo: int) -> Image.Image:
    largura, altura = tamanho
    diagonal = int((largura ** 2 + altura ** 2) ** .5) + 2
    # 0° vai da esquerda para a direita; girar no sentido horário
    rampa = Image.linear_gradient("L").rotate(90, expand=True).resize((diagonal, diagonal)).rotate(-angulo)
    sobra = ((diagonal - largura) // 2, (diagonal - altura) // 2)
    mascara = rampa.crop((sobra[0], sobra[1], sobra[0] + largura, sobra[1] + altura))
    return Image.composite(Image.new("RGBA", tamanho, cor2), Image.new("RGBA", tamanho, cor1), mascara)


def desenhar_cartao(avatar: bytes | None, titulo: str, subtitulo: str, cor: str,
                    fundo: Image.Image | None = None, lado: bool = False, arte: dict | None = None,
                    imagens: dict[str, Image.Image] | None = None) -> bytes:
    """PNG 1000x400: fundo, avatar e textos; `arte` (ver ler_arte) muda posição, cores, fonte e formato.

    Fundo animado (GIF, Premium) devolve um GIF menor, com no máximo 15 quadros.
    """
    arte = arte or {}
    if getattr(fundo, "is_animated", False):
        quadros, tempos = [], []
        passo = max(1, -(-fundo.n_frames // 15))
        for i in range(0, fundo.n_frames, passo):
            fundo.seek(i)
            tempos.append(int(fundo.info.get("duration") or 100) * passo)
            png = desenhar_cartao(avatar, titulo, subtitulo, cor, fundo.convert("RGBA"), lado, arte, imagens)
            quadros.append(Image.open(io.BytesIO(png)).resize((600, 240)))
        saida = io.BytesIO()
        quadros[0].save(saida, "GIF", save_all=True, append_images=quadros[1:], duration=tempos, loop=0, optimize=True)
        return saida.getvalue()
    L, A = 1000, 400
    try:
        base = Image.new("RGBA", (L, A), cor)
    except ValueError:
        cor = PADRAO["cor"]
        base = Image.new("RGBA", (L, A), cor)
    if fundo is not None:
        img, veu = ImageOps.fit(fundo, (L, A)).convert("RGBA"), (0, 0, 0, 130)
    elif arte.get("cor_fundo"):
        cor1 = arte["cor_fundo"]
        img = _degrade((L, A), cor1, arte.get("cor_fundo2") or cor1, arte.get("angulo", 0))
        veu = (0, 0, 0, 0)  # quem escolheu a cor quer vê-la como é
    else:
        img, veu = base, (20, 14, 10, 225)
    if "escurecer" in arte:
        veu = (*veu[:3], arte["escurecer"] * 255 // 100)
    img = Image.alpha_composite(img, Image.new("RGBA", (L, A), veu))
    draw = ImageDraw.Draw(img)

    D = arte.get("av_tam", 180)
    # sem posição escolhida: avatar no centro em cima, ou à esquerda com o texto ao lado
    av_x = arte["av_x"] * L // 100 if "av_x" in arte else (60 + D // 2 if lado else L // 2)
    av_y = arte["av_y"] * A // 100 if "av_y" in arte else (A // 2 if lado else 35 + D // 2)
    if D:
        forma, borda = arte.get("forma", "circulo"), arte.get("borda", 7)
        if borda:
            anel = D + borda * 2
            img.paste(Image.new("RGBA", (anel, anel), arte.get("borda_cor") or cor),
                      (av_x - anel // 2, av_y - anel // 2), _mascara(forma, anel))
        try:
            foto = Image.open(io.BytesIO(avatar or b"")).convert("RGBA")
        except Exception:
            foto = Image.new("RGBA", (D, D), (80, 70, 62, 255))
        img.paste(ImageOps.fit(foto, (D, D)), (av_x - D // 2, av_y - D // 2), _mascara(forma, D))

    # por cima do avatar (coroa, moldura) e por baixo dos textos
    for nome, (px, py) in IMAGENS.items():
        if enfeite := (imagens or {}).get(nome):
            tam = arte.get(f"{nome}_tam", 120)
            enfeite = ImageOps.contain(enfeite.convert("RGBA"), (tam, tam))
            camada = Image.new("RGBA", (L, A))
            camada.paste(enfeite, (arte.get(f"{nome}_x", px) * L // 100 - enfeite.width // 2,
                                   arte.get(f"{nome}_y", py) * A // 100 - enfeite.height // 2))
            img = Image.alpha_composite(img, camada)
    draw = ImageDraw.Draw(img)

    texto_x = av_x + D // 2 + 45 if lado else L // 2
    arquivo = FONTES[arte.get("fonte", "baloo")][1]
    linhas = (("ti", titulo, 52, 170 if lado else 275, "#FFFFFF"),
              ("su", subtitulo, 32, 240 if lado else 340, "#E7D9CC"),
              ("ex", arte.get("extra", ""), 24, 320 if lado else 378, "#E7D9CC"))
    for p, texto, tamanho, altura, tinta in linhas:
        if not texto:
            continue
        movido = f"{p}_x" in arte
        x = arte[f"{p}_x"] * L // 100 if movido else texto_x
        y = arte[f"{p}_y"] * A // 100 if f"{p}_y" in arte else altura
        esquerda = lado and not movido
        largura = L - x - 40 if esquerda else 2 * min(x, L - x) - 20
        texto, fonte = _ajustar(draw, texto, arte.get(f"{p}_tam", tamanho), max(largura, 80), arquivo)
        sombra = {"stroke_width": 3, "stroke_fill": "#000000"} if arte.get("sombra") else {}
        draw.text((x, y), texto, font=fonte, fill=arte.get(f"{p}_cor") or tinta,
                  anchor="lm" if esquerda else "mm", **sombra)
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
    arte = ler_arte(cfg.get("arte") or {})
    imagens = {}
    links = [(n, arte[n]) for n in IMAGENS if n in arte] + ([("fundo", cfg["fundo"])] if cfg.get("fundo") else [])
    if links:
        async with aiohttp.ClientSession() as sessao:
            for nome, url in links:
                try:
                    if nome == "fundo":
                        fundo = await baixar_imagem(sessao, url, animada=True)
                    else:
                        imagens[nome] = await baixar_imagem(sessao, url)
                except Exception as e:
                    logger.warning("[boas-vindas] %s não baixou: %s", nome, e)
    if "extra" in arte:
        arte["extra"] = _texto(arte["extra"], membro)
    async with _DESENHOS:
        return await asyncio.to_thread(
            desenhar_cartao, avatar,
            _texto(cfg.get("titulo") or PADRAO["titulo"], membro),
            _texto(cfg.get("subtitulo") or PADRAO["subtitulo"], membro),
            cfg.get("cor") or PADRAO["cor"], fundo, cfg.get("layout") == "esquerda", arte, imagens,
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


RODAPE_PADRAO = "Poin • Boas-vindas"


def sem_premium(cfg: dict) -> dict:
    """Rodapé, fundo próprio e imagens são do Premium: sem ele sai o rodapé padrão e o cartão só com o desenho."""
    entrada = cfg.get("entrada") or {}
    arte = {k: v for k, v in (entrada.get("arte") or {}).items() if k not in IMAGENS}
    cfg = {**cfg, "entrada": {**entrada, "fundo": "", **({"arte": arte} if "arte" in entrada else {})}}
    return {k: {**v, "rodape": RODAPE_PADRAO, "rodape_icone": ""} for k, v in cfg.items()}


class BoasVindasCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _config(self, guild_id: int) -> dict:
        try:
            cfg = (await self.bot.db.get_guild_settings(str(guild_id))).get("boas_vindas") or {}
            if cfg and not await self.bot.db.is_premium(str(guild_id)):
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
