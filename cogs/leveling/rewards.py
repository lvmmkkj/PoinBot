# cogs/leveling/rewards.py
"""Escuta poin_level_up, envia anúncio customizável e entrega cargo — com rate limiter."""
import logging

import discord
from discord import ui
from discord.ext import commands

from utils import components as comp, embeds
from utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


# ─── Constantes ───
DEFAULT_COLOR = 0xF08742
DEFAULT_THUMB = "https://cdn.discordapp.com/emojis/1548061433521119343.png"
DEFAULT_TITLE = "🎉 Level Up!"
DEFAULT_MSG = "Parabéns {mention}, você chegou ao nível {level}!"
DEFAULT_FOOTER = "Poin • Sistema de Níveis"

_VALID_MODES = {"atual", "canal", "dm", "off", "desativado"}
_VALID_TYPES = {"modern", "embed", "text"}


def _format_template(
    template: str | None,
    member: discord.Member,
    guild: discord.Guild,
    novo_nivel: int,
) -> str:
    """Substitui variáveis no template de anúncio."""
    if not template:
        return ""
    return (
        str(template)
        .replace("{mention}", member.mention)
        .replace("{user}", member.mention)
        .replace("{name}", member.name)
        .replace("{username}", member.name)
        .replace("{level}", str(novo_nivel))
        .replace("{server}", guild.name)
    )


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
        c.add_item(comp.text(f"## {title_formatted}\n{formatted}"))
        c.add_item(comp.separator())

        thumb_url = (
            member.display_avatar.url
            if show_avatar and member.display_avatar
            else DEFAULT_THUMB
        )

        c.add_item(comp.section(
            f"🌟 **Novo Nível:** `{novo_nivel}`\n"
            f"👤 **Membro:** {member.mention}",
            accessory=comp.thumb(thumb_url),
        ))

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
            emb.title = title_formatted
        if formatted:
            emb.description = formatted

        author_name = settings.get("announce_author_name")
        if author_name:
            emb.set_author(
                name=_format_template(author_name, member, guild, novo_nivel),
                icon_url=settings.get("announce_author_icon") or None,
            )

        thumbnail = settings.get("announce_thumbnail")
        if thumbnail:
            emb.set_thumbnail(url=thumbnail)
        elif show_avatar and member.display_avatar:
            emb.set_thumbnail(url=member.display_avatar.url)

        if banner_url:
            emb.set_image(url=banner_url)

        footer_text = settings.get("announce_footer_text")
        footer_icon = settings.get("announce_footer_icon")
        if footer_text or footer_icon:
            emb.set_footer(
                text=_format_template(footer_text, member, guild, novo_nivel) or "",
                icon_url=footer_icon or None,
            )
        else:
            emb.set_footer(text=DEFAULT_FOOTER)

        fields = settings.get("announce_fields") or []
        if isinstance(fields, list):
            for field in fields:
                if not isinstance(field, dict):
                    continue
                f_name = _format_template(field.get("name", ""), member, guild, novo_nivel)
                f_value = _format_template(field.get("value", ""), member, guild, novo_nivel)
                if f_name and f_value:
                    emb.add_field(
                        name=f_name, value=f_value,
                        inline=bool(field.get("inline", False)),
                    )

        return {"embed": emb}

    # text
    return {"content": f"**{title_formatted}**\n{formatted}"}


def montar_anuncio(
    member: discord.Member, guild: discord.Guild, novo_nivel: int, settings: dict,
) -> dict:
    """Kwargs de envio do anúncio, a partir das configs do servidor."""
    announce_type = str(settings.get("announce_type") or "embed").strip().lower()
    if announce_type not in _VALID_TYPES:
        announce_type = "embed"

    return _build_announcement(
        announce_type,
        _format_template(settings.get("announce_title") or DEFAULT_TITLE, member, guild, novo_nivel),
        _format_template(settings.get("announce_message") or DEFAULT_MSG, member, guild, novo_nivel),
        _parse_color(settings.get("announce_color")),
        member, settings,
        settings.get("announce_image") or None,
        bool(settings.get("announce_show_avatar", True)),
        guild, novo_nivel,
    )


async def testar_anuncio(enviar, member: discord.Member, settings: dict) -> str | None:
    """Envia o anúncio de exemplo (nível 10) por `enviar`. Retorna o erro legível, ou None se deu certo."""
    try:
        await enviar(**montar_anuncio(member, member.guild, 10, settings))
    except discord.Forbidden:
        return "Não consegui te enviar a mensagem. Libere as DMs deste servidor e tente de novo."
    except discord.HTTPException as e:
        return f"O Discord recusou este anúncio (URL inválida ou texto longo demais?): {e.text or e}"[:1000]
    return None


# ═══════════════════════════════════════════════════════
# Processamento principal
# ═══════════════════════════════════════════════════════
async def processar_level_up(
    bot, db, guild: discord.Guild, member: discord.Member,
    channel, novo_nivel: int, settings: dict,
):
    guild_id = str(guild.id)

    # ─── Normaliza configs ───
    announce_mode = str(settings.get("announce_mode") or "atual").strip().lower()
    if announce_mode not in _VALID_MODES:
        announce_mode = "atual"

    # ─── Envio do anúncio ───
    if announce_mode not in ("off", "desativado"):
        kwargs = montar_anuncio(member, guild, novo_nivel, settings)

        if announce_mode == "dm":
            try:
                await member.send(**kwargs)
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
                msg = await rate_limiter.send(target, **kwargs)
                if msg is None and channel is not None:
                    await rate_limiter.send(channel, **kwargs)
            elif channel is not None:
                await rate_limiter.send(channel, **kwargs)

        else:  # "atual"
            if channel is not None:
                await rate_limiter.send(channel, **kwargs)

    # ─── Recompensa de cargo ───
    try:
        rewards = await db.get_level_rewards(guild_id)
    except Exception as e:
        logger.exception(
            "LevelRewards.get_level_rewards falhou (Guild: %s): %s",
            guild_id, e,
        )
        return

    if not rewards:
        return

    current = next(
        (r for r in rewards if int(r.get("level_required", 0)) == novo_nivel),
        None,
    )
    if not current:
        return

    try:
        new_role = guild.get_role(int(current["role_id"]))
    except (ValueError, TypeError, KeyError):
        new_role = None
    if not new_role:
        return

    raw = settings.get("stack_roles")
    if isinstance(raw, bool):
        stack_mode = "acumular" if raw else "substituir"
    else:
        stack_mode = str(raw or "substituir").strip().lower()
        if stack_mode not in ("acumular", "substituir"):
            stack_mode = "substituir"

    if stack_mode == "substituir":
        anteriores: list[discord.Role] = []
        for r in rewards:
            try:
                if int(r.get("level_required", 0)) >= novo_nivel:
                    continue
                role = guild.get_role(int(r["role_id"]))
                if role:
                    anteriores.append(role)
            except (ValueError, TypeError, KeyError):
                continue

        for prev in anteriores:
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

    if new_role not in member.roles:
        try:
            await member.add_roles(
                new_role, reason=f"Recompensa nível {novo_nivel}",
            )
        except (discord.Forbidden, discord.HTTPException) as e:
            logger.exception(
                "LevelRewards.add_roles falhou (Role: %s, User: %s): %s",
                new_role.id, member.id, e,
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