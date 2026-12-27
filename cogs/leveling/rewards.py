# cogs/leveling/rewards.py
"""Escuta poin_level_up, envia anúncio customizável e entrega cargo — com rate limiter."""
import logging
import re

import discord
from discord import ui
from discord.ext import commands

from shared.constants import xp_acumulado
from shared.protecoes import permissoes_graves
from utils import components as comp
from utils.embeds import STAR, STREAK
from utils.emojis_app import texto_original
from utils.imagem_url import formato_valido
from utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


# ─── Constantes ───
DEFAULT_COLOR = 0xF08742
DEFAULT_TITLE = "🎉 Level Up!"
DEFAULT_MSG = "Parabéns {mention}, você chegou ao nível {level}!"
DEFAULT_FOOTER = "Poin • Sistema de Níveis"

_VALID_MODES = {"atual", "canal", "dm", "off", "desativado"}
_VALID_TYPES = {"modern", "embed", "text"}
_VARIAVEL_RE = re.compile(r"\{(mention|user|name|username|display_name|level|xp|server|membros|avatar)\}")

# Limites do Discord (o texto puro e o Moderno têm folga para o trecho fixo e as variáveis)
_MAX_TEXTO = 1900
_MAX_MODERNO = 3700
_URLS = {
    "announce_author_icon": "Ícone do autor",
    "announce_thumbnail": "Thumbnail",
    "announce_image": "Imagem grande",
    "announce_footer_icon": "Ícone do rodapé",
}
_LIMITES = {
    "announce_title": ("Título", 256),
    "announce_message": ("Mensagem", 4000),
    "announce_author_name": ("Nome do autor", 256),
    "announce_footer_text": ("Rodapé", 2048),
}


def _format_template(
    template: str | None,
    member: discord.Member,
    guild: discord.Guild,
    novo_nivel: int,
) -> str:
    """Substitui variáveis no template de anúncio."""
    if not template:
        return ""
    valores = {
        "mention": member.mention,
        "user": member.mention,
        "name": member.name,
        "username": member.name,
        "display_name": member.display_name,
        "level": str(novo_nivel),
        "xp": f"{xp_acumulado(novo_nivel):,}".replace(",", "."),
        "server": guild.name,
        "membros": str(guild.member_count or 0),
        "avatar": member.display_avatar.url,
    }
    # Uma passada só: um membro chamado "{server}" não vira outra variável.
    return _VARIAVEL_RE.sub(lambda m: valores[m.group(1)], str(template))


def _url_final(raw: str | None, member: discord.Member) -> str | None:
    """URL pronta para o Discord, ou None se for inválida (uma URL ruim derruba o anúncio inteiro)."""
    url = str(raw or "").strip().replace("{avatar}", member.display_avatar.url)
    return url if formato_valido(url) else None


def validar_anuncio(dados: dict) -> str | None:
    """Erro legível se o Discord fosse recusar este anúncio. Só confere as chaves presentes."""
    for chave, nome in _URLS.items():
        url = str(dados.get(chave) or "").strip()
        if url and url != "{avatar}" and not formato_valido(url):
            return f"{nome}: use um link começando com http:// ou https://, sem espaços, aspas ou parênteses."

    for chave, (nome, limite) in _LIMITES.items():
        if len(str(dados.get(chave) or "")) > limite:
            return f"{nome}: máximo de {limite} caracteres."

    titulo, msg = str(dados.get("announce_title") or ""), str(dados.get("announce_message") or "")
    tipo = dados.get("announce_type")
    if tipo == "text" and len(titulo) + len(msg) > _MAX_TEXTO:
        return f"No estilo Texto Puro, título e mensagem somam no máximo {_MAX_TEXTO} caracteres."
    if tipo == "modern" and len(titulo) + len(msg) > _MAX_MODERNO:
        return f"No estilo Moderno, título e mensagem somam no máximo {_MAX_MODERNO} caracteres."

    fields = dados.get("announce_fields") or []
    if len(fields) > 25:
        return "Use no máximo 25 campos."
    for i, f in enumerate(fields, 1):
        if not f.get("name") or not f.get("value"):
            return f"Campo {i}: preencha o nome e o valor."
        if len(f["name"]) > 256 or len(f["value"]) > 1024:
            return f"Campo {i}: o nome vai até 256 caracteres e o valor até 1024."

    total = len(titulo) + len(msg) + sum(len(f["name"]) + len(f["value"]) for f in fields)
    total += len(str(dados.get("announce_author_name") or "")) + len(str(dados.get("announce_footer_text") or ""))
    if total > 6000:
        return f"O anúncio inteiro soma {total} caracteres; o Discord aceita até 6000."
    return None


def _parse_color(raw: str | None) -> int:
    """Parseia cor HEX. Fallback pro laranja Poin."""
    if not raw:
        return DEFAULT_COLOR
    raw = str(raw).strip()
    if not raw.startswith("#"):
        raw = "#" + raw
    try:
        if len(raw) == 4:
            raw = "#" + raw[1] + raw[1] + raw[2] + raw[2] + raw[3] + raw[3]
        return int(raw.replace("#", ""), 16)
    except (ValueError, IndexError):
        return DEFAULT_COLOR


def _build_announcement(
    announce_type: str,
    title_formatted: str,
    formatted: str,
    color_int: int,
    member: discord.Member,
    settings: dict,
    banner_url: str | None,
    show_avatar: bool,
    guild: discord.Guild,
    novo_nivel: int,
) -> dict:
    """Constrói os kwargs pra envio do anúncio (view, embed ou content).

    Retorna dict com:
      - {"view": view, "content": None} → modern
      - {"embed": emb, "content": None} → embed
      - {"content": "..."} → text
    """
    if announce_type == "modern":
        c = comp.container(accent=color_int)
        texto = f"## {title_formatted}\n{formatted}"[:3800]
        avatar = comp.thumb(member.display_avatar.url) if show_avatar else None
        c.add_item(comp.section(texto, accessory=avatar))
        c.add_item(comp.separator())
        c.add_item(comp.text(f"-# {STREAK} Continue assim para chegar ao nível **{novo_nivel + 1}**"))

        if banner_url:
            try:
                c.add_item(comp.gallery(banner_url))
            except Exception:
                pass

        v = ui.LayoutView()
        v.add_item(c)
        return {"view": v}

    if announce_type == "embed":
        emb = discord.Embed(color=color_int)
        if title_formatted:
            emb.title = title_formatted[:256]
        if formatted:
            emb.description = formatted[:4096]

        author_name = settings.get("announce_author_name")
        if author_name:
            emb.set_author(
                name=_format_template(author_name, member, guild, novo_nivel)[:256],
                icon_url=_url_final(settings.get("announce_author_icon"), member),
            )

        thumbnail = _url_final(settings.get("announce_thumbnail"), member)
        if thumbnail:
            emb.set_thumbnail(url=thumbnail)
        elif show_avatar and member.display_avatar:
            emb.set_thumbnail(url=member.display_avatar.url)

        if banner_url:
            emb.set_image(url=banner_url)

        footer_text = settings.get("announce_footer_text")
        if footer_text is None:  # nunca configurado; "" = o servidor escondeu o rodapé
            footer_text = DEFAULT_FOOTER
        footer_text = str(footer_text).replace("PoinBot", "Poin")  # nome antigo salvo no banco
        if footer_text:
            emb.set_footer(
                text=_format_template(footer_text, member, guild, novo_nivel)[:2048],
                icon_url=_url_final(settings.get("announce_footer_icon"), member),
            )

        fields = settings.get("announce_fields") or []
        if isinstance(fields, list):
            for field in fields[:25]:
                if not isinstance(field, dict):
                    continue
                f_name = _format_template(field.get("name", ""), member, guild, novo_nivel)
                f_value = _format_template(field.get("value", ""), member, guild, novo_nivel)
                if f_name and f_value:
                    emb.add_field(
                        name=f_name[:256], value=f_value[:1024],
                        inline=bool(field.get("inline", False)),
                    )

        return {"embed": emb}

    # text
    return {"content": f"**{title_formatted}**\n{formatted}"[:2000]}


def sem_rodape_proprio(settings: dict) -> dict:
    """Editar o rodapé é do Premium: sem ele sai o padrão (o texto salvo fica guardado)."""
    return {k: v for k, v in settings.items() if k not in ("announce_footer_text", "announce_footer_icon")}


def montar_anuncio(
    member: discord.Member, guild: discord.Guild, novo_nivel: int, settings: dict,
) -> dict:
    """Kwargs de envio do anúncio, a partir das configs do servidor."""
    announce_type = str(settings.get("announce_type") or "modern").strip().lower()
    if announce_type not in _VALID_TYPES:
        announce_type = "modern"
    titulo = settings.get("announce_title") or DEFAULT_TITLE
    if titulo == DEFAULT_TITLE:  # o painel salva o padrão como texto; o emoji próprio entra só no envio
        titulo = f"{STAR} Level Up!"

    return _build_announcement(
        announce_type,
        _format_template(titulo, member, guild, novo_nivel),
        _format_template(settings.get("announce_message") or DEFAULT_MSG, member, guild, novo_nivel),
        _parse_color(settings.get("announce_color")),
        member, settings,
        _url_final(settings.get("announce_image"), member),
        bool(settings.get("announce_show_avatar", True)),
        guild, novo_nivel,
    )


async def testar_anuncio(enviar, member: discord.Member, settings: dict) -> str | None:
    """Envia o anúncio de exemplo (nível 10) por `enviar`. Retorna o erro legível, ou None se deu certo."""
    try:
        with texto_original():
            await enviar(**montar_anuncio(member, member.guild, 10, settings))
    except discord.Forbidden:
        return "Não consegui te enviar a mensagem. Libere as DMs deste servidor e tente de novo."
    except discord.HTTPException as e:
        return f"O Discord recusou este anúncio (URL inválida ou texto longo demais?): {e.text or e}"[:1000]
    return None


async def _enviar_no_canal(canal, member: discord.Member, novo_nivel: int, kwargs: dict):
    """Se o Discord recusar o visual do servidor, manda o anúncio simples em vez de sumir com ele."""
    with texto_original():  # texto e emojis escolhidos pelo servidor
        msg = await rate_limiter.send(canal, **kwargs)
    if msg is None:
        msg = await rate_limiter.send(
            canal, _format_template(DEFAULT_MSG, member, member.guild, novo_nivel),
        )
    return msg


# ═══════════════════════════════════════════════════════
# Processamento principal
# ═══════════════════════════════════════════════════════
async def processar_level_up(
    bot, db, guild: discord.Guild, member: discord.Member,
    channel, novo_nivel: int, settings: dict,
):
    guild_id = str(guild.id)
    if bot:  # gatilho das Automações
        bot.dispatch("poin_nivel", member, channel, novo_nivel)

    # ─── Normaliza configs ───
    announce_mode = str(settings.get("announce_mode") or "atual").strip().lower()
    if announce_mode not in _VALID_MODES:
        announce_mode = "atual"

    # ─── Envio do anúncio ───
    if announce_mode not in ("off", "desativado"):
        visual = settings if await db.is_premium(guild_id) else sem_rodape_proprio(settings)
        kwargs = montar_anuncio(member, guild, novo_nivel, visual)

        if announce_mode == "dm":
            try:
                try:
                    with texto_original():
                        await member.send(**kwargs)
                except discord.Forbidden:
                    raise
                except discord.HTTPException as e:
                    logger.warning("[LevelRewards] visual recusado na DM (guild=%s): %s", guild_id, e)
                    await member.send(_format_template(DEFAULT_MSG, member, guild, novo_nivel))
            except discord.Forbidden:
                pass
            except Exception as e:
                logger.exception(
                    "LevelRewards.processar_level_up DM (User: %s): %s",
                    member.id, e,
                )

        elif announce_mode == "canal":
            chan_id = settings.get("announce_channel")
            target = None
            if chan_id and str(chan_id).isdigit():
                target = guild.get_channel(int(chan_id))
            if target:
                msg = await _enviar_no_canal(target, member, novo_nivel, kwargs)
                if msg is None and channel is not None:
                    await _enviar_no_canal(channel, member, novo_nivel, kwargs)
            elif channel is not None:
                await _enviar_no_canal(channel, member, novo_nivel, kwargs)

        else:  # "atual"
            if channel is not None:
                await _enviar_no_canal(channel, member, novo_nivel, kwargs)

    await entregar_cargos(db, guild, member, novo_nivel, settings)


async def entregar_cargos(db, guild: discord.Guild, member: discord.Member, novo_nivel: int, settings: dict) -> None:
    """Entrega os cargos de recompensa do nível, respeitando acumular/substituir."""
    guild_id = str(guild.id)
    try:
        rewards = await db.get_level_rewards(guild_id)
    except Exception as e:
        logger.exception(
            "LevelRewards.get_level_rewards falhou (Guild: %s): %s",
            guild_id, e,
        )
        return

    # Todas as recompensas já alcançadas: quem pula níveis (ganho grande de XP) não perde o cargo.
    alcancadas: list[discord.Role] = []
    for r in sorted(rewards or [], key=lambda r: int(r.get("level_required") or 0)):
        try:
            if int(r.get("level_required") or 0) <= novo_nivel and (role := guild.get_role(int(r["role_id"]))):
                alcancadas.append(role)
        except (ValueError, TypeError, KeyError):
            continue
    if not alcancadas:
        return
    new_role = alcancadas[-1]

    raw = settings.get("stack_roles")
    if isinstance(raw, bool):
        stack_mode = "acumular" if raw else "substituir"
    else:
        stack_mode = str(raw or "substituir").strip().lower()
        if stack_mode not in ("acumular", "substituir"):
            stack_mode = "substituir"

    if stack_mode == "substituir":
        for prev in set(alcancadas) - {new_role}:
            if prev in member.roles:
                try:
                    await member.remove_roles(
                        prev, reason=f"Substituição no nível {novo_nivel}",
                    )
                except (discord.Forbidden, discord.HTTPException) as e:
                    logger.exception(
                        "LevelRewards.remove_roles falhou (Role: %s, User: %s): %s",
                        prev.id, member.id, e,
                    )

    for role in (alcancadas if stack_mode == "acumular" else [new_role]):
        if role in member.roles or permissoes_graves(role):
            continue
        try:
            await member.add_roles(
                role, reason=f"Recompensa nível {novo_nivel}",
            )
        except (discord.Forbidden, discord.HTTPException) as e:
            logger.exception(
                "LevelRewards.add_roles falhou (Role: %s, User: %s): %s",
                role.id, member.id, e,
            )


class LevelRewards(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_poin_level_up(
        self, guild: discord.Guild, member: discord.Member,
        channel, novo_nivel: int, settings: dict,
    ):
        try:
            await processar_level_up(
                self.bot, self.bot.db, guild, member, channel,
                novo_nivel, settings,
            )
        except Exception as e:
            logger.exception(
                "LevelRewards.on_poin_level_up crash (Guild: %s, User: %s, Level: %s): %s",
                guild.id, member.id, novo_nivel, e,
            )


async def setup(bot):
    await bot.add_cog(LevelRewards(bot))