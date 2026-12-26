# cogs/entrada.py
"""Mensagem de boas-vindas — enviada quando o bot entra em um novo servidor."""
from __future__ import annotations

import logging

import discord
from discord import app_commands, ui
from discord.ext import commands

from utils import components as comp, embeds
from utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)

SUPPORT_URL = "https://discord.gg/snGDwy79Rs"
OTTER_EMOJI_URL = "https://poin.yngs.dev/static/img/otters/positive.png?v=2"

CANAL_PRIORITARIO = (
    "geral", "general", "chat", "bate-papo", "main",
    "welcome", "boas-vindas", "bem-vindo", "bem-vindos",
)


def _escolher_canal(guild: discord.Guild) -> discord.TextChannel | None:
    """Retorna o melhor canal para enviar a mensagem de boas-vindas."""
    def _pode_enviar(ch: discord.TextChannel) -> bool:
        perms = ch.permissions_for(guild.me)
        return perms.send_messages and perms.embed_links

    if guild.system_channel and _pode_enviar(guild.system_channel):
        return guild.system_channel

    canais_por_nome = {ch.name.lower(): ch for ch in guild.text_channels}
    for nome in CANAL_PRIORITARIO:
        ch = canais_por_nome.get(nome)
        if ch and _pode_enviar(ch):
            return ch

    for ch in guild.text_channels:
        if _pode_enviar(ch):
            return ch

    return None


class JoinMessageCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def _view_boas_vindas(self, guild: discord.Guild) -> ui.LayoutView:
        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.text(
            f"## <:y_poin:1585486269125886153> Obrigado por me adicionar ao **{guild.name}**!\n"
            f"Eu sou o **Poin**, a lontra mais fofa do Discord. "
            f"Estou muito feliz em estar aqui!"
        ))
        c.add_item(comp.separator())
        c.add_item(comp.section(
            "### <:y_novidades:1585486261278212207> Primeiros Passos\n"
            "Use o comando `/setup` para configurar automaticamente cargos, "
            "canais e logs do servidor de forma rápida e fácil.\n\n"
            "### <:y_docs:1585486252973625426> O que configurar?\n"
            "• **XP & Níveis:** `/painel`\n"
            "• **Moderação & Logs:** `/config logs`\n"
            "• **Cargos Automáticos:** `/config autorole`",
            accessory=comp.thumb(OTTER_EMOJI_URL),
        ))
        c.add_item(comp.separator())
        c.add_item(comp.text(
            "### <:y_suporte:1585486277640200262> Precisa de ajuda?\n"
            "Junte-se ao nosso servidor de suporte oficial:\n"
            f"<:y_site:1585486273995481158> [Clique aqui para entrar]({SUPPORT_URL})"
        ))

        view = ui.LayoutView(timeout=None)
        view.add_item(c)
        return view

    def _view_dm_owner(
        self, guild: discord.Guild, owner: discord.User | discord.Member,
    ) -> ui.LayoutView:
        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.text(
            f"## <:y_poin:1585486269125886153> Muito obrigado por me adicionar!\n"
            f"Olá **{owner.name}**, eu sou o **Poin**!\n\n"
            f"Estou aqui para ajudar a cuidar do **{guild.name}**. "
            f"Para configurar tudo rapidinho, use o comando `/setup` no seu servidor.\n\n"
            f"Se precisar de ajuda, entre no meu [Servidor de Suporte]({SUPPORT_URL})."
        ))
        view = ui.LayoutView(timeout=None)
        view.add_item(c)
        return view

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self.bot.wait_until_ready()

        canal = _escolher_canal(guild)
        if canal:
            try:
                await rate_limiter.send(
                    canal,
                    view=self._view_boas_vindas(guild),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except Exception as e:
                logger.exception(
                    "JoinMessageCog.on_guild_join (guild %s) — envio no canal: %s",
                    guild.id, e,
                )
        else:
            logger.info(
                "[entrada] Nenhum canal disponível em %s (%s)",
                guild.name, guild.id,
            )

        owner = guild.owner
        if not owner:
            return
        try:
            await owner.send(view=self._view_dm_owner(guild, owner))
        except (discord.Forbidden, discord.HTTPException):
            pass
        except Exception as e:
            logger.exception(
                "JoinMessageCog.on_guild_join (guild %s) — DM ao owner: %s",
                guild.id, e,
            )

    @app_commands.command(
        name="testar-entrada",
        description="[Dev] Simula a mensagem de boas-vindas (exclusivo do dono do bot).",
    )
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 15.0, key=lambda i: i.user.id)
    async def testar(self, interaction: discord.Interaction) -> None:
        if not await interaction.client.is_owner(interaction.user):
            return await interaction.response.send_message(
                embed=embeds.error(
                    "Este comando é restrito à equipe de desenvolvimento."
                ),
                ephemeral=True,
            )

        assert interaction.guild is not None

        if interaction.channel is None or not hasattr(interaction.channel, "send"):
            return await interaction.response.send_message(
                embed=embeds.error("Canal inválido para simular a mensagem."),
                ephemeral=True,
            )

        try:
            await interaction.channel.send(
                view=self._view_boas_vindas(interaction.guild),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.Forbidden:
            return await interaction.response.send_message(
                embed=embeds.error(
                    "Não tenho permissão para enviar mensagens neste canal."
                ),
                ephemeral=True,
            )
        except discord.HTTPException as e:
            logger.exception(
                "JoinMessageCog.testar (guild %s): %s",
                interaction.guild.id, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Falha ao enviar a mensagem de teste."),
                ephemeral=True,
            )

        await interaction.response.send_message(
            embed=embeds.success("Mensagem de entrada simulada com sucesso!"),
            ephemeral=True,
        )

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError,
    ) -> None:
        original = getattr(error, "original", error)

        async def _avisar(texto: str) -> None:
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
            return await _avisar(
                f"Comando em cooldown. Tente em {original.retry_after:.1f}s."
            )

        await _avisar("Ocorreu um erro. A equipe já foi notificada.")
        cmd = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: JoinMessageCog | Comando: /%s | %s", cmd, original,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(JoinMessageCog(bot))