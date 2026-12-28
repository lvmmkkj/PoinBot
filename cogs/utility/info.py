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


_INSIGNIAS = {
    "staff": "Equipe do Discord", "partner": "Parceiro", "hypesquad": "HypeSquad Events",
    "hypesquad_bravery": "HypeSquad Bravery", "hypesquad_brilliance": "HypeSquad Brilliance",
    "hypesquad_balance": "HypeSquad Balance", "bug_hunter": "Caçador de bugs",
    "bug_hunter_level_2": "Caçador de bugs nível 2", "early_supporter": "Apoiador inicial",
    "verified_bot_developer": "Desenvolvedor verificado", "active_developer": "Desenvolvedor ativo",
    "discord_certified_moderator": "Moderador certificado", "verified_bot": "Bot verificado",
}
_PERMISSOES = {
    "manage_guild": "Gerenciar servidor", "manage_roles": "Gerenciar cargos", "manage_channels": "Gerenciar canais",
    "manage_messages": "Gerenciar mensagens", "manage_webhooks": "Gerenciar webhooks",
    "manage_nicknames": "Gerenciar apelidos", "ban_members": "Banir", "kick_members": "Expulsar",
    "moderate_members": "Castigar", "mention_everyone": "Mencionar @everyone", "view_audit_log": "Ver auditoria",
}


def _barra_progresso(atual: int, total: int, tamanho: int = 12) -> str:
    if total <= 0:
        return "▱" * tamanho
    pct = max(0.0, min(1.0, atual / total))
    preenchido = min(tamanho, int(pct * tamanho))
    return "▰" * preenchido + "▱" * (tamanho - preenchido)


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


def _opcoes(itens, atual: str) -> list[app_commands.Choice[str]]:
    atual = atual.lower()
    return [app_commands.Choice(name=nome[:100], value=str(valor)) for nome, valor in itens
            if atual in nome.lower() or atual in str(valor)][:25]


async def _ac_usuario(interaction: discord.Interaction, atual: str):
    membros = interaction.guild.members if interaction.guild else [interaction.user]
    return _opcoes(((f"{m.display_name} ({m.name})", m.id) for m in membros), atual)


async def _ac_emoji(interaction: discord.Interaction, atual: str):
    emojis = interaction.guild.emojis if interaction.guild else []
    return _opcoes(((e.name, e.id) for e in emojis), atual)


async def _ac_servidor(interaction: discord.Interaction, atual: str):
    # só os servidores em que a própria pessoa está: os outros não são da conta dela
    return _opcoes(((g.name, g.id) for g in interaction.client.guilds if g.get_member(interaction.user.id)), atual)


async def _achar_usuario(interaction: discord.Interaction, texto: str) -> discord.abc.User | None:
    texto = texto.strip().strip("<@!>")
    guild = interaction.guild
    if texto.isdigit():
        return (guild and guild.get_member(int(texto))) or await _buscar_usuario(interaction.client, int(texto))
    return guild.get_member_named(texto) if guild else None


async def _buscar_usuario(bot, uid: int) -> discord.User | None:
    try:
        return await bot.fetch_user(uid)
    except (discord.HTTPException, OverflowError):
        return None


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
                else "https://poin.yngs.dev/static/img/otters/positive.png?v=2"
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
    @app_commands.describe(membro="Escolha a pessoa (vazio = você)", busca="Ou digite o nome ou o ID")
    @app_commands.autocomplete(busca=_ac_usuario)
    async def user_info(
        self, interaction: discord.Interaction, membro: discord.Member = None, busca: str = None,
    ):
        await interaction.response.defer()
        alvo = await _achar_usuario(interaction, busca) if busca else (membro or interaction.user)
        if alvo is None:
            return await interaction.followup.send(embed=embeds.error("Não achei ninguém com esse nome ou ID."))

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
        membro = alvo if isinstance(alvo, discord.Member) else None
        quando = lambda d: f"<t:{int(d.timestamp())}:D> (<t:{int(d.timestamp())}:R>)"

        c = comp.container(accent=cor)
        c.add_item(comp.section(
            f"## <:y_usuario:1585488784206594089> {alvo.display_name}\n{alvo.mention} · `{alvo.name}`",
            accessory=comp.thumb(alvo.display_avatar.url),
        ))
        c.add_item(comp.separator())

        conta = [f"**ID:** `{alvo.id}`", f"**Conta criada:** {quando(alvo.created_at)}"]
        if alvo.bot:
            conta.append("**Tipo:** <:y_bot:1585488834827784343> aplicativo")
        if insignias := [_INSIGNIAS[f.name] for f in alvo.public_flags.all() if f.name in _INSIGNIAS]:
            conta.append(f"**Insígnias:** {', '.join(insignias)}")
        c.add_item(comp.text("**Conta**\n" + "\n".join(conta)))

        if membro:
            linhas = []
            if membro.nick:
                linhas.append(f"**Apelido:** {discord.utils.escape_markdown(membro.nick)}")
            if membro.joined_at:
                linhas.append(f"**Entrou:** {quando(membro.joined_at)}")
                antes = sum(1 for m in membro.guild.members if m.joined_at and m.joined_at < membro.joined_at)
                linhas.append(f"**Ordem de chegada:** {antes + 1}º de {membro.guild.member_count}")
            if membro.guild.owner_id == membro.id:
                linhas.append("**Dono(a) do servidor**")
            if len(membro.roles) > 1:
                linhas.append(f"**Maior cargo:** {membro.top_role.mention}")
            if membro.premium_since:
                linhas.append(f"**Impulsiona desde:** {quando(membro.premium_since)}")
            if membro.is_timed_out():
                linhas.append(f"**Castigado até:** <t:{int(membro.timed_out_until.timestamp())}:f>")
            c.add_item(comp.separator())
            c.add_item(comp.text("**No servidor**\n" + "\n".join(linhas)))

        if membro and dados:
            dentro, necessario = xp_no_nivel(exp, nivel)
            pct = round(dentro / necessario * 100) if necessario > 0 else 0
            c.add_item(comp.text(
                f"**<:y_grafico:1585488787985797170> Nível {nivel}** · `{exp}` de XP\n"
                f"{_barra_progresso(dentro, necessario)} `{pct}%`"
            ))

        if membro and (cargos := [r.mention for r in reversed(membro.roles[1:])]):
            texto_cargos = " ".join(cargos)
            if len(texto_cargos) > 1000:
                texto_cargos = texto_cargos[:1000].rsplit(" ", 1)[0] + " ... (truncado)"  # não corta menção ao meio
            c.add_item(comp.text(f"**🏷️ Cargos ({len(cargos)})**\n{texto_cargos}"))

        botoes = [ui.Button(label="Avatar", emoji="🖼️", url=alvo.display_avatar.url)]
        completo = await _buscar_usuario(interaction.client, alvo.id)  # o banner só vem pela API
        if completo and completo.banner:
            botoes.append(ui.Button(label="Banner", emoji="🏞️", url=completo.banner.url))
        if membro:
            botao = ui.Button(label="Permissões", emoji="🛡️", style=discord.ButtonStyle.secondary)

            async def permissoes(i: discord.Interaction) -> None:
                if membro.guild_permissions.administrator:
                    texto = "**Administrador**: pode tudo."
                else:
                    graves = [n for p, n in _PERMISSOES.items() if getattr(membro.guild_permissions, p)]
                    texto = ", ".join(graves) or "Nenhuma permissão de administração ou moderação."
                await i.response.send_message(f"Permissões de {membro.mention}: {texto}", ephemeral=True,
                                              allowed_mentions=discord.AllowedMentions.none())

            botao.callback = permissoes
            botoes.append(botao)
        c.add_item(ui.ActionRow(*botoes))

        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none())

    @group.command(
        name="servidor",
        description="[Todos] Exibe informações completas e estatísticas do servidor atual.",
    )
    @app_commands.describe(busca="Nome ou ID de um servidor seu, ou um link de convite (vazio = este)")
    @app_commands.autocomplete(busca=_ac_servidor)
    async def server_info(self, interaction: discord.Interaction, busca: str = None):
        await interaction.response.defer()
        g = interaction.guild
        texto = (busca or "").strip()
        if texto.isdigit():
            g = interaction.client.get_guild(int(texto))
            if g is None or g.get_member(interaction.user.id) is None:
                return await interaction.followup.send(embed=embeds.error("Só mostro servidores em que você e eu estamos. Para outros, envie um convite."))
        elif "discord.gg/" in texto or "discord.com/invite/" in texto:
            return await interaction.followup.send(embed=await self._info_convite(interaction.client, texto))
        elif texto:
            g = next((x for x in interaction.client.guilds if x.name.lower() == texto.lower() and x.get_member(interaction.user.id)), None)
        if g is None:
            return await interaction.followup.send(embed=embeds.error("Não achei esse servidor."))
        premium = await self.db.is_premium(str(g.id)) if self.db else False

        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.section(
            f"## 🏰 Servidor: {g.name}\n*{g.description or 'Sem descrição definida'}*",
            accessory=comp.thumb(
                g.icon.url if g.icon
                else "https://poin.yngs.dev/static/img/otters/positive.png?v=2"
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

    @staticmethod
    async def _info_convite(bot, link: str) -> discord.Embed:
        try:
            convite = await bot.fetch_invite(link, with_counts=True)
        except (discord.HTTPException, ValueError):
            return embeds.error("Convite inválido ou vencido.")
        g = convite.guild
        if g is None:
            return embeds.error("Esse convite não é de um servidor.")
        emb = embeds.info(g.description or "Sem descrição definida", title=f"🏰 {g.name}")
        emb.add_field(name="ID", value=f"`{g.id}`", inline=True)
        emb.add_field(name="Membros", value=str(convite.approximate_member_count or "?"), inline=True)
        emb.add_field(name="Online", value=str(convite.approximate_presence_count or "?"), inline=True)
        emb.add_field(name="Criado", value=f"<t:{int(g.created_at.timestamp())}:R>", inline=True)
        if g.icon:
            emb.set_thumbnail(url=g.icon.url)
        return emb

    @group.command(
        name="avatar",
        description="[Todos] Mostra o avatar em alta resolução com link de download.",
    )
    @app_commands.describe(membro="Escolha a pessoa (vazio = você)", busca="Ou digite o nome ou o ID")
    @app_commands.autocomplete(busca=_ac_usuario)
    async def avatar(self, interaction: discord.Interaction, membro: discord.Member = None, busca: str = None):
        alvo = await _achar_usuario(interaction, busca) if busca else (membro or interaction.user)
        if alvo is None:
            return await interaction.response.send_message(embed=embeds.error("Não achei ninguém com esse nome ou ID."), ephemeral=True)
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
    @app_commands.describe(emoji="Cole o emoji ou digite o nome ou o ID")
    @app_commands.autocomplete(emoji=_ac_emoji)
    async def emoji_info(self, interaction: discord.Interaction, emoji: str):
        texto = emoji.strip()
        if not texto.startswith("<"):  # nome ou ID: acha o emoji e segue como se tivesse sido colado
            achado = (interaction.client.get_emoji(int(texto)) if texto.isdigit()
                      else discord.utils.get(interaction.guild.emojis if interaction.guild else [], name=texto.strip(":")))
            emoji = str(achado) if achado else (f"<:emoji:{texto}>" if texto.isdigit() and len(texto) >= 15 else texto)
        match = re.search(r"<a?:(\w+):(\d+)>", emoji)
        if not match:
            return await interaction.response.send_message(
                embed=embeds.error(
                    "Forneça um emoji customizado válido (ex: `<:y_parceiro:123>`)."
                ),
                ephemeral=True,
            )
        nome, eid = match.group(1), match.group(2)
        ext = "gif" if match.group(0).startswith("<a:") else "png"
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
            "**<:y_presente:1585488794344493178> Recompensa:** Badge **Apoiador** + **1.5x XP** por 12h. Votar nos dois sites soma até 24h.\n\n"
            f"**Top.gg (Poin):** [Clique aqui](https://top.gg/bot/{BOT_ID}/vote)\n"
            "**Top.gg (</> Comunidade yngs.dev)**: "
            "[Clique aqui](https://top.gg/discord/servers/924457692712054784/vote)\n"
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