# cogs/utility/info.py
"""Comandos de info e links — convertidos para Components V2."""
import logging
import os
import platform
import re
import time
from datetime import datetime, timezone

import discord
from discord import app_commands, ui
from discord.ext import commands

from shared.constants import xp_no_nivel, BOT_ID, BOT_INVITE, WEBSITE_URL
from shared.command_utils import contar_comandos_folha, OWNER_ONLY
from utils import components as comp, embeds

logger = logging.getLogger(__name__)

try:
    import psutil  # type: ignore
    _HAS_PSUTIL = True
except ImportError:
    psutil = None  # type: ignore
    _HAS_PSUTIL = False
    logger.warning("[info] psutil não instalado — informações de memória indisponíveis.")


def _barra_progresso(atual: int, total: int, tamanho: int = 12) -> str:
    if total <= 0:
        return "░" * tamanho
    pct = max(0.0, min(1.0, atual / total))
    preenchido = min(tamanho, int(pct * tamanho))
    return "█" * preenchido + "░" * (tamanho - preenchido)


def _formatar_bytes(bytes_: float) -> str:
    for unidade in ("B", "KB", "MB", "GB"):
        if bytes_ < 1024:
            return f"{bytes_:.1f} {unidade}"
        bytes_ /= 1024
    return f"{bytes_:.1f} TB"


def _formatar_uptime(segundos: int) -> str:
    segundos = max(0, int(segundos))
    d, resto = divmod(segundos, 86400)
    h, resto = divmod(resto, 3600)
    m, _ = divmod(resto, 60)
    partes = []
    if d:
        partes.append(f"{d}d")
    if h or d:
        partes.append(f"{h}h")
    partes.append(f"{m}m")
    return " ".join(partes)


def _total_membros(bot) -> int:
    return sum((g.member_count or 0) for g in bot.guilds)


def _safe_color(member) -> int:
    """Retorna a cor do membro ou PRIMARY se for DM / sem cor."""
    if not isinstance(member, discord.Member):
        return embeds.PRIMARY
    cor = member.color
    return cor.value if (cor and cor.value != 0) else embeds.PRIMARY


class InfoCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    group = app_commands.Group(
        name="info",
        description="Consulte informações detalhadas do bot, utilizadores, servidores e links úteis.",
    )

    @group.command(
        name="bot",
        description="Apresenta as informações técnicas e estatísticas globais do Poin.",
    )
    async def bot_info(self, interaction: discord.Interaction):
        await interaction.response.defer()
        bot = self.bot

        if _HAS_PSUTIL and psutil is not None:
            try:
                proc = psutil.Process(os.getpid())
                up = int(time.time() - proc.create_time())
                mem = _formatar_bytes(proc.memory_info().rss)
            except Exception:
                up = int(time.time() - getattr(bot, "_started_at", time.time()))
                mem = "N/D"
        else:
            up = int(time.time() - getattr(bot, "_started_at", time.time()))
            mem = "N/D"

        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.section(
            f"## 🦦 Poin — Central de Informações\n"
            f"A lontra mais fofa do Discord que cuida do balanceamento do seu servidor.",
            accessory=comp.thumb(
                bot.user.display_avatar.url
                if bot.user and bot.user.display_avatar
                else "https://cdn.discordapp.com/emojis/1548061433521119343.png"
            ),
        ))
        c.add_item(comp.separator())

        c.add_item(comp.text(
            f"**📊 Alcance Global**\n"
            f"• Servidores: `{len(bot.guilds)}`\n"
            f"• Utilizadores: `{_total_membros(bot)}`\n"
            f"• Comandos: `{contar_comandos_folha(bot.tree, exclude=OWNER_ONLY)}`"
        ))
        c.add_item(comp.text(
            f"**⚡ Desempenho**\n"
            f"• Latência: `{round(bot.latency * 1000) if bot.latency else 0} ms`\n"
            f"• Uptime: `{_formatar_uptime(up)}`\n"
            f"• RAM: `{mem}`"
        ))
        c.add_item(comp.text(
            f"**🛠️ Tecnologias**\n"
            f"• Discord.py: `{discord.__version__}`\n"
            f"• Python: `{platform.python_version()}`"
        ))
        c.add_item(comp.separator())
        c.add_item(comp.text(
            "**🔗 Links Úteis**\n"
            "• [Servidor de Suporte](https://discord.gg/gYxQ292WGW)\n"
            f"• [Adicionar o Poin]({BOT_INVITE})"
        ))

        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view)

    @group.command(
        name="usuario",
        description="Mostra o perfil detalhado, estatísticas de nível e cargos de um utilizador.",
    )
    @app_commands.describe(membro="Utilizador alvo (deixe vazio para consultar o seu próprio perfil)")
    async def user_info(
        self, interaction: discord.Interaction, membro: discord.Member = None,
    ):
        await interaction.response.defer()
        alvo = membro or interaction.user

        dados = None
        nivel = 0
        exp = 0
        if interaction.guild and isinstance(alvo, discord.Member):
            try:
                dados = await self.db.get_user_level(
                    str(interaction.guild.id), str(alvo.id),
                )
                if dados:
                    nivel = int(dados.get("level") or 0)
                    exp = int(dados.get("exp") or 0)
            except Exception:
                pass

        cor = _safe_color(alvo)

        c = comp.container(accent=cor)
        c.add_item(comp.section(
            f"## 👤 Perfil de {alvo.name}\n*{alvo.mention}*",
            accessory=comp.thumb(alvo.display_avatar.url),
        ))
        c.add_item(comp.separator())

        c.add_item(comp.text(
            f"**📋 Identidade**\n"
            f"• **ID:** `{alvo.id}`\n"
            f"• **Apelido:** {getattr(alvo, 'nick', None) or '`—`'}\n"
            f"• **É um Bot?** {'Sim 🤖' if alvo.bot else 'Não 👤'}"
        ))

        datas_valor = f"**Conta criada:** <t:{int(alvo.created_at.timestamp())}:R>\n"
        if isinstance(alvo, discord.Member) and alvo.joined_at:
            datas_valor += (
                f"**Entrou no Servidor:** "
                f"<t:{int(alvo.joined_at.timestamp())}:R>\n"
            )
        if isinstance(alvo, discord.Member) and alvo.premium_since:
            datas_valor += (
                f"**Impulsionando desde:** "
                f"<t:{int(alvo.premium_since.timestamp())}:R>"
            )
        c.add_item(comp.text(datas_valor))

        if interaction.guild and dados and isinstance(alvo, discord.Member):
            dentro, necessario = xp_no_nivel(exp, nivel)
            pct = round(dentro / necessario * 100) if necessario > 0 else 0
            c.add_item(comp.text(
                f"**📊 Nível Atual**\n"
                f"**Nível** `{nivel}` · **XP Total** `{exp}`\n"
                f"`{_barra_progresso(dentro, necessario)}` `{pct}%`"
            ))

        if isinstance(alvo, discord.Member):
            cargos = [r.mention for r in reversed(alvo.roles[1:])]
            if cargos:
                texto_cargos = " ".join(cargos)
                if len(texto_cargos) > 1000:
                    texto_cargos = texto_cargos[:1000] + " ... (truncado)"
                c.add_item(comp.text(f"**🏷️ Cargos ({len(cargos)})**\n{texto_cargos}"))

        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view)

    @group.command(
        name="servidor",
        description="Exibe informações completas e estatísticas do servidor atual.",
    )
    @app_commands.guild_only()
    async def server_info(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )

        await interaction.response.defer()
        g = interaction.guild
        premium = await self.db.is_premium(str(g.id)) if self.db else False

        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.section(
            f"## 🏰 Servidor: {g.name}\n*{g.description or 'Sem descrição definida'}*",
            accessory=comp.thumb(
                g.icon.url if g.icon
                else "https://cdn.discordapp.com/emojis/1548061433521119343.png"
            ),
        ))
        c.add_item(comp.separator())

        c.add_item(comp.text(
            f"**👑 Dono(a):** <@{g.owner_id}>\n"
            f"**🆔 ID:** `{g.id}`\n"
            f"**📅 Criado:** <t:{int(g.created_at.timestamp())}:R>"
        ))
        boost_count = g.premium_subscription_count or 0
        c.add_item(comp.text(
            f"**👥 Membros:** `{g.member_count or '?'}`\n"
            f"**💎 Boosts:** Nível `{g.premium_tier}` · `{boost_count}`\n"
            f"**🔒 Segurança:** Nível `{g.verification_level.name.title()}`"
        ))
        c.add_item(comp.text(
            f"**📂 Canais:** `{len(g.text_channels)}` Texto · `{len(g.voice_channels)}` Voz\n"
            f"**🛡️ Cargos:** `{len(g.roles)}` · **😀 Emojis:** `{len(g.emojis)}`"
        ))

        if premium:
            c.add_item(comp.separator())
            c.add_item(comp.text("✨ **Este servidor possui o Premium Ativo!**"))

        if g.banner:
            try:
                c.add_item(comp.gallery(g.banner.url))
            except Exception:
                pass

        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view)

    @group.command(
        name="avatar",
        description="Mostra o avatar em alta resolução com link de download.",
    )
    @app_commands.describe(membro="Membro (padrão: você)")
    async def avatar(self, interaction: discord.Interaction, membro: discord.Member = None):
        alvo = membro or interaction.user
        av = alvo.display_avatar
        emb = embeds.info(
            f"[📥 Clique aqui para baixar a imagem]({av.with_size(1024).url})",
            title=f"🖼️ Avatar de {alvo.display_name}",
        )
        emb.set_image(url=av.with_size(1024).url)
        await interaction.response.send_message(embed=emb)

    @group.command(
        name="emoji",
        description="Mostra detalhes e link de download de um emoji customizado.",
    )
    @app_commands.describe(emoji="O emoji (ex: <:poin_star:1553782200049336401>)")
    async def emoji_info(self, interaction: discord.Interaction, emoji: str):
        match = re.search(r"<a?:(\w+):(\d+)>", emoji)
        if not match:
            return await interaction.response.send_message(
                embed=embeds.error(
                    "Forneça um emoji customizado válido (ex: `<:poin_star:123>`)."
                ),
                ephemeral=True,
            )
        nome, eid = match.group(1), match.group(2)
        ext = "gif" if emoji.startswith("<a:") else "png"
        url = f"https://cdn.discordapp.com/emojis/{eid}.{ext}?size=128"

        emb = embeds.info(
            f"**Nome:** `:{nome}:`\n"
            f"**ID:** `{eid}`\n"
            f"**Animated:** {'Sim' if ext == 'gif' else 'Não'}\n\n"
            f"[📥 Baixar Imagem]({url})",
            title=f"😀 Emoji: {nome}",
        )
        emb.set_thumbnail(url=url)
        await interaction.response.send_message(embed=emb)

    @group.command(
        name="suporte",
        description="Envia o link do servidor de suporte oficial.",
    )
    async def suporte(self, interaction: discord.Interaction):
        emb = embeds.info(
            "Precisa de ajuda? Junte-se ao nosso servidor oficial!\n\n"
            "🔗 **[Clique aqui para entrar](https://discord.gg/gYxQ292WGW)**",
            title="🛠️ Servidor de Suporte",
        )
        await interaction.response.send_message(embed=emb)

    @group.command(
        name="convite",
        description="Gera o link para adicionar o Poin em outros servidores.",
    )
    async def convite(self, interaction: discord.Interaction):
        emb = embeds.info(
            "Compartilhe o Poin com outros servidores!\n\n"
            f"🔗 **[Clique aqui para adicionar o bot]({BOT_INVITE})**",
            title="➕ Convidar o Poin",
        )
        await interaction.response.send_message(embed=emb)

    @group.command(
        name="votar",
        description="Ajude o bot votando nas plataformas.",
    )
    async def votar(self, interaction: discord.Interaction):
        emb = embeds.base(
            "🗳️ Vote no Poin!",
            "Votar nos ajuda a crescer e a ficar mais visível!\n\n"
            "**🎁 Recompensa:** Badge **Apoiador** + **1.5x XP** por 12h.\n\n"
            f"**Top.gg (Poin):** [Clique aqui](https://top.gg/bot/{BOT_ID}/vote)\n"
            "**Top.gg (</> Comunidade yngs.dev)**: "
            "[Clique aqui](https://top.gg/discord/servers/897153813169197056/vote)\n"
            "**DiscordBotList:** "
            "[Clique aqui](https://discordbotlist.com/bots/poin/upvote)",
            color=embeds.PREMIUM,
        )
        await interaction.response.send_message(embed=emb)

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError,
    ):
        original = getattr(error, "original", error)

        async def _avisar(texto: str):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(embed=embeds.error(texto), ephemeral=True)
                else:
                    await interaction.response.send_message(embed=embeds.error(texto), ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            return await _avisar("Sem permissão.")

        await _avisar("Ocorreu um erro. A equipe já foi notificada.")
        cmd = interaction.command.name if interaction.command else "?"
        logger.exception("Cog: InfoCog | Cmd: /%s | %s", cmd, original)


async def setup(bot):
    await bot.add_cog(InfoCog(bot))