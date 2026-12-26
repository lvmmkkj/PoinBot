# cogs/owner.py
"""Comandos exclusivos do dono do bot."""
import logging
import re
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from bot.organizar import organizar

from utils import embeds

logger = logging.getLogger(__name__)

BADGES_VALIDAS = {"Staff", "Bug", "Beta", "Premium", "Dev", "Apoiador"}

_BADGE_CHOICES = [
    app_commands.Choice(name="🛡️ Staff", value="Staff"),
    app_commands.Choice(name="🐛 Bug", value="Bug"),
    app_commands.Choice(name="🧪 Beta", value="Beta"),
    app_commands.Choice(name="💎 Premium", value="Premium"),
    app_commands.Choice(name="👨‍💻 Dev", value="Dev"),
    app_commands.Choice(name="⭐ Apoiador", value="Apoiador"),
]


def expiracao(tempo: str) -> str | None:
    """'permanent' -> None; '30_days', '6_months', '1_year' -> data de vencimento (ISO)."""
    texto = tempo.strip().lower()
    if texto == "permanent":
        return None
    m = re.fullmatch(r"([1-9]\d{0,3})_(day|month|year)s?", texto)
    if not m:
        raise ValueError(tempo)
    dias = int(m[1]) * {"day": 1, "month": 30, "year": 365}[m[2]]
    return (datetime.now(timezone.utc) + timedelta(days=dias)).isoformat()


def owner_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        if await interaction.client.is_owner(interaction.user):
            return True
        raise app_commands.CheckFailure("Apenas o dono do bot pode usar este comando.")
    return app_commands.check(predicate)


class OwnerSlash(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    group = app_commands.Group(
        name="dev",
        description="[Owner] Comandos exclusivos do desenvolvedor",
        default_permissions=discord.Permissions(administrator=True),
    )

    @group.command(
        name="reload",
        description="[Dev] Recarrega um Cog específico sem desligar o bot.",
    )
    @app_commands.describe(cog="Nome do arquivo/cog (ex: leveling.core, config.logs)")
    @owner_only()
    async def reload_cog(self, interaction: discord.Interaction, cog: str):
        ext_name = cog.strip()
        if not ext_name.startswith("cogs."):
            ext_name = f"cogs.{ext_name}"
        if ext_name.endswith(".py"):
            ext_name = ext_name[:-3]

        await interaction.response.defer(ephemeral=True)
        try:
            await self.bot.reload_extension(ext_name)
            organizar(self.bot)
            await interaction.followup.send(
                f"<:positive:1566274397466009691> Cog `{ext_name}` recarregado com sucesso!", ephemeral=True,
            )
        except commands.ExtensionNotLoaded:
            try:
                await self.bot.load_extension(ext_name)
                organizar(self.bot)
                await interaction.followup.send(
                    f"<:positive:1566274397466009691> Cog `{ext_name}` carregado com sucesso!",
                    ephemeral=True,
                )
            except Exception as e:
                logger.exception(
                    "OwnerSlash.reload_cog | load falhou ext=%s: %s", ext_name, e,
                )
                await interaction.followup.send(
                    f"<:negative:1566274395603738634> Erro ao carregar `{ext_name}`:\n`{e}`",
                    ephemeral=True,
                )
        except Exception as e:
            logger.exception(
                "OwnerSlash.reload_cog | reload falhou ext=%s: %s", ext_name, e,
            )
            await interaction.followup.send(
                f"<:negative:1566274395603738634> Erro ao recarregar `{ext_name}`:\n`{e}`",
                ephemeral=True,
            )

    @group.command(
        name="reloadall",
        description="[Dev] Recarrega TODOS os Cogs do bot de uma vez.",
    )
    @owner_only()
    async def reload_all(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        sucesso = 0
        falhas = []
        for ext_name in list(self.bot.extensions.keys()):
            try:
                await self.bot.reload_extension(ext_name)
                organizar(self.bot)
                sucesso += 1
            except Exception as e:
                logger.exception(
                    "OwnerSlash.reload_all | falhou ext=%s: %s", ext_name, e,
                )
                falhas.append(f"`{ext_name}`: {e}")
        res = f"<:positive:1566274397466009691> {sucesso} Cogs recarregados com sucesso!"
        if falhas:
            res += "\n\n<:negative:1566274395603738634> **Falhas:**\n" + "\n".join(falhas)
        await interaction.followup.send(res, ephemeral=True)

    @group.command(
        name="sync",
        description="[Dev] Sincroniza os novos comandos de barra com o Discord.",
    )
    @owner_only()
    async def sync_tree(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            organizar(self.bot)
            synced = await self.bot.tree.sync()
            await interaction.followup.send(
                f"<:positive:1566274397466009691> {len(synced)} comandos sincronizados!", ephemeral=True,
            )
        except Exception as e:
            logger.exception("OwnerSlash.sync_tree falhou: %s", e)
            await interaction.followup.send(
                f"<:negative:1566274395603738634> Ocorreu um erro: {e}", ephemeral=True,
            )

    @group.command(
        name="servidores",
        description="[Dev] Lista todos os servidores que o bot está, ordenados por membros.",
    )
    @owner_only()
    async def listar_servidores(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guilds = self.bot.guilds
        total_guilds = len(guilds)
        total_members = sum((g.member_count or 0) for g in guilds)

        emb = discord.Embed(
            title="<:y_site:1585486273995481158> Servidores",
            description=f"Total: {total_guilds} servidores | {total_members:,} membros",
            color=embeds.CLEAN,
        )

        sorted_guilds = sorted(guilds, key=lambda g: g.member_count or 0, reverse=True)
        lines: list[str] = []
        embed_index = 1

        for g in sorted_guilds:
            owner = g.owner.mention if g.owner else f"<@{g.owner_id}>"
            joined = (
                g.me.joined_at.strftime("%d/%m/%Y")
                if g.me and g.me.joined_at else "?"
            )

            convite = ""
            try:
                invites = await g.invites()
                if invites:
                    convite = f"\n┣ 🔗 [Convite]({invites[0].url})"
            except Exception as e:
                logger.debug(
                    "OwnerSlash.listar_servidores | invites guild=%s: %s", g.id, e,
                )

            server_block = (
                f"**{g.name}**\n"
                f"┣ 🆔 `{g.id}`\n"
                f"┣ <:y_owner:1585486263920754801> {owner}\n"
                f"┣ <:y_usuario:1585488784206594089> `{g.member_count or 0}` membros"
                f"{convite}\n"
                f"┗ 📅 Entrou em: {joined}"
            )

            possible_text = "\n\n".join(lines + [server_block])

            if len(possible_text) > 1000 and lines:
                emb.add_field(
                    name=f"Parte {embed_index}",
                    value="\n\n".join(lines), inline=False,
                )
                await interaction.followup.send(embed=emb, ephemeral=True)
                embed_index += 1
                emb = discord.Embed(
                    title="<:y_site:1585486273995481158> Servidores (continuação)",
                    color=embeds.CLEAN,
                )
                lines = [server_block]
            else:
                lines.append(server_block)

        if lines:
            name = f"Parte {embed_index}" if embed_index > 1 else "Servidores"
            emb.add_field(name=name, value="\n\n".join(lines), inline=False)
            await interaction.followup.send(embed=emb, ephemeral=True)

    @group.command(
        name="setarpremium",
        description="[Dev] Ativa premium num servidor.",
    )
    @app_commands.describe(
        guild_id="ID do servidor",
        tempo="Duração (ex: permanent, 30_days, 1_year)",
        user_id="ID opcional do usuário dono/comprador",
    )
    @owner_only()
    async def set_premium(
        self, interaction: discord.Interaction,
        guild_id: str, tempo: str = "permanent", user_id: str = None,
    ):
        if not guild_id.isdigit():
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> ID do servidor inválido.", ephemeral=True,
            )

        if user_id and not user_id.isdigit():
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> ID do usuário inválido.", ephemeral=True,
            )

        try:
            expira = expiracao(tempo)
        except ValueError:
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> Duração inválida. Use permanent, 30_days, 6_months ou 1_year.", ephemeral=True,
            )

        try:
            dados_premium = {"status": True, "duration": tempo, "expires_at": expira}
            if not user_id:  # sem comprador ninguém personaliza o card: vale o dono do servidor
                atual = await self.db.get_premium_info(guild_id) or {}
                guild = self.bot.get_guild(int(guild_id))
                if not atual.get("user_id") and guild:
                    user_id = str(guild.owner_id)
            if user_id:
                dados_premium["user_id"] = user_id

            await self.db.set_premium(guild_id, dados_premium)

            msg = f"<:positive:1566274397466009691> Premium ativado para o servidor `{guild_id}` (Duração: {tempo})."
            if user_id:
                msg += f"\n<:y_usuario:1585488784206594089> Usuário ID: `{user_id}`"

            await interaction.response.send_message(msg, ephemeral=True)
        except Exception as e:
            logger.exception(
                "OwnerSlash.set_premium falhou guild=%s user=%s: %s",
                guild_id, user_id, e,
            )
            await interaction.response.send_message(
                f"<:negative:1566274395603738634> Ocorreu um erro: {e}", ephemeral=True,
            )

    @group.command(
        name="removerpremium",
        description="[Dev] Remove premium de um servidor.",
    )
    @app_commands.describe(guild_id="ID do servidor")
    @owner_only()
    async def rm_premium(self, interaction, guild_id: str):
        if not guild_id.isdigit():
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> ID inválido.", ephemeral=True,
            )
        try:
            await self.db.remove_premium(guild_id)
            await interaction.response.send_message(
                f"<:positive:1566274397466009691> Premium removido do servidor `{guild_id}`.", ephemeral=True,
            )
        except Exception as e:
            logger.exception(
                "OwnerSlash.rm_premium falhou guild=%s: %s", guild_id, e,
            )
            await interaction.response.send_message(
                f"<:negative:1566274395603738634> Ocorreu um erro: {e}", ephemeral=True,
            )

    @group.command(
        name="darbadge",
        description="[Dev] Concede badge a um usuário.",
    )
    @app_commands.describe(
        membro="Membro",
        badge="Nome da badge (Staff, Bug, Beta, Premium, Dev, Apoiador)",
    )
    @app_commands.choices(badge=_BADGE_CHOICES)
    @owner_only()
    async def give_badge(
        self, interaction, membro: discord.Member,
        badge: app_commands.Choice[str],
    ):
        nome = badge.value
        if nome not in BADGES_VALIDAS:
            return await interaction.response.send_message(
                f"<:negative:1566274395603738634> Badge inválida: {nome}", ephemeral=True,
            )

        # ─── FIX: getattr defensivo (bot pode não ter os atributos setados) ───
        emojis = {
            "Staff": getattr(self.bot, "badge_staff", ""),
            "Bug": getattr(self.bot, "badge_bug", ""),
            "Beta": getattr(self.bot, "badge_beta", ""),
            "Premium": getattr(self.bot, "badge_premium", ""),
            "Dev": getattr(self.bot, "badge_dev", ""),
            "Apoiador": getattr(self.bot, "badge_apoiador", ""),
        }
        emoji = emojis.get(nome, "")

        try:
            check = await self.db._run(
                lambda: self.bot.supabase.table("user_badges")
                .select("id").eq("user_id", str(membro.id))
                .eq("badge_name", nome).execute(),
            )
            if check.data:
                return await interaction.response.send_message(
                    f"<:warning:1566274393787731978> O membro {membro.mention} já possui a badge {emoji} **{nome}**.",
                    ephemeral=True,
                )
            await self.db._run(
                lambda: self.bot.supabase.table("user_badges").insert({
                    "user_id": str(membro.id), "badge_name": nome,
                }).execute(),
            )
            await interaction.response.send_message(
                f"<:positive:1566274397466009691> Badge {emoji} **{nome}** concedida para {membro.mention}.",
                ephemeral=True,
            )
        except Exception as e:
            logger.exception(
                "OwnerSlash.give_badge falhou user=%s badge=%s: %s",
                membro.id, nome, e,
            )
            await interaction.response.send_message(
                f"<:negative:1566274395603738634> Ocorreu um erro: {e}", ephemeral=True,
            )

    @group.command(
        name="removerbadge",
        description="[Dev] Remove badge de um usuário.",
    )
    @app_commands.describe(membro="Membro", badge="Nome da badge")
    @app_commands.choices(badge=_BADGE_CHOICES)
    @owner_only()
    async def rm_badge(
        self, interaction, membro: discord.Member,
        badge: app_commands.Choice[str],
    ):
        nome = badge.value
        if nome not in BADGES_VALIDAS:
            return await interaction.response.send_message(
                f"<:negative:1566274395603738634> Badge inválida: {nome}", ephemeral=True,
            )
        try:
            res = await self.db._run(
                lambda: self.bot.supabase.table("user_badges")
                .delete().eq("user_id", str(membro.id))
                .eq("badge_name", nome).execute(),
            )
            if not res.data:
                return await interaction.response.send_message(
                    f"<:negative:1566274395603738634> O membro {membro.mention} não possui a badge **{nome}**.",
                    ephemeral=True,
                )
            await interaction.response.send_message(
                f"<:positive:1566274397466009691> Badge **{nome}** removida de {membro.mention}.", ephemeral=True,
            )
        except Exception as e:
            logger.exception(
                "OwnerSlash.rm_badge falhou user=%s badge=%s: %s",
                membro.id, nome, e,
            )
            await interaction.response.send_message(
                f"<:negative:1566274395603738634> Ocorreu um erro: {e}", ephemeral=True,
            )

    @group.command(
        name="feature-ocultar",
        description="[Dev] Remove um servidor da vitrine de marketing do site.",
    )
    @app_commands.describe(guild_id="ID do servidor que deseja ocultar")
    @owner_only()
    async def hide_featured(self, interaction: discord.Interaction, guild_id: str):
        if not guild_id.isdigit():
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> ID inválido.", ephemeral=True,
            )
        try:
            await self.db._run(
                lambda: self.bot.supabase.table("featured_servers_ignore")
                .upsert({"guild_id": guild_id, "pelo_admin": False}).execute(),
            )
            await interaction.response.send_message(
                f"<:positive:1566274397466009691> Servidor `{guild_id}` **ocultado** da vitrine do site.",
                ephemeral=True,
            )
        except Exception as e:
            logger.exception(
                "OwnerSlash.hide_featured falhou guild=%s: %s", guild_id, e,
            )
            await interaction.response.send_message(f"<:negative:1566274395603738634> Erro: {e}", ephemeral=True)

    @group.command(
        name="feature-mostrar",
        description="[Dev] Volta a mostrar um servidor na vitrine do site.",
    )
    @app_commands.describe(guild_id="ID do servidor que deseja mostrar")
    @owner_only()
    async def show_featured(self, interaction: discord.Interaction, guild_id: str):
        if not guild_id.isdigit():
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> ID inválido.", ephemeral=True,
            )
        try:
            await self.db._run(
                lambda: self.bot.supabase.table("featured_servers_ignore")
                .delete().eq("guild_id", guild_id).execute(),
            )
            await interaction.response.send_message(
                f"<:positive:1566274397466009691> Servidor `{guild_id}` **visível** na vitrine novamente.",
                ephemeral=True,
            )
        except Exception as e:
            logger.exception(
                "OwnerSlash.show_featured falhou guild=%s: %s", guild_id, e,
            )
            await interaction.response.send_message(f"<:negative:1566274395603738634> Erro: {e}", ephemeral=True)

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
            return await _avisar("Apenas o dono do bot pode usar este comando.")

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(
                f"Comando em cooldown. Tente em {original.retry_after:.1f}s."
            )

        await _avisar("Ocorreu um erro. A equipe já foi notificada.")
        cmd_name = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: OwnerSlash | Cmd: /%s | User: %s | %s",
            cmd_name, interaction.user.id, original,
        )


async def setup(bot):
    await bot.add_cog(OwnerSlash(bot))