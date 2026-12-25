# cogs/config/quick.py
"""Comandos rápidos de configuração (um comando por ajuste)."""
import logging

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

from utils import embeds
from utils.checks import is_admin_or_poinmod, validar_cargo_automatico
from cogs.config.settings import MessagesConfigView

logger = logging.getLogger(__name__)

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
        description="[Admin] Recursos extras: temporada, prestígio, represa e destaques.",
        guild_only=True,
    )

    @niveis_group.command(name="xp", description=locale_str("[Admin] XP por mensagem e o tempo de espera entre elas.", en="[Admin] XP per message and its cooldown."))
    @app_commands.describe(
        minimo=locale_str("XP mínimo por mensagem", en="Minimum XP"),
        maximo=locale_str("XP máximo por mensagem", en="Maximum XP"),
        cooldown=locale_str("Segundos entre mensagens que dão XP", en="Seconds between messages that give XP"),
    )
    @app_commands.check(is_admin_or_poinmod)
    async def setxp(
        self, interaction: discord.Interaction,
        minimo: app_commands.Range[int, 1, 200] | None = None,
        maximo: app_commands.Range[int, 1, 200] | None = None,
        cooldown: app_commands.Range[int, 2, 3600] | None = None,
    ):
        gid = str(interaction.guild.id)
        cfg = await self.db.get_guild_settings(gid)
        novo = {
            "min_xp": minimo or cfg.get("min_xp") or 15, "max_xp": maximo or cfg.get("max_xp") or 25,
            "cooldown": cooldown or cfg.get("cooldown") or 60,
        }
        if novo["min_xp"] > novo["max_xp"]:
            return await interaction.response.send_message(
                embed=embeds.error(f"O mínimo (**{novo['min_xp']}**) não pode ser maior que o máximo (**{novo['max_xp']}**)."), ephemeral=True,
            )
        mudou = minimo or maximo or cooldown
        if mudou:
            await self.db.upsert_guild_settings(gid, novo)
        texto = f"**{novo['min_xp']} a {novo['max_xp']}** de XP por mensagem, a cada **{novo['cooldown']}s**."
        await interaction.response.send_message(
            embed=embeds.success(texto) if mudou else embeds.info(texto, title="⚡ XP por mensagem"), ephemeral=True,
        )

    @niveis_group.command(name="anuncio", description=locale_str("[Admin] Canal, texto e visual do aviso de level up.", en="[Admin] Level-up channel, text and look."))
    @app_commands.check(is_admin_or_poinmod)
    async def anuncio(self, interaction: discord.Interaction):
        embed = await self.bot.get_cog("SettingsSlash").create_messages_embed(interaction.guild)
        await interaction.response.send_message(embed=embed, view=MessagesConfigView(interaction.user.id), ephemeral=True)

    @niveis_group.command(name="multiplicador", description=locale_str("[Admin · Premium] Multiplicador global de XP.", en="[Admin · Premium] Global XP multiplier."))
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

    @niveis_group.command(name="voz", description=locale_str("[Admin · Premium] Configura XP por voz.", en="[Admin · Premium] Configures voice XP."))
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

    async def _boost(self, interaction: discord.Interaction, campo: str, chave: str, alvo, valor: float, extra: dict) -> None:
        """Grava o multiplicador do cargo ou canal; 0 remove."""
        gid = str(interaction.guild.id)
        if valor and not await self.db.is_premium(gid):
            return await interaction.response.send_message(
                embed=embeds.error("Este recurso requer um servidor **Premium**."), ephemeral=True,
            )
        if valor and valor < 0.1:
            return await interaction.response.send_message(
                embed=embeds.error("Use um valor de 0.1 a 10.0, ou 0 para remover."), ephemeral=True,
            )
        cfg = await self.db.get_guild_settings(gid)
        novo = [b for b in (cfg.get(campo) or []) if str(b.get(chave)) != str(alvo.id)]
        if valor:
            novo.append({chave: str(alvo.id), **extra, "multiplier": valor})
        await self.db.upsert_guild_settings(gid, {campo: novo})
        await interaction.response.send_message(embed=embeds.success(
            f"{alvo.mention} agora dá **{valor}x** de XP." if valor else f"Multiplicador removido de {alvo.mention}.",
        ), ephemeral=True)

    @boost_group.command(name="cargo", description=locale_str("[Admin · Premium] Multiplicador de XP de um cargo (0 remove).", en="[Admin · Premium] XP multiplier for a role (0 removes)."))
    @app_commands.describe(cargo=locale_str("Cargo", en="Role"), valor=locale_str("0.1 a 10.0 (0 remove)", en="0.1 to 10.0 (0 removes)"))
    @app_commands.check(is_admin_or_poinmod)
    async def boost_cargo(self, interaction: discord.Interaction, cargo: discord.Role, valor: app_commands.Range[float, 0, 10]):
        await self._boost(interaction, "role_boosters", "role_id", cargo, valor, {})

    @boost_group.command(name="canal", description=locale_str("[Admin · Premium] Multiplicador de XP de um canal (0 remove).", en="[Admin · Premium] XP multiplier for a channel (0 removes)."))
    @app_commands.describe(canal=locale_str("Canal", en="Channel"), valor=locale_str("0.1 a 10.0 (0 remove)", en="0.1 to 10.0 (0 removes)"))
    @app_commands.check(is_admin_or_poinmod)
    async def boost_canal(self, interaction: discord.Interaction, canal: discord.TextChannel, valor: app_commands.Range[float, 0, 10]):
        await self._boost(interaction, "channel_boosters", "channel_id", canal, valor, {"name": canal.name, "type": 0})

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
            f"Mensagens com **{minimo}** <:y_parceiro:1585486266441662474> ou mais vão para {canal.mention}, e o autor ganha 50 XP." if canal
            else "Destaques desligados.",
        ), ephemeral=True)

    @config_group.command(name="vitrine", description="[Admin] Mostra ou esconde este servidor no site do Poin.")
    @app_commands.describe(mostrar="Aparecer em Servidores em destaque e no ranking global?")
    @app_commands.check(is_admin_or_poinmod)
    async def config_vitrine(self, interaction: discord.Interaction, mostrar: bool):
        from bot.web import _servidor_publico

        await interaction.response.defer(ephemeral=True)
        gid = str(interaction.guild_id)

        def _aplicar() -> bool:
            """True se o servidor continua oculto."""
            tabela = lambda: self.db.supabase.table("featured_servers_ignore")
            if mostrar:
                tabela().delete().eq("guild_id", gid).eq("pelo_admin", True).execute()
            atual = tabela().select("guild_id").eq("guild_id", gid).execute().data
            if not mostrar and not atual:
                tabela().insert({"guild_id": gid, "pelo_admin": True}).execute()
            return bool(atual) or not mostrar

        oculto = await self.db._run(_aplicar)
        if not mostrar:
            texto = "Este servidor **não aparece** mais no site. A mudança leva até 1 minuto."
        elif oculto:
            texto = "A equipe do Poin ocultou este servidor. Fale com o suporte para voltar."
        elif not _servidor_publico(interaction.guild):
            texto = "Liberado, mas só aparecem servidores com **Comunidade** ativada ou URL personalizada."
        else:
            texto = "Este servidor **pode aparecer** no site. A mudança leva até 1 minuto."
        await interaction.followup.send(embed=embeds.success(texto), ephemeral=True)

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