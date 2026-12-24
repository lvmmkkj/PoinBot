# cogs/utility/info.py
"""Comandos de info e links — convertidos para Components V2."""
import logging
import os
import platform
import re
import time

import discord
from discord import app_commands, ui
from discord.ext import commands

from shared.constants import xp_no_nivel, BOT_ID, BOT_INVITE, DISCORD_INVITE, WEBSITE_URL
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
        description="Consulte informações detalhadas do bot, usuários, servidores e links úteis.",
    )

    @group.command(
        name="bot",
        description="[Todos] Apresenta as informações técnicas e estatísticas globais do Poin.",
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
            "## <:y_poin:1585486269125886153> Poin\n"
            f"**{len(bot.guilds)}** servidores · **{_total_membros(bot)}** usuários · "
            f"**{contar_comandos_folha(bot.tree, exclude=OWNER_ONLY)}** comandos\n"
            f"-# {round(bot.latency * 1000) if bot.latency else 0} ms · no ar há {_formatar_uptime(up)} · {mem} de RAM · "
            f"discord.py {discord.__version__} · Python {platform.python_version()}",
            accessory=comp.thumb(
                bot.user.display_avatar.url
                if bot.user and bot.user.display_avatar
                else "https://cdn.discordapp.com/emojis/1548061433521119343.png"
            ),
        ))
        c.add_item(comp.row(
            comp.link_button("Adicionar", BOT_INVITE, "<:y_helper:1585486256023011338>"),
            comp.link_button("Suporte", DISCORD_INVITE, "🛠️"),
            comp.link_button("Site", WEBSITE_URL, "<:y_site:1585486273995481158>"),
        ))

        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view)

    @group.command(
        name="usuario",
        description="[Todos] Mostra o perfil detalhado, estatísticas de nível e cargos de um usuário.",
    )
    @app_commands.describe(membro="Usuário alvo (deixe vazio para consultar o seu próprio perfil)")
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
            f"## <:y_usuario:1585488784206594089> Perfil de {alvo.name}\n*{alvo.mention}*",
            accessory=comp.thumb(alvo.display_avatar.url),
        ))
        c.add_item(comp.separator())

        linhas = [f"`{alvo.id}`" + (" · <:y_bot:1585488834827784343> bot" if alvo.bot else "") + (f" · apelido **{alvo.nick}**" if getattr(alvo, "nick", None) else "")]
        datas = f"Conta criada <t:{int(alvo.created_at.timestamp())}:R>"
        if isinstance(alvo, discord.Member) and alvo.joined_at:
            datas += f" · entrou <t:{int(alvo.joined_at.timestamp())}:R>"
        if isinstance(alvo, discord.Member) and alvo.premium_since:
            datas += f" · impulsiona <t:{int(alvo.premium_since.timestamp())}:R>"
        c.add_item(comp.text("\n".join([*linhas, datas])))

        if interaction.guild and dados and isinstance(alvo, discord.Member):
            dentro, necessario = xp_no_nivel(exp, nivel)
            pct = round(dentro / necessario * 100) if necessario > 0 else 0
            c.add_item(comp.text(
                f"**<:y_grafico:1585488787985797170> Nível Atual**\n"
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
        description="[Todos] Exibe informações completas e estatísticas do servidor atual.",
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
            f"**<:y_owner:1585486263920754801> Dono(a):** <@{g.owner_id}>\n"
            f"**🆔 ID:** `{g.id}`\n"
            f"**📅 Criado:** <t:{int(g.created_at.timestamp())}:R>"
        ))
        boost_count = g.premium_subscription_count or 0
        c.add_item(comp.text(
            f"**<:y_usuario:1585488784206594089> Membros:** `{g.member_count or '?'}`\n"
            f"**<:y_gema:1585488812648173610> Boosts:** Nível `{g.premium_tier}` · `{boost_count}`\n"
            f"**<:y_cadeado:1585488777357295759> Segurança:** Nível `{g.verification_level.name.title()}`"
        ))
        c.add_item(comp.text(
            f"**📂 Canais:** `{len(g.text_channels)}` Texto · `{len(g.voice_channels)}` Voz\n"
            f"**<:y_mod:1585486258589802517> Cargos:** `{len(g.roles)}` · **😀 Emojis:** `{len(g.emojis)}`"
        ))

        if premium:
            c.add_item(comp.separator())
            c.add_item(comp.text("<:y_parceiro:1585486266441662474> **Este servidor possui o Premium Ativo!**"))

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
        description="[Todos] Mostra o avatar em alta resolução com link de download.",
    )
    @app_commands.describe(membro="Membro (padrão: você)")
    async def avatar(self, interaction: discord.Interaction, membro: discord.Member = None):
        alvo = membro or interaction.user
        av = alvo.display_avatar
        emb = embeds.info(
            f"[<:y_caixa:1585488828825731133> Clique aqui para baixar a imagem]({av.with_size(1024).url})",
            title=f"🖼️ Avatar de {alvo.display_name}",
        )
        emb.set_image(url=av.with_size(1024).url)
        await interaction.response.send_message(embed=emb)

    @group.command(
        name="emoji",
        description="[Todos] Mostra detalhes e link de download de um emoji customizado.",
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
            f"[<:y_caixa:1585488828825731133> Baixar Imagem]({url})",
            title=f"😀 Emoji: {nome}",
        )
        emb.set_thumbnail(url=url)
        await interaction.response.send_message(embed=emb)

    @group.command(
        name="votar",
        description="[Todos] Ajude o bot votando nas plataformas.",
    )
    async def votar(self, interaction: discord.Interaction):
        emb = embeds.base(
            "🗳️ Vote no Poin!",
            "Votar nos ajuda a crescer e a ficar mais visível!\n\n"
            "**<:y_presente:1585488794344493178> Recompensa:** Badge **Apoiador** + **1.5x XP** por 12h.\n\n"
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