"""Painel /painel — configuração visual avançada com suporte a paginação, modais dinâmicos e validações robustas."""
import logging
import re

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

from cogs.leveling.rewards import (
    DEFAULT_FOOTER, DEFAULT_MSG, DEFAULT_TITLE, sem_rodape_proprio, testar_anuncio, validar_anuncio,
)
from utils.checks import is_admin_or_poinmod, validar_cargo_automatico
from shared.constants import WEBSITE_URL
from utils import embeds
from utils.imagem_url import formato_valido

logger = logging.getLogger(__name__)

# ─── Validação estrita de cor HEX (evita "#GGGGGG" passar pelo len check) ───
_HEX_RE = re.compile(r"^#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")


# ═════════════════════════════════════════════════════════
# Helpers internos
# ═════════════════════════════════════════════════════════
def _normalize_stack(raw) -> str:
    """Normaliza stack_roles pra 'acumular' ou 'substituir'."""
    if isinstance(raw, bool):
        return "acumular" if raw else "substituir"
    txt = str(raw or "substituir").strip().lower()
    return "acumular" if txt in ("acumular", "acum", "true", "1") else "substituir"


def _truncate(text: str, limit: int = 1000) -> str:
    """Trunca texto pra caber no limite de campo do Discord (1024)."""
    if len(text) <= limit:
        return text
    return text[: limit - 20] + f"... (+{len(text) - limit + 20} mais)"


async def _ensure_guild(interaction: discord.Interaction) -> bool:
    """Garante que a interação é em servidor. Se não for, responde erro e retorna False."""
    if interaction.guild is None:
        await interaction.response.send_message(
            embed=embeds.error("Este recurso só funciona em servidores."),
            ephemeral=True,
        )
        return False
    return True


async def _avisar_premium(interaction: discord.Interaction) -> None:
    texto = "<:y_gema:1585488812648173610> Este recurso requer um servidor **Poin Premium** ativo."
    if interaction.response.is_done():
        await interaction.followup.send(embed=embeds.error(texto), ephemeral=True)
    else:
        await interaction.response.send_message(embed=embeds.error(texto), ephemeral=True)


async def _tem_premium(interaction: discord.Interaction) -> bool:
    if not interaction.guild:
        return False
    try:
        return await interaction.client.db.is_premium(str(interaction.guild.id))
    except Exception as e:
        logger.exception(
            "[settings] _tem_premium falhou guild=%s: %s",
            interaction.guild.id, e,
        )
        return False


# ═════════════════════════════════════════════════════════
# Modais
# ═════════════════════════════════════════════════════════
async def _salvar_anuncio(interaction: discord.Interaction, cog, gid: str, dados: dict, ok: str) -> None:
    """Valida e salva um pedaço do anúncio, respondendo ao modal."""
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        cfg = await cog.db.get_guild_settings(gid)
        erro = validar_anuncio({"announce_type": cfg.get("announce_type"), **dados})
        if not erro:
            await cog.db.upsert_guild_settings(gid, dados)
    except Exception as e:
        logger.exception("_salvar_anuncio falhou guild=%s: %s", gid, e)
        erro = "Não foi possível concluir agora. Tente novamente em instantes."
    await interaction.followup.send(
        embed=embeds.error(erro) if erro else embeds.success(ok), ephemeral=True,
    )


def _campos_para_texto(fields: list | None) -> str:
    """Um campo por linha: Nome | Valor (com "| lado" no fim quando fica lado a lado)."""
    return "\n".join(
        f"{f.get('name', '')} | {f.get('value', '')}" + (" | lado" if f.get("inline") else "")
        for f in fields or [] if isinstance(f, dict)
    )


def _texto_para_campos(texto: str) -> list[dict]:
    fields = []
    for linha in texto.splitlines():
        if not linha.strip():
            continue
        partes = [p.strip() for p in linha.split("|")]
        inline = len(partes) > 2 and partes[-1].lower() == "lado"
        if inline:
            partes.pop()
        fields.append({"name": partes[0], "value": " | ".join(partes[1:]), "inline": inline})
    return fields


class LevelUpTextModal(discord.ui.Modal):
    def __init__(self, cog, guild_id: str, current_title: str, current_msg: str):
        super().__init__(title="Editar Textos de Level Up")
        self.cog = cog
        self.guild_id = guild_id

        self.titulo = discord.ui.TextInput(
            label="Título do Anúncio",
            placeholder="🎉 Level Up!",
            default=(current_title or DEFAULT_TITLE)[:256],
            max_length=256,
            required=True,
        )
        self.mensagem = discord.ui.TextInput(
            label="Mensagem do Anúncio",
            style=discord.TextStyle.paragraph,
            placeholder="{mention} {username} {display_name} {level} {xp} {server} {membros}",
            default=(current_msg or DEFAULT_MSG)[:4000],
            max_length=4000,
            required=True,
        )
        self.add_item(self.titulo)
        self.add_item(self.mensagem)

    async def on_submit(self, interaction: discord.Interaction):
        await _salvar_anuncio(interaction, self.cog, self.guild_id, {
            "announce_title": self.titulo.value.strip(),
            "announce_message": self.mensagem.value.strip(),
        }, "**Textos de anúncio atualizados com sucesso!**")


class LevelUpVisualModal(discord.ui.Modal):
    def __init__(self, cog, guild_id: str, current_color: str, current_image: str, show_avatar: bool = True):
        super().__init__(title="Editar Visual de Level Up")
        self.cog = cog
        self.guild_id = guild_id

        self.cor = discord.ui.TextInput(
            label="Cor do Embed (HEX)",
            placeholder="#F08742",
            default=current_color or "#F08742",
            max_length=7,
            required=True,
        )
        self.imagem = discord.ui.TextInput(
            label="URL da Imagem / Banner",
            placeholder="https://exemplo.com/imagem.png",
            default=(current_image or "")[:500],
            max_length=500,
            required=False,
        )
        self.avatar = discord.ui.TextInput(
            label="Mostrar o avatar? (sim ou não)", default="sim" if show_avatar else "não", max_length=3,
        )
        self.add_item(self.cor)
        self.add_item(self.imagem)
        self.add_item(self.avatar)

    async def on_submit(self, interaction: discord.Interaction):
        cor = self.cor.value.strip()
        # ─── FIX: regex estrita (antes, "#GGGGGG" passava no len check) ───
        if not _HEX_RE.match(cor):
            return await interaction.response.send_message(
                embed=embeds.error("Formato de cor HEX inválido (ex: `#5865F2` ou `#5CF`)."),
                ephemeral=True,
            )

        await _salvar_anuncio(interaction, self.cog, self.guild_id, {
            "announce_color": cor.upper(),
            "announce_image": self.imagem.value.strip() or None,
            "announce_show_avatar": not self.avatar.value.strip().lower().startswith("n"),
        }, "**Visual de anúncio atualizado com sucesso!**")


class LevelUpDetalhesModal(discord.ui.Modal, title="Autor, Thumbnail e Rodapé"):
    def __init__(self, cog, guild_id: str, cfg: dict):
        super().__init__()
        self.cog = cog
        self.guild_id = guild_id
        rodape = cfg.get("announce_footer_text")
        rodape = rodape and rodape.replace("PoinBot", "Poin")
        self.entradas = {}
        for chave, rotulo, dica, atual, limite in (
            ("announce_author_name", "Nome do autor (topo)", "Sistema de Níveis", cfg.get("announce_author_name"), 256),
            ("announce_author_icon", "Ícone do autor (URL)", "https://... ou {avatar}", cfg.get("announce_author_icon"), 500),
            ("announce_thumbnail", "Thumbnail (URL)", "https://... ou {avatar}", cfg.get("announce_thumbnail"), 500),
            ("announce_footer_text", "Rodapé (vazio = sem rodapé)", DEFAULT_FOOTER,
             DEFAULT_FOOTER if rodape is None else rodape, 2048),
            ("announce_footer_icon", "Ícone do rodapé (URL)", "https://... ou {avatar}", cfg.get("announce_footer_icon"), 500),
        ):
            entrada = discord.ui.TextInput(
                label=rotulo, placeholder=dica, default=(atual or "")[:limite],
                max_length=limite, required=False,
            )
            self.entradas[chave] = entrada
            self.add_item(entrada)

    async def on_submit(self, interaction: discord.Interaction):
        dados = {k: e.value.strip() or None for k, e in self.entradas.items()}
        dados["announce_footer_text"] = dados["announce_footer_text"] or ""  # "" = escondido
        aviso = "**Detalhes do anúncio atualizados!** Eles aparecem no estilo Embed Clássico."
        if not await _tem_premium(interaction):
            dados = sem_rodape_proprio(dados)
            aviso += "\nO rodapé não mudou: editar o rodapé é do **Premium**."
        await _salvar_anuncio(interaction, self.cog, self.guild_id, dados, aviso)


class LevelUpCamposModal(discord.ui.Modal, title="Campos do Embed"):
    def __init__(self, cog, guild_id: str, texto: str):
        super().__init__()
        self.cog = cog
        self.guild_id = guild_id
        self.campos = discord.ui.TextInput(
            label="Um por linha: Nome | Valor",
            style=discord.TextStyle.paragraph,
            placeholder="⭐ Nível | {level} | lado\n✨ XP total | {xp} | lado",
            default=texto,
            max_length=4000,
            required=False,
        )
        self.add_item(self.campos)

    async def on_submit(self, interaction: discord.Interaction):
        await _salvar_anuncio(
            interaction, self.cog, self.guild_id,
            {"announce_fields": _texto_para_campos(self.campos.value)},
            "**Campos do anúncio atualizados!** Eles aparecem no estilo Embed Clássico.",
        )


class LevelRewardModal(discord.ui.Modal):
    def __init__(self, role: discord.Role):
        super().__init__(title="Adicionar Recompensa por Nível")
        self.role = role
        self.nivel = discord.ui.TextInput(
            label="Nível necessário para o cargo",
            max_length=4, required=True, placeholder="10",
        )
        self.add_item(self.nivel)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _ensure_guild(interaction):
            return

        try:
            lvl = int(self.nivel.value)
            if lvl < 1 or lvl > 1000:
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Por favor, insira um nível válido entre 1 e 1000."),
                ephemeral=True,
            )

        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("LevelRewardModal | SettingsSlash não carregado")
            return await interaction.response.send_message(
                embed=embeds.error("Erro interno."), ephemeral=True,
            )

        try:
            await cog.db.upsert_level_reward(
                str(interaction.guild.id), lvl, str(self.role.id),
            )
            await interaction.response.send_message(
                embed=embeds.success(
                    f"Recompensa configurada: o cargo {self.role.mention} "
                    f"será concedido ao atingir o nível **{lvl}**."
                ),
                ephemeral=True,
            )
        except Exception as e:
            logger.exception(
                "LevelRewardModal.on_submit falhou guild=%s role=%s level=%s: %s",
                interaction.guild.id, self.role.id, lvl, e,
            )
            await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )


class XPRangeModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="Configurar Intervalo de XP")
        self.minimo = discord.ui.TextInput(
            label="XP Mínimo por mensagem (1-200)",
            max_length=3, required=True, placeholder="15",
        )
        self.maximo = discord.ui.TextInput(
            label="XP Máximo por mensagem (1-200)",
            max_length=3, required=True, placeholder="25",
        )
        self.add_item(self.minimo)
        self.add_item(self.maximo)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _ensure_guild(interaction):
            return

        try:
            mn = int(self.minimo.value)
            mx = int(self.maximo.value)
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Insira apenas números inteiros válidos."),
                ephemeral=True,
            )

        if not (1 <= mn <= 200) or not (1 <= mx <= 200):
            return await interaction.response.send_message(
                embed=embeds.error("Os valores de XP devem estar entre 1 e 200."),
                ephemeral=True,
            )
        if mn > mx:
            return await interaction.response.send_message(
                embed=embeds.error("O XP mínimo não pode ser maior que o máximo."),
                ephemeral=True,
            )

        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("XPRangeModal | SettingsSlash não carregado")
            return
        try:
            await cog.db.upsert_guild_settings(
                str(interaction.guild.id), {"min_xp": mn, "max_xp": mx},
            )
        except Exception as e:
            logger.exception(
                "XPRangeModal.on_submit falhou guild=%s: %s",
                interaction.guild.id, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_message(
            embed=embeds.success(f"Intervalo de XP por mensagem atualizado para **{mn} - {mx}**."),
            ephemeral=True,
        )


class CooldownModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="Configurar Cooldown de XP")
        self.segundos = discord.ui.TextInput(
            label="Segundos entre mensagens (2-3600)",
            max_length=4, required=True, placeholder="60",
        )
        self.add_item(self.segundos)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _ensure_guild(interaction):
            return

        try:
            s = int(self.segundos.value)
            if not (2 <= s <= 3600):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("O cooldown deve estar entre 2 e 3600 segundos."),
                ephemeral=True,
            )

        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("CooldownModal | SettingsSlash não carregado")
            return
        try:
            await cog.db.upsert_guild_settings(
                str(interaction.guild.id), {"cooldown": s},
            )
        except Exception as e:
            logger.exception(
                "CooldownModal.on_submit falhou guild=%s: %s",
                interaction.guild.id, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_message(
            embed=embeds.success(f"Cooldown configurado para **{s} segundos**."),
            ephemeral=True,
        )


class GlobalMultiplierModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="Multiplicador Global de XP")
        self.valor = discord.ui.TextInput(
            label="Multiplicador (ex: 1.5)",
            max_length=6, required=True, placeholder="1.5",
        )
        self.add_item(self.valor)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _ensure_guild(interaction):
            return
        if not await _tem_premium(interaction):
            return await _avisar_premium(interaction)

        try:
            v = float(self.valor.value.replace(",", "."))
            if not (0.1 <= v <= 10.0):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Valor inválido. Insira um número entre 0.1 e 10.0."),
                ephemeral=True,
            )

        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("GlobalMultiplierModal | SettingsSlash não carregado")
            return
        try:
            await cog.db.upsert_guild_settings(
                str(interaction.guild.id), {"xp_multiplier": v},
            )
        except Exception as e:
            logger.exception(
                "GlobalMultiplierModal.on_submit falhou guild=%s: %s",
                interaction.guild.id, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_message(
            embed=embeds.success(f"Multiplicador global ajustado para **{v}x**."),
            ephemeral=True,
        )


class VoiceMultiplierModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="Multiplicador de Voz")
        self.valor = discord.ui.TextInput(
            label="XP por minuto em call (0.1-100.0)",
            max_length=6, required=True, placeholder="5.0",
        )
        self.add_item(self.valor)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _ensure_guild(interaction):
            return
        if not await _tem_premium(interaction):
            return await _avisar_premium(interaction)

        try:
            v = float(self.valor.value.replace(",", "."))
            if not (0.1 <= v <= 100.0):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Valor inválido. Insira um número entre 0.1 e 100.0."),
                ephemeral=True,
            )

        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("VoiceMultiplierModal | SettingsSlash não carregado")
            return
        try:
            await cog.db.upsert_guild_settings(
                str(interaction.guild.id), {"voice_multiplier": v},
            )
        except Exception as e:
            logger.exception(
                "VoiceMultiplierModal.on_submit falhou guild=%s: %s",
                interaction.guild.id, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_message(
            embed=embeds.success(f"Multiplicador de voz ajustado para **{v} XP/min**."),
            ephemeral=True,
        )


class VoiceCooldownModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="Cooldown de Voz")
        self.val = discord.ui.TextInput(
            label="Segundos entre ticks de voz (10-3600)",
            max_length=5, required=True, placeholder="60",
        )
        self.add_item(self.val)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _ensure_guild(interaction):
            return
        if not await _tem_premium(interaction):
            return await _avisar_premium(interaction)

        try:
            s = int(self.val.value)
            if not (10 <= s <= 3600):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Insira um valor entre 10 e 3600 segundos."),
                ephemeral=True,
            )

        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("VoiceCooldownModal | SettingsSlash não carregado")
            return
        try:
            await cog.db.upsert_guild_settings(
                str(interaction.guild.id), {"voice_cooldown": s},
            )
        except Exception as e:
            logger.exception(
                "VoiceCooldownModal.on_submit falhou guild=%s: %s",
                interaction.guild.id, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_message(
            embed=embeds.success(f"Cooldown de voz atualizado para **{s} segundos**."),
            ephemeral=True,
        )


class MinUsersModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="Mínimo de Usuários na Call")
        self.qtd = discord.ui.TextInput(
            label="Quantidade mínima (1-99)",
            max_length=2, required=True, placeholder="2",
        )
        self.add_item(self.qtd)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _ensure_guild(interaction):
            return
        if not await _tem_premium(interaction):
            return await _avisar_premium(interaction)

        try:
            q = int(self.qtd.value)
            if not (1 <= q <= 99):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Insira um número válido entre 1 e 99."),
                ephemeral=True,
            )

        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MinUsersModal | SettingsSlash não carregado")
            return
        try:
            await cog.db.upsert_guild_settings(
                str(interaction.guild.id), {"voice_min_users": q},
            )
        except Exception as e:
            logger.exception(
                "MinUsersModal.on_submit falhou guild=%s: %s",
                interaction.guild.id, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_message(
            embed=embeds.success(f"Mínimo de usuários em call definido para **{q}**."),
            ephemeral=True,
        )


class RoleMultModal(discord.ui.Modal):
    def __init__(self, role_ids: list[str]):
        super().__init__(title="Boost de Cargo em XP")
        self.role_ids = role_ids
        self.valor = discord.ui.TextInput(
            label="Multiplicador do cargo (0.1-10.0)",
            max_length=6, required=True, placeholder="1.5",
        )
        self.add_item(self.valor)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _ensure_guild(interaction):
            return
        if not await _tem_premium(interaction):
            return await _avisar_premium(interaction)

        try:
            v = float(self.valor.value.replace(",", "."))
            if not (0.1 <= v <= 10.0):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Multiplicador inválido (use entre 0.1 e 10.0)."),
                ephemeral=True,
            )

        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("RoleMultModal | SettingsSlash não carregado")
            return
        gid = str(interaction.guild.id)
        try:
            cfg = await cog.db.get_guild_settings(gid)
            boosters = list(cfg.get("role_boosters") or [])

            for rid in self.role_ids:
                existente = next((b for b in boosters if str(b.get("role_id")) == rid), None)
                if existente:
                    existente["multiplier"] = v
                else:
                    boosters.append({"role_id": rid, "multiplier": v})

            await cog.db.upsert_guild_settings(gid, {"role_boosters": boosters})
        except Exception as e:
            logger.exception(
                "RoleMultModal.on_submit falhou guild=%s roles=%s: %s",
                gid, self.role_ids, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_message(
            embed=embeds.success(f"Multiplicador de **{v}x** aplicado a {len(self.role_ids)} cargo(s)."),
            ephemeral=True,
        )


class ChanMultModal(discord.ui.Modal):
    def __init__(self, channel_ids: list[str]):
        super().__init__(title="Boost de Canal em XP")
        self.channel_ids = channel_ids
        self.valor = discord.ui.TextInput(
            label="Multiplicador do canal (0.1-10.0)",
            max_length=6, required=True, placeholder="1.5",
        )
        self.add_item(self.valor)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _ensure_guild(interaction):
            return
        if not await _tem_premium(interaction):
            return await _avisar_premium(interaction)

        try:
            v = float(self.valor.value.replace(",", "."))
            if not (0.1 <= v <= 10.0):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Multiplicador inválido (use entre 0.1 e 10.0)."),
                ephemeral=True,
            )

        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("ChanMultModal | SettingsSlash não carregado")
            return
        gid = str(interaction.guild.id)
        try:
            cfg = await cog.db.get_guild_settings(gid)
            boosters = list(cfg.get("channel_boosters") or [])

            for cid in self.channel_ids:
                existente = next((b for b in boosters if str(b.get("channel_id")) == cid), None)
                if existente:
                    existente["multiplier"] = v
                else:
                    boosters.append({"channel_id": cid, "multiplier": v})

            await cog.db.upsert_guild_settings(gid, {"channel_boosters": boosters})
        except Exception as e:
            logger.exception(
                "ChanMultModal.on_submit falhou guild=%s channels=%s: %s",
                gid, self.channel_ids, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_message(
            embed=embeds.success(f"Multiplicador de **{v}x** aplicado a {len(self.channel_ids)} canal(is)."),
            ephemeral=True,
        )


# ═════════════════════════════════════════════════════════
# Views e Navegação
# ═════════════════════════════════════════════════════════
class ResetConfirmView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=60)
        self.author_id = author_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.author_id:
            return True
        await interaction.response.send_message(
            embed=embeds.error("Esta ação não é para você."), ephemeral=True,
        )
        return False

    @discord.ui.button(label="Confirmar Reset", style=discord.ButtonStyle.danger, emoji="✔️")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("ResetConfirmView.confirm | SettingsSlash não carregado")
            return await interaction.response.send_message(
                embed=embeds.error("Erro interno."), ephemeral=True,
            )
        try:
            await cog.db.delete_guild_settings(str(interaction.guild.id))
        except Exception as e:
            logger.exception(
                "ResetConfirmView.confirm | delete_guild_settings falhou guild=%s: %s",
                interaction.guild.id, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.edit_message(
            embed=embeds.success("Todas as configurações do servidor foram resetadas para o padrão."),
            view=None,
        )

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary, emoji="<:negative:1566274395603738634>")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            embed=embeds.info("Operação cancelada."), view=None,
        )


class BackButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            style=discord.ButtonStyle.secondary, row=4,
            emoji="◀️", label="Voltar ao Menu Principal",
        )

    async def callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("BackButton | SettingsSlash não carregado")
            return
        embed = await cog.create_main_embed(interaction.guild)
        await interaction.response.edit_message(
            embed=embed, view=MainPanelView(interaction.user.id),
        )


class MainPanelSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(placeholder="📂 Selecione uma categoria de configuração...", options=[
            discord.SelectOption(label="Níveis e Cargos", emoji="<:y_grafico:1585488787985797170>", value="levels", description="Recompensas, autorole, stack."),
            discord.SelectOption(label="XP por Mensagem", emoji="⚡", value="xp", description="Intervalos e cooldowns."),
            discord.SelectOption(label="Mensagens de Anúncio", emoji="<:y_suporte:1585486277640200262>", value="messages", description="Títulos, visuais, canais."),
            discord.SelectOption(label="Multiplicadores [Premium]", emoji="<:y_parceiro:1585486266441662474>", value="multipliers", description="Global, cargo, canal."),
            discord.SelectOption(label="Sistema de Voz [Premium]", emoji="🎙️", value="voice", description="XP passivo em call."),
            discord.SelectOption(label="Blacklists", emoji="<:negative:1566274395603738634>", value="blacklists", description="Cargos/canais sem XP."),
        ])

    async def callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MainPanelSelect | SettingsSlash não carregado")
            return
        cat = self.values[0]

        if cat in ("multipliers", "voice") and not await _tem_premium(interaction):
            return await _avisar_premium(interaction)

        if cat == "levels":
            embed = await cog.create_levels_embed(interaction.guild)
            view = LevelsConfigView(interaction.user.id)
        elif cat == "xp":
            embed = await cog.create_xp_embed(interaction.guild)
            view = XPConfigView(interaction.user.id)
        elif cat == "messages":
            embed = await cog.create_messages_embed(interaction.guild)
            view = MessagesConfigView(interaction.user.id)
        elif cat == "multipliers":
            embed = await cog.create_multipliers_embed(interaction.guild)
            view = MultipliersConfigView(interaction.user.id)
        elif cat == "voice":
            embed = await cog.create_voice_embed(interaction.guild)
            view = VoiceConfigView(interaction.user.id)
        else:
            embed = await cog.create_blacklists_embed(interaction.guild)
            view = BlacklistsConfigView(interaction.user.id)

        await interaction.response.edit_message(embed=embed, view=view)


class MainPanelView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=180)
        self.author_id = author_id
        self.add_item(MainPanelSelect())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.author_id:
            return True
        await interaction.response.send_message(
            embed=embeds.error("Este painel pertence a outro usuário. Execute `/painel` para abrir o seu."),
            ephemeral=True,
        )
        return False

    @discord.ui.button(label="Resetar Configurações", style=discord.ButtonStyle.danger, emoji="<:warning:1566274393787731978>", row=1)
    async def reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            embed=embeds.warn("**Atenção:** Deseja realmente restaurar todas as configurações originais?"),
            view=ResetConfirmView(self.author_id),
            ephemeral=True,
        )


class XPConfigView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=180)
        self.author_id = author_id

        menu = discord.ui.Select(placeholder="Selecione o parâmetro de XP...", options=[
            discord.SelectOption(label="Intervalo de XP por Mensagem", emoji="<:y_grafico:1585488787985797170>", value="xp_range"),
            discord.SelectOption(label="Cooldown entre Mensagens", emoji="<:y_tempo:1585488774459039787>", value="cooldown"),
        ])
        menu.callback = self._callback
        self.add_item(menu)
        self.add_item(BackButton())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.author_id

    async def _callback(self, interaction: discord.Interaction):
        v = interaction.data["values"][0]
        if v == "xp_range":
            return await interaction.response.send_modal(XPRangeModal())
        if v == "cooldown":
            return await interaction.response.send_modal(CooldownModal())


class LevelsConfigView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=180)
        self.author_id = author_id

        menu = discord.ui.Select(placeholder="Selecione a opção de níveis...", options=[
            discord.SelectOption(label="Modo de Cargos (Stack)", description="Acumular ou substituir", emoji="<:y_usuario:1585488784206594089>", value="stack"),
            discord.SelectOption(label="Adicionar Recompensa", emoji="<:y_presente:1585488794344493178>", value="add_reward"),
            discord.SelectOption(label="Remover Recompensa", emoji="<:y_lixeira:1585488771611361433>", value="rm_reward"),
            discord.SelectOption(label="Definir Cargo Automático (Autorole)", emoji="<:y_bot:1585488834827784343>", value="add_autorole"),
            discord.SelectOption(label="Desativar Cargo Automático", emoji="<:y_lixeira:1585488771611361433>", value="rm_autorole"),
            discord.SelectOption(label="Alternar Sistema Semanal", emoji="<:y_grafico:1585488787985797170>", value="weekly"),
            discord.SelectOption(label="Alternar Perda de XP ao Sair", emoji="🚪", value="coleave"),
        ])
        menu.callback = self._callback
        self.add_item(menu)
        self.add_item(BackButton())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.author_id

    async def _callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("LevelsConfigView | SettingsSlash não carregado")
            return
        v = interaction.data["values"][0]
        gid = str(interaction.guild.id)

        if v == "stack":
            view = discord.ui.View(timeout=120)
            sel = discord.ui.Select(placeholder="Escolha o comportamento...", options=[
                discord.SelectOption(label="Substituir cargos anteriores", value="substituir"),
                discord.SelectOption(label="Acumular todos os cargos", value="acumular"),
            ])

            async def cb(i):
                escolha = i.data["values"][0]
                try:
                    await cog.db.upsert_guild_settings(gid, {"stack_roles": escolha})
                except Exception as e:
                    logger.exception(
                        "LevelsConfigView.stack falhou guild=%s: %s", gid, e,
                    )
                    return await i.response.send_message(
                        embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                    )
                await i.response.send_message(
                    embed=embeds.success(f"Modo de acúmulo alterado para: **{escolha.title()}**"),
                    ephemeral=True,
                )

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Como os cargos de nível devem se comportar?"),
                view=view,
                ephemeral=True,
            )

        if v == "add_reward":
            view = discord.ui.View(timeout=120)
            sel = discord.ui.RoleSelect(placeholder="Selecione o cargo de recompensa...")

            async def cb(i):
                if erro := validar_cargo_automatico(i, sel.values[0]):
                    return await i.response.send_message(embed=embeds.error(erro), ephemeral=True)
                await i.response.send_modal(LevelRewardModal(sel.values[0]))

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Selecione o cargo que será dado como recompensa:"),
                view=view,
                ephemeral=True,
            )

        if v == "rm_reward":
            try:
                rewards = await cog.db.get_level_rewards(gid)
            except Exception as e:
                logger.exception(
                    "LevelsConfigView.rm_reward | get_level_rewards falhou guild=%s: %s",
                    gid, e,
                )
                return await interaction.response.send_message(
                    embed=embeds.error("Erro ao buscar recompensas. Tente novamente em instantes."),
                    ephemeral=True,
                )
            if not rewards:
                return await interaction.response.send_message(
                    embed=embeds.info("Não há recompensas de nível configuradas neste servidor."),
                    ephemeral=True,
                )
            view = discord.ui.View(timeout=120)
            options = []
            for r in rewards[:25]:
                role = interaction.guild.get_role(int(r["role_id"]))
                role_name = role.name if role else "Cargo Deletado"
                options.append(discord.SelectOption(
                    label=f"Nível {r['level_required']} → @{role_name}"[:100],
                    value=str(r["level_required"]), emoji="<:y_presente:1585488794344493178>",
                ))
            sel = discord.ui.Select(placeholder="Selecione o nível para remover...", options=options)

            async def cb(i):
                lvl = int(sel.values[0])
                try:
                    await cog.db.delete_level_reward(gid, lvl)
                except Exception as e:
                    logger.exception(
                        "LevelsConfigView.rm_reward | delete falhou guild=%s level=%s: %s",
                        gid, lvl, e,
                    )
                    return await i.response.send_message(
                        embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                    )
                await i.response.send_message(
                    embed=embeds.success(f"Recompensa do nível {lvl} removida com sucesso."),
                    ephemeral=True,
                )

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Selecione qual recompensa deseja remover:"),
                view=view,
                ephemeral=True,
            )

        if v == "add_autorole":
            view = discord.ui.View(timeout=120)
            sel = discord.ui.RoleSelect(placeholder="Selecione o cargo automático...")

            async def cb(i):
                role = sel.values[0]
                if erro := validar_cargo_automatico(i, role):
                    return await i.response.send_message(embed=embeds.error(erro), ephemeral=True)
                try:
                    await cog.db.upsert_guild_settings(gid, {"join_role_id": str(role.id)})
                except Exception as e:
                    logger.exception(
                        "LevelsConfigView.add_autorole falhou guild=%s role=%s: %s",
                        gid, role.id, e,
                    )
                    return await i.response.send_message(
                        embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                    )
                await i.response.send_message(
                    embed=embeds.success(f"Autorole configurado com sucesso para {role.mention}."),
                    ephemeral=True,
                )

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Selecione o cargo que novos membros receberão ao entrar:"),
                view=view,
                ephemeral=True,
            )

        if v == "rm_autorole":
            try:
                await cog.db.upsert_guild_settings(gid, {"join_role_id": "Nenhum"})
            except Exception as e:
                logger.exception(
                    "LevelsConfigView.rm_autorole falhou guild=%s: %s", gid, e,
                )
                return await interaction.response.send_message(
                    embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                )
            return await interaction.response.send_message(
                embed=embeds.success("Sistema de Autorole desativado."),
                ephemeral=True,
            )

        if v == "weekly":
            try:
                cfg = await cog.db.get_guild_settings(gid)
                novo = not cfg.get("weekly_system", False)
                await cog.db.upsert_guild_settings(gid, {"weekly_system": novo})
            except Exception as e:
                logger.exception(
                    "LevelsConfigView.weekly falhou guild=%s: %s", gid, e,
                )
                return await interaction.response.send_message(
                    embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                )
            state = "Ativado" if novo else "Desativado"
            return await interaction.response.send_message(
                embed=embeds.success(f"Sistema de XP Semanal agora está: **{state}**"),
                ephemeral=True,
            )

        if v == "coleave":
            try:
                cfg = await cog.db.get_guild_settings(gid)
                novo = not cfg.get("coleave", False)
                await cog.db.upsert_guild_settings(gid, {"coleave": novo})
            except Exception as e:
                logger.exception(
                    "LevelsConfigView.coleave falhou guild=%s: %s", gid, e,
                )
                return await interaction.response.send_message(
                    embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                )
            state = "Ativado" if novo else "Desativado"
            return await interaction.response.send_message(
                embed=embeds.success(f"Perda de XP ao sair do servidor agora está: **{state}**"),
                ephemeral=True,
            )


class MessagesConfigView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=180)
        self.author_id = author_id

        menu_estilo = discord.ui.Select(placeholder="Selecione o estilo visual...", options=[
            discord.SelectOption(label="✨ Moderno (Components V2)", value="modern"),
            discord.SelectOption(label="🖼️ Embed Clássico", value="embed"),
            discord.SelectOption(label="📝 Texto Puro", value="text"),
        ], row=0)
        menu_estilo.callback = self._on_style
        self.add_item(menu_estilo)

        btn_texto = discord.ui.Button(label="Editar Textos", emoji="<:y_editar:1585488781035708517>", style=discord.ButtonStyle.primary, row=1)
        btn_texto.callback = self._on_text
        self.add_item(btn_texto)

        btn_visual = discord.ui.Button(label="Editar Visual", emoji="🎨", style=discord.ButtonStyle.secondary, row=1)
        btn_visual.callback = self._on_visual
        self.add_item(btn_visual)

        btn_channel = discord.ui.Button(label="Canal Específico", emoji="<:y_novidades:1585486261278212207>", style=discord.ButtonStyle.secondary, row=1)
        btn_channel.callback = self._on_channel
        self.add_item(btn_channel)

        btn_testar = discord.ui.Button(label="Testar Anúncio", emoji="<:y_pocao:1585488825839394957>", style=discord.ButtonStyle.secondary, row=1)
        btn_testar.callback = self._on_testar
        self.add_item(btn_testar)

        btn_current = discord.ui.Button(label="Canal Atual", emoji="<:y_suporte:1585486277640200262>", style=discord.ButtonStyle.success, row=2)
        btn_current.callback = self._on_set_current
        self.add_item(btn_current)

        btn_disable = discord.ui.Button(label="Desativar Anúncios", emoji="<:negative:1566274395603738634>", style=discord.ButtonStyle.danger, row=2)
        btn_disable.callback = self._on_disable
        self.add_item(btn_disable)

        btn_detalhes = discord.ui.Button(label="Autor e Rodapé", emoji="🪪", style=discord.ButtonStyle.secondary, row=2)
        btn_detalhes.callback = self._on_detalhes
        self.add_item(btn_detalhes)

        btn_campos = discord.ui.Button(label="Campos", emoji="📋", style=discord.ButtonStyle.secondary, row=2)
        btn_campos.callback = self._on_campos
        self.add_item(btn_campos)

        self.add_item(BackButton())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.author_id

    async def _cfg_para_modal(self, interaction: discord.Interaction):
        """(cog, guild_id, configs) para abrir um modal, ou None se já respondeu com erro."""
        cog = interaction.client.get_cog("SettingsSlash")
        if not interaction.guild or not cog:
            return None
        gid = str(interaction.guild.id)
        try:
            return cog, gid, await cog.db.get_guild_settings(gid)
        except Exception as e:
            logger.exception("MessagesConfigView | get_settings falhou guild=%s: %s", gid, e)
            await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
            return None

    async def _on_detalhes(self, interaction: discord.Interaction):
        if dados := await self._cfg_para_modal(interaction):
            await interaction.response.send_modal(LevelUpDetalhesModal(*dados))

    async def _on_campos(self, interaction: discord.Interaction):
        if not (dados := await self._cfg_para_modal(interaction)):
            return
        cog, gid, cfg = dados
        texto = _campos_para_texto(cfg.get("announce_fields"))
        if len(texto) > 4000:
            return await interaction.response.send_message(
                embed=embeds.error("Seus campos são longos demais para editar por aqui. Use o painel do site."),
                ephemeral=True,
            )
        await interaction.response.send_modal(LevelUpCamposModal(cog, gid, texto))

    async def _on_style(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MessagesConfigView._on_style | SettingsSlash não carregado")
            return
        gid = str(interaction.guild.id)
        escolha = interaction.data["values"][0]
        try:
            await cog.db.upsert_guild_settings(gid, {"announce_type": escolha})
        except Exception as e:
            logger.exception(
                "MessagesConfigView._on_style falhou guild=%s: %s", gid, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        embed = await cog.create_messages_embed(interaction.guild)
        await interaction.response.edit_message(embed=embed, view=self)

    async def _on_text(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MessagesConfigView._on_text | SettingsSlash não carregado")
            return
        gid = str(interaction.guild.id)
        try:
            cfg = await cog.db.get_guild_settings(gid)
        except Exception as e:
            logger.exception(
                "MessagesConfigView._on_text | get_settings falhou guild=%s: %s",
                gid, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_modal(
            LevelUpTextModal(cog, gid, cfg.get("announce_title"), cfg.get("announce_message")),
        )

    async def _on_testar(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MessagesConfigView._on_testar | SettingsSlash não carregado")
            return
        gid = str(interaction.guild.id)
        await interaction.response.defer(ephemeral=True, thinking=True)

        async def enviar(**kwargs):
            await interaction.followup.send(ephemeral=True, **kwargs)

        try:
            cfg = await cog.db.get_guild_settings(gid)
            if not await _tem_premium(interaction):
                cfg = sem_rodape_proprio(cfg)
            erro = await testar_anuncio(enviar, interaction.user, cfg)
        except Exception as e:
            logger.exception("MessagesConfigView._on_testar falhou guild=%s: %s", gid, e)
            erro = "Não foi possível concluir agora. Tente novamente em instantes."
        if erro:
            await interaction.followup.send(embed=embeds.error(erro), ephemeral=True)

    async def _on_visual(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MessagesConfigView._on_visual | SettingsSlash não carregado")
            return
        gid = str(interaction.guild.id)
        try:
            cfg = await cog.db.get_guild_settings(gid)
        except Exception as e:
            logger.exception(
                "MessagesConfigView._on_visual | get_settings falhou guild=%s: %s",
                gid, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        await interaction.response.send_modal(
            LevelUpVisualModal(cog, gid, cfg.get("announce_color"), cfg.get("announce_image"), cfg.get("announce_show_avatar", True)),
        )

    async def _on_channel(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MessagesConfigView._on_channel | SettingsSlash não carregado")
            return
        gid = str(interaction.guild.id)

        view = discord.ui.View(timeout=120)
        sel = discord.ui.ChannelSelect(
            placeholder="Selecione o canal...",
            channel_types=[discord.ChannelType.text],
        )

        async def cb(i):
            canal = sel.values[0]
            try:
                await cog.db.upsert_guild_settings(gid, {
                    "announce_channel": str(canal.id),
                    "announce_mode": "canal",
                })
            except Exception as e:
                logger.exception(
                    "MessagesConfigView._on_channel cb falhou guild=%s: %s", gid, e,
                )
                return await i.response.send_message(
                    embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                )
            embed = await cog.create_messages_embed(i.guild)
            await i.response.edit_message(embed=embed, view=self)

        sel.callback = cb
        view.add_item(sel)
        await interaction.response.send_message(
            embed=embeds.info("Selecione o canal onde os avisos de level up serão enviados:"),
            view=view,
            ephemeral=True,
        )

    async def _on_set_current(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MessagesConfigView._on_set_current | SettingsSlash não carregado")
            return
        gid = str(interaction.guild.id)
        try:
            await cog.db.upsert_guild_settings(gid, {
                "announce_mode": "atual", "announce_channel": None,
            })
        except Exception as e:
            logger.exception(
                "MessagesConfigView._on_set_current falhou guild=%s: %s", gid, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        embed = await cog.create_messages_embed(interaction.guild)
        await interaction.response.edit_message(embed=embed, view=self)

    async def _on_disable(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MessagesConfigView._on_disable | SettingsSlash não carregado")
            return
        gid = str(interaction.guild.id)
        try:
            await cog.db.upsert_guild_settings(gid, {"announce_mode": "off"})
        except Exception as e:
            logger.exception(
                "MessagesConfigView._on_disable falhou guild=%s: %s", gid, e,
            )
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        embed = await cog.create_messages_embed(interaction.guild)
        await interaction.response.edit_message(embed=embed, view=self)


class MultipliersConfigView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=180)
        self.author_id = author_id

        menu = discord.ui.Select(placeholder="Selecione uma opção de multiplicador...", options=[
            discord.SelectOption(label="Multiplicador Global de XP", emoji="<:y_site:1585486273995481158>", value="global"),
            discord.SelectOption(label="Multiplicador de Voz", emoji="<:y_som:1585488837625520163>", value="voice"),
            discord.SelectOption(label="Adicionar Boost de Cargo", emoji="<:y_mod:1585486258589802517>", value="role_add"),
            discord.SelectOption(label="Remover Boost de Cargo", emoji="<:y_lixeira:1585488771611361433>", value="role_rm"),
            discord.SelectOption(label="Adicionar Boost de Canal", emoji="<:y_editar:1585488781035708517>", value="chan_add"),
            discord.SelectOption(label="Remover Boost de Canal", emoji="<:y_lixeira:1585488771611361433>", value="chan_rm"),
        ])
        menu.callback = self._callback
        self.add_item(menu)
        self.add_item(BackButton())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                embed=embeds.error("Este painel pertence a outro usuário."),
                ephemeral=True,
            )
            return False
        if not await _tem_premium(interaction):
            await _avisar_premium(interaction)
            return False
        return True

    async def _callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("MultipliersConfigView | SettingsSlash não carregado")
            return
        v = interaction.data["values"][0]
        gid = str(interaction.guild.id)

        if v == "global":
            return await interaction.response.send_modal(GlobalMultiplierModal())
        if v == "voice":
            return await interaction.response.send_modal(VoiceMultiplierModal())

        if v == "role_add":
            view = discord.ui.View(timeout=120)
            sel = discord.ui.RoleSelect(placeholder="Selecione os cargos...", min_values=1, max_values=10)

            async def cb(i):
                await i.response.send_modal(RoleMultModal([str(r.id) for r in sel.values]))

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Selecione os cargos para configurar o multiplicador:"),
                view=view,
                ephemeral=True,
            )

        if v == "role_rm":
            view = discord.ui.View(timeout=120)
            sel = discord.ui.RoleSelect(placeholder="Selecione os cargos...", min_values=1, max_values=10)

            async def cb(i):
                try:
                    cfg = await cog.db.get_guild_settings(gid)
                    boosters = cfg.get("role_boosters") or []
                    ids = {str(r.id) for r in sel.values}
                    boosters = [b for b in boosters if str(b.get("role_id")) not in ids]
                    await cog.db.upsert_guild_settings(gid, {"role_boosters": boosters})
                except Exception as e:
                    logger.exception(
                        "MultipliersConfigView.role_rm falhou guild=%s: %s", gid, e,
                    )
                    return await i.response.send_message(
                        embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                    )
                await i.response.send_message(
                    embed=embeds.success("Boosts de cargo selecionados foram removidos."),
                    ephemeral=True,
                )

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Selecione os cargos para remover o boost:"),
                view=view,
                ephemeral=True,
            )

        if v == "chan_add":
            view = discord.ui.View(timeout=120)
            sel = discord.ui.ChannelSelect(placeholder="Selecione os canais...", min_values=1, max_values=10)

            async def cb(i):
                await i.response.send_modal(ChanMultModal([str(c.id) for c in sel.values]))

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Selecione os canais para configurar o multiplicador:"),
                view=view,
                ephemeral=True,
            )

        if v == "chan_rm":
            view = discord.ui.View(timeout=120)
            sel = discord.ui.ChannelSelect(placeholder="Selecione os canais...", min_values=1, max_values=10)

            async def cb(i):
                try:
                    cfg = await cog.db.get_guild_settings(gid)
                    boosters = cfg.get("channel_boosters") or []
                    ids = {str(c.id) for c in sel.values}
                    boosters = [b for b in boosters if str(b.get("channel_id")) not in ids]
                    await cog.db.upsert_guild_settings(gid, {"channel_boosters": boosters})
                except Exception as e:
                    logger.exception(
                        "MultipliersConfigView.chan_rm falhou guild=%s: %s", gid, e,
                    )
                    return await i.response.send_message(
                        embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                    )
                await i.response.send_message(
                    embed=embeds.success("Boosts de canal selecionados foram removidos."),
                    ephemeral=True,
                )

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Selecione os canais para remover o boost:"),
                view=view,
                ephemeral=True,
            )


class VoiceConfigView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=180)
        self.author_id = author_id

        menu = discord.ui.Select(placeholder="Selecione uma opção de voz...", options=[
            discord.SelectOption(label="Ativar / Desativar XP de Voz", emoji="🎙️", value="toggle"),
            discord.SelectOption(label="Configurar Cooldown de Voz", emoji="<:y_tempo:1585488774459039787>", value="cd"),
            discord.SelectOption(label="Mínimo de Usuários na Call", emoji="<:y_usuario:1585488784206594089>", value="min"),
        ])
        menu.callback = self._callback
        self.add_item(menu)
        self.add_item(BackButton())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                embed=embeds.error("Este painel pertence a outro usuário."),
                ephemeral=True,
            )
            return False
        if not await _tem_premium(interaction):
            await _avisar_premium(interaction)
            return False
        return True

    async def _callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("VoiceConfigView | SettingsSlash não carregado")
            return
        v = interaction.data["values"][0]
        gid = str(interaction.guild.id)

        if v == "toggle":
            try:
                cfg = await cog.db.get_guild_settings(gid)
                novo = not cfg.get("voice_enabled", False)
                await cog.db.upsert_guild_settings(gid, {"voice_enabled": novo})
            except Exception as e:
                logger.exception(
                    "VoiceConfigView.toggle falhou guild=%s: %s", gid, e,
                )
                return await interaction.response.send_message(
                    embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                )
            state = "Ativado" if novo else "Desativado"
            return await interaction.response.send_message(
                embed=embeds.success(f"Sistema de XP por voz agora está: **{state}**"),
                ephemeral=True,
            )
        elif v == "cd":
            return await interaction.response.send_modal(VoiceCooldownModal())
        elif v == "min":
            return await interaction.response.send_modal(MinUsersModal())


class BlacklistsConfigView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=180)
        self.author_id = author_id

        menu = discord.ui.Select(placeholder="Selecione o tipo de blacklist...", options=[
            discord.SelectOption(label="Bloquear / Desbloquear Cargos", emoji="<:negative:1566274395603738634>", value="roles"),
            discord.SelectOption(label="Bloquear / Desbloquear Canais", emoji="<:y_editar:1585488781035708517>", value="channels"),
        ])
        menu.callback = self._callback
        self.add_item(menu)
        self.add_item(BackButton())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.author_id

    async def _callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("SettingsSlash")
        if not cog:
            logger.error("BlacklistsConfigView | SettingsSlash não carregado")
            return
        v = interaction.data["values"][0]
        gid = str(interaction.guild.id)

        if v == "roles":
            view = discord.ui.View(timeout=120)
            sel = discord.ui.RoleSelect(placeholder="Selecione os cargos...", min_values=1, max_values=10)

            async def cb(i):
                try:
                    cfg = await cog.db.get_guild_settings(gid)
                    bl = set(map(str, cfg.get("blacklisted_roles") or []))
                    ids = {str(r.id) for r in sel.values}
                    bl = bl ^ ids  # Toggle
                    await cog.db.upsert_guild_settings(gid, {"blacklisted_roles": list(bl)})
                except Exception as e:
                    logger.exception(
                        "BlacklistsConfigView.roles falhou guild=%s: %s", gid, e,
                    )
                    return await i.response.send_message(
                        embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                    )
                await i.response.send_message(
                    embed=embeds.success("Blacklist de cargos atualizada com sucesso."),
                    ephemeral=True,
                )

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Selecione os cargos para alternar na blacklist:"),
                view=view,
                ephemeral=True,
            )

        if v == "channels":
            view = discord.ui.View(timeout=120)
            sel = discord.ui.ChannelSelect(
                placeholder="Selecione os canais...", min_values=1, max_values=10,
                channel_types=[discord.ChannelType.text, discord.ChannelType.voice],
            )

            async def cb(i):
                try:
                    cfg = await cog.db.get_guild_settings(gid)
                    text_ids = {str(c.id) for c in sel.values if c.type == discord.ChannelType.text}
                    voice_ids = {str(c.id) for c in sel.values if c.type == discord.ChannelType.voice}

                    if text_ids:
                        bl_text = set(map(str, cfg.get("blacklisted_text_channels") or []))
                        bl_text = bl_text ^ text_ids
                        await cog.db.upsert_guild_settings(gid, {"blacklisted_text_channels": list(bl_text)})

                    if voice_ids:
                        bl_voice = set(map(str, cfg.get("blacklisted_voice_channels") or []))
                        bl_voice = bl_voice ^ voice_ids
                        await cog.db.upsert_guild_settings(gid, {"blacklisted_voice_channels": list(bl_voice)})
                except Exception as e:
                    logger.exception(
                        "BlacklistsConfigView.channels falhou guild=%s: %s", gid, e,
                    )
                    return await i.response.send_message(
                        embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
                    )

                await i.response.send_message(
                    embed=embeds.success("Blacklist de canais atualizada com sucesso."),
                    ephemeral=True,
                )

            sel.callback = cb
            view.add_item(sel)
            return await interaction.response.send_message(
                embed=embeds.info("Selecione os canais para alternar na blacklist:"),
                view=view,
                ephemeral=True,
            )


# ═════════════════════════════════════════════════════════
# Cog Principal
# ═════════════════════════════════════════════════════════
class SettingsSlash(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    def _fmt_boosters(self, items: list, key: str) -> str:
        none = "`Nenhum`"
        if not items:
            return none
        partes = []
        for it in items:
            if not isinstance(it, dict):
                continue
            kid = it.get(key)
            mult = it.get("multiplier", 1.0)
            if not kid:
                continue
            prefixo = "<@&" if key == "role_id" else "<#"
            partes.append(f"{prefixo}{kid}> (`{mult}x`)")
        if not partes:
            return none
        return _truncate(", ".join(partes))

    def _fmt_blacklist(self, items: list, is_role: bool) -> str:
        none = "`Nenhum`"
        if not items:
            return none
        prefixo = "<@&" if is_role else "<#"
        return _truncate(", ".join(f"{prefixo}{i}>" for i in items))

    async def create_main_embed(self, guild: discord.Guild) -> discord.Embed:
        cfg = await self.db.get_guild_settings(str(guild.id))
        premium = await self.db.is_premium(str(guild.id))

        def liga(valor) -> str:
            return "<:positive:1566274397466009691> Ligado" if valor else "<:negative:1566274395603738634> Desligado"

        canal = cfg.get("announce_channel")
        modo = cfg.get("announce_mode", "atual")
        aviso = {"off": "Desligado", "dm": "Na DM", "canal": f"Em <#{canal}>" if canal else "Sem canal definido"}.get(modo, "No canal da conversa")
        entrada = cfg.get("join_role_id")
        stack = "Acumulam" if _normalize_stack(cfg.get("stack_roles")) == "acumular" else "Só o mais alto"
        boosts = len(cfg.get("role_boosters") or []) + len(cfg.get("channel_boosters") or [])
        sem_xp = sum(len(cfg.get(c) or []) for c in ("blacklisted_roles", "blacklisted_text_channels", "blacklisted_voice_channels"))
        extras = [texto for ligado, texto in (
            (cfg.get("season_role_id"), f"Temporada: <@&{cfg.get('season_role_id')}>"),
            (cfg.get("prestige_level"), f"Prestígio: nível {cfg.get('prestige_level')}"),
            (cfg.get("dam_prize"), f"Represa: {cfg.get('dam_prize')} moedas"),
            (cfg.get("starboard_channel_id"), f"Destaques: <#{cfg.get('starboard_channel_id')}>"),
        ) if ligado]

        emb = embeds.base("<:y_suporte:1585486277640200262> Configurações do servidor", "Escolha uma categoria no menu abaixo para alterar.", footer_text=f"Poin · {guild.name}"[:2048])
        emb.add_field(name="⚡ XP por mensagem", value=f"**{cfg.get('min_xp', 15)} a {cfg.get('max_xp', 25)}** de XP\nEspera de {cfg.get('cooldown', 60)}s", inline=True)
        emb.add_field(name="<:y_novidades:1585486261278212207> Aviso de level up", value=aviso, inline=True)
        emb.add_field(name="<:y_usuario:1585488784206594089> Cargos", value=f"Nível: {stack.lower()}\nEntrada: " + (f"<@&{entrada}>" if entrada and entrada != "Nenhum" else "nenhum"), inline=True)
        emb.add_field(name="<:y_grafico:1585488787985797170> Semanal", value=liga(cfg.get("weekly_system")), inline=True)
        emb.add_field(name="<:y_som:1585488837625520163> XP em voz", value=liga(cfg.get("voice_enabled")), inline=True)
        emb.add_field(name="<:y_parceiro:1585486266441662474> Premium", value=liga(premium), inline=True)
        emb.add_field(name="<:y_grafico:1585488787985797170> Multiplicadores", value=f"Global {cfg.get('xp_multiplier') or 1}x · {boosts} por cargo ou canal", inline=True)
        emb.add_field(name="<:negative:1566274395603738634> Sem XP", value=f"{sem_xp} cargo(s) e canal(is)", inline=True)
        emb.add_field(name="<:y_presente:1585488794344493178> Extras (`/config`)", value="\n".join(extras) or "Nenhum ligado", inline=False)
        if guild.icon:
            emb.set_thumbnail(url=guild.icon.url)
        return emb

    async def create_levels_embed(self, guild: discord.Guild) -> discord.Embed:
        cfg = await self.db.get_guild_settings(str(guild.id))
        rewards = await self.db.get_level_rewards(str(guild.id))
        entrada = cfg.get("join_role_id")
        stack = "Acumulam" if _normalize_stack(cfg.get("stack_roles")) == "acumular" else "Só o mais alto"
        linhas = [f"Nível **{r['level_required']}** → <@&{r['role_id']}>" if r.get("role_id") else f"Nível **{r['level_required']}**" for r in rewards[:10]]
        if len(rewards) > 10:
            linhas.append(f"e mais {len(rewards) - 10}")

        def liga(valor) -> str:
            return "<:positive:1566274397466009691> Ligado" if valor else "<:negative:1566274395603738634> Desligado"

        emb = embeds.base("<:y_grafico:1585488787985797170> Níveis e cargos", "O que cada pessoa ganha ao subir de nível.")
        emb.add_field(name="<:y_presente:1585488794344493178> Recompensas", value="\n".join(linhas) or "Nenhuma ainda. Adicione pelo menu abaixo.", inline=False)
        emb.add_field(name="<:y_usuario:1585488784206594089> Cargos de nível", value=stack, inline=True)
        emb.add_field(name="<:y_bot:1585488834827784343> Cargo na entrada", value=f"<@&{entrada}>" if entrada and entrada != "Nenhum" else "Nenhum", inline=True)
        emb.add_field(name="\u200b", value="\u200b", inline=True)
        emb.add_field(name="<:y_grafico:1585488787985797170> Ranking semanal", value=liga(cfg.get("weekly_system")), inline=True)
        emb.add_field(name="<:negative:1566274395603738634> Perder XP ao sair", value=liga(cfg.get("coleave")), inline=True)
        return emb

    async def create_xp_embed(self, guild: discord.Guild) -> discord.Embed:
        cfg = await self.db.get_guild_settings(str(guild.id))
        return embeds.base(
            "⚡ XP por mensagem",
            f"**{cfg.get('min_xp', 15)} a {cfg.get('max_xp', 25)}** de XP por mensagem, a cada **{cfg.get('cooldown', 60)}s**.",
        )

    async def create_messages_embed(self, guild: discord.Guild) -> discord.Embed:
        cfg = await self.db.get_guild_settings(str(guild.id))
        emb = discord.Embed(title="<:y_suporte:1585486277640200262> Aviso de level up", color=embeds.SUCCESS)

        modo_raw = cfg.get("announce_mode", "atual")
        if modo_raw == "canal":
            modo_txt = "Canal Específico"
            ch = cfg.get("announce_channel")
            canal_str = f"<#{ch}>" if ch and str(ch).isdigit() else "`Não definido`"
        elif modo_raw == "off":
            modo_txt = "Desativado"
            canal_str = "—"
        elif modo_raw == "dm":
            modo_txt = "Mensagem Direta (DM)"
            canal_str = "—"
        else:
            modo_txt = "Canal Atual da Mensagem"
            canal_str = "—"

        estilo_raw = cfg.get("announce_type") or "modern"
        if estilo_raw == "modern":
            estilo = "<:y_parceiro:1585486266441662474> Moderno (V2)"
        elif estilo_raw == "text":
            estilo = "<:y_editar:1585488781035708517> Texto Puro"
        else:
            estilo = "🖼️ Embed Clássico"

        cor = cfg.get("announce_color") or "#F08742"
        titulo = (cfg.get("announce_title") or DEFAULT_TITLE).replace("```", "'''")
        msg = (cfg.get("announce_message") or DEFAULT_MSG).replace("```", "'''")

        campos = len(cfg.get("announce_fields") or [])
        rodape = "sem rodapé" if cfg.get("announce_footer_text") == "" else "com rodapé"
        avatar = "com avatar" if cfg.get("announce_show_avatar", True) else "sem avatar"
        emb.description = "Como o bot comemora quando alguém sobe de nível."
        emb.add_field(name="<:y_novidades:1585486261278212207> Envio", value=f"{modo_txt}{f' ({canal_str})' if modo_raw == 'canal' else ''}", inline=True)
        emb.add_field(name="<:y_editar:1585488781035708517> Estilo", value=estilo, inline=True)
        emb.add_field(name="🎨 Cor", value=f"`{cor}`", inline=True)
        emb.add_field(name="<:y_docs:1585486252973625426> Extras", value=f"{avatar.capitalize()} · {rodape} · {campos} campo(s)", inline=False)
        emb.add_field(name="Título", value=f"```{_truncate(titulo, 200)}```", inline=False)
        emb.add_field(name="Mensagem", value=f"```{_truncate(msg, 300)}```", inline=False)

        if formato_valido(cfg.get("announce_image")):
            emb.set_thumbnail(url=cfg["announce_image"])

        return emb

    async def create_multipliers_embed(self, guild: discord.Guild) -> discord.Embed:
        cfg = await self.db.get_guild_settings(str(guild.id))
        return embeds.base("<:y_parceiro:1585486266441662474> Multiplicadores [Premium]", "\n".join([
            f"<:y_site:1585486273995481158> **Global:** {cfg.get('xp_multiplier', 1.0)}x · 🎙️ **Voz:** {cfg.get('voice_multiplier', 1.0)}x",
            f"<:y_mod:1585486258589802517> **Cargos:** {self._fmt_boosters(cfg.get('role_boosters'), 'role_id')}",
            f"<:y_editar:1585488781035708517> **Canais:** {self._fmt_boosters(cfg.get('channel_boosters'), 'channel_id')}",
        ]), color=embeds.PREMIUM)

    async def create_voice_embed(self, guild: discord.Guild) -> discord.Embed:
        cfg = await self.db.get_guild_settings(str(guild.id))
        return embeds.base(
            "🎙️ XP por voz [Premium]",
            f"{'🟢 Ligado' if cfg.get('voice_enabled') else '🔴 Desligado'} · a cada **{cfg.get('voice_cooldown', 60)}s** "
            f"· mínimo de **{cfg.get('voice_min_users', 1)}** pessoa(s) na call",
            color=embeds.PREMIUM,
        )

    async def create_blacklists_embed(self, guild: discord.Guild) -> discord.Embed:
        cfg = await self.db.get_guild_settings(str(guild.id))
        return embeds.base("<:negative:1566274395603738634> Lista negra de XP", "\n".join([
            f"<:y_mod:1585486258589802517> **Cargos:** {self._fmt_blacklist(cfg.get('blacklisted_roles'), True)}",
            f"<:y_suporte:1585486277640200262> **Texto:** {self._fmt_blacklist(cfg.get('blacklisted_text_channels'), False)}",
            f"<:y_som:1585488837625520163> **Voz:** {self._fmt_blacklist(cfg.get('blacklisted_voice_channels'), False)}",
        ]), color=embeds.ERROR)

    @app_commands.command(name="dashboard", description="[Todos] Abre o painel web do Poin.")
    async def dashboard(self, interaction: discord.Interaction):
        membro = interaction.user
        gerencia = interaction.guild is not None and membro.guild_permissions.manage_guild
        url = f"{WEBSITE_URL}/dashboard/{interaction.guild.id}" if gerencia else f"{WEBSITE_URL}/meus-servidores"
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Abrir painel", url=url))
        await interaction.response.send_message(
            embed=embeds.info("O login fica salvo por 7 dias neste navegador.", title="Painel web"),
            view=view, ephemeral=True,
        )

    @app_commands.command(
        name="painel",
        description=locale_str(
            "[Admin] Abre o painel interativo de configurações do bot.",
            en="[Admin] Opens the interactive bot settings panel.",
        ),
    )
    @app_commands.check(is_admin_or_poinmod)
    async def painel(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Este comando só pode ser utilizado em servidores."),
                ephemeral=True,
            )
        embed = await self.create_main_embed(interaction.guild)
        await interaction.response.send_message(
            embed=embed, view=MainPanelView(interaction.user.id), ephemeral=True,
        )

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError,
    ):
        original = getattr(error, "original", error)

        async def _avisar(embed: discord.Embed):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(embed=embed, ephemeral=True)
                else:
                    await interaction.response.send_message(embed=embed, ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            return await _avisar(embeds.error(
                "Você não possui permissão para executar este comando "
                "(Requer cargo de moderador/administrador)."
            ))

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(embeds.warn(
                f"Comando em cooldown. Tente em {original.retry_after:.1f}s."
            ))

        await _avisar(embeds.error("Ocorreu um erro interno ao processar sua solicitação."))
        cmd = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: SettingsSlash | Cmd: /%s | User: %s | Guild: %s | %s",
            cmd,
            interaction.user.id,
            interaction.guild.id if interaction.guild else "DM",
            original,
        )


async def setup(bot):
    await bot.add_cog(SettingsSlash(bot))