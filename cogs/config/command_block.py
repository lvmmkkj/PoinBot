from __future__ import annotations

import logging
from typing import Dict, List, Optional, Set

import discord
from discord import app_commands, ui
from discord.app_commands import locale_str
from discord.ext import commands

from utils.checks import is_admin_or_poinmod
from utils import embeds, components as comp

logger = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════
# Constantes
# ═══════════════════════════════════════════════════════════
CMD_GROUP_NAME = "travas"
RESERVED_COMMANDS: Set[str] = {CMD_GROUP_NAME, "ajuda", "help"}

# ─── FIX: variável module-level preserva o check original entre reloads ───
_ORIGINAL_TREE_CHECK = None


def _is_poinmod(member) -> bool:
    """Verifica se o membro possui o cargo PoinMod."""
    if not isinstance(member, discord.Member):
        return False
    target = "poinmod"
    return any(
        r.name.lower().replace(" ", "").replace("_", "").replace("-", "") == target
        for r in member.roles
    )


# ═══════════════════════════════════════════════════════════
# Helpers de modo e lista
# ═══════════════════════════════════════════════════════════
def _channel_mode(settings: dict, channel_id: str) -> str:
    """Retorna 'whitelist' se o canal está em modo whitelist, senão 'blacklist'."""
    wl = settings.get("whitelisted_channels") or {}
    return "whitelist" if str(channel_id) in wl else "blacklist"


def _get_list(settings: dict, channel_id: str) -> List[str]:
    """Retorna a lista de comandos do canal conforme o modo atual."""
    cid = str(channel_id)
    mode = _channel_mode(settings, cid)
    if mode == "whitelist":
        wl = settings.get("whitelisted_channels") or {}
        return list(wl.get(cid) or [])
    blocked = settings.get("blocked_commands") or {}
    return list(blocked.get(cid) or [])


def _set_list(settings: dict, channel_id: str, mode: str, lista: List[str]) -> dict:
    """Retorna payload completo, removendo o canal do modo oposto."""
    cid = str(channel_id)

    blocked = dict(settings.get("blocked_commands") or {})
    wl = dict(settings.get("whitelisted_channels") or {})

    if mode == "whitelist":
        blocked.pop(cid, None)
        # ─── FIX: `*` não faz sentido em whitelist, remove pra evitar confusão ───
        lista = [c for c in lista if c != "*"]
        wl[cid] = sorted(set(lista)) if lista else []
    else:
        wl.pop(cid, None)
        if lista:
            blocked[cid] = sorted(set(lista))
        else:
            blocked.pop(cid, None)

    return {
        "blocked_commands": blocked,
        "whitelisted_channels": wl,
    }


# ═══════════════════════════════════════════════════════════
# Modal adaptativo (blacklist = bloquear / whitelist = permitir)
# ═══════════════════════════════════════════════════════════

# Nomes antigos dos comandos (antes da reorganização de 12/2026). Travas salvas
# com o nome antigo continuam valendo para o comando novo.
NOMES_ANTIGOS: Dict[str, tuple] = {
    "niveis xp": ("setxp",), "niveis cooldown": ("setcooldown",), "niveis canal": ("setcanal",),
    "niveis mensagem": ("setmensagem",), "niveis visual": ("setanuncio",),
    "niveis multiplicador": ("setmult",), "niveis voz": ("setvoz",),
    "config ver": ("verconfig",), "config resetar": ("resetconfig",),
    "massa": ("massban", "masskick", "massmute", "massrole",
              "massa banir", "massa expulsar", "massa silenciar", "massa cargo"),
    "canal": ("bloquear-canal", "desbloquear-canal", "modolento"),
    "autorole": ("autorole definir", "autorole remover", "autorole ver"),
    "sorte": ("sorte bola8", "sorte dado", "sorte moeda", "sorte escolher"),
    "ranking": ("lideres",), "historico-staff": ("modlogs",),
    "info usuario": ("info user",), "info servidor": ("info server",),
    "xp definir-nivel": ("xp dar",), "xp adicionar": ("xp modificar",), "xp remover": ("xp modificar",),
}


# "diversao" numa trava vale para todos os comandos de diversão de uma vez
COMANDOS_DIVERSAO = frozenset({"aura", "mog", "medidor", "ship", "f", "interagir", "sorte"})


def _nomes_do_comando(qualified: str, root: str) -> set:
    nomes = {qualified, root, *NOMES_ANTIGOS.get(qualified, ())}
    if root in COMANDOS_DIVERSAO:
        nomes.add("diversao")
    return nomes


class AddComandoModal(ui.Modal):
    def __init__(self, *, cog: "CommandBlockCog", channel: discord.TextChannel, mode: str) -> None:
        title = "🚫 Bloquear Comando" if mode == "blacklist" else "✅ Permitir Comando"
        super().__init__(title=title)
        self.cog = cog
        self.channel = channel
        self.mode = mode

        label = (
            "Comandos a bloquear (separados por vírgula)"
            if mode == "blacklist"
            else "Comandos a permitir (separados por vírgula)"
        )
        placeholder = (
            "ex: banir, expulsar, perfil ver, *"
            if mode == "blacklist"
            else "ex: info votar, ajuda"
        )

        self.campo = ui.TextInput(
            label=label[:45],
            placeholder=placeholder[:100],
            max_length=200,
            required=True,
        )
        self.add_item(self.campo)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.guild or not interaction.guild_id:
            return await interaction.response.send_message(
                embed=embeds.error("Este comando só pode ser usado em servidores."),
                ephemeral=True,
            )

        raw_input = (self.campo.value or "").strip().lower()
        comandos = [c.strip().lstrip("/") for c in raw_input.split(",") if c.strip()]

        if not comandos:
            return await interaction.response.send_message(
                embed=embeds.error("Nenhum comando válido fornecido."),
                ephemeral=True,
            )

        gid = str(interaction.guild_id)
        settings = await self.cog.db.get_guild_settings(gid)
        atual = set(_get_list(settings, str(self.channel.id)))

        adicionados = []
        ignorados = []
        invalidos = []

        for comando in comandos:
            if self.mode == "whitelist" and comando == "*":
                invalidos.append("`*` (não faz sentido em whitelist)")
                continue

            root = comando.split()[0] if comando else ""
            if root in RESERVED_COMMANDS:
                invalidos.append(f"`{root}` (reservado)")
                continue

            if comando in atual:
                ignorados.append(f"`/{comando}`")
            else:
                atual.add(comando)
                adicionados.append(f"`/{comando}`")

        if not adicionados:
            msg = "Nenhum comando novo foi adicionado."
            if ignorados:
                msg += f"\n⚠️ Já estavam configurados: {', '.join(ignorados)}"
            if invalidos:
                msg += f"\n❌ Inválidos/Reservados: {', '.join(invalidos)}"
            return await interaction.response.send_message(
                embed=embeds.warn(msg, title="Nada a fazer"),
                ephemeral=True,
            )

        payload = _set_list(settings, str(self.channel.id), self.mode, list(atual))
        await self.cog.db.upsert_guild_settings(gid, payload)

        verbo = "bloqueado(s)" if self.mode == "blacklist" else "permitido(s)"
        res = f"✅ **{len(adicionados)}** comando(s) {verbo} em {self.channel.mention}."
        if ignorados:
            res += f"\n\n⚠️ Já estavam configurados: {', '.join(ignorados)}"
        if invalidos:
            res += f"\n\n❌ Ignorados: {', '.join(invalidos)}"

        view = PainelCanal(self.cog, interaction.user.id, self.channel)
        await view.async_init()
        embed_painel = await view.build_embed()

        await interaction.response.send_message(
            embed=embeds.success(res), ephemeral=True,
        )
        try:
            if interaction.message:
                await interaction.message.edit(embed=embed_painel, view=view)
        except Exception:
            pass


# ═══════════════════════════════════════════════════════════
# Confirmação de troca de modo
# ═══════════════════════════════════════════════════════════
class ConfirmModeChangeView(ui.View):
    def __init__(
        self, cog: "CommandBlockCog", author_id: int, channel: discord.TextChannel,
        novo_mode: str, old_mode: str, lista_atual: list,
    ) -> None:
        super().__init__(timeout=60)
        self.cog = cog
        self.author_id = author_id
        self.channel = channel
        self.novo_mode = novo_mode
        self.old_mode = old_mode
        self.lista_atual = lista_atual

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.author_id

    @ui.button(label="Sim, alterar modo", emoji="✅", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, _: ui.Button) -> None:
        guild = self.channel.guild
        if guild is None:
            return
        gid = str(guild.id)
        settings = await self.cog.db.get_guild_settings(gid)

        payload = _set_list(settings, str(self.channel.id), self.novo_mode, self.lista_atual)
        await self.cog.db.upsert_guild_settings(gid, payload)

        label = "Whitelist" if self.novo_mode == "whitelist" else "Blacklist"
        msg = f"Canal alterado para modo **{label}**."
        if self.novo_mode == "whitelist" and "*" in self.lista_atual:
            msg += "\n⚠️ O caractere `*` foi removido automaticamente."

        await interaction.response.edit_message(
            embed=embeds.success(msg), view=None,
        )

    @ui.button(label="Cancelar", emoji="✖️", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: ui.Button) -> None:
        await interaction.response.edit_message(
            embed=embeds.info("Ação cancelada."), view=None,
        )


# ═══════════════════════════════════════════════════════════
# Painel Principal
# ═══════════════════════════════════════════════════════════
class PainelPrincipal(ui.View):
    def __init__(self, cog: "CommandBlockCog", author_id: int, guild: discord.Guild) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.author_id = author_id
        self.guild = guild

        canais = [
            c for c in guild.text_channels
            if c.permissions_for(guild.me).view_channel
        ][:25]

        if canais:
            options = [
                discord.SelectOption(
                    label=f"#{c.name}"[:100],
                    value=str(c.id),
                    emoji="📢",
                    description=f"ID: {c.id}",
                )
                for c in canais
            ]
            sel = ui.Select(
                placeholder="Selecione um canal para configurar...",
                options=options, row=0,
            )
            sel.callback = self._on_select
            self.add_item(sel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                embed=embeds.error("Este painel não pertence a você."),
                ephemeral=True,
            )
            return False
        return True

    async def _on_select(self, interaction: discord.Interaction) -> None:
        select = interaction.data.get("values", [])
        if not select:
            return

        canal_id = int(select[0])
        canal = self.guild.get_channel(canal_id)
        if not isinstance(canal, discord.TextChannel):
            return await interaction.response.send_message(
                embed=embeds.error("Canal não encontrado ou inválido."),
                ephemeral=True,
            )

        view = PainelCanal(self.cog, self.author_id, canal)
        await view.async_init()
        embed = await view.build_embed()
        await interaction.response.edit_message(embed=embed, view=view)

    @ui.button(label="Alternar Bypass de Admins", emoji="🔓", style=discord.ButtonStyle.secondary, row=1)
    async def toggle_admins(self, interaction: discord.Interaction, _: ui.Button) -> None:
        gid = str(self.guild.id)
        settings = await self.cog.db.get_guild_settings(gid)
        atual = settings.get("cmd_block_ignore_admins", True)
        novo = not atual
        await self.cog.db.upsert_guild_settings(gid, {"cmd_block_ignore_admins": novo})

        view = PainelPrincipal(self.cog, self.author_id, self.guild)
        embed = await view.build_embed()
        await interaction.response.edit_message(embed=embed, view=view)

        state = "ignoram os bloqueios" if novo else "estão sujeitos aos bloqueios"
        await interaction.followup.send(
            embed=embeds.success(f"Administradores e PoinMods agora **{state}**."),
            ephemeral=True,
        )

    @ui.button(label="Atualizar Painel", emoji="🔄", style=discord.ButtonStyle.primary, row=1)
    async def atualizar(self, interaction: discord.Interaction, _: ui.Button) -> None:
        view = PainelPrincipal(self.cog, self.author_id, self.guild)
        embed = await view.build_embed()
        await interaction.response.edit_message(embed=embed, view=view)

    async def build_embed(self) -> discord.Embed:
        gid = str(self.guild.id)
        settings = await self.cog.db.get_guild_settings(gid)
        blocked_map: Dict[str, List[str]] = settings.get("blocked_commands") or {}
        wl_map: Dict[str, List[str]] = settings.get("whitelisted_channels") or {}
        ignore_admins = settings.get("cmd_block_ignore_admins", True)

        emb = embeds.base(
            "🚫 Central de Bloqueio de Comandos",
            "Gerencie as restrições de execução de comandos por canal no servidor.",
            color=embeds.PRIMARY,
        )
        emb.add_field(
            name="📊 Status Geral",
            value=(
                f"• Canais em **Blacklist**: **{len(blocked_map)}**\n"
                f"• Canais em **Whitelist**: **{len(wl_map)}**"
            ),
            inline=True,
        )
        emb.add_field(
            name="🛡️ Administradores / Staff",
            value=(
                "`Ignoram Bloqueios`" if ignore_admins
                else "`Sujeitos aos Bloqueios`"
            ),
            inline=True,
        )

        resumo = []
        for chave, lista in list(blocked_map.items())[:3]:
            ch = self.guild.get_channel(int(chave))
            nome = ch.mention if ch else f"`#{chave}`"
            if "*" in lista:
                resumo.append(f"• {nome} — **Blacklist total** (`*`)")
            else:
                resumo.append(f"• {nome} — Blacklist (`{len(lista)}` cmds)")

        for chave, lista in list(wl_map.items())[:3]:
            ch = self.guild.get_channel(int(chave))
            nome = ch.mention if ch else f"`#{chave}`"
            if not lista:
                resumo.append(f"• {nome} — **Whitelist vazia** (bloqueia tudo)")
            else:
                resumo.append(f"• {nome} — Whitelist (`{len(lista)}` cmds)")

        emb.add_field(
            name="📌 Canais Configurados",
            value="\n".join(resumo) if resumo else "Nenhum canal configurado.",
            inline=False,
        )

        emb.set_footer(
            text="PoinBot · Block Center",
            icon_url=self.guild.icon.url if self.guild.icon else None,
        )
        return emb


# ═══════════════════════════════════════════════════════════
# Painel do Canal
# ═══════════════════════════════════════════════════════════
class PainelCanal(ui.View):
    def __init__(self, cog: "CommandBlockCog", author_id: int, channel: discord.TextChannel) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.author_id = author_id
        self.channel = channel

    async def async_init(self) -> None:
        sel = await self._build_remove_select()
        if sel is not None:
            self.add_item(sel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                embed=embeds.error("Este painel não pertence a você."),
                ephemeral=True,
            )
            return False
        return True

    async def _get_state(self):
        guild = self.channel.guild
        if guild is None:
            return "blacklist", []
        try:
            settings = await self.cog.db.get_guild_settings(str(guild.id))
            mode = _channel_mode(settings, str(self.channel.id))
            lista = _get_list(settings, str(self.channel.id))
            return mode, lista
        except Exception:
            return "blacklist", []

    async def build_embed(self) -> discord.Embed:
        mode, lista = await self._get_state()
        is_white = mode == "whitelist"

        emb = embeds.base(
            f"Painel do Canal: #{self.channel.name}",
            f"Gerenciamento de restrições em {self.channel.mention}.",
            color=embeds.SUCCESS if is_white else (embeds.ERROR if lista else embeds.NEUTRAL),
        )

        badge = "✅ Whitelist (só os listados)" if is_white else "🚫 Blacklist (bloqueia os listados)"
        emb.add_field(name="Modo do Canal", value=f"`{badge}`", inline=False)

        if not lista:
            if is_white:
                emb.add_field(
                    name="⚠️ Whitelist Vazia",
                    value="Nenhum comando permitido. **Todos** bloqueados neste canal (exceto reservados e admins).",
                    inline=False,
                )
            else:
                emb.add_field(
                    name="Status do Canal",
                    value="Nenhum comando bloqueado neste canal.",
                    inline=False,
                )
        elif "*" in lista and not is_white:
            emb.add_field(
                name="⚠️ Bloqueio Total",
                value="Todos os comandos estão bloqueados neste canal (`*`).",
                inline=False,
            )
        else:
            chips = " ".join(f"`/{c}`" for c in lista[:20])
            if len(lista) > 20:
                chips += f" _+{len(lista) - 20}_"
            verbo = "Permitidos" if is_white else "Bloqueados"
            emb.add_field(
                name=f"{verbo} ({len(lista)})",
                value=chips,
                inline=False,
            )

        emb.set_footer(text="Use os controles abaixo para modificar este canal.")
        return emb

    async def _build_remove_select(self) -> Optional[ui.Select]:
        _, lista = await self._get_state()
        if not lista:
            return None

        options = [
            discord.SelectOption(
                label=f"/{cmd}"[:100],
                value=cmd,
                emoji="🚫" if cmd == "*" else "▪️",
            )
            for cmd in lista[:25]
        ]
        sel = ui.Select(
            placeholder="Selecione comandos para remover...",
            options=options,
            min_values=1,
            max_values=min(len(options), 10),
            row=1,
        )

        async def _cb(interaction: discord.Interaction) -> None:
            guild = self.channel.guild
            if guild is None:
                return await interaction.response.send_message(
                    embed=embeds.error("Este canal não pertence a nenhum servidor."),
                    ephemeral=True,
                )

            remover = set(interaction.data.get("values", []))
            gid = str(guild.id)
            settings = await self.cog.db.get_guild_settings(gid)
            mode = _channel_mode(settings, str(self.channel.id))
            atual = set(_get_list(settings, str(self.channel.id))) - remover

            payload = _set_list(settings, str(self.channel.id), mode, list(atual))
            await self.cog.db.upsert_guild_settings(gid, payload)

            view = PainelCanal(self.cog, self.author_id, self.channel)
            await view.async_init()
            emb = await view.build_embed()
            await interaction.response.edit_message(embed=emb, view=view)
            await interaction.followup.send(
                embed=embeds.success(f"**{len(remover)}** comando(s) removido(s)."),
                ephemeral=True,
            )

        sel.callback = _cb
        return sel

    @ui.button(label="Adicionar Comando", emoji="➕", style=discord.ButtonStyle.danger, row=0)
    async def btn_add(self, interaction: discord.Interaction, _: ui.Button) -> None:
        mode, _ = await self._get_state()
        await interaction.response.send_modal(
            AddComandoModal(cog=self.cog, channel=self.channel, mode=mode),
        )

    @ui.button(label="Alternar Modo", emoji="🔀", style=discord.ButtonStyle.primary, row=0)
    async def btn_toggle_mode(self, interaction: discord.Interaction, _: ui.Button) -> None:
        mode, lista = await self._get_state()
        novo = "whitelist" if mode == "blacklist" else "blacklist"
        await interaction.response.send_message(
            embed=embeds.warn(
                f"Trocar {self.channel.mention} para **{novo.title()}**?\n\n"
                f"A lista atual (`{len(lista)}` cmds) será reinterpretada no novo modo.",
                title="🔀 Confirmar Mudança",
            ),
            view=ConfirmModeChangeView(self.cog, self.author_id, self.channel, novo, mode, lista),
            ephemeral=True,
        )

    @ui.button(label="Limpar Tudo", emoji="🧹", style=discord.ButtonStyle.secondary, row=0)
    async def btn_clear(self, interaction: discord.Interaction, _: ui.Button) -> None:
        await interaction.response.send_message(
            embed=embeds.warn(
                f"Tem certeza de que deseja limpar **TODA** a configuração de {self.channel.mention}?"
            ),
            view=ConfirmLimpar(self.cog, self.author_id, self.channel),
            ephemeral=True,
        )

    @ui.button(label="Voltar", emoji="◀️", style=discord.ButtonStyle.secondary, row=0)
    async def btn_back(self, interaction: discord.Interaction, _: ui.Button) -> None:
        guild = self.channel.guild
        if guild is None:
            return
        view = PainelPrincipal(self.cog, self.author_id, guild)
        emb = await view.build_embed()
        await interaction.response.edit_message(embed=emb, view=view)


class ConfirmLimpar(ui.View):
    def __init__(self, cog: "CommandBlockCog", author_id: int, channel: discord.TextChannel) -> None:
        super().__init__(timeout=60)
        self.cog = cog
        self.author_id = author_id
        self.channel = channel

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.author_id

    @ui.button(label="Confirmar", emoji="✅", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, _: ui.Button) -> None:
        guild = self.channel.guild
        if guild is None:
            return
        gid = str(guild.id)
        settings = await self.cog.db.get_guild_settings(gid)
        cid = str(self.channel.id)
        blocked = dict(settings.get("blocked_commands") or {})
        wl = dict(settings.get("whitelisted_channels") or {})
        blocked.pop(cid, None)
        wl.pop(cid, None)

        await self.cog.db.upsert_guild_settings(gid, {
            "blocked_commands": blocked,
            "whitelisted_channels": wl,
        })
        await interaction.response.edit_message(
            embed=embeds.success(f"Todas as travas removidas de {self.channel.mention}."),
            view=None,
        )

    @ui.button(label="Cancelar", emoji="✖️", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: ui.Button) -> None:
        await interaction.response.edit_message(
            embed=embeds.info("Ação cancelada."), view=None,
        )


# ═══════════════════════════════════════════════════════════
# Cog principal
# ═══════════════════════════════════════════════════════════
class CommandBlockCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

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
                    logger.error(f"[cmd_block] Verificação original da Tree falhou: {e}")
            return await cog._global_check(interaction)

        self.bot.tree.interaction_check = _check

    async def cog_unload(self) -> None:
        global _ORIGINAL_TREE_CHECK
        self.bot.tree.interaction_check = _ORIGINAL_TREE_CHECK
        _ORIGINAL_TREE_CHECK = None

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        if not channel.guild:
            return
        gid = str(channel.guild.id)
        try:
            settings = await self.db.get_guild_settings(gid)
            blocked = dict(settings.get("blocked_commands") or {})
            wl = dict(settings.get("whitelisted_channels") or {})
            mudou = False
            if str(channel.id) in blocked:
                del blocked[str(channel.id)]
                mudou = True
            if str(channel.id) in wl:
                del wl[str(channel.id)]
                mudou = True
            if mudou:
                await self.db.upsert_guild_settings(gid, {
                    "blocked_commands": blocked,
                    "whitelisted_channels": wl,
                })
                logger.info(f"[cmd_block] Auto-cleanup do canal {channel.id}.")
        except Exception as e:
            logger.error(f"[cmd_block] Erro no auto-cleanup do canal {channel.id}: {e}")

    async def _limpar_fantasmas(self, guild: discord.Guild, settings: dict) -> dict:
        blocked = dict(settings.get("blocked_commands") or {})
        wl = dict(settings.get("whitelisted_channels") or {})
        mudou = False

        for m in (blocked, wl):
            for chave in list(m.keys()):
                if guild.get_channel(int(chave)) is None:
                    del m[chave]
                    mudou = True

        if mudou:
            await self.db.upsert_guild_settings(str(guild.id), {
                "blocked_commands": blocked,
                "whitelisted_channels": wl,
            })
        return {"blocked_commands": blocked, "whitelisted_channels": wl}

    async def _global_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            return True
        if interaction.type != discord.InteractionType.application_command:
            return True

        cmd = interaction.command
        if cmd is None or isinstance(cmd, app_commands.ContextMenu):
            return True

        if isinstance(cmd, app_commands.Command):
            qualified = cmd.qualified_name
            root = cmd.root_parent.name if cmd.root_parent else qualified
        elif isinstance(cmd, app_commands.Group):
            qualified = cmd.qualified_name
            root = qualified
        else:
            return True

        if root in RESERVED_COMMANDS:
            return True

        try:
            settings = await self.db.get_guild_settings(str(interaction.guild.id))
        except Exception as e:
            logger.error(f"[cmd_block] Erro ao buscar settings: {e}")
            return True

        channel_id = str(interaction.channel_id)
        mode = _channel_mode(settings, channel_id)

        # Bypass para admin/poinmod
        if settings.get("cmd_block_ignore_admins", True):
            member = interaction.user
            if isinstance(member, discord.Member):
                if member.guild_permissions.administrator or _is_poinmod(member):
                    return True

        # ═══ MODO WHITELIST ═══
        if mode == "whitelist":
            wl = settings.get("whitelisted_channels") or {}
            lista = wl.get(channel_id) or []

            if _nomes_do_comando(qualified, root) & set(lista):
                return True

            return await self._rejeitar(interaction, whitelist=True, comando=qualified)

        # ═══ MODO BLACKLIST ═══
        blocked_map: Dict[str, List[str]] = settings.get("blocked_commands") or {}
        blocked_list = blocked_map.get(channel_id)
        if not blocked_list:
            return True

        if "*" in blocked_list:
            return await self._rejeitar(interaction, tudo=True)

        if _nomes_do_comando(qualified, root) & set(blocked_list):
            return await self._rejeitar(interaction, comando=qualified)

        return True

    async def _rejeitar(
        self, interaction: discord.Interaction, *,
        tudo: bool = False, whitelist: bool = False, comando: Optional[str] = None,
    ) -> bool:
        if whitelist:
            emb = embeds.error(
                f"Este canal está em modo **Whitelist** e o comando `/{comando}` não está liberado.",
                title="✅ Comando Não Permitido",
            )
        elif tudo:
            emb = embeds.error(
                "A execução de comandos está completamente desativada neste canal.",
                title="🚫 Canal Bloqueado",
            )
        else:
            emb = embeds.error(
                f"O comando `/{comando}` está bloqueado para uso neste canal.",
                title="🚫 Comando Bloqueado",
            )

        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=emb, ephemeral=True)
            else:
                await interaction.response.send_message(embed=emb, ephemeral=True)
        except discord.HTTPException:
            pass
        return False

    group = app_commands.Group(
        name=CMD_GROUP_NAME,
        description=locale_str(
            "Sistema de bloqueio de comandos por canal",
            en="Per-channel command block system",
        ),
    )

    @group.command(name="painel", description=locale_str("[Admin] Abre o painel visual.", en="[Admin] Opens the visual panel."))
    @app_commands.guild_only()
    @app_commands.check(is_admin_or_poinmod)
    async def painel(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )

        settings = await self.db.get_guild_settings(str(interaction.guild.id))
        settings = {**settings, **await self._limpar_fantasmas(interaction.guild, settings)}

        view = PainelPrincipal(self, interaction.user.id, interaction.guild)
        emb = await view.build_embed()
        await interaction.response.send_message(embed=emb, view=view, ephemeral=True)

    @group.command(name="adicionar", description=locale_str("[Admin] Adiciona um comando à lista do canal.", en="[Admin] Adds a command to the channel's list."))
    @app_commands.guild_only()
    @app_commands.describe(
        canal=locale_str("Canal alvo", en="Target channel"),
        comando=locale_str("Comando ou *", en="Command or *"),
    )
    @app_commands.check(is_admin_or_poinmod)
    async def adicionar(
        self, interaction: discord.Interaction,
        canal: discord.TextChannel, comando: str,
    ) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )

        comando = comando.strip().lower().lstrip("/")
        root = comando.split()[0] if comando else ""

        if not comando:
            return await interaction.response.send_message(
                embed=embeds.error("O comando não pode estar vazio."), ephemeral=True,
            )
        if root in RESERVED_COMMANDS:
            return await interaction.response.send_message(
                embed=embeds.error(f"O comando `{root}` é reservado."), ephemeral=True,
            )

        gid = str(interaction.guild.id)
        settings = await self.db.get_guild_settings(gid)
        mode = _channel_mode(settings, str(canal.id))

        if mode == "whitelist" and comando == "*":
            return await interaction.response.send_message(
                embed=embeds.error("`*` não faz sentido em Whitelist (ela já libera só os listados)."),
                ephemeral=True,
            )

        atual = set(_get_list(settings, str(canal.id)))
        if comando in atual:
            return await interaction.response.send_message(
                embed=embeds.error(f"O comando `/{comando}` já está na lista de {canal.mention}."),
                ephemeral=True,
            )

        atual.add(comando)
        payload = _set_list(settings, str(canal.id), mode, list(atual))
        await self.db.upsert_guild_settings(gid, payload)

        verbo = "bloqueado" if mode == "blacklist" else "permitido"
        await interaction.response.send_message(
            embed=embeds.success(
                f"O comando `/{comando}` foi {verbo} em {canal.mention} (modo: **{mode}**)."
            ),
            ephemeral=True,
        )

    @group.command(name="remover", description=locale_str("[Admin] Remove um comando da lista do canal.", en="[Admin] Removes a command from the channel's list."))
    @app_commands.guild_only()
    @app_commands.describe(
        canal=locale_str("Canal alvo", en="Target channel"),
        comando=locale_str("Comando ou *", en="Command or *"),
    )
    @app_commands.check(is_admin_or_poinmod)
    async def remover(
        self, interaction: discord.Interaction,
        canal: discord.TextChannel, comando: str,
    ) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )

        comando = comando.strip().lower().lstrip("/")
        gid = str(interaction.guild.id)
        settings = await self.db.get_guild_settings(gid)
        mode = _channel_mode(settings, str(canal.id))
        atual = set(_get_list(settings, str(canal.id)))

        if comando not in atual:
            return await interaction.response.send_message(
                embed=embeds.error(f"O comando `/{comando}` não está na lista de {canal.mention}."),
                ephemeral=True,
            )

        atual.discard(comando)
        payload = _set_list(settings, str(canal.id), mode, list(atual))
        await self.db.upsert_guild_settings(gid, payload)

        await interaction.response.send_message(
            embed=embeds.success(f"O comando `/{comando}` foi removido da lista de {canal.mention}."),
            ephemeral=True,
        )

    @group.command(name="modo", description=locale_str("[Admin] Alterna entre blacklist e whitelist num canal.", en="[Admin] Toggles blacklist/whitelist on a channel."))
    @app_commands.guild_only()
    @app_commands.describe(
        canal=locale_str("Canal alvo", en="Target channel"),
        modo=locale_str("blacklist ou whitelist", en="blacklist or whitelist"),
    )
    @app_commands.choices(modo=[
        app_commands.Choice(name="🚫 Blacklist (bloqueia os listados)", value="blacklist"),
        app_commands.Choice(name="✅ Whitelist (permite só os listados)", value="whitelist"),
    ])
    @app_commands.check(is_admin_or_poinmod)
    async def modo(
        self, interaction: discord.Interaction,
        canal: discord.TextChannel,
        modo: app_commands.Choice[str],
    ) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )

        gid = str(interaction.guild.id)
        settings = await self.db.get_guild_settings(gid)
        mode_atual = _channel_mode(settings, str(canal.id))
        lista = _get_list(settings, str(canal.id))

        if mode_atual == modo.value:
            return await interaction.response.send_message(
                embed=embeds.info(f"O canal já está em **{modo.name}**."),
                ephemeral=True,
            )

        await interaction.response.send_message(
            embed=embeds.warn(
                f"Trocar {canal.mention} para **{modo.name}**?\n\n"
                f"⚠️ Os `{len(lista)}` comando(s) da lista serão reinterpretados no novo modo.\n\n"
                f"Deseja continuar?",
                title="🔀 Confirmar Mudança",
            ),
            view=ConfirmModeChangeView(
                self, interaction.user.id, canal, modo.value, mode_atual, lista,
            ),
            ephemeral=True,
        )

    @group.command(name="listar", description=locale_str("[Admin] Lista as travas.", en="[Admin] Lists blocks."))
    @app_commands.guild_only()
    @app_commands.describe(canal=locale_str("Canal específico (opcional)", en="Specific channel (optional)"))
    @app_commands.check(is_admin_or_poinmod)
    async def listar(
        self, interaction: discord.Interaction,
        canal: Optional[discord.TextChannel] = None,
    ) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )

        gid = str(interaction.guild.id)
        settings = await self.db.get_guild_settings(gid)
        settings = {**settings, **await self._limpar_fantasmas(interaction.guild, settings)}

        blocked = settings.get("blocked_commands") or {}
        wl = settings.get("whitelisted_channels") or {}

        if not blocked and not wl:
            return await interaction.response.send_message(
                embed=embeds.info("Nenhuma trava configurada neste servidor."),
                ephemeral=True,
            )

        if canal:
            mode = _channel_mode(settings, str(canal.id))
            lista = _get_list(settings, str(canal.id))

            if not lista and mode == "blacklist":
                return await interaction.response.send_message(
                    embed=embeds.error(f"Nenhuma trava configurada em {canal.mention}."),
                    ephemeral=True,
                )

            c = comp.container(accent=embeds.SUCCESS if mode == "whitelist" else embeds.ERROR)
            c.add_item(comp.text(f"## Travas em #{canal.name}\n**Modo:** `{mode}`"))

            if not lista:
                c.add_item(comp.text("⚠️ Whitelist vazia — tudo bloqueado (exceto reservados e admins)."))
            elif "*" in lista and mode == "blacklist":
                c.add_item(comp.text("⚠️ **Todos os comandos estão bloqueados** neste canal (`*`)."))
            else:
                c.add_item(comp.text("\n".join(f"▪️ `/{c}`" for c in lista)))

            c.add_item(comp.separator())
            c.add_item(comp.text(f"-# Total: {len(lista)} regra(s)"))

            view = ui.LayoutView(timeout=None)
            view.add_item(c)
            return await interaction.response.send_message(view=view, ephemeral=True)

        c = comp.container(accent=embeds.ERROR)
        c.add_item(comp.text(f"## 📋 Todas as Travas do Servidor"))
        c.add_item(comp.separator())

        for chave, lista in sorted(blocked.items()):
            ch = interaction.guild.get_channel(int(chave))
            nome = ch.mention if ch else f"`#{chave}`"
            if "*" in lista:
                valor = "🚫 Blacklist total (`*`)"
            else:
                valor = " ".join(f"`/{c}`" for c in lista[:10])
                if len(lista) > 10:
                    valor += f" _+{len(lista) - 10}_"
            c.add_item(comp.text(f"**{nome}** — `blacklist`\n> {valor or '—'}"))

        for chave, lista in sorted(wl.items()):
            ch = interaction.guild.get_channel(int(chave))
            nome = ch.mention if ch else f"`#{chave}`"
            if not lista:
                valor = "⚠️ Whitelist vazia (bloqueia tudo)"
            else:
                valor = " ".join(f"`/{c}`" for c in lista[:10])
                if len(lista) > 10:
                    valor += f" _+{len(lista) - 10}_"
            c.add_item(comp.text(f"**{nome}** — `whitelist`\n> {valor}"))

        view = ui.LayoutView(timeout=None)
        view.add_item(c)
        await interaction.response.send_message(view=view, ephemeral=True)

    @group.command(name="limpar", description=locale_str("[Admin] Remove TODAS as travas de um canal.", en="[Admin] Removes ALL blocks from a channel."))
    @app_commands.guild_only()
    @app_commands.describe(canal=locale_str("Canal a ser limpo", en="Channel to clean"))
    @app_commands.check(is_admin_or_poinmod)
    async def limpar(self, interaction: discord.Interaction, canal: discord.TextChannel) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )

        gid = str(interaction.guild.id)
        settings = await self.db.get_guild_settings(gid)
        cid = str(canal.id)
        blocked = dict(settings.get("blocked_commands") or {})
        wl = dict(settings.get("whitelisted_channels") or {})

        if cid not in blocked and cid not in wl:
            return await interaction.response.send_message(
                embed=embeds.error(f"Não há travas configuradas para {canal.mention}."),
                ephemeral=True,
            )

        blocked.pop(cid, None)
        wl.pop(cid, None)
        await self.db.upsert_guild_settings(gid, {
            "blocked_commands": blocked,
            "whitelisted_channels": wl,
        })
        await interaction.response.send_message(
            embed=embeds.success(f"Todas as travas foram removidas de {canal.mention}."),
            ephemeral=True,
        )

    @group.command(name="ignorar-admins", description=locale_str("[Admin] Alterna se Admins ignoram bloqueios.", en="[Admin] Toggles admin bypass."))
    @app_commands.guild_only()
    @app_commands.check(is_admin_or_poinmod)
    async def ignorar_admins(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."), ephemeral=True,
            )

        gid = str(interaction.guild.id)
        settings = await self.db.get_guild_settings(gid)
        atual = settings.get("cmd_block_ignore_admins", True)
        novo = not atual

        await self.db.upsert_guild_settings(gid, {"cmd_block_ignore_admins": novo})
        state = "ignoram bloqueios" if novo else "não ignoram bloqueios"

        await interaction.response.send_message(
            embed=embeds.success(f"Administradores e PoinMods agora **{state}**."),
            ephemeral=True,
        )

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError,
    ) -> None:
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
            return await _avisar(embeds.error("Você não tem permissão para usar este comando."))

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(embeds.warn(f"Comando em cooldown. Tente em {original.retry_after:.1f}s."))

        logger.error(f"[cmd_block] Erro na cog: {original}", exc_info=True)
        await _avisar(embeds.error("Ocorreu um erro. A equipe já foi notificada."))

        try:
            
            cmd = interaction.command.name if interaction.command else "?"
            ctx = (
                f"Cog: CommandBlockCog\nComando: /{cmd}\n"
                f"Autor: {interaction.user} ({interaction.user.id})\n"
                f"Servidor: {interaction.guild.name if interaction.guild else 'DM'}"
            )
            logger.error(ctx, exc_info=original)
        except Exception as e:
            print(f"[command_block cog_app_command_error] {e}")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CommandBlockCog(bot))