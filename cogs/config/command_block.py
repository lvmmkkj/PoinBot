"""Travas de comandos: por canal e por cargo, cada um em blacklist ou whitelist.

A regra de decisão fica em shared/travas.py (a mesma usada pelo painel web).
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple, Union

import discord
from discord import app_commands, ui
from discord.app_commands import locale_str
from discord.ext import commands

from shared.travas import (
    CMD_GROUP_NAME, RESERVED_COMMANDS, COMANDOS_DIVERSAO, NOMES_ANTIGOS,  # noqa: F401
    avaliar, normalizar_cmds, regras_cargos, poinmod_role_id,
)
from utils.checks import is_admin_or_poinmod, is_poinmod
from utils import embeds, components as comp

logger = logging.getLogger(__name__)

# Variável module-level preserva o check original da tree entre reloads
_ORIGINAL_TREE_CHECK = None

CanalTrava = Union[discord.TextChannel, discord.VoiceChannel, discord.StageChannel, discord.ForumChannel]
TIPOS_CANAL = [
    discord.ChannelType.text, discord.ChannelType.news, discord.ChannelType.voice,
    discord.ChannelType.stage_voice, discord.ChannelType.forum,
]


# ═══════════════════════════════════════════════════════════
# Alvo genérico (canal ou cargo)
# ═══════════════════════════════════════════════════════════
class Alvo:
    """Um canal ou um cargo que recebe travas."""

    def __init__(self, obj: Union[discord.abc.GuildChannel, discord.Role]) -> None:
        self.obj = obj
        self.tipo = "cargo" if isinstance(obj, discord.Role) else "canal"
        self.id = str(obj.id)
        self.guild: discord.Guild = obj.guild

    @property
    def mention(self) -> str:
        if self.tipo == "cargo" and self.obj.is_default():
            return "@everyone"
        return self.obj.mention

    @property
    def nome(self) -> str:
        return f"@{self.obj.name}" if self.tipo == "cargo" else f"#{self.obj.name}"

    def estado(self, settings: dict) -> Tuple[str, List[str]]:
        if self.tipo == "cargo":
            r = regras_cargos(settings).get(self.id)
            return (r["mode"], list(r["commands"])) if r else ("blacklist", [])
        wl = settings.get("whitelisted_channels") or {}
        if self.id in wl:
            return "whitelist", list(wl.get(self.id) or [])
        return "blacklist", list((settings.get("blocked_commands") or {}).get(self.id) or [])

    def payload(self, settings: dict, mode: str, lista: List[str]) -> dict:
        lista = sorted(set(lista))
        if mode == "whitelist":
            lista = [c for c in lista if c != "*"]
        if self.tipo == "cargo":
            regras = regras_cargos(settings)
            if lista or mode == "whitelist":
                regras[self.id] = {"mode": mode, "commands": lista}
            else:
                regras.pop(self.id, None)
            return {"role_command_rules": regras}
        blocked = dict(settings.get("blocked_commands") or {})
        wl = dict(settings.get("whitelisted_channels") or {})
        if mode == "whitelist":
            blocked.pop(self.id, None)
            wl[self.id] = lista
        else:
            wl.pop(self.id, None)
            if lista:
                blocked[self.id] = lista
            else:
                blocked.pop(self.id, None)
        return {"blocked_commands": blocked, "whitelisted_channels": wl}

    def payload_limpar(self, settings: dict) -> dict:
        if self.tipo == "cargo":
            regras = regras_cargos(settings)
            regras.pop(self.id, None)
            return {"role_command_rules": regras}
        blocked = dict(settings.get("blocked_commands") or {})
        wl = dict(settings.get("whitelisted_channels") or {})
        blocked.pop(self.id, None)
        wl.pop(self.id, None)
        return {"blocked_commands": blocked, "whitelisted_channels": wl}

    def configurado(self, settings: dict) -> bool:
        if self.tipo == "cargo":
            return self.id in regras_cargos(settings)
        return self.id in (settings.get("blocked_commands") or {}) or \
            self.id in (settings.get("whitelisted_channels") or {})


def _eh_admin(member) -> bool:
    return isinstance(member, discord.Member) and (
        member.guild_permissions.administrator or member.id == member.guild.owner_id
    )


def _erro_cargo(member, role: discord.Role) -> Optional[str]:
    """PoinMod (não-admin) só mexe em cargos abaixo do seu e sem poderes de admin."""
    if _eh_admin(member) or role.is_default():
        return None
    if role.permissions.administrator:
        return "Só administradores podem criar travas para cargos com permissão de **Administrador**."
    if role >= member.top_role:
        return "Você só pode criar travas para cargos **abaixo** do seu."
    return None


def _desc_lista(mode: str, lista: List[str], tipo: str) -> str:
    if mode == "whitelist" and not lista:
        return "⚠️ Whitelist vazia — **nenhum** comando liberado" + (" para este cargo." if tipo == "cargo" else " neste canal.")
    if "*" in lista:
        return "🚫 **Todos os comandos bloqueados** (`*`)."
    if not lista:
        return "Nenhuma trava."
    chips = " ".join(f"`/{c}`" for c in lista[:20])
    return chips + (f" _+{len(lista) - 20}_" if len(lista) > 20 else "")


# ═══════════════════════════════════════════════════════════
# Modal de adicionar
# ═══════════════════════════════════════════════════════════
class AddComandoModal(ui.Modal):
    def __init__(self, *, cog: "CommandBlockCog", alvo: Alvo, mode: str) -> None:
        super().__init__(title="🚫 Bloquear Comandos" if mode == "blacklist" else "✅ Permitir Comandos")
        self.cog, self.alvo, self.mode = cog, alvo, mode
        self.campo = ui.TextInput(
            label=("Comandos a bloquear" if mode == "blacklist" else "Comandos a permitir") + " (vírgula)",
            placeholder="ex: banir, perfil ver, diversao" + (", *" if mode == "blacklist" else ""),
            style=discord.TextStyle.paragraph, max_length=1000, required=True,
        )
        self.add_item(self.campo)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        gid = str(self.alvo.guild.id)
        settings = await self.cog.db.get_guild_settings(gid, use_cache=False)
        mode, atual = self.alvo.estado(settings)
        novos, invalidos = normalizar_cmds(
            self.campo.value.split(","), permitir_asterisco=mode == "blacklist",
        )
        adicionados = [c for c in novos if c not in atual]
        if not adicionados:
            msg = "Nenhum comando novo foi adicionado."
            if invalidos:
                msg += f"\n❌ Inválidos/reservados: {', '.join(f'`{c}`' for c in invalidos)}"
            return await interaction.response.send_message(embed=embeds.warn(msg, title="Nada a fazer"), ephemeral=True)

        await self.cog.db.upsert_guild_settings(gid, self.alvo.payload(settings, mode, atual + adicionados))
        verbo = "bloqueado(s)" if mode == "blacklist" else "permitido(s)"
        res = f"✅ **{len(adicionados)}** comando(s) {verbo} para {self.alvo.mention}."
        if invalidos:
            res += f"\n❌ Ignorados: {', '.join(f'`{c}`' for c in invalidos)}"
        await interaction.response.send_message(embed=embeds.success(res), ephemeral=True)

        view = PainelAlvo(self.cog, interaction.user.id, self.alvo)
        try:
            if interaction.message:
                await interaction.message.edit(embed=await view.preparar(), view=view)
        except discord.HTTPException:
            pass


# ═══════════════════════════════════════════════════════════
# Confirmações
# ═══════════════════════════════════════════════════════════
class _Confirmacao(ui.View):
    def __init__(self, author_id: int) -> None:
        super().__init__(timeout=60)
        self.author_id = author_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.author_id

    @ui.button(label="Cancelar", emoji="✖️", style=discord.ButtonStyle.secondary, row=1)
    async def cancel(self, interaction: discord.Interaction, _: ui.Button) -> None:
        await interaction.response.edit_message(embed=embeds.info("Ação cancelada."), view=None)


class ConfirmModeChangeView(_Confirmacao):
    def __init__(self, cog: "CommandBlockCog", author_id: int, alvo: Alvo, novo_mode: str) -> None:
        super().__init__(author_id)
        self.cog, self.alvo, self.novo_mode = cog, alvo, novo_mode

    @ui.button(label="Sim, alterar modo", emoji="✅", style=discord.ButtonStyle.success, row=0)
    async def confirm(self, interaction: discord.Interaction, _: ui.Button) -> None:
        gid = str(self.alvo.guild.id)
        settings = await self.cog.db.get_guild_settings(gid, use_cache=False)
        _, lista = self.alvo.estado(settings)
        await self.cog.db.upsert_guild_settings(gid, self.alvo.payload(settings, self.novo_mode, lista))
        msg = f"{self.alvo.mention} agora está em **{self.novo_mode.title()}**."
        if self.novo_mode == "whitelist" and "*" in lista:
            msg += "\n⚠️ O `*` foi removido (não existe em whitelist)."
        await interaction.response.edit_message(embed=embeds.success(msg), view=None)


class ConfirmLimpar(_Confirmacao):
    def __init__(self, cog: "CommandBlockCog", author_id: int, alvo: Alvo) -> None:
        super().__init__(author_id)
        self.cog, self.alvo = cog, alvo

    @ui.button(label="Confirmar", emoji="✅", style=discord.ButtonStyle.danger, row=0)
    async def confirm(self, interaction: discord.Interaction, _: ui.Button) -> None:
        gid = str(self.alvo.guild.id)
        settings = await self.cog.db.get_guild_settings(gid, use_cache=False)
        await self.cog.db.upsert_guild_settings(gid, self.alvo.payload_limpar(settings))
        await interaction.response.edit_message(
            embed=embeds.success(f"Todas as travas removidas de {self.alvo.mention}."), view=None,
        )


def _confirmar_modo_embed(alvo: Alvo, novo: str, qtd: int) -> discord.Embed:
    return embeds.warn(
        f"Trocar {alvo.mention} para **{novo.title()}**?\n\n"
        f"A lista atual (`{qtd}` cmds) será reinterpretada no novo modo.",
        title="🔀 Confirmar Mudança",
    )


# ═══════════════════════════════════════════════════════════
# Painéis
# ═══════════════════════════════════════════════════════════
class _PainelBase(ui.View):
    def __init__(self, cog: "CommandBlockCog", author_id: int) -> None:
        super().__init__(timeout=300)
        self.cog, self.author_id = cog, author_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(embed=embeds.error("Este painel não pertence a você."), ephemeral=True)
            return False
        return True


class PainelPrincipal(_PainelBase):
    def __init__(self, cog: "CommandBlockCog", author_id: int, guild: discord.Guild) -> None:
        super().__init__(cog, author_id)
        self.guild = guild

    @ui.select(cls=ui.ChannelSelect, channel_types=TIPOS_CANAL, placeholder="📢 Configurar um canal...", row=0)
    async def sel_canal(self, interaction: discord.Interaction, select: ui.ChannelSelect) -> None:
        canal = self.guild.get_channel(select.values[0].id)
        if canal is None:
            return await interaction.response.send_message(embed=embeds.error("Canal não encontrado."), ephemeral=True)
        view = PainelAlvo(self.cog, self.author_id, Alvo(canal))
        await interaction.response.edit_message(embed=await view.preparar(), view=view)

    @ui.select(cls=ui.RoleSelect, placeholder="🎭 Configurar um cargo...", row=1)
    async def sel_cargo(self, interaction: discord.Interaction, select: ui.RoleSelect) -> None:
        role = self.guild.get_role(select.values[0].id)
        if role is None:
            return await interaction.response.send_message(embed=embeds.error("Cargo não encontrado."), ephemeral=True)
        if (erro := _erro_cargo(interaction.user, role)):
            return await interaction.response.send_message(embed=embeds.error(erro), ephemeral=True)
        view = PainelAlvo(self.cog, self.author_id, Alvo(role))
        await interaction.response.edit_message(embed=await view.preparar(), view=view)

    @ui.button(label="Bypass de Admins", emoji="🔓", style=discord.ButtonStyle.secondary, row=2)
    async def toggle_admins(self, interaction: discord.Interaction, _: ui.Button) -> None:
        if not _eh_admin(interaction.user):
            return await interaction.response.send_message(
                embed=embeds.error("Só administradores podem mudar o bypass de admins/PoinMod."), ephemeral=True,
            )
        gid = str(self.guild.id)
        settings = await self.cog.db.get_guild_settings(gid, use_cache=False)
        novo = not settings.get("cmd_block_ignore_admins", True)
        await self.cog.db.upsert_guild_settings(gid, {"cmd_block_ignore_admins": novo})
        await interaction.response.edit_message(embed=await self.build_embed(), view=self)
        state = "ignoram as travas" if novo else "estão sujeitos às travas"
        await interaction.followup.send(embed=embeds.success(f"Administradores e PoinMods agora **{state}**."), ephemeral=True)

    @ui.button(label="Atualizar", emoji="🔄", style=discord.ButtonStyle.primary, row=2)
    async def atualizar(self, interaction: discord.Interaction, _: ui.Button) -> None:
        await interaction.response.edit_message(embed=await self.build_embed(), view=self)

    async def build_embed(self) -> discord.Embed:
        settings = await self.cog._limpar_fantasmas(self.guild)
        blocked = settings.get("blocked_commands") or {}
        wl = settings.get("whitelisted_channels") or {}
        regras = regras_cargos(settings)
        ignore = settings.get("cmd_block_ignore_admins", True)

        emb = embeds.base(
            "🚫 Central de Travas",
            "Bloqueie ou libere comandos por **canal** e por **cargo**.\n"
            "-# Cargo com whitelist libera os comandos listados até em canais travados.",
            color=embeds.PRIMARY,
        )
        emb.add_field(
            name="📊 Resumo",
            value=f"• Canais: **{len(blocked) + len(wl)}**\n• Cargos: **{len(regras)}**",
            inline=True,
        )
        emb.add_field(
            name="🛡️ Admins / PoinMod",
            value="`Ignoram as travas`" if ignore else "`Sujeitos às travas`",
            inline=True,
        )

        linhas = []
        for cid, lista in list(blocked.items())[:5]:
            linhas.append(f"• <#{cid}> — Blacklist" + (" total (`*`)" if "*" in lista else f" (`{len(lista)}`)"))
        for cid, lista in list(wl.items())[:5]:
            linhas.append(f"• <#{cid}> — Whitelist (`{len(lista)}`)")
        emb.add_field(name="📢 Canais", value="\n".join(linhas) or "Nenhum.", inline=False)

        linhas = []
        for rid, r in list(regras.items())[:8]:
            role = self.guild.get_role(int(rid))
            nome = "@everyone" if role and role.is_default() else (role.mention if role else f"`{rid}`")
            extra = " total (`*`)" if "*" in r["commands"] else f" (`{len(r['commands'])}`)"
            linhas.append(f"• {nome} — {r['mode'].title()}{extra}")
        emb.add_field(name="🎭 Cargos", value="\n".join(linhas) or "Nenhum.", inline=False)
        emb.set_footer(text="PoinBot · Travas", icon_url=self.guild.icon.url if self.guild.icon else None)
        return emb


class PainelAlvo(_PainelBase):
    """Painel de um canal ou cargo."""

    def __init__(self, cog: "CommandBlockCog", author_id: int, alvo: Alvo) -> None:
        super().__init__(cog, author_id)
        self.alvo = alvo
        self.mode = "blacklist"
        self.lista: List[str] = []

    async def preparar(self) -> discord.Embed:
        settings = await self.cog.db.get_guild_settings(str(self.alvo.guild.id))
        self.mode, self.lista = self.alvo.estado(settings)
        if self.lista:
            sel = ui.Select(
                placeholder="Selecione comandos para remover...",
                options=[discord.SelectOption(label=f"/{c}"[:100], value=c, emoji="🚫" if c == "*" else "▪️")
                         for c in self.lista[:25]],
                min_values=1, max_values=min(len(self.lista), 25), row=1,
            )
            sel.callback = self._remover
            self.add_item(sel)
        return self.build_embed()

    def build_embed(self) -> discord.Embed:
        white = self.mode == "whitelist"
        tipo = self.alvo.tipo
        emb = embeds.base(
            f"{'🎭 Cargo' if tipo == 'cargo' else '📢 Canal'}: {self.alvo.nome}",
            f"Travas de {self.alvo.mention}.",
            color=embeds.SUCCESS if white else (embeds.ERROR if self.lista else embeds.NEUTRAL),
        )
        if tipo == "cargo":
            modo_txt = ("✅ Whitelist — o cargo só usa os listados (e eles passam por cima das travas de canal)"
                        if white else "🚫 Blacklist — o cargo não pode usar os listados")
        else:
            modo_txt = "✅ Whitelist — só os listados funcionam aqui" if white else "🚫 Blacklist — os listados não funcionam aqui"
        emb.add_field(name="Modo", value=modo_txt, inline=False)
        titulo = ("Permitidos" if white else "Bloqueados") + f" ({len(self.lista)})"
        emb.add_field(name=titulo, value=_desc_lista(self.mode, self.lista, tipo), inline=False)
        emb.set_footer(text="Dica: use 'diversao' para todos os comandos de diversão, ou o nome do grupo (ex: 'xp').")
        return emb

    async def _remover(self, interaction: discord.Interaction) -> None:
        remover = set(interaction.data.get("values", []))
        gid = str(self.alvo.guild.id)
        settings = await self.cog.db.get_guild_settings(gid, use_cache=False)
        mode, atual = self.alvo.estado(settings)
        await self.cog.db.upsert_guild_settings(gid, self.alvo.payload(settings, mode, [c for c in atual if c not in remover]))
        view = PainelAlvo(self.cog, self.author_id, self.alvo)
        await interaction.response.edit_message(embed=await view.preparar(), view=view)
        await interaction.followup.send(embed=embeds.success(f"**{len(remover)}** comando(s) removido(s)."), ephemeral=True)

    @ui.button(label="Adicionar", emoji="➕", style=discord.ButtonStyle.danger, row=0)
    async def btn_add(self, interaction: discord.Interaction, _: ui.Button) -> None:
        await interaction.response.send_modal(AddComandoModal(cog=self.cog, alvo=self.alvo, mode=self.mode))

    @ui.button(label="Alternar Modo", emoji="🔀", style=discord.ButtonStyle.primary, row=0)
    async def btn_toggle_mode(self, interaction: discord.Interaction, _: ui.Button) -> None:
        novo = "whitelist" if self.mode == "blacklist" else "blacklist"
        await interaction.response.send_message(
            embed=_confirmar_modo_embed(self.alvo, novo, len(self.lista)),
            view=ConfirmModeChangeView(self.cog, self.author_id, self.alvo, novo), ephemeral=True,
        )

    @ui.button(label="Limpar Tudo", emoji="🧹", style=discord.ButtonStyle.secondary, row=0)
    async def btn_clear(self, interaction: discord.Interaction, _: ui.Button) -> None:
        await interaction.response.send_message(
            embed=embeds.warn(f"Remover **todas** as travas de {self.alvo.mention}?"),
            view=ConfirmLimpar(self.cog, self.author_id, self.alvo), ephemeral=True,
        )

    @ui.button(label="Voltar", emoji="◀️", style=discord.ButtonStyle.secondary, row=0)
    async def btn_back(self, interaction: discord.Interaction, _: ui.Button) -> None:
        view = PainelPrincipal(self.cog, self.author_id, self.alvo.guild)
        await interaction.response.edit_message(embed=await view.build_embed(), view=view)


# ═══════════════════════════════════════════════════════════
# Cog principal
# ═══════════════════════════════════════════════════════════
_MODO_CHOICES = [
    app_commands.Choice(name="🚫 Blacklist (bloqueia os listados)", value="blacklist"),
    app_commands.Choice(name="✅ Whitelist (só os listados)", value="whitelist"),
]


class CommandBlockCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db
        self._nomes_cache: Optional[List[str]] = None

    async def cog_load(self) -> None:
        global _ORIGINAL_TREE_CHECK
        if _ORIGINAL_TREE_CHECK is None:
            _ORIGINAL_TREE_CHECK = self.bot.tree.interaction_check
        original = _ORIGINAL_TREE_CHECK
        cog = self

        async def _check(interaction: discord.Interaction) -> bool:
            if original is not None:
                try:
                    if not await original(interaction):
                        return False
                except Exception as e:
                    logger.error(f"[travas] Verificação original da Tree falhou: {e}")
            return await cog._global_check(interaction)

        self.bot.tree.interaction_check = _check

    async def cog_unload(self) -> None:
        global _ORIGINAL_TREE_CHECK
        self.bot.tree.interaction_check = _ORIGINAL_TREE_CHECK
        _ORIGINAL_TREE_CHECK = None

    # ─── limpeza automática ───
    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        await self._remover_alvo(channel.guild.id, Alvo(channel))

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        await self._remover_alvo(role.guild.id, Alvo(role))

    async def _remover_alvo(self, guild_id: int, alvo: Alvo) -> None:
        gid = str(guild_id)
        try:
            settings = await self.db.get_guild_settings(gid, use_cache=False)
            if alvo.configurado(settings):
                await self.db.upsert_guild_settings(gid, alvo.payload_limpar(settings))
                logger.info(f"[travas] Auto-cleanup {alvo.tipo} {alvo.id} em {gid}.")
        except Exception as e:
            logger.error(f"[travas] Erro no auto-cleanup {alvo.tipo} {alvo.id}: {e}")

    async def _limpar_fantasmas(self, guild: discord.Guild) -> dict:
        """Remove travas de canais/cargos apagados. Retorna as settings atualizadas."""
        settings = dict(await self.db.get_guild_settings(str(guild.id), use_cache=False))
        blocked = {k: v for k, v in (settings.get("blocked_commands") or {}).items() if guild.get_channel(int(k))}
        wl = {k: v for k, v in (settings.get("whitelisted_channels") or {}).items() if guild.get_channel(int(k))}
        regras_raw = regras_cargos(settings)
        regras = {k: v for k, v in regras_raw.items() if guild.get_role(int(k))}
        if (len(blocked) != len(settings.get("blocked_commands") or {})
                or len(wl) != len(settings.get("whitelisted_channels") or {})
                or len(regras) != len(regras_raw)):
            payload = {"blocked_commands": blocked, "whitelisted_channels": wl, "role_command_rules": regras}
            await self.db.upsert_guild_settings(str(guild.id), payload)
            settings.update(payload)
        return settings

    # ─── check global ───
    async def _global_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None or interaction.type != discord.InteractionType.application_command:
            return True
        cmd = interaction.command
        if not isinstance(cmd, (app_commands.Command, app_commands.Group)):
            return True
        qualified = cmd.qualified_name
        root = cmd.root_parent.name if getattr(cmd, "root_parent", None) else qualified.split()[0]
        if root in RESERVED_COMMANDS:
            return True

        try:
            settings = await self.db.get_guild_settings(str(interaction.guild.id))
        except Exception as e:
            logger.error(f"[travas] Erro ao buscar settings: {e}")
            return True

        member = interaction.user
        role_ids = [str(r.id) for r in getattr(member, "roles", [])]
        is_staff = _eh_admin(member) or is_poinmod(member, poinmod_role_id(settings))

        canais = [str(interaction.channel_id)]
        parent_id = getattr(interaction.channel, "parent_id", None)
        if parent_id:
            canais.append(str(parent_id))

        bloqueio = avaliar(
            settings, qualified=qualified, root=root,
            channel_ids=canais, role_ids=role_ids, is_staff=is_staff,
        )
        if bloqueio is None:
            return True
        return await self._rejeitar(interaction, bloqueio)

    async def _rejeitar(self, interaction: discord.Interaction, b: dict) -> bool:
        cmd = b.get("comando")
        motivo = b["motivo"]
        if motivo == "cargo_whitelist":
            emb = embeds.error(f"Seu cargo só pode usar comandos liberados, e `/{cmd}` não está entre eles.",
                               title="🎭 Comando Não Liberado")
        elif motivo == "cargo":
            txt = "Seu cargo não pode usar comandos neste servidor." if b.get("tudo") else \
                f"Seu cargo não pode usar o comando `/{cmd}`."
            emb = embeds.error(txt, title="🎭 Comando Bloqueado")
        elif motivo == "canal_whitelist":
            emb = embeds.error(f"Este canal só aceita comandos liberados, e `/{cmd}` não está entre eles.",
                               title="✅ Comando Não Permitido")
        elif b.get("tudo"):
            emb = embeds.error("A execução de comandos está desativada neste canal.", title="🚫 Canal Bloqueado")
        else:
            emb = embeds.error(f"O comando `/{cmd}` está bloqueado neste canal.", title="🚫 Comando Bloqueado")
        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=emb, ephemeral=True)
            else:
                await interaction.response.send_message(embed=emb, ephemeral=True)
        except discord.HTTPException:
            pass
        return False

    # ─── helpers dos comandos ───
    def _nomes_comandos(self) -> List[str]:
        if self._nomes_cache is None:
            nomes = {"diversao", "*"}
            for c in self.bot.tree.walk_commands():
                if c.root_parent is None and c.name in RESERVED_COMMANDS:
                    continue
                if c.qualified_name.split()[0] in RESERVED_COMMANDS:
                    continue
                nomes.add(c.qualified_name)
            self._nomes_cache = sorted(nomes)
        return self._nomes_cache

    async def _auto_comando(self, interaction: discord.Interaction, atual: str) -> List[app_commands.Choice[str]]:
        partes = atual.split(",")
        prefixo = ",".join(p.strip() for p in partes[:-1])
        ultimo = partes[-1].strip().lower().lstrip("/")
        out = []
        for n in self._nomes_comandos():
            if ultimo in n:
                valor = f"{prefixo}, {n}" if prefixo else n
                out.append(app_commands.Choice(name=valor[:100], value=valor[:100]))
            if len(out) >= 25:
                break
        return out

    async def _adicionar(self, interaction: discord.Interaction, alvo: Alvo, comando: str) -> None:
        gid = str(alvo.guild.id)
        settings = await self.db.get_guild_settings(gid, use_cache=False)
        mode, atual = alvo.estado(settings)
        novos, invalidos = normalizar_cmds(comando.split(","), permitir_asterisco=mode == "blacklist")
        adicionados = [c for c in novos if c not in atual]
        if not adicionados:
            msg = "Nada novo para adicionar."
            if invalidos:
                msg += f"\n❌ Inválidos/reservados: {', '.join(f'`{c}`' for c in invalidos)}"
            return await interaction.response.send_message(embed=embeds.error(msg), ephemeral=True)
        await self.db.upsert_guild_settings(gid, alvo.payload(settings, mode, atual + adicionados))
        verbo = "bloqueado(s)" if mode == "blacklist" else "permitido(s)"
        chips = ", ".join(f"`/{c}`" for c in adicionados)
        msg = f"{chips} {verbo} para {alvo.mention} (modo **{mode}**)."
        if invalidos:
            msg += f"\n❌ Ignorados: {', '.join(f'`{c}`' for c in invalidos)}"
        await interaction.response.send_message(embed=embeds.success(msg), ephemeral=True)

    async def _remover(self, interaction: discord.Interaction, alvo: Alvo, comando: str) -> None:
        gid = str(alvo.guild.id)
        settings = await self.db.get_guild_settings(gid, use_cache=False)
        mode, atual = alvo.estado(settings)
        alvos = {" ".join(c.strip().lower().lstrip("/").split()) for c in comando.split(",")}
        removidos = [c for c in atual if c in alvos]
        if not removidos:
            return await interaction.response.send_message(
                embed=embeds.error(f"Nenhum desses comandos está na lista de {alvo.mention}."), ephemeral=True,
            )
        await self.db.upsert_guild_settings(gid, alvo.payload(settings, mode, [c for c in atual if c not in alvos]))
        await interaction.response.send_message(
            embed=embeds.success(f"{', '.join(f'`/{c}`' for c in removidos)} removido(s) de {alvo.mention}."),
            ephemeral=True,
        )

    async def _modo(self, interaction: discord.Interaction, alvo: Alvo, modo: app_commands.Choice[str]) -> None:
        settings = await self.db.get_guild_settings(str(alvo.guild.id), use_cache=False)
        atual, lista = alvo.estado(settings)
        if atual == modo.value and alvo.configurado(settings):
            return await interaction.response.send_message(embed=embeds.info(f"{alvo.mention} já está em **{modo.value}**."), ephemeral=True)
        await interaction.response.send_message(
            embed=_confirmar_modo_embed(alvo, modo.value, len(lista)),
            view=ConfirmModeChangeView(self, interaction.user.id, alvo, modo.value), ephemeral=True,
        )

    async def _limpar(self, interaction: discord.Interaction, alvo: Alvo) -> None:
        gid = str(alvo.guild.id)
        settings = await self.db.get_guild_settings(gid, use_cache=False)
        if not alvo.configurado(settings):
            return await interaction.response.send_message(embed=embeds.error(f"{alvo.mention} não tem travas."), ephemeral=True)
        await self.db.upsert_guild_settings(gid, alvo.payload_limpar(settings))
        await interaction.response.send_message(embed=embeds.success(f"Travas removidas de {alvo.mention}."), ephemeral=True)

    async def _checar_cargo(self, interaction: discord.Interaction, cargo: discord.Role) -> bool:
        if (erro := _erro_cargo(interaction.user, cargo)):
            await interaction.response.send_message(embed=embeds.error(erro), ephemeral=True)
            return False
        return True

    # ═══ /travas ═══
    group = app_commands.Group(
        name=CMD_GROUP_NAME,
        description=locale_str("Bloqueio de comandos por canal e por cargo", en="Command locks per channel and role"),
        guild_only=True,
    )
    cargo_group = app_commands.Group(
        name="cargo", parent=group,
        description=locale_str("Travas por cargo", en="Per-role locks"),
    )

    @group.command(name="painel", description=locale_str("[Admin] Abre o painel visual.", en="[Admin] Opens the visual panel."))
    @app_commands.check(is_admin_or_poinmod)
    async def painel(self, interaction: discord.Interaction) -> None:
        view = PainelPrincipal(self, interaction.user.id, interaction.guild)
        await interaction.response.send_message(embed=await view.build_embed(), view=view, ephemeral=True)

    @group.command(name="adicionar", description=locale_str("[Admin] Adiciona comandos à lista do canal.", en="[Admin] Adds commands to the channel's list."))
    @app_commands.describe(
        canal=locale_str("Canal alvo", en="Target channel"),
        comando=locale_str("Comando(s) separados por vírgula, 'diversao' ou *", en="Command(s), comma separated, or *"),
    )
    @app_commands.check(is_admin_or_poinmod)
    async def adicionar(self, interaction: discord.Interaction, canal: CanalTrava, comando: str) -> None:
        await self._adicionar(interaction, Alvo(canal), comando)

    @group.command(name="remover", description=locale_str("[Admin] Remove comandos da lista do canal.", en="[Admin] Removes commands from the channel's list."))
    @app_commands.describe(canal=locale_str("Canal alvo", en="Target channel"), comando=locale_str("Comando(s)", en="Command(s)"))
    @app_commands.check(is_admin_or_poinmod)
    async def remover(self, interaction: discord.Interaction, canal: CanalTrava, comando: str) -> None:
        await self._remover(interaction, Alvo(canal), comando)

    @group.command(name="modo", description=locale_str("[Admin] Alterna blacklist/whitelist num canal.", en="[Admin] Toggles blacklist/whitelist on a channel."))
    @app_commands.describe(canal=locale_str("Canal alvo", en="Target channel"), modo=locale_str("Modo", en="Mode"))
    @app_commands.choices(modo=_MODO_CHOICES)
    @app_commands.check(is_admin_or_poinmod)
    async def modo(self, interaction: discord.Interaction, canal: CanalTrava, modo: app_commands.Choice[str]) -> None:
        await self._modo(interaction, Alvo(canal), modo)

    @group.command(name="limpar", description=locale_str("[Admin] Remove TODAS as travas de um canal.", en="[Admin] Removes ALL locks from a channel."))
    @app_commands.describe(canal=locale_str("Canal a ser limpo", en="Channel to clean"))
    @app_commands.check(is_admin_or_poinmod)
    async def limpar(self, interaction: discord.Interaction, canal: CanalTrava) -> None:
        await self._limpar(interaction, Alvo(canal))

    @cargo_group.command(name="adicionar", description=locale_str("[Admin] Adiciona comandos à lista do cargo.", en="[Admin] Adds commands to the role's list."))
    @app_commands.describe(
        cargo=locale_str("Cargo alvo", en="Target role"),
        comando=locale_str("Comando(s) separados por vírgula, 'diversao' ou *", en="Command(s), comma separated, or *"),
    )
    @app_commands.check(is_admin_or_poinmod)
    async def cargo_adicionar(self, interaction: discord.Interaction, cargo: discord.Role, comando: str) -> None:
        if await self._checar_cargo(interaction, cargo):
            await self._adicionar(interaction, Alvo(cargo), comando)

    @cargo_group.command(name="remover", description=locale_str("[Admin] Remove comandos da lista do cargo.", en="[Admin] Removes commands from the role's list."))
    @app_commands.describe(cargo=locale_str("Cargo alvo", en="Target role"), comando=locale_str("Comando(s)", en="Command(s)"))
    @app_commands.check(is_admin_or_poinmod)
    async def cargo_remover(self, interaction: discord.Interaction, cargo: discord.Role, comando: str) -> None:
        if await self._checar_cargo(interaction, cargo):
            await self._remover(interaction, Alvo(cargo), comando)

    @cargo_group.command(name="modo", description=locale_str("[Admin] Blacklist ou whitelist para um cargo.", en="[Admin] Blacklist or whitelist for a role."))
    @app_commands.describe(cargo=locale_str("Cargo alvo", en="Target role"), modo=locale_str("Modo", en="Mode"))
    @app_commands.choices(modo=_MODO_CHOICES)
    @app_commands.check(is_admin_or_poinmod)
    async def cargo_modo(self, interaction: discord.Interaction, cargo: discord.Role, modo: app_commands.Choice[str]) -> None:
        if await self._checar_cargo(interaction, cargo):
            await self._modo(interaction, Alvo(cargo), modo)

    @cargo_group.command(name="limpar", description=locale_str("[Admin] Remove TODAS as travas de um cargo.", en="[Admin] Removes ALL locks from a role."))
    @app_commands.describe(cargo=locale_str("Cargo alvo", en="Target role"))
    @app_commands.check(is_admin_or_poinmod)
    async def cargo_limpar(self, interaction: discord.Interaction, cargo: discord.Role) -> None:
        if await self._checar_cargo(interaction, cargo):
            await self._limpar(interaction, Alvo(cargo))

    @adicionar.autocomplete("comando")
    @remover.autocomplete("comando")
    @cargo_adicionar.autocomplete("comando")
    @cargo_remover.autocomplete("comando")
    async def _ac(self, interaction: discord.Interaction, atual: str):
        return await self._auto_comando(interaction, atual)

    @group.command(name="listar", description=locale_str("[Admin] Lista as travas.", en="[Admin] Lists locks."))
    @app_commands.check(is_admin_or_poinmod)
    async def listar(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        settings = await self._limpar_fantasmas(guild)
        blocked = settings.get("blocked_commands") or {}
        wl = settings.get("whitelisted_channels") or {}
        regras = regras_cargos(settings)
        if not blocked and not wl and not regras:
            return await interaction.response.send_message(embed=embeds.info("Nenhuma trava configurada."), ephemeral=True)

        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.text("## 📋 Travas do Servidor"))
        bypass = settings.get("cmd_block_ignore_admins", True)
        c.add_item(comp.text(f"-# Admins/PoinMod: {'ignoram as travas' if bypass else 'sujeitos às travas'}"))
        linhas = []
        for cid, lista in sorted(blocked.items()):
            linhas.append(f"**<#{cid}>** — `blacklist`\n> {_desc_lista('blacklist', lista, 'canal')}")
        for cid, lista in sorted(wl.items()):
            linhas.append(f"**<#{cid}>** — `whitelist`\n> {_desc_lista('whitelist', lista, 'canal')}")
        if linhas:
            c.add_item(comp.separator())
            c.add_item(comp.text("### 📢 Canais\n" + "\n".join(linhas)[:3500]))
        linhas = []
        for rid, r in regras.items():
            role = guild.get_role(int(rid))
            nome = "@everyone" if role and role.is_default() else (role.mention if role else f"`{rid}`")
            linhas.append(f"**{nome}** — `{r['mode']}`\n> {_desc_lista(r['mode'], r['commands'], 'cargo')}")
        if linhas:
            c.add_item(comp.separator())
            c.add_item(comp.text("### 🎭 Cargos\n" + "\n".join(linhas)[:3500]))
        view = ui.LayoutView(timeout=None)
        view.add_item(c)
        await interaction.response.send_message(view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @group.command(name="ignorar-admins", description=locale_str("[Admin] Alterna se Admins/PoinMod ignoram as travas.", en="[Admin] Toggles admin bypass."))
    async def ignorar_admins(self, interaction: discord.Interaction) -> None:
        if not _eh_admin(interaction.user):
            return await interaction.response.send_message(
                embed=embeds.error("Só administradores podem mudar isso."), ephemeral=True,
            )
        gid = str(interaction.guild.id)
        settings = await self.db.get_guild_settings(gid, use_cache=False)
        novo = not settings.get("cmd_block_ignore_admins", True)
        await self.db.upsert_guild_settings(gid, {"cmd_block_ignore_admins": novo})
        state = "ignoram as travas" if novo else "estão sujeitos às travas"
        await interaction.response.send_message(embed=embeds.success(f"Administradores e PoinMods agora **{state}**."), ephemeral=True)

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        original = getattr(error, "original", error)

        async def _avisar(emb: discord.Embed):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(embed=emb, ephemeral=True)
                else:
                    await interaction.response.send_message(embed=emb, ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            return await _avisar(embeds.error(str(original) or "Você não tem permissão para usar este comando."))
        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(embeds.warn(f"Comando em cooldown. Tente em {original.retry_after:.1f}s."))
        cmd = interaction.command.qualified_name if interaction.command else "?"
        logger.error(f"[travas] Erro em /{cmd} ({interaction.guild_id}): {original}", exc_info=original)
        await _avisar(embeds.error("Ocorreu um erro. A equipe já foi notificada."))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CommandBlockCog(bot))
