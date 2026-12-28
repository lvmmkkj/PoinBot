# cogs/owner.py
"""Comandos exclusivos do dono do bot."""
import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone

import discord
import psutil
from discord import app_commands
from discord.ext import commands

from bot.organizar import organizar
from shared import badges, reputacao
from shared.constants import level_from_exp, xp_acumulado
from shared.travas import GLOBAL
from shared.economy_service import EconomyService

from utils import embeds

logger = logging.getLogger(__name__)

async def _auto_badge(interaction: discord.Interaction, atual: str):
    nomes = [n for n in (*badges.FIXAS, *badges.EXTRAS) if atual.lower() in n.lower()]
    return [app_commands.Choice(name=n, value=n) for n in nomes[:25]]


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


_ACOES = [app_commands.Choice(name=n, value=v) for n, v in (
    ("Adicionar", "add"), ("Remover", "rm"), ("Definir", "set"))]
_Valor = app_commands.Range[int, 0, 1_000_000_000]
# o que /dev zerar apaga, por tabela (sempre filtrado por servidor e membro)
_APAGAVEIS = {
    "reputacao": ("reputacao", "para"), "inventario": ("user_inventory", "user_id"),
    "conquistas": ("user_achievements", "user_id"), "infracoes": ("user_infractions", "user_id"),
    "missoes": ("user_missions", "user_id"), "minigames": ("minigame_stats", "user_id"),
}


def novo_valor(atual: int, acao: str, valor: int) -> int:
    """Resultado de adicionar, remover ou definir; nunca abaixo de zero."""
    return max(0, {"add": atual + valor, "rm": atual - valor, "set": valor}[acao])


def owner_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        if await interaction.client.is_owner(interaction.user):
            return True
        raise app_commands.CheckFailure("Apenas o dono do bot pode usar este comando.")
    return app_commands.check(predicate)


async def entregar_aviso(guild: discord.Guild, texto: str) -> str | None:
    """DM para o dono; com a DM fechada, um canal do servidor marcando o dono. "dm", "canal" ou None."""
    so_o_dono = discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(guild.owner_id)])
    try:
        dono = guild.owner or await guild.fetch_member(guild.owner_id)
        await dono.send(texto, allowed_mentions=so_o_dono)
        return "dm"
    except discord.HTTPException:
        pass
    for canal in [guild.system_channel, *guild.text_channels]:
        if canal and canal.permissions_for(guild.me).view_channel and canal.permissions_for(guild.me).send_messages:
            try:
                await canal.send(f"<@{guild.owner_id}>\n{texto}", allowed_mentions=so_o_dono)
                return "canal"
            except discord.HTTPException:
                continue
    return None


class AvisoDonosModal(discord.ui.Modal, title="Comunicado aos donos"):
    texto = discord.ui.TextInput(label="Mensagem", style=discord.TextStyle.paragraph, max_length=1900)

    def __init__(self, guilds: list[discord.Guild]):
        super().__init__()
        self.guilds = guilds

    async def on_submit(self, interaction: discord.Interaction):
        texto, guilds = self.texto.value, self.guilds
        view = discord.ui.View(timeout=180)
        botao = discord.ui.Button(label=f"Enviar para {len(guilds)} servidor(es)", style=discord.ButtonStyle.danger)

        async def enviar(clique: discord.Interaction):
            view.stop()
            botao.disabled = True
            await clique.response.edit_message(content=f"Enviando...\n\n{texto}", view=view)
            feitos = {"dm": [], "canal": [], None: []}
            for guild in guilds:
                feitos[await entregar_aviso(guild, texto)].append(guild.name)
                await asyncio.sleep(1)  # sem pressa: DM em rajada é tratada como spam
            resumo = f"Por DM: {len(feitos['dm'])} · Em canal: {len(feitos['canal'])} · Falharam: {len(feitos[None])}"
            if feitos[None]:
                resumo += "\nSem como avisar: " + ", ".join(feitos[None])[:1500]
            await clique.followup.send(resumo, ephemeral=True)

        botao.callback = enviar
        view.add_item(botao)
        await interaction.response.send_message(f"**Prévia:**\n{texto}"[:2000], view=view, ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())


class OwnerSlash(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    async def cog_load(self):
        await asyncio.to_thread(badges.carregar, self.bot.supabase)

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

    @group.command(name="insignia", description="[Dev] Cria ou apaga uma insígnia.")
    @app_commands.describe(acao="Criar ou apagar", nome="Nome da insígnia",
                           descricao="Texto curto (ao criar)", imagem="PNG, JPG ou WEBP até 1 MB (ao criar)")
    @app_commands.choices(acao=[app_commands.Choice(name="criar", value="criar"),
                                app_commands.Choice(name="apagar", value="apagar")])
    @app_commands.autocomplete(nome=_auto_badge)
    @owner_only()
    async def insignia(self, interaction, acao: app_commands.Choice[str], nome: str,
                       descricao: str = "", imagem: discord.Attachment | None = None):
        await interaction.response.defer(ephemeral=True)
        try:
            if acao.value == "apagar":
                await asyncio.to_thread(badges.apagar, self.bot.supabase, nome)
                texto = f"<:positive:1566274397466009691> Insígnia **{nome}** apagada."
            else:
                if imagem is None or imagem.size > 1024 * 1024:
                    raise ValueError("Anexe uma imagem de até 1 MB.")
                nome = await asyncio.to_thread(
                    badges.criar, self.bot.supabase, nome, descricao, await imagem.read())
                texto = f"<:positive:1566274397466009691> Insígnia **{nome}** criada. Entregue com /dev darbadge."
        except ValueError as e:
            texto = f"<:negative:1566274395603738634> {e}"
        except Exception as e:
            logger.exception("OwnerSlash.insignia falhou %s %s: %s", acao.value, nome, e)
            texto = f"<:negative:1566274395603738634> Ocorreu um erro: {e}"
        await interaction.followup.send(texto, ephemeral=True)

    @group.command(
        name="darbadge",
        description="[Dev] Concede badge a um usuário.",
    )
    @app_commands.describe(
        membro="Membro",
        badge="Nome da badge (Staff, Bug, Apoiador, Evento, Artista...)",
    )
    @app_commands.autocomplete(badge=_auto_badge)
    @owner_only()
    async def give_badge(
        self, interaction, membro: discord.Member,
        badge: str,
    ):
        nome = badge
        if nome not in badges.FIXAS and nome not in badges.EXTRAS:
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
            "Campeão de Evento": "🏆", "Artista": "🎨", "Parceiro": "🤝",
        }
        emoji = emojis.get(nome, "🏅")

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
    @app_commands.autocomplete(badge=_auto_badge)
    @owner_only()
    async def rm_badge(
        self, interaction, membro: discord.Member,
        badge: str,
    ):
        nome = badge
        if nome not in badges.FIXAS and nome not in badges.EXTRAS:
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

    # ── edição de dados (só o dono) ──────────────────────────
    async def _feito(self, interaction: discord.Interaction, texto: str) -> None:
        logger.info("[dev] %s em guild=%s: %s", interaction.user.id, interaction.guild_id, texto)
        await interaction.followup.send(f"<:positive:1566274397466009691> {texto}", ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())

    async def _mudar_xp(self, membro: discord.Member, calcular) -> tuple[int, int]:
        gid, uid = str(membro.guild.id), str(membro.id)
        dados = await self.db.get_user_level(gid, uid)
        exp = calcular(int((dados or {}).get("exp") or 0))
        # mesmo caminho do /xp: não conta para a temporada e entrega os cargos de nível
        await self.bot.get_cog("AdminXP")._salvar_xp(membro, dados, exp, level_from_exp(exp))
        return exp, level_from_exp(exp)

    @group.command(name="moedas", description="[Dev] Adiciona, remove ou define as moedas de um membro.")
    @app_commands.choices(acao=_ACOES)
    @app_commands.guild_only()
    @owner_only()
    async def moedas(self, interaction: discord.Interaction, membro: discord.Member,
                     acao: app_commands.Choice[str], valor: _Valor):
        await interaction.response.defer(ephemeral=True)
        economia, gid, uid = EconomyService(self.bot), str(interaction.guild_id), str(membro.id)
        atual = await economia.get_balance(uid, gid)
        saldo = await economia.add_balance(uid, gid, novo_valor(atual, acao.value, valor) - atual, tipo="admin")
        if saldo is None:
            raise RuntimeError("o banco recusou a mudança de saldo")
        await self._feito(interaction, f"Moedas de {membro.mention}: {atual} → **{saldo}**.")

    @group.command(name="xp", description="[Dev] Adiciona, remove ou define o XP de um membro.")
    @app_commands.choices(acao=_ACOES)
    @app_commands.guild_only()
    @owner_only()
    async def xp(self, interaction: discord.Interaction, membro: discord.Member,
                 acao: app_commands.Choice[str], valor: _Valor):
        await interaction.response.defer(ephemeral=True)
        exp, nivel = await self._mudar_xp(membro, lambda atual: novo_valor(atual, acao.value, valor))
        await self._feito(interaction, f"XP de {membro.mention}: **{exp}** (nível {nivel}).")

    @group.command(name="nivel", description="[Dev] Define o nível de um membro.")
    @app_commands.guild_only()
    @owner_only()
    async def nivel(self, interaction: discord.Interaction, membro: discord.Member,
                    nivel: app_commands.Range[int, 0, 1000]):
        await interaction.response.defer(ephemeral=True)
        exp, novo = await self._mudar_xp(membro, lambda _: xp_acumulado(nivel))
        await self._feito(interaction, f"{membro.mention} agora é nível **{novo}** ({exp} XP).")

    @group.command(name="xpglobal", description="[Dev] Muda o XP global de um usuário (ranking de todos).")
    @app_commands.choices(acao=_ACOES)
    @owner_only()
    async def xpglobal(self, interaction: discord.Interaction, usuario: discord.User,
                       acao: app_commands.Choice[str], valor: _Valor):
        await interaction.response.defer(ephemeral=True)
        atual = await self.db.get_global_xp(str(usuario.id))
        novo = novo_valor(atual, acao.value, valor)
        await self.db.set_global_xp(str(usuario.id), novo)
        await self._feito(interaction, f"XP global de {usuario.mention}: {atual} → **{novo}**.")

    @group.command(name="reputacao", description="[Dev] Adiciona, remove ou define a reputação de um membro.")
    @app_commands.choices(acao=_ACOES)
    @app_commands.guild_only()
    @owner_only()
    async def reputacao_dev(self, interaction: discord.Interaction, membro: discord.Member,
                            acao: app_commands.Choice[str], valor: app_commands.Range[int, 0, 1000]):
        await interaction.response.defer(ephemeral=True)
        sb, gid, uid, dono = self.bot.supabase, str(interaction.guild_id), str(membro.id), str(interaction.user.id)

        def _q():
            atual = reputacao.total(sb, gid, uid)
            novo = novo_valor(atual, acao.value, valor)
            if novo > atual:  # data antiga: não gasta a espera de 24h de quem deu
                linha = {"guild_id": gid, "de": dono, "para": uid, "motivo": "ajuste do dono",
                         "criado_em": "2000-01-01T00:00:00+00:00"}
                sb.table("reputacao").insert([linha] * (novo - atual)).execute()
            elif novo < atual:
                ids = sb.table("reputacao").select("id").eq("guild_id", gid).eq("para", uid) \
                    .order("id", desc=True).limit(atual - novo).execute().data
                sb.table("reputacao").delete().in_("id", [r["id"] for r in ids]).execute()
            return atual, novo

        atual, novo = await asyncio.to_thread(_q)
        await self._feito(interaction, f"Reputação de {membro.mention}: {atual} → **{novo}**.")

    @group.command(name="streak", description="[Dev] Define a sequência diária (daily) de um membro.")
    @app_commands.guild_only()
    @owner_only()
    async def streak(self, interaction: discord.Interaction, membro: discord.Member,
                     dias: app_commands.Range[int, 0, 10_000]):
        await interaction.response.defer(ephemeral=True)
        linha = {"guild_id": str(interaction.guild_id), "user_id": str(membro.id), "daily_streak": dias}
        await asyncio.to_thread(lambda: self.bot.supabase.table("user_economy")
                                .upsert(linha, on_conflict="user_id,guild_id").execute())
        await self._feito(interaction, f"Sequência diária de {membro.mention}: **{dias}** dias.")

    @group.command(name="ver", description="[Dev] Tudo o que o bot guarda de um membro neste servidor.")
    @app_commands.guild_only()
    @owner_only()
    async def ver(self, interaction: discord.Interaction, membro: discord.Member):
        await interaction.response.defer(ephemeral=True)
        sb, gid, uid = self.bot.supabase, str(interaction.guild_id), str(membro.id)
        nivel = await self.db.get_user_level(gid, uid) or {}
        carteira = await EconomyService(self.bot).get_wallet(uid, gid)
        xp_global = await self.db.get_global_xp(uid)

        def _q():
            return {nome: sb.table(tabela).select("*", count="exact").eq("guild_id", gid).eq(coluna, uid)
                    .limit(1).execute().count or 0 for nome, (tabela, coluna) in _APAGAVEIS.items()}

        contagens = await asyncio.to_thread(_q)
        linhas = [f"**Nível** {nivel.get('level', 0)} · **XP** {nivel.get('exp', 0)} · **XP global** {xp_global}",
                  f"**Carteira** {carteira.get('balance') or 0} · **Banco** {carteira.get('bank') or 0}",
                  " · ".join(f"**{nome}** {n}" for nome, n in contagens.items())]
        await interaction.followup.send(f"{membro.mention}\n" + "\n".join(linhas), ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())

    @group.command(name="zerar", description="[Dev] Apaga dados de um membro neste servidor. Não dá para desfazer.")
    @app_commands.describe(o_que="O que apagar", confirmar="Marque True para apagar de verdade")
    @app_commands.choices(o_que=[app_commands.Choice(name=n, value=v) for n, v in (
        ("XP e nível", "xp"), ("Moedas", "moedas"), ("Reputação", "reputacao"), ("Inventário", "inventario"),
        ("Conquistas", "conquistas"), ("Infrações", "infracoes"), ("Missões", "missoes"),
        ("Mini-games", "minigames"), ("TUDO", "tudo"))])
    @app_commands.guild_only()
    @owner_only()
    async def zerar(self, interaction: discord.Interaction, membro: discord.Member,
                    o_que: app_commands.Choice[str], confirmar: bool):
        if not confirmar:
            return await interaction.response.send_message("Nada foi apagado (confirmar = False).", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        gid, uid, tipo = str(interaction.guild_id), str(membro.id), o_que.value
        if tipo in ("xp", "tudo"):
            await self.db.upsert_user_level(gid, uid, {"exp": 0, "level": 0, "weekly_exp": 0, "season_base": 0})
        if tipo in ("moedas", "tudo"):
            economia = EconomyService(self.bot)
            if await economia.add_balance(uid, gid, -await economia.get_balance(uid, gid), tipo="admin") is None:
                raise RuntimeError("o banco recusou zerar o saldo")
            await asyncio.to_thread(lambda: self.bot.supabase.table("user_economy").update({"bank": 0})
                                    .eq("guild_id", gid).eq("user_id", uid).execute())

        def _q():
            for nome, (tabela, coluna) in _APAGAVEIS.items():
                if tipo in (nome, "tudo"):
                    self.bot.supabase.table(tabela).delete().eq("guild_id", gid).eq(coluna, uid).execute()

        await asyncio.to_thread(_q)
        await self._feito(interaction, f"Apagado de {membro.mention}: **{o_que.name}**.")

    @group.command(name="desligar", description="[Dev] Desliga ou religa um comando ou a armadilha.")
    @app_commands.describe(recurso="Ex.: roubar, banco, armadilha (vazio = ver o que está desligado)",
                           religar="True para ligar de novo", todos="Vale para todos os servidores")
    @app_commands.guild_only()
    @owner_only()
    async def desligar(self, interaction: discord.Interaction, recurso: str | None = None,
                       religar: bool = False, todos: bool = False):
        await interaction.response.defer(ephemeral=True)
        gid = GLOBAL if todos else str(interaction.guild_id)
        fora = set((await self.db.get_guild_settings(gid, use_cache=False)).get("dev_off") or [])
        onde = "em todos os servidores" if todos else "neste servidor"
        if not recurso:
            return await interaction.followup.send(
                f"Desligado {onde}: {', '.join(sorted(fora)) or 'nada'}.", ephemeral=True)
        recurso = " ".join(recurso.lower().lstrip("/").split())
        validos = {"armadilha", "diversao"}
        for c in self.bot.tree.walk_commands():
            validos |= {c.qualified_name, c.qualified_name.split()[0]}
        if recurso not in fora and (recurso not in validos or recurso.split()[0] == "dev"):
            return await interaction.followup.send(f"Não conheço `{recurso[:50]}`.", ephemeral=True)
        fora = fora - {recurso} if religar else fora | {recurso}
        await self.db.upsert_guild_settings(gid, {"dev_off": sorted(fora)})
        await self._feito(interaction, f"`{recurso}` {'religado' if religar else 'desligado'} {onde}.")

    @group.command(name="simular", description="[Dev] Testa boas-vindas e automações sem precisar do evento real.")
    @app_commands.describe(membro="Quem simula o evento (vazio = você)")
    @app_commands.choices(evento=[app_commands.Choice(name=n, value=v) for n, v in (
        ("Entrada no servidor", "entrou"), ("Saída do servidor", "saida"), ("Boost", "boost"),
        ("Subir de nível (10)", "nivel"), ("Entrar em call", "voz"))])
    @app_commands.guild_only()
    @owner_only()
    async def simular(self, interaction: discord.Interaction, evento: app_commands.Choice[str],
                      membro: discord.Member | None = None):
        alvo, tipo = membro or interaction.user, evento.value
        await interaction.response.defer(ephemeral=True)
        # chama só os módulos testados: um evento falso acordaria anti-raid, logs e contadores
        boas_vindas = self.bot.get_cog("BoasVindasCog")
        if tipo == "entrou" and boas_vindas:
            await boas_vindas.on_member_join(alvo)
        elif tipo == "saida" and boas_vindas:
            await boas_vindas.on_member_remove(alvo)
        automacoes = self.bot.get_cog("AutomacoesCog")
        if tipo != "saida" and automacoes:
            await automacoes._rodar(tipo, alvo, canal=interaction.channel, nivel=10 if tipo == "nivel" else 0)
        await interaction.followup.send(
            f"Simulei **{evento.name}** para {alvo.mention}. Ações ligadas rodaram de verdade "
            "(mensagem, cargo, moedas, XP).", ephemeral=True)

    @group.command(name="liberar", description="[Dev] Zera a espera do /rep, do /roubar e das automações de um membro aqui.")
    @app_commands.guild_only()
    @owner_only()
    async def liberar(self, interaction: discord.Interaction, membro: discord.Member):
        await interaction.response.defer(ephemeral=True)
        gid, uid = str(interaction.guild_id), str(membro.id)
        ontem = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()

        def _q():
            # a reputação recebida fica; só a espera de quem deu é adiantada
            self.bot.supabase.table("reputacao").update({"criado_em": ontem}) \
                .eq("guild_id", gid).eq("de", uid).gt("criado_em", ontem).execute()
            self.bot.supabase.table("automacao_uso").delete().eq("guild_id", gid).eq("user_id", uid).execute()
            self.bot.supabase.table("user_economy").update({"last_rob": None, "robbed_at": None}) \
                .eq("guild_id", gid).eq("user_id", uid).execute()

        await asyncio.to_thread(_q)
        if automacoes := self.bot.get_cog("AutomacoesCog"):
            automacoes._recentes.clear()
            automacoes._curtas.clear()
        await interaction.followup.send(f"Esperas de {membro.mention} zeradas neste servidor.", ephemeral=True)

    @group.command(name="comunicado", description="[Dev] Envia um comunicado oficial aos donos de servidores.")
    @app_commands.describe(servidor_id="Só este servidor (vazio = todos)")
    @owner_only()
    async def comunicado(self, interaction: discord.Interaction, servidor_id: str | None = None):
        if servidor_id:
            guild = self.bot.get_guild(int(servidor_id)) if servidor_id.strip().isdigit() else None
            guilds = [guild] if guild else []
        else:
            guilds = list(self.bot.guilds)
        if not guilds:
            return await interaction.response.send_message("Não achei esse servidor.", ephemeral=True)
        await interaction.response.send_modal(AvisoDonosModal(guilds))

    @group.command(name="status", description="[Dev] Latência, memória e módulos do bot.")
    @owner_only()
    async def status(self, interaction: discord.Interaction):
        memoria = f"{psutil.Process().memory_info().rss / 1048576:.0f} MB"
        await interaction.response.send_message(
            f"**Latência:** {self.bot.latency * 1000:.0f} ms\n**Memória:** {memoria}\n"
            f"**Servidores:** {len(self.bot.guilds)}\n**Módulos:** {len(self.bot.extensions)}\n"
            f"**Ligado:** {discord.utils.format_dt(datetime.fromtimestamp(psutil.Process().create_time(), timezone.utc), 'R')}",
            ephemeral=True)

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