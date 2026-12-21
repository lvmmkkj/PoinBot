# cogs/config/quick.py
"""Comandos rápidos de configuração (um comando por ajuste)."""
import logging
import re

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

from utils import embeds
from utils.checks import is_admin_or_poinmod, validar_cargo_automatico
from cogs.config.settings import LevelUpTextModal, _truncate
from cogs.leveling.rewards import DEFAULT_MSG, DEFAULT_TITLE, validar_anuncio

logger = logging.getLogger(__name__)

_HEX_RE = re.compile(r"^#?[0-9A-Fa-f]{3}(?:[0-9A-Fa-f]{3})?$")


def _normalize_stack(raw) -> str:
    """Normaliza stack_roles pra 'acumular' ou 'substituir'."""
    if isinstance(raw, bool):
        return "acumular" if raw else "substituir"
    txt = str(raw or "substituir").strip().lower()
    return "acumular" if txt in ("acumular", "acum", "true", "1") else "substituir"


def _escape_codeblock(text: str) -> str:
    """Evita que backticks quebrem o bloco ``` ``` do embed."""
    return str(text or "").replace("```", "'''")


def _embed_config(guild: discord.Guild, cfg: dict, is_premium: bool, lang=None) -> discord.Embed:
    emoji_prem = "💎" if is_premium else "🔓"
    emb = discord.Embed(
        title="⚙️ Configurações Atuais do Servidor",
        color=embeds.PRIMARY if is_premium else embeds.NEUTRAL,
    )
    if guild.icon:
        emb.set_thumbnail(url=guild.icon.url)

    emb.add_field(name="⚡ Intervalo de XP", value=f"`{cfg.get('min_xp', 15)} - {cfg.get('max_xp', 25)}`", inline=True)
    emb.add_field(name="⏱️ Cooldown", value=f"`{cfg.get('cooldown', 60)}s`", inline=True)

    ch = cfg.get("announce_channel")
    modo = cfg.get("announce_mode", "atual")
    canal_str = f"<#{ch}>" if ch and str(ch).isdigit() else f"`{modo}`"
    emb.add_field(name="📢 Canal de Anúncio", value=canal_str, inline=True)

    estilo_raw = cfg.get("announce_type", "embed")
    if estilo_raw == "modern":
        estilo = "✨ Moderno (V2)"
    elif estilo_raw == "embed":
        estilo = "🖼️ Embed Clássico"
    else:
        estilo = "📝 Texto Puro"

    emb.add_field(name="🎨 Estilo", value=f"`{estilo}`", inline=True)
    emb.add_field(name="🌈 Cor", value=f"`{cfg.get('announce_color', '#F08742')}`", inline=True)

    titulo = _escape_codeblock(cfg.get("announce_title") or DEFAULT_TITLE)
    msg_txt = _truncate(_escape_codeblock(cfg.get("announce_message") or DEFAULT_MSG), 900)
    emb.add_field(name="📝 Título", value=f"```{titulo}```", inline=False)
    emb.add_field(name="💬 Mensagem", value=f"```{msg_txt}```", inline=False)

    jr = cfg.get("join_role_id")
    autorole = f"<@&{jr}>" if jr and jr != "Nenhum" else "`Nenhum`"
    emb.add_field(name="🤖 Cargo ao Entrar (Autorole)", value=autorole, inline=True)

    stack_txt = "Acumular" if _normalize_stack(cfg.get("stack_roles")) == "acumular" else "Substituir"
    emb.add_field(name="👥 Cargos de Nível", value=f"`{stack_txt}`", inline=True)

    cargo_temp, destaque, prestigio = cfg.get("season_role_id"), cfg.get("starboard_channel_id"), cfg.get("prestige_level")
    emb.add_field(name="🏁 Cargo do Top 3 (temporada)", value=f"<@&{cargo_temp}>" if cargo_temp else "`Nenhum`", inline=True)
    emb.add_field(
        name="🌟 Destaques", inline=True,
        value=f"<#{destaque}> com `{cfg.get('starboard_min') or 5}` ⭐" if destaque else "Desativado",
    )
    emb.add_field(name="⭐ Prestígio", value=f"A partir do nível `{prestigio}`" if prestigio else "Desativado", inline=True)
    represa = cfg.get("dam_prize")
    emb.add_field(name="🦫 Represa", value=f"`{represa}` moedas por pessoa" if represa else "Desativada", inline=True)
    emb.add_field(name="📊 Sistema Semanal", value="Ativado" if cfg.get("weekly_system") else "Desativado", inline=True)
    emb.add_field(name=f"{emoji_prem} Multiplicador Global", value=f"`{cfg.get('xp_multiplier', 1.0)}x`", inline=True)
    emb.add_field(name=f"{emoji_prem} Sistema de Voz", value="Ativado" if cfg.get("voice_enabled") else "Desativado", inline=True)
    emb.add_field(name=f"{emoji_prem} Multiplicador de Voz", value=f"`{cfg.get('voice_multiplier', 1.0)}x`", inline=True)

    br = len(cfg.get("role_boosters") or [])
    bc = len(cfg.get("channel_boosters") or [])
    bl_r = len(cfg.get("blacklisted_roles") or [])
    bl_t = len(cfg.get("blacklisted_text_channels") or [])
    bl_v = len(cfg.get("blacklisted_voice_channels") or [])

    emb.add_field(name="🎁 Boosters", value=f"Cargos: `{br}` · Canais: `{bc}`", inline=True)
    emb.add_field(name="🚫 Blacklists", value=f"Cargos: `{bl_r}` · Textos: `{bl_t}` · Voz: `{bl_v}`", inline=True)
    return emb


class ResetConfigView(discord.ui.View):
    def __init__(self, author_id: int, lang=None):
        super().__init__(timeout=60)
        self.author_id = author_id
        self.lang = lang

    async def interaction_check(self, interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                embed=embeds.error("Este painel não pertence a você."),
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Confirmar Reset", style=discord.ButtonStyle.danger, emoji="⚠️")
    async def confirm(self, interaction, button):
        cog = interaction.client.get_cog("QuickConfig")
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )
        try:
            await cog.db.delete_guild_settings(str(interaction.guild.id))
        except Exception as e:
            logger.exception(
                "ResetConfigView.confirm | delete_guild_settings falhou guild=%s: %s",
                interaction.guild.id, e,
            )
            return await interaction.response.edit_message(
                embed=embeds.error("Não foi possível resetar as configurações."),
                view=None,
            )
        await interaction.response.edit_message(
            embed=embeds.success("Todas as configurações do servidor foram resetadas para o padrão."),
            view=None,
        )

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        await interaction.response.edit_message(
            embed=embeds.info("Ação cancelada."), view=None,
        )


class QuickConfig(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    niveis_group = app_commands.Group(
        name="niveis",
        description=locale_str("[Admin] Configura o sistema de níveis.", en="[Admin] Configures the level system."),
        guild_only=True,
    )
    config_group = app_commands.Group(
        name="config",
        description=locale_str("[Admin] Ver ou resetar as configurações do servidor.", en="[Admin] View or reset server settings."),
        guild_only=True,
    )

    @niveis_group.command(name="xp", description=locale_str("[Admin] XP min/max por mensagem.", en="[Admin] Min/max XP per message."))
    @app_commands.describe(
        minimo=locale_str("XP mínimo por mensagem (1-200)", en="Minimum XP (1-200)"),
        maximo=locale_str("XP máximo por mensagem (1-200)", en="Maximum XP (1-200)"),
    )
    @app_commands.check(is_admin_or_poinmod)
    async def setxp(self, interaction, minimo: int, maximo: int):
        if not (1 <= minimo <= 200) or not (1 <= maximo <= 200):
            return await interaction.response.send_message(
                embed=embeds.error("Os valores devem estar entre 1 e 200."),
                ephemeral=True,
            )
        if minimo > maximo:
            return await interaction.response.send_message(
                embed=embeds.error("O XP mínimo não pode ser maior que o máximo."),
                ephemeral=True,
            )

        await self.db.upsert_guild_settings(
            str(interaction.guild.id), {"min_xp": minimo, "max_xp": maximo},
        )
        await interaction.response.send_message(
            embed=embeds.success(f"Intervalo de XP por mensagem atualizado para **{minimo} - {maximo}**."),
            ephemeral=True,
        )

    @niveis_group.command(name="cooldown", description=locale_str("[Admin] Cooldown entre mensagens.", en="[Admin] Cooldown between messages."))
    @app_commands.describe(segundos=locale_str("Segundos (2-3600)", en="Seconds (2-3600)"))
    @app_commands.check(is_admin_or_poinmod)
    async def setcooldown(self, interaction, segundos: int):
        if not (2 <= segundos <= 3600):
            return await interaction.response.send_message(
                embed=embeds.error("O cooldown deve estar entre 2 e 3600 segundos."),
                ephemeral=True,
            )

        await self.db.upsert_guild_settings(
            str(interaction.guild.id), {"cooldown": segundos},
        )
        await interaction.response.send_message(
            embed=embeds.success(f"Cooldown entre mensagens definido para **{segundos} segundos**."),
            ephemeral=True,
        )

    @niveis_group.command(name="canal", description=locale_str("[Admin] Canal de anúncio de level up.", en="[Admin] Level-up announcement channel."))
    @app_commands.describe(canal=locale_str("Canal", en="Channel"))
    @app_commands.check(is_admin_or_poinmod)
    async def setcanal(self, interaction, canal: discord.TextChannel):
        await self.db.upsert_guild_settings(
            str(interaction.guild.id),
            {"announce_channel": str(canal.id), "announce_mode": "canal"},
        )
        await interaction.response.send_message(
            embed=embeds.success(f"Canal de anúncios de level up definido para {canal.mention}."),
            ephemeral=True,
        )

    @niveis_group.command(name="mensagem", description=locale_str("[Admin] Edita o título e a mensagem de level up via Modal.", en="[Admin] Edit level up via Modal."))
    @app_commands.check(is_admin_or_poinmod)
    async def setmensagem(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )
        gid = str(interaction.guild.id)
        cfg = await self.db.get_guild_settings(gid)
        await interaction.response.send_modal(
            LevelUpTextModal(self, gid, cfg.get("announce_title"), cfg.get("announce_message")),
        )

    @niveis_group.command(name="visual", description=locale_str("[Admin] Configura o visual do Level Up.", en="[Admin] Configures the Level Up visual."))
    @app_commands.describe(
        estilo=locale_str("Estilo da mensagem", en="Message style"),
        cor=locale_str("Cor em HEX (ex: #F08742)", en="HEX Color"),
        imagem=locale_str("URL de uma imagem de fundo", en="Background image URL"),
        mostrar_avatar=locale_str("Mostrar o avatar?", en="Show avatar?"),
    )
    @app_commands.choices(estilo=[
        app_commands.Choice(name="✨ Moderno (Components V2)", value="modern"),
        app_commands.Choice(name="🖼️ Embed Clássico", value="embed"),
        app_commands.Choice(name="📝 Texto Puro", value="text"),
    ])
    @app_commands.check(is_admin_or_poinmod)
    async def setanuncio(
        self, interaction: discord.Interaction,
        estilo: app_commands.Choice[str] = None,
        cor: str = None, imagem: str = None,
        mostrar_avatar: bool = None,
    ):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Este comando só pode ser usado em servidores."),
                ephemeral=True,
            )

        payload = {}
        if estilo:
            payload["announce_type"] = estilo.value

        if cor:
            cor = cor.strip()
            if not _HEX_RE.match(cor):
                return await interaction.response.send_message(
                    embed=embeds.error(
                        "Cor HEX inválida! Use `#F08742` (6 dígitos) ou `#F08` (3 dígitos)."
                    ),
                    ephemeral=True,
                )
            if not cor.startswith("#"):
                cor = "#" + cor
            payload["announce_color"] = cor.upper()

        if imagem is not None:
            payload["announce_image"] = imagem.strip() or None
            erro = validar_anuncio(payload)
            if erro:
                return await interaction.response.send_message(
                    embed=embeds.error(erro), ephemeral=True,
                )

        if mostrar_avatar is not None:
            payload["announce_show_avatar"] = mostrar_avatar

        if not payload:
            return await interaction.response.send_message(
                embed=embeds.error("Forneça pelo menos um parâmetro para atualizar."),
                ephemeral=True,
            )

        await self.db.upsert_guild_settings(str(interaction.guild.id), payload)
        await interaction.response.send_message(
            embed=embeds.success(
                "Configurações Visuais do Level Up atualizadas!\n"
                "Use `/niveis mensagem` para editar o Título e o Texto."
            ),
            ephemeral=True,
        )

    @niveis_group.command(name="multiplicador", description=locale_str("[Premium] Multiplicador global de XP.", en="[Premium] Global XP multiplier."))
    @app_commands.describe(valor=locale_str("Multiplicador (0.1–10.0)", en="Multiplier (0.1–10.0)"))
    @app_commands.check(is_admin_or_poinmod)
    async def setmult(self, interaction, valor: float):
        if not await self.db.is_premium(str(interaction.guild.id)):
            return await interaction.response.send_message(
                embed=embeds.error("Este recurso requer um servidor **Premium**."),
                ephemeral=True,
            )
        if not (0.1 <= valor <= 10.0):
            return await interaction.response.send_message(
                embed=embeds.error("O multiplicador deve estar entre 0.1 e 10.0."),
                ephemeral=True,
            )

        await self.db.upsert_guild_settings(
            str(interaction.guild.id), {"xp_multiplier": valor},
        )
        await interaction.response.send_message(
            embed=embeds.success(f"Multiplicador global de XP definido para **{valor}x**."),
            ephemeral=True,
        )

    @niveis_group.command(name="voz", description=locale_str("[Premium] Configura XP por voz.", en="[Premium] Configures voice XP."))
    @app_commands.describe(
        ativado=locale_str("Liga/desliga", en="Enable/disable"),
        multiplicador=locale_str("XP por minuto (0.1-100.0)", en="XP per minute"),
        min_usuarios=locale_str("Mínimo de pessoas na call (1-10)", en="Min people"),
    )
    @app_commands.check(is_admin_or_poinmod)
    async def setvoz(
        self, interaction: discord.Interaction,
        ativado: bool = None,
        multiplicador: float = None,
        min_usuarios: int = None,
    ):
        if not await self.db.is_premium(str(interaction.guild.id)):
            return await interaction.response.send_message(
                embed=embeds.error("Este recurso requer um servidor **Premium**."),
                ephemeral=True,
            )

        payload, msgs = {}, []

        if ativado is not None:
            payload["voice_enabled"] = ativado
            msgs.append(f"Status: **{'Ativado' if ativado else 'Desativado'}**")

        if multiplicador is not None:
            if not (0.1 <= multiplicador <= 100.0):
                return await interaction.response.send_message(
                    embed=embeds.error(
                        "O multiplicador de voz deve estar entre 0.1 e 100.0 XP/min."
                    ),
                    ephemeral=True,
                )
            payload["voice_multiplier"] = float(multiplicador)
            msgs.append(f"XP por minuto: **{multiplicador}**")

        if min_usuarios is not None:
            if not (1 <= min_usuarios <= 10):
                return await interaction.response.send_message(
                    embed=embeds.error("O número mínimo de usuários deve estar entre 1 e 10."),
                    ephemeral=True,
                )
            payload["voice_min_users"] = int(min_usuarios)
            msgs.append(f"Mínimo de usuários: **{min_usuarios}**")

        if not payload:
            return await interaction.response.send_message(
                embed=embeds.error("Forneça pelo menos um parâmetro para atualizar."),
                ephemeral=True,
            )

        await self.db.upsert_guild_settings(str(interaction.guild.id), payload)
        await interaction.response.send_message(
            embed=embeds.success("Configurações de voz atualizadas:\n> " + "\n> ".join(msgs)),
            ephemeral=True,
        )

    boost_group = app_commands.Group(name="boost", description=locale_str("[Premium] Multiplicadores.", en="[Premium] Multipliers."), guild_only=True)

    @boost_group.command(name="cargo", description=locale_str("[Mod] Multiplicador pra um cargo.", en="[Mod] Multiplier for a role."))
    @app_commands.describe(cargo=locale_str("Cargo", en="Role"), valor=locale_str("Multiplicador (0.1–10.0)", en="Multiplier"))
    @app_commands.check(is_admin_or_poinmod)
    async def boost_cargo(self, interaction, cargo: discord.Role, valor: float):
        if not await self.db.is_premium(str(interaction.guild.id)):
            return await interaction.response.send_message(
                embed=embeds.error("Este recurso requer um servidor **Premium**."),
                ephemeral=True,
            )
        if not (0.1 <= valor <= 10.0):
            return await interaction.response.send_message(
                embed=embeds.error("O multiplicador deve estar entre 0.1 e 10.0."),
                ephemeral=True,
            )

        gid = str(interaction.guild.id)
        cfg = await self.db.get_guild_settings(gid)
        novo = [b for b in (cfg.get("role_boosters") or []) if str(b.get("role_id")) != str(cargo.id)]
        novo.append({"role_id": str(cargo.id), "multiplier": valor})
        await self.db.upsert_guild_settings(gid, {"role_boosters": novo})

        await interaction.response.send_message(
            embed=embeds.success(f"Boost de XP configurado para o cargo {cargo.mention}: **{valor}x**"),
            ephemeral=True,
        )

    @boost_group.command(name="canal", description=locale_str("Multiplicador pra um canal.", en="Multiplier for a channel."))
    @app_commands.describe(canal=locale_str("Canal", en="Channel"), valor=locale_str("Multiplicador (0.1–10.0)", en="Multiplier"))
    @app_commands.check(is_admin_or_poinmod)
    async def boost_canal(self, interaction, canal: discord.TextChannel, valor: float):
        if not await self.db.is_premium(str(interaction.guild.id)):
            return await interaction.response.send_message(
                embed=embeds.error("Este recurso requer um servidor **Premium**."),
                ephemeral=True,
            )
        if not (0.1 <= valor <= 10.0):
            return await interaction.response.send_message(
                embed=embeds.error("O multiplicador deve estar entre 0.1 e 10.0."),
                ephemeral=True,
            )

        gid = str(interaction.guild.id)
        cfg = await self.db.get_guild_settings(gid)
        novo = [b for b in (cfg.get("channel_boosters") or []) if str(b.get("channel_id")) != str(canal.id)]
        novo.append({
            "channel_id": str(canal.id), "name": canal.name,
            "type": 0, "multiplier": valor,
        })
        await self.db.upsert_guild_settings(gid, {"channel_boosters": novo})

        await interaction.response.send_message(
            embed=embeds.success(f"Boost de XP configurado para o canal {canal.mention}: **{valor}x**"),
            ephemeral=True,
        )

    @boost_group.command(name="remover-cargo", description=locale_str("Remove boost de cargo.", en="Removes role boost."))
    @app_commands.describe(cargo=locale_str("Cargo", en="Role"))
    @app_commands.check(is_admin_or_poinmod)
    async def rm_boost_cargo(self, interaction, cargo: discord.Role):
        gid = str(interaction.guild.id)
        cfg = await self.db.get_guild_settings(gid)
        boosters = [b for b in (cfg.get("role_boosters") or []) if str(b.get("role_id")) != str(cargo.id)]
        await self.db.upsert_guild_settings(gid, {"role_boosters": boosters})
        await interaction.response.send_message(
            embed=embeds.success(f"Boost removido para o cargo {cargo.mention}."),
            ephemeral=True,
        )

    @boost_group.command(name="remover-canal", description=locale_str("Remove boost de canal.", en="Removes channel boost."))
    @app_commands.describe(canal=locale_str("Canal", en="Channel"))
    @app_commands.check(is_admin_or_poinmod)
    async def rm_boost_canal(self, interaction, canal: discord.TextChannel):
        gid = str(interaction.guild.id)
        cfg = await self.db.get_guild_settings(gid)
        boosters = [b for b in (cfg.get("channel_boosters") or []) if str(b.get("channel_id")) != str(canal.id)]
        await self.db.upsert_guild_settings(gid, {"channel_boosters": boosters})
        await interaction.response.send_message(
            embed=embeds.success(f"Boost removido para o canal {canal.mention}."),
            ephemeral=True,
        )

    @config_group.command(name="ver", description=locale_str("Mostra toda a configuração atual.", en="Shows all current settings."))
    @app_commands.check(is_admin_or_poinmod)
    async def verconfig(self, interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )
        gid = str(interaction.guild.id)
        cfg = await self.db.get_guild_settings(gid)
        is_premium = await self.db.is_premium(gid)
        emb = _embed_config(interaction.guild, cfg, is_premium, interaction.locale)
        await interaction.response.send_message(embed=emb, ephemeral=True)

    @config_group.command(name="temporada", description="[Admin] Cargo que o top 3 da temporada recebe.")
    @app_commands.describe(cargo="Cargo dos campeões (vazio = nenhum)")
    @app_commands.check(is_admin_or_poinmod)
    async def config_temporada(self, interaction: discord.Interaction, cargo: discord.Role | None = None):
        if cargo and (erro := validar_cargo_automatico(interaction, cargo)):
            return await interaction.response.send_message(embed=embeds.error(erro), ephemeral=True)
        await self.db.upsert_guild_settings(str(interaction.guild_id), {"season_role_id": str(cargo.id) if cargo else None})
        await interaction.response.send_message(embed=embeds.success(
            f"O top 3 de cada temporada vai receber {cargo.mention}. O cargo sai de quem não estiver no novo top 3."
            if cargo else "O top 3 da temporada não recebe mais cargo.",
        ), ephemeral=True)

    @config_group.command(name="prestigio", description="[Admin] Nível para subir de prestígio (0 desliga).")
    @app_commands.describe(nivel="Nível mínimo para usar /prestigio (0 desliga)")
    @app_commands.check(is_admin_or_poinmod)
    async def config_prestigio(self, interaction: discord.Interaction, nivel: app_commands.Range[int, 0, 4000]):
        await self.db.upsert_guild_settings(str(interaction.guild_id), {"prestige_level": nivel})
        await interaction.response.send_message(embed=embeds.success(
            f"Quem chegar ao nível **{nivel}** pode usar `/prestigio`." if nivel else "Prestígio desligado.",
        ), ephemeral=True)

    @config_group.command(name="represa", description="[Admin] Liga a Represa da Lontra: meta de XP do servidor inteiro.")
    @app_commands.describe(premio="Moedas para cada um que ajudar quando a meta encher (0 desliga)")
    @app_commands.check(is_admin_or_poinmod)
    async def config_represa(self, interaction: discord.Interaction, premio: app_commands.Range[int, 0, 100_000]):
        await self.db.upsert_guild_settings(str(interaction.guild_id), {"dam_prize": premio})
        await interaction.response.send_message(embed=embeds.success(
            f"Represa ligada: **{premio}** moedas para cada um que ajudar a encher a meta da semana. Veja em `/represa`."
            if premio else "Represa desligada.",
        ), ephemeral=True)

    @config_group.command(name="destaques", description="[Admin] Canal que recebe as mensagens com muitas ⭐.")
    @app_commands.describe(canal="Canal dos destaques (vazio = desliga)", minimo="Quantas ⭐ são necessárias (padrão 5)")
    @app_commands.check(is_admin_or_poinmod)
    async def config_destaques(
        self, interaction: discord.Interaction,
        canal: discord.TextChannel | None = None, minimo: app_commands.Range[int, 2, 100] = 5,
    ):
        if canal:
            p = canal.permissions_for(interaction.guild.me)
            if not (p.view_channel and p.send_messages and p.embed_links):
                return await interaction.response.send_message(embed=embeds.error(
                    f"Preciso de **Ver Canal**, **Enviar Mensagens** e **Inserir Links** em {canal.mention}.",
                ), ephemeral=True)
        await self.db.upsert_guild_settings(str(interaction.guild_id), {
            "starboard_channel_id": str(canal.id) if canal else None, "starboard_min": minimo,
        })
        await interaction.response.send_message(embed=embeds.success(
            f"Mensagens com **{minimo}** ⭐ ou mais vão para {canal.mention}, e o autor ganha 50 XP." if canal
            else "Destaques desligados.",
        ), ephemeral=True)

    @config_group.command(name="resetar", description=locale_str("[Admin] Resetar TODA a config.", en="[Admin] Resets ALL settings."))
    @app_commands.check(is_admin_or_poinmod)
    async def resetconfig(self, interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )
        view = ResetConfigView(interaction.user.id, interaction.locale)
        await interaction.response.send_message(
            embed=embeds.warn("Deseja realmente resetar **todas** as configurações do servidor para os valores padrão?"),
            view=view,
            ephemeral=True,
        )

    async def cog_app_command_error(self, interaction, error):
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
            return await _avisar("Você não tem permissão para usar este comando.")
        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(f"Comando em cooldown. Tente em {original.retry_after:.1f}s.")

        await _avisar("Ocorreu um erro ao executar este comando. A equipe já foi notificada.")
        cmd = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: QuickConfig | Cmd: /%s | User: %s | Guild: %s | %s",
            cmd,
            interaction.user.id,
            interaction.guild.id if interaction.guild else "DM",
            original,
        )


async def setup(bot):
    await bot.add_cog(QuickConfig(bot))