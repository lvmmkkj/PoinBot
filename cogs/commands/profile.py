"""Perfil + card PNG de rank."""
import io
import os
import re
import textwrap
from pathlib import Path
import logging

import asyncio

import aiohttp
import discord
from discord import app_commands, ui
from discord.app_commands import locale_str
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

from shared import reputacao
from shared import badges as badges_extras
from shared.cache import emoji_image_cache, rank_card_cache
from shared.constants import xp_no_nivel
from shared.supabase_client import pode_personalizar
from utils import embeds, components as comp
from utils.imagem_url import baixar_imagem, checar_imagem_url
from utils.artes import bloqueio

logger = logging.getLogger(__name__)



# ─── Caminhos absolutos (não depende do CWD) ───
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_FONTS_DIR = _PROJECT_ROOT / "fonts"
_DECO_DIR = _PROJECT_ROOT / "deco"

_BASE_URL = (os.getenv("BASE_URL") or "https://poin.yngs.dev").rstrip("/")

# ─── Fallbacks de fonte (sistema + paths comuns) ───
_FONT_FALLBACKS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "C:\\Windows\\Fonts\\arialbd.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]

DEFAULT_BACKGROUNDS = {
    "Esconderijo de Madeira": f"{_BASE_URL}/static/img/backgrounds/default_1.jpg",
    "Margem do Rio": f"{_BASE_URL}/static/img/backgrounds/default_2.jpg",
    "Fogueira Estelar": f"{_BASE_URL}/static/img/backgrounds/default_3.jpg",
    "Caverna Mágica": f"{_BASE_URL}/static/img/backgrounds/default_4.jpg",
    "Varanda de Outono": f"{_BASE_URL}/static/img/backgrounds/default_5.jpg",
}

_DECO_NAMES = {
    "anjinho_deco": "Anjinho", "flores_deco": "Flores",
    "ninja_deco": "Ninja", "rgb_deco": "RGB",
    "gato_fome_deco": "Gato com Fome",
    "caveiras_azul_deco": "Caveiras Azuis",
    "caveiras_vermelho_deco": "Caveiras Vermelhas",
    "vampiro_deco": "Vampiro", "olho_deco": "Olho Místico",
    "fantasma_deco": "Fantasma", "espinhos_preto_deco": "Espinhos Pretos",
    "lua_branca_deco": "Lua Branca",
    "lua_vermelha_deco": "Lua Vermelha",
    "tarot_deco": "Tarot",
    "dragao_rosa_deco": "Dragão Rosa",
    "nuvem_deco": "Nuvem", "louros_deco": "Louros de Vitória",
    "rosas_brancas_deco": "Rosas Brancas",
    "rosas_pretas_deco": "Rosas Pretas",
    "outono_deco": "Outono",
    "folhas_outono_deco": "Folhas de Outono",
    "borboletas_deco": "Borboletas",
    "gatinho_listrado_deco": "Gatinho Listrado",
    "gatinha_lacinho_deco": "Gatinha de Lacinho",
    "gatinho_rosa_deco": "Gatinho Rosa",
    "coracoes_pixel_deco": "Corações Pixelated",
    "raiva_deco": "Raiva",
    "skill_issue_deco": "Skill Issue",
}

# arte de cada badge no card (assets/emojis)
_BADGE_ARTES = {"Staff": "badge_mod", "Bug": "badge_bug", "Beta": "badge_beta", "Premium": "badge_premium",
                "Dev": "badge_dev", "Apoiador": "badge_apoiador",
                "Campeão de Evento": "badge_evento", "Artista": "badge_artista", "Parceiro": "badge_parceiro"}

_BADGE_EMOJIS = {
    "Staff": "<:staff:1566274391774601277>",
    "Bug": "<:bug_hunter:1566274388846706788>",
    "Beta": "<:beta_user:1566274386892427284>",
    "Premium": "<:premium:1566274385025704088>",
    "Dev": "<:badge_dev:1585486283403436053>",
    "Apoiador": "<:y_apoiador:1585486245927059456>",
    "Campeão de Evento": "🏆",
    "Artista": "🎨",
    "Parceiro": "🤝",
}


class BadgeInfoView(discord.ui.View):
    def __init__(self, lang=None):
        super().__init__(timeout=180)

    @discord.ui.button(label="Badges & Conquistas", style=discord.ButtonStyle.secondary, emoji="🏅")
    async def info(self, interaction, button):
        await interaction.response.send_message(
            embed=embeds.base(
                "🏅 Informações sobre Badges",
                "As badges são selos de prestígio exibidos no seu card de perfil.\n\n"
                "<:staff:1566274391774601277> **Staff**: Equipe de suporte/moderação.\n"
                "<:bug_hunter:1566274388846706788> **Bug**: Caçadores de bugs ativos.\n"
                "<:beta_user:1566274386892427284> **Beta**: Membros antigos e testadores.\n"
                "<:premium:1566274385025704088> **Premium**: Apoiadores do bot.\n"
                "<:y_yngs_dev:1585486283403436053> **Dev**: Apenas o desenvolvedor.\n"
                "<:y_apoiador:1585486245927059456> **Apoiador**: Quem vota diariamente.\n"
                "🏆 **Campeão de Evento**: Venceu um evento da comunidade.\n"
                "🎨 **Artista**: Venceu concurso de arte ou tem arte no Poin.\n"
                "🤝 **Parceiro**: Servidores e criadores parceiros.",
                color=embeds.PRIMARY,
            ),
            ephemeral=True,
        )


class BadgeSelectView(discord.ui.View):
    def __init__(self, cog, user_id, guild_id, allowed, lang=None):
        super().__init__(timeout=180)
        self.cog = cog
        self.user_id = user_id
        self.guild_id = guild_id
        self.lang = lang

        all_badges = {
            "Staff": discord.SelectOption(label="Staff", value="Staff", emoji="<:staff:1566274391774601277>"),
            "Bug": discord.SelectOption(label="Bug", value="Bug", emoji="🐛"),
            "Beta": discord.SelectOption(label="Beta", value="Beta", emoji="<:beta_user:1566274386892427284>"),
            "Premium": discord.SelectOption(label="Premium", value="Premium", emoji="<:premium:1566274385025704088>"),
            "Dev": discord.SelectOption(label="Dev", value="Dev", emoji="👨‍💻"),
            "Apoiador": discord.SelectOption(label="Apoiador", value="Apoiador", emoji="<:y_parceiro:1585486266441662474>"),
            **{n: discord.SelectOption(label=n, value=n, emoji=_BADGE_EMOJIS[n])
               for n in ("Campeão de Evento", "Artista", "Parceiro")},
        }
        all_badges.update({n: discord.SelectOption(label=n, value=n, emoji="🏅") for n in badges_extras.EXTRAS})
        opcoes = [all_badges[b] for b in allowed if b in all_badges][:25]
        if not opcoes:
            opcoes = [discord.SelectOption(label="Nenhuma", value="none", emoji="<:negative:1566274395603738634>")]

        menu = discord.ui.Select(
            placeholder="Selecione até 3 badges para exibir...",
            min_values=1, max_values=min(3, len(opcoes)),
            options=opcoes,
        )
        menu.callback = self._callback
        self.menu = menu
        self.add_item(menu)

    async def _callback(self, interaction):
        if str(interaction.user.id) != self.user_id:
            return await interaction.response.send_message(
                embed=embeds.error("Você só pode alterar as badges do seu próprio perfil."),
                ephemeral=True,
            )

        selecionadas = list(self.menu.values)
        if "none" in selecionadas:
            selecionadas = []
        if ("Premium" in selecionadas
                and not await self.cog._check_premium(interaction.guild.id)):
            selecionadas.remove("Premium")

        perfil = await self.cog._get_profile(self.guild_id, self.user_id)
        perfil["selected_badges"] = ",".join(selecionadas) if selecionadas else None

        try:
            await self.cog.db.upsert_profile(perfil)
            badges_str = (
                " ".join(self.cog.badge_emojis.get(b, f"`{b}`") for b in selecionadas)
                or "Nenhuma"
            )
            await interaction.response.edit_message(
                embed=embeds.success(f"Badges atualizadas com sucesso: {badges_str}"),
                view=None,
            )
        except Exception as e:
            logger.error("Cog: Profile | BadgeSelectView | Falha ao atualizar badge", exc_info=e)
            await interaction.response.send_message(
                embed=embeds.error("Ocorreu um erro ao atualizar as badges. Tente novamente em instantes."),
                ephemeral=True,
            )


class AvatarDecorationView(discord.ui.View):
    def __init__(self, cog, user_id, guild_id, lang=None):
        super().__init__(timeout=180)
        self.cog = cog
        self.user_id = user_id
        self.guild_id = guild_id
        self.lang = lang
        self.pagina = 0

        none = discord.SelectOption(label="Nenhuma Moldura", value="none", emoji="<:negative:1566274395603738634>")
        self.pagina_1 = [
            none,
            discord.SelectOption(label="Anjinho", value="anjinho_deco", emoji="😇"),
            discord.SelectOption(label="Flores", value="flores_deco", emoji="🌸"),
            discord.SelectOption(label="Ninja", value="ninja_deco", emoji="🥷"),
            discord.SelectOption(label="RGB", value="rgb_deco", emoji="🌈"),
            discord.SelectOption(label="Gato com Fome", value="gato_fome_deco", emoji="😼"),
            discord.SelectOption(label="Caveiras Azuis", value="caveiras_azul_deco", emoji="💀"),
            discord.SelectOption(label="Caveiras Vermelhas", value="caveiras_vermelho_deco", emoji="<:y_fogo:1585488804310032395>"),
            discord.SelectOption(label="Vampiro", value="vampiro_deco", emoji="🧛"),
            discord.SelectOption(label="Olho Místico", value="olho_deco", emoji="👁️"),
            discord.SelectOption(label="Fantasma", value="fantasma_deco", emoji="👻"),
            discord.SelectOption(label="Espinhos Pretos", value="espinhos_preto_deco", emoji="🖤"),
            discord.SelectOption(label="Lua Branca", value="lua_branca_deco", emoji="🌕"),
            discord.SelectOption(label="Lua Vermelha", value="lua_vermelha_deco", emoji="🌑"),
            discord.SelectOption(label="Tarot", value="tarot_deco", emoji="🔮"),
        ]
        self.pagina_2 = [
            none,
            discord.SelectOption(label="Dragão Rosa", value="dragao_rosa_deco", emoji="🐉"),
            discord.SelectOption(label="Nuvem", value="nuvem_deco", emoji="☁️"),
            discord.SelectOption(label="Louros de Vitória", value="louros_deco", emoji="<:y_trofeu:1585488801344528384>"),
            discord.SelectOption(label="Rosas Brancas", value="rosas_brancas_deco", emoji="🤍"),
            discord.SelectOption(label="Rosas Pretas", value="rosas_pretas_deco", emoji="🖤"),
            discord.SelectOption(label="Outono", value="outono_deco", emoji="🍂"),
            discord.SelectOption(label="Folhas de Outono", value="folhas_outono_deco", emoji="🍁"),
            discord.SelectOption(label="Borboletas", value="borboletas_deco", emoji="🦋"),
            discord.SelectOption(label="Gatinho Listrado", value="gatinho_listrado_deco", emoji="🐱"),
            discord.SelectOption(label="Gatinha de Lacinho", value="gatinha_lacinho_deco", emoji="🎀"),
            discord.SelectOption(label="Gatinho Rosa", value="gatinho_rosa_deco", emoji="🐈"),
            discord.SelectOption(label="Corações Pixelated", value="coracoes_pixel_deco", emoji="<:y_apoiador:1585486245927059456>"),
            discord.SelectOption(label="Raiva", value="raiva_deco", emoji="💢"),
            discord.SelectOption(label="Skill Issue", value="skill_issue_deco", emoji="<:y_suporte:1585486277640200262>"),
        ]
        self._montar_menu()
        btn_a = discord.ui.Button(label="Página Anterior", style=discord.ButtonStyle.secondary, row=1)
        btn_p = discord.ui.Button(label="Próxima Página", style=discord.ButtonStyle.secondary, row=1)
        btn_a.callback = self._anterior
        btn_p.callback = self._proximo
        self.add_item(btn_a)
        self.add_item(btn_p)

    def _montar_menu(self):
        for item in list(self.children):
            if isinstance(item, discord.ui.Select):
                self.remove_item(item)
        opcoes = self.pagina_1 if self.pagina == 0 else self.pagina_2
        menu = discord.ui.Select(
            placeholder=f"Selecione uma moldura (Página {self.pagina + 1})...",
            min_values=1, max_values=1, options=opcoes, row=0,
        )
        menu.callback = self._callback
        self.menu = menu
        self.add_item(menu)

    async def _anterior(self, interaction):
        if str(interaction.user.id) != self.user_id:
            return await interaction.response.send_message(
                embed=embeds.error("Você só pode alterar a moldura do seu próprio perfil."),
                ephemeral=True,
            )
        self.pagina = max(0, self.pagina - 1)
        self._montar_menu()
        await interaction.response.edit_message(view=self)

    async def _proximo(self, interaction):
        if str(interaction.user.id) != self.user_id:
            return await interaction.response.send_message(
                embed=embeds.error("Você só pode alterar a moldura do seu próprio perfil."),
                ephemeral=True,
            )
        self.pagina = min(1, self.pagina + 1)
        self._montar_menu()
        await interaction.response.edit_message(view=self)

    async def _callback(self, interaction):
        if str(interaction.user.id) != self.user_id:
            return await interaction.response.send_message(
                embed=embeds.error("Você só pode alterar a moldura do seu próprio perfil."),
                ephemeral=True,
            )
        escolha = self.menu.values[0]
        valor = None if escolha == "none" else escolha
        label = escolha
        for opt in self.pagina_1 + self.pagina_2:
            if opt.value == escolha:
                label = opt.label
                break
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.cog.enviar_previa(
            interaction, {"avatar_decoration": valor},
            f"🎨 Moldura **{label}**." if valor else "<:negative:1566274395603738634> Remover a moldura.",
        )


PERFIL_VISUAL_PADRAO = {
    "color": None, "background_url": None, "opacity": 100, "blur": 0,
    "font_style": "Segoe UI Gras 700.ttf", "avatar_decoration": None,
}


class PreviaPerfilView(discord.ui.View):
    """Botões Salvar/Cancelar da prévia do card."""

    def __init__(self, cog, user_id, guild_id, mudancas: dict, descricao: str, exige_premium: bool):
        super().__init__(timeout=300)
        self.cog = cog
        self.user_id = str(user_id)
        self.guild_id = str(guild_id)
        self.mudancas = mudancas
        self.descricao = descricao
        self.exige_premium = exige_premium
        self.mensagem: discord.WebhookMessage | None = None

    async def interaction_check(self, interaction):
        if str(interaction.user.id) != self.user_id:
            await interaction.response.send_message(
                embed=embeds.error("Essa prévia é de outra pessoa."), ephemeral=True,
            )
            return False
        return True

    async def _fechar(self, interaction, embed):
        self.stop()
        await interaction.response.edit_message(embed=embed, attachments=[], view=None)

    @discord.ui.button(label="Salvar", style=discord.ButtonStyle.success, emoji="<:positive:1566274397466009691>")
    async def salvar(self, interaction: discord.Interaction, button):
        if self.exige_premium and not await self.cog._is_premium_buyer(self.guild_id, self.user_id):
            return await self._fechar(interaction, embeds.error(
                "<:y_gema:1585488812648173610> Este recurso é exclusivo para quem comprou o Premium para este servidor."
            ))
        try:
            perfil = await self.cog._get_profile(self.guild_id, self.user_id)
            perfil.update(self.mudancas)
            await self.cog.db.upsert_profile(perfil)
        except Exception as e:
            logger.error("Cog: Profile | prévia | falha ao salvar", exc_info=e)
            return await interaction.response.send_message(
                embed=embeds.error("Não consegui salvar agora. Tente de novo em instantes."),
                ephemeral=True,
            )
        await self._fechar(interaction, embeds.success(
            f"{self.descricao}\n\nSalvo! Veja o resultado com `/rank`."
        ))

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary, emoji="<:negative:1566274395603738634>")
    async def cancelar(self, interaction: discord.Interaction, button):
        await self._fechar(interaction, embeds.info("Nada foi alterado.", title="Cancelado"))

    async def on_timeout(self):
        if self.mensagem is not None:
            try:
                await self.mensagem.edit(
                    embed=embeds.info("A prévia expirou e nada foi alterado.", title="Prévia expirada"),
                    attachments=[], view=None,
                )
            except discord.HTTPException:
                pass


class BackgroundModal(discord.ui.Modal):
    def __init__(self, cog, author_id, guild_id):
        super().__init__(title="Plano de fundo via URL")
        self.cog = cog
        self.author_id = author_id
        self.guild_id = guild_id
        self.url_input = discord.ui.TextInput(
            label="URL da Imagem",
            placeholder="https://exemplo.com/imagem.png",
            required=True,
        )
        self.add_item(self.url_input)

    async def on_submit(self, interaction: discord.Interaction):
        url = self.url_input.value.strip()
        # O download pode levar alguns segundos; a interação expira em 3s sem defer
        await interaction.response.defer(ephemeral=True, thinking=True)
        # Mesma validação do site (formato, endereço público e Content-Type de imagem)
        erro = await asyncio.to_thread(checar_imagem_url, url)
        if erro:
            return await interaction.followup.send(embed=embeds.error(erro), ephemeral=True)
        await self.cog.enviar_previa(interaction, {"background_url": url}, "🖼️ Novo plano de fundo (link próprio).")


class BackgroundSelectView(discord.ui.View):
    def __init__(self, cog, author_id, guild_id, lang=None):
        super().__init__(timeout=120)
        self.cog = cog
        self.author_id = int(author_id)
        self.guild_id = guild_id
        self.lang = lang

        opcoes = [
            discord.SelectOption(label=nome, value=url, emoji="🖼️")
            for nome, url in DEFAULT_BACKGROUNDS.items()
        ]
        opcoes.append(discord.SelectOption(label="Personalizado (URL)", value="custom", emoji="<:y_site:1585486273995481158>"))
        opcoes.append(discord.SelectOption(label="Remover fundo", value="none", emoji="<:negative:1566274395603738634>"))

        menu = discord.ui.Select(placeholder="Escolha um plano de fundo...", options=opcoes)
        menu.callback = self._callback
        self.add_item(menu)

    async def interaction_check(self, interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                embed=embeds.error("Você só pode alterar o plano de fundo do seu próprio perfil."),
                ephemeral=True,
            )
            return False
        return True

    async def _callback(self, interaction: discord.Interaction):
        escolha = interaction.data["values"][0]

        if escolha == "custom":
            modal = BackgroundModal(self.cog, str(self.author_id), self.guild_id)
            return await interaction.response.send_modal(modal)

        await interaction.response.defer(ephemeral=True, thinking=True)
        if escolha == "none":
            await self.cog.enviar_previa(interaction, {"background_url": None}, "<:negative:1566274395603738634> Remover o plano de fundo.")
        else:
            nome = next((n for n, u in DEFAULT_BACKGROUNDS.items() if u == escolha), "Fundo")
            await self.cog.enviar_previa(interaction, {"background_url": escolha}, f"🖼️ Plano de fundo **{nome}**.")


FONTES = {
    "Segoe UI Gras 700.ttf": "🎮 Clássica (Segoe UI)", "Orbitron-Medium.ttf": "🚀 Futurista (Orbitron)",
    "Montserrat-Medium.ttf": "💼 Moderna (Montserrat)", "Fredoka-Medium.ttf": "🎈 Divertida (Fredoka)",
    "Orbitron-Black.ttf": "🌆 Cyberpunk (Orbitron Black)", "PlayfairDisplay-Bold.ttf": "👑 Elegante (Playfair)",
    "MPLUSRounded1c-Bold.ttf": "🌸 Anime (M PLUS Rounded)", "Minecraftia-Regular.ttf": "⛏️ Minecraft (Minecraftia)",
    "DancingScript-Bold.ttf": "✍️ Cursiva (Dancing Script)", "Poppins-Bold.ttf": "✨ Minimalista (Poppins)",
    "PressStart2P-Regular.ttf": "👾 Retrô (Press Start 2P)", "UnifrakturCook-Bold.ttf": "🦇 Gótica (UnifrakturCook)",
    "JetBrainsMono-Bold.ttf": "💻 Geek (JetBrains Mono)", "Baloo2-Bold.ttf": "🧸 Fofa (Baloo 2)",
}


async def _erro_editar(interaction: discord.Interaction, erro: Exception) -> None:
    logger.error("Cog: Profile | /perfil editar | %s", interaction.user.id, exc_info=erro)
    envio = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    try:
        await envio(embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True)
    except discord.HTTPException:
        pass


class CampoPerfilModal(discord.ui.Modal):
    """Um campo de texto que chama o método do cog com o valor."""

    def __init__(self, titulo: str, aplicar, **campo):
        super().__init__(title=titulo)
        self.aplicar = aplicar
        self.campo = discord.ui.TextInput(label=titulo, **campo)
        self.add_item(self.campo)

    async def on_submit(self, interaction: discord.Interaction):
        await self.aplicar(interaction, self.campo.value)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        await _erro_editar(interaction, error)


class EditarPerfilView(discord.ui.View):
    def __init__(self, cog, guild_id):
        super().__init__(timeout=600)
        self.cog = cog
        for rotulo, emoji, destino in (("Card no site", "🖼️", guild_id), ("Página pública", "<:y_site:1585486273995481158>", "global")):
            self.add_item(discord.ui.Button(label=rotulo, emoji=emoji, url=f"{_BASE_URL}/meu-perfil?guild_id={destino}", row=2))

    async def on_error(self, interaction: discord.Interaction, error: Exception, item):
        await _erro_editar(interaction, error)

    @discord.ui.button(label="Bio", emoji="<:y_editar:1585488781035708517>", style=discord.ButtonStyle.primary, row=0)
    async def bio(self, interaction: discord.Interaction, _):
        await interaction.response.send_modal(CampoPerfilModal(
            "Sua biografia", self.cog.bio, max_length=120, style=discord.TextStyle.paragraph,
        ))

    @discord.ui.button(label="Insígnias", emoji="🏅", style=discord.ButtonStyle.primary, row=0)
    async def badge(self, interaction: discord.Interaction, _):
        await self.cog.badge(interaction)

    @discord.ui.button(label="Voltar ao padrão", emoji="♻️", style=discord.ButtonStyle.secondary, row=0)
    async def resetar(self, interaction: discord.Interaction, _):
        await self.cog.resetar(interaction)

    @discord.ui.button(label="💎 Cor", style=discord.ButtonStyle.secondary, row=1)
    async def cor(self, interaction: discord.Interaction, _):
        await interaction.response.send_modal(CampoPerfilModal("Cor do card", self.cog.cor, placeholder="#FF5733", max_length=7))

    @discord.ui.button(label="💎 Fonte", style=discord.ButtonStyle.secondary, row=1)
    async def fonte(self, interaction: discord.Interaction, _):
        menu = discord.ui.Select(placeholder="Escolha a fonte", options=[
            discord.SelectOption(label=nome, value=arquivo) for arquivo, nome in FONTES.items()
        ])

        async def escolher(i: discord.Interaction):
            await self.cog.fonte(i, menu.values[0])

        menu.callback = escolher
        view = discord.ui.View(timeout=300)
        view.add_item(menu)
        await interaction.response.send_message(view=view, ephemeral=True)

    @discord.ui.button(label="💎 Fundo", style=discord.ButtonStyle.secondary, row=1)
    async def fundo(self, interaction: discord.Interaction, _):
        await self.cog.fundo(interaction)

    @discord.ui.button(label="💎 Opacidade", style=discord.ButtonStyle.secondary, row=1)
    async def opacidade(self, interaction: discord.Interaction, _):
        await interaction.response.send_modal(CampoPerfilModal(
            "Opacidade do fundo (0 a 100)", self.cog.opacidade, placeholder="80", max_length=3,
        ))

    @discord.ui.button(label="💎 Moldura", style=discord.ButtonStyle.secondary, row=1)
    async def moldura(self, interaction: discord.Interaction, _):
        await self.cog.moldura(interaction)


class ProfileCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.badge_emojis = dict(_BADGE_EMOJIS)

    async def _check_premium(self, guild_id) -> bool:
        return await self.db.is_premium(str(guild_id))

    async def _is_premium_buyer(self, guild_id, user_id) -> bool:
        """Verifica se o usuário é o comprador do Premium no servidor."""
        info = await self.db.get_premium_info(str(guild_id))
        guild = self.bot.get_guild(int(guild_id))
        return pode_personalizar(info, user_id, guild.owner_id if guild else None)

    async def _posicoes(self, gid: str, exp: int, weekly: int) -> tuple[int, int]:
        """Posição no ranking geral e semanal: 1 + quantos têm mais XP."""
        posicoes = []
        for coluna, valor in (("exp", exp), ("weekly_exp", weekly)):
            try:
                res = await self.db._run(
                    lambda c=coluna, v=valor: self.bot.supabase.table("user_levels")
                    .select("user_id", count="exact").eq("guild_id", gid)
                    .gt(c, v).limit(1).execute()
                )
                posicoes.append((res.count or 0) + 1)
            except Exception:
                posicoes.append(1)
        return posicoes[0], posicoes[1]

    async def _card_previa(self, member, gid: str, perfil: dict, locale=None) -> io.BytesIO:
        """Gera o card com um perfil ainda não salvo (para a prévia)."""
        uid = str(member.id)
        try:
            dados = await self.db.get_user_level(gid, uid) or {}
        except Exception:
            dados = {}
        badges = (
            [b.strip() for b in perfil["selected_badges"].split(",") if b.strip()]
            if perfil.get("selected_badges") else []
        )
        server_rank, weekly_rank = await self._posicoes(
            gid, int(dados.get("exp") or 0), int(dados.get("weekly_exp") or 0),
        )
        return await self._gerar_card(
            member, int(dados.get("exp") or 0), int(dados.get("level") or 0),
            int(dados.get("weekly_exp") or 0), server_rank, weekly_rank,
            perfil, badges, int(dados.get("streak") or 0), locale,
        )

    async def enviar_previa(
        self, interaction: discord.Interaction, mudancas: dict, descricao: str,
        exige_premium: bool = True,
    ):
        """Mostra o card com as mudanças e pede confirmação antes de salvar.
        A interação já precisa ter sido respondida (defer)."""
        gid, uid = str(interaction.guild.id), str(interaction.user.id)
        if await asyncio.to_thread(bloqueio, self.bot.supabase, uid):
            return await interaction.followup.send(embed=embeds.error("Seu perfil está bloqueado para edição por uso indevido."), ephemeral=True)
        perfil = dict(await self._get_profile(gid, uid))
        perfil.update(mudancas)
        view = PreviaPerfilView(self, uid, gid, mudancas, descricao, exige_premium)
        try:
            buf = await self._card_previa(interaction.user, gid, perfil, interaction.locale)
        except Exception as e:
            logger.error("Cog: Profile | prévia | falha ao gerar card", exc_info=e)
            buf = None
        embed = embeds.info(
            f"{descricao}\n\nConfira a prévia e clique em **Salvar** para aplicar. "
            "Nada muda até você confirmar.",
            title="👀 Prévia do card",
        )
        if buf is not None:
            embed.set_image(url="attachment://previa.png")
            msg = await interaction.followup.send(
                embed=embed, file=discord.File(buf, filename="previa.png"),
                view=view, ephemeral=True, wait=True,
            )
        else:
            embed.description += "\n\n*(Não consegui gerar a imagem da prévia agora.)*"
            msg = await interaction.followup.send(embed=embed, view=view, ephemeral=True, wait=True)
        view.mensagem = msg

    async def _get_profile(self, guild_id, user_id) -> dict:
        perfil = await self.db.get_profile(guild_id, user_id)
        if perfil:
            return perfil
        # ─── FIX: default inclui font_style (evita None no _gerar_card) ───
        default = {
            "guild_id": guild_id, "user_id": user_id,
            "color": None, "background_url": None, "opacity": 100,
            "font_style": "Segoe UI Gras 700.ttf",
            "selected_badges": None,
            "bio": "Use /perfil editar para escrever sua biografia.",
            "avatar_decoration": None,
            "blur": 0,
        }
        try:
            await self.db.upsert_profile(default)
        except Exception as e:
            logger.error("Cog: Profile | _get_profile | Falha ao criar perfil padrão", exc_info=e)
        return default

    # ═══════════════════════════════════════════════════════
    # Helpers de download (session opcional)
    # ═══════════════════════════════════════════════════════
    async def _fetch_avatar(
        self, session: aiohttp.ClientSession, member: discord.Member,
    ) -> Image.Image:
        try:
            url = str(member.display_avatar.with_size(128).url)
            async with session.get(url) as r:
                if r.status == 200:
                    data = await r.read()
                    return Image.open(io.BytesIO(data)).convert("RGBA")
        except Exception:
            pass
        return Image.new("RGBA", (110, 110), (70, 70, 80, 255))

    async def _baixar_emoji(
        self, session: aiohttp.ClientSession | None, emoji_str: str,
    ) -> io.BytesIO | None:
        match = re.search(r"<a?:.+?:(\d+)>", emoji_str)
        if not match:
            return None
        eid = match.group(1)

        cached = emoji_image_cache.get(eid)
        if cached is not None:
            return io.BytesIO(cached)

        url = f"https://cdn.discordapp.com/emojis/{eid}.png?size=128"
        try:
            if session is None:
                async with aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as s:
                    async with s.get(url) as resp:
                        if resp.status == 200:
                            data = await resp.read()
                            emoji_image_cache.set(eid, data)
                            return io.BytesIO(data)
            else:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        emoji_image_cache.set(eid, data)
                        return io.BytesIO(data)
        except Exception as e:
            print(f"[profile] _baixar_emoji falhou para {eid}: {e}")
        return None

    async def _fetch_bg(
        self, session: aiohttp.ClientSession, bg_url: str,
    ) -> Image.Image | None:
        try:
            # Fundos escolhidos no site são salvos como caminho relativo
            if bg_url.startswith("/static/"):
                local = (_PROJECT_ROOT / bg_url.lstrip("/")).resolve()
                if _PROJECT_ROOT / "static" in local.parents and local.is_file():
                    return Image.open(local).convert("RGBA")
                bg_url = _BASE_URL + bg_url
            return await baixar_imagem(session, bg_url)
        except Exception as e:
            logger.error(f"Cog: Profile | _gerar_card | Falha ao baixar bg: {bg_url[:60]}", exc_info=e)
        return None

    # ═══════════════════════════════════════════════════════
    # Geração do card
    # ═══════════════════════════════════════════════════════
    def _load_font(self, font_file: str, tamanho: int) -> ImageFont.FreeTypeFont:
        """Carrega fonte com fallback pra fontes do sistema."""
        # 1. Fontes do projeto
        for nome in (font_file, "Segoe UI Gras 700.ttf"):
            p = _FONTS_DIR / nome
            if p.exists():
                try:
                    return ImageFont.truetype(str(p), tamanho)
                except OSError as e:
                    print(f"[card font] falha ao carregar {p}: {e}")
                    continue

        # 2. Fallbacks do sistema
        for path in _FONT_FALLBACKS:
            try:
                return ImageFont.truetype(path, tamanho)
            except OSError:
                continue

        # 3. DejaVu via search path do PIL
        for nome in ("DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
            try:
                return ImageFont.truetype(nome, tamanho)
            except OSError:
                continue

        if not getattr(self, "_avisou_font", False):
            print(f"[card font] ⚠️ Nenhuma TTF encontrada em {_FONTS_DIR} nem no sistema")
            self._avisou_font = True
        return ImageFont.load_default()

    async def _reputacao(self, guild_id: int, user_id: int) -> int:
        try:
            return await asyncio.to_thread(reputacao.total, self.bot.supabase, guild_id, user_id)
        except Exception as e:
            logger.warning("Cog: Profile | reputação indisponível: %s", e)
            return 0

    async def _gerar_card(
        self, member, exp, level, weekly,
        server_rank, weekly_rank, profile, badges, streak, lang=None,
    ):
        W, H = 930, 280
        card = Image.new("RGBA", (W, H), (25, 25, 30, 255))
        draw = ImageDraw.Draw(card)

        accent = profile.get("color") or "#3498DB"
        if not accent.startswith("#"):
            accent = f"#{accent}"
        opacity = profile.get("opacity", 100)
        bg_url = profile.get("background_url")
        font_file = profile.get("font_style") or "Segoe UI Gras 700.ttf"
        bio = profile.get("bio", "") or ""
        deco = profile.get("avatar_decoration")
        blur = profile.get("blur", 0) or 0

        # ─── Resolve bg local (se for /static/) ───
        bg_image: Image.Image | None = None
        if bg_url and bg_url.startswith("/"):
            local_path = _PROJECT_ROOT / bg_url.lstrip("/")
            if local_path.exists():
                try:
                    with Image.open(local_path) as img:
                        bg_image = img.convert("RGBA")
                except Exception as e:
                    logger.error("Cog: Profile | _gerar_card | Falha ao abrir bg local", exc_info=e)
            if not bg_image:
                bg_url = f"{_BASE_URL}{bg_url}"

        # ═══════════════════════════════════════════════════════
        # ─── FIX: UMA session pra todos os downloads ───
        # ═══════════════════════════════════════════════════════
        avatar_img: Image.Image | None = None
        emoji_imgs: dict[str, io.BytesIO | None] = {}

        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=10),
        ) as session:
            # Background externo
            if bg_url and not bg_image:
                bg_image = await self._fetch_bg(session, bg_url)

            # Avatar
            avatar_img = await self._fetch_avatar(session, member)

            # Emojis (badges)
            for b in badges[:3]:
                arte = _PROJECT_ROOT / "assets" / "emojis" / f"{_BADGE_ARTES.get(b.strip(), '')}.png"
                if arte.is_file():
                    emoji_imgs[b] = io.BytesIO(arte.read_bytes())
                    continue
                extra = badges_extras.EXTRAS.get(b.strip())
                if extra:
                    async with session.get(extra["url"]) as resp:
                        emoji_imgs[b] = io.BytesIO(await resp.read()) if resp.status == 200 else None
                    continue
                emoji_str = self.badge_emojis.get(b, "")
                emoji_imgs[b] = await self._baixar_emoji(session, emoji_str)

        # ─── Background ───
        if bg_image:
            try:
                bg_fit = ImageOps.fit(bg_image, (W, H), Image.Resampling.LANCZOS)
                if blur > 0:
                    bg_fit = bg_fit.filter(ImageFilter.GaussianBlur(blur))
                if opacity < 100:
                    alpha = bg_fit.getchannel("A").point(
                        lambda p: int(p * opacity / 100),
                    )
                    bg_fit.putalpha(alpha)

                card = Image.alpha_composite(card, bg_fit)
                overlay_escuro = Image.new("RGBA", (W, H), (15, 15, 22, 120))
                card = Image.alpha_composite(card, overlay_escuro)
            except Exception as e:
                logger.error("Cog: Profile | _gerar_card | Falha ao aplicar bg", exc_info=e)

        draw = ImageDraw.Draw(card)

        # ─── Painéis (Glassmorphism) ───
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.rounded_rectangle((25, 20, 675, 250), radius=16, fill=(15, 15, 22, 170))
        od.rounded_rectangle((695, 20, 905, 250), radius=16, fill=(15, 15, 22, 170))
        od.rounded_rectangle((715, 75, 885, 135), radius=8, fill=(25, 25, 35, 210))
        od.rounded_rectangle((715, 165, 885, 225), radius=8, fill=(25, 25, 35, 210))

        card = Image.alpha_composite(card, overlay)
        draw = ImageDraw.Draw(card)

        # ─── Avatar ───
        if avatar_img is None:
            avatar_img = Image.new("RGBA", (110, 110), (70, 70, 80, 255))
        avatar_img = avatar_img.resize((110, 110), Image.Resampling.LANCZOS)
        mask = Image.new("L", (110, 110), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 110, 110), fill=255)
        card.paste(avatar_img, (55, 60), mask)

        # ─── Moldura ───
        if deco:
            deco_path = _DECO_DIR / f"{deco}.png"
            if deco_path.exists():
                try:
                    with Image.open(deco_path) as d:
                        d = d.convert("RGBA").resize(
                            (130, 130), Image.Resampling.LANCZOS,
                        )
                        card.paste(d, (45, 50), d)
                except Exception as e:
                    logger.error(f"Cog: Profile | _gerar_card | Falha moldura {deco}", exc_info=e)

        # ─── Fontes ───
        f_large = self._load_font(font_file, 26)
        f_medium = self._load_font(font_file, 22)
        f_small = self._load_font(font_file, 14)
        f_number = self._load_font(font_file, 28)
        f_bio = self._load_font(font_file, 15)

        # ─── Nome ───
        nome = (
            member.display_name[:14] + "..."
            if len(member.display_name) > 16
            else member.display_name
        )
        draw.text((185, 45), nome, fill="white", font=f_large)

        # ─── Bio ───
        y = 82
        for linha in textwrap.wrap(bio, width=38)[:2]:
            draw.text((185, y), linha, fill="#CCCCCC", font=f_bio)
            y += 18

        # ─── Badges ───
        bx, by = 510, 45
        for b in badges[:3]:
            draw.rounded_rectangle(
                (bx, by, bx + 45, by + 30), radius=6,
                fill=(40, 40, 55, 200),
            )
            img_data = emoji_imgs.get(b)
            if img_data:
                try:
                    with Image.open(img_data) as e_img:
                        e_img = e_img.resize(
                            (35, 35), Image.Resampling.LANCZOS,
                        ).convert("RGBA")
                        card.paste(e_img, (bx + 5, by - 2), e_img)
                except Exception:
                    pass
            bx += 52

        # ─── Recria draw (paste pode ter invalidado) ───
        draw = ImageDraw.Draw(card)

        # ─── Stats ───
        draw.text((185, 125), "RANK ATUAL", fill=(170, 170, 170), font=f_small)
        draw.text((185, 152), f"#{server_rank}", fill=accent, font=f_medium)
        draw.text((350, 125), "RANK SEMANAL", fill=(170, 170, 170), font=f_small)
        draw.text((350, 152), f"#{weekly_rank}", fill="white", font=f_medium)

        draw.text((515, 125), "STREAK", fill=(170, 170, 170), font=f_small)
        draw.text((515, 152), f"{streak} dias", fill="white", font=f_medium)

        dentro, necessario = xp_no_nivel(exp, level)
        draw.text((725, 45), "NÍVEL", fill=(170, 170, 170), font=f_small)
        draw.text((800, 105), str(level), fill=accent, font=f_number, anchor="mm")
        draw.text((725, 138), "EXP", fill=(170, 170, 170), font=f_small)
        draw.text(
            (800, 195), f"{dentro} / {necessario}",
            fill="white", font=f_medium, anchor="mm",
        )

        # ─── Barra de progresso ───
        bx_, by_, bw, bh = 25, 260, 880, 10
        draw.rounded_rectangle(
            (bx_, by_, bx_ + bw, by_ + bh), radius=5, fill=(40, 40, 50),
        )
        pct = min(dentro / necessario, 1.0) if necessario > 0 else 0
        preench = int(bw * pct)
        if preench > 0:
            draw.rounded_rectangle(
                (bx_, by_, bx_ + preench, by_ + bh), radius=5, fill=accent,
            )

        out = io.BytesIO()
        card.convert("RGB").save(out, format="PNG")
        out.seek(0)
        return out

    # ═══════════════════════════════════════════════════════
    # Comandos
    # ═══════════════════════════════════════════════════════
    profile_group = app_commands.Group(
        name="perfil",
        description=locale_str("Gerenciar perfil", en="Manage profile"),
        guild_only=True,
    )

    @profile_group.command(
        name="ver",
        description=locale_str("[Todos] Perfil completo: insígnias, sequência e posição global.", en="[Everyone] Shows the full profile."),
    )
    @app_commands.guild_only()
    @app_commands.describe(membro=locale_str("Membro (padrão: você)", en="Member (default: you)"))
    async def ver(self, interaction, membro: discord.Member = None):
        if not interaction.guild:
            return
        alvo = membro or interaction.user
        gid, uid = str(interaction.guild.id), str(alvo.id)
        await interaction.response.defer()

        # ─── Dados de nível ───
        try:
            dados = await self.db.get_user_level(gid, uid)
        except Exception:
            dados = None

        exp = int(dados.get("exp") or 0) if dados else 0
        nivel = int(dados.get("level") or 0) if dados else 0
        weekly = int(dados.get("weekly_exp") or 0) if dados else 0
        streak = int(dados.get("streak") or 0) if dados else 0

        # ─── XP Global + rank global ───
        global_xp = await self.db.get_global_xp(uid)
        global_rank = 0
        if global_xp > 0:
            try:
                res_global = await self.db._run(
                    lambda: self.bot.supabase.table("global_ranking")
                    .select("user_id", count="exact")
                    .gt("total_xp", global_xp).execute()
                )
                global_rank = (res_global.count or 0) + 1
            except Exception:
                pass

        # ─── Rank do servidor ───
        server_rank = 0
        try:
            meus = await self.db.get_user_level(gid, uid) or {}  # sem XP também tem posição, como no /rank
            exp, weekly = int(meus.get("exp") or 0), int(meus.get("weekly_exp") or 0)
            server_rank = (await self._posicoes(gid, exp, weekly))[0]
        except Exception as e:
            logger.error(f"Cog: Profile | /perfil ver | {uid}", exc_info=e)

        perfil = await self._get_profile(gid, uid)
        selected = perfil.get("selected_badges")
        badges_str = (
            " ".join(
                self.badge_emojis.get(b.strip(), f"`{b.strip()}`")
                for b in selected.split(",") if b.strip()
            )
            if selected else "Nenhuma selecionada"
        )

        deco_raw = perfil.get("avatar_decoration")
        deco = (
            "Sem moldura"
            if not deco_raw or deco_raw == "none"
            else _DECO_NAMES.get(deco_raw, deco_raw)
        )

        # ─── Cor ───
        cor = alvo.color if alvo.color.value != 0 else discord.Color.blue()
        if perfil.get("color"):
            try:
                cor = discord.Color(int(perfil["color"].replace("#", ""), 16))
            except ValueError:
                pass
        cor_int = cor if isinstance(cor, int) else cor.value

        # ─── Barra ───
        dentro, necessario = xp_no_nivel(exp, nivel)
        pct = min(1.0, dentro / necessario) if necessario > 0 else 0
        preenchido = int(pct * 14)
        barra = "▰" * preenchido + "▱" * (14 - preenchido)

        rank_txt = server_rank if server_rank else "?"
        global_rank_txt = global_rank if global_rank else "?"
        global_xp_txt = f"{global_xp:,}"
        bio = perfil.get("bio", "Nenhuma biografia definida.")

        # ─── Layout ───
        c = comp.container(accent=cor_int)
        c.add_item(comp.text(
            f"## {alvo.display_name}\n*{bio}*"
        ))

        progresso_txt = (
            f"**Nível** `{nivel}`\n"
                f"**Reputação** `{await self._reputacao(interaction.guild_id, alvo.id)}`\n"
            f"**XP** `{dentro}/{necessario}`\n"
            f"{barra} **{round(pct * 100)}%**"
        )
        if alvo.display_avatar:
            c.add_item(comp.section(progresso_txt, comp.thumb(alvo.display_avatar.url)))
        else:
            c.add_item(comp.text(progresso_txt))

        c.add_item(comp.separator())
        c.add_item(comp.text(
            f"<:y_trofeu:1585488801344528384> Servidor **#{rank_txt}** · 🌎 Global **#{global_rank_txt}** ({global_xp_txt} XP)\n"
            f"📅 **{weekly}** XP na semana · <:y_fogo:1585488804310032395> **{streak}** dia(s) seguidos\n"
            f"🏅 {badges_str}" + (f" · 🖼️ {deco}" if deco != "Sem moldura" else "")
        ))

        bg = perfil.get("background_url")
        if bg:
            if bg.startswith("/"):
                bg = f"{_BASE_URL}{bg}"
            try:
                c.add_item(comp.separator())
                c.add_item(comp.gallery(bg))
            except Exception as e:
                print(f"[profile ver] gallery erro: {e}")
                c.add_item(comp.text("*Erro ao carregar o plano de fundo.*"))
        conq = self.bot.get_cog("Conquistas")
        if conq is not None:
            try:
                from cogs.conquistas import BotaoConquistas
                feitas, total = await conq.contagem(gid, uid)
                c.add_item(comp.separator())
                c.add_item(ui.ActionRow(BotaoConquistas(alvo.id, f"Conquistas ({feitas}/{total})")))
            except Exception as e:
                logger.warning("[profile ver] botão conquistas: %s", e)

        view = ui.LayoutView(timeout=None)
        view.add_item(c)
        await interaction.followup.send(view=view)

    @profile_group.command(
        name="rank",
        description=locale_str("[Todos] Seu card em imagem: nível, XP e posição.", en="[Everyone] Shows the visual rank card."),
    )
    @app_commands.guild_only()
    @app_commands.describe(membro=locale_str("Membro (padrão: você)", en="Member (default: you)"))
    @app_commands.checks.cooldown(1, 5.0, key=lambda i: (i.guild_id, i.user.id))
    async def rank(self, interaction, membro: discord.Member = None):
        if not interaction.guild:
            return
        alvo = membro or interaction.user
        gid, uid = str(interaction.guild.id), str(alvo.id)
        await interaction.response.defer()

        try:
            dados = await self.db.get_user_level(gid, uid)
        except Exception:
            dados = None

        exp = int(dados.get("exp") or 0) if dados else 0
        nivel = int(dados.get("level") or 0) if dados else 0
        weekly = int(dados.get("weekly_exp") or 0) if dados else 0
        streak = int(dados.get("streak") or 0) if dados else 0

        perfil = await self._get_profile(gid, uid)
        badges = (
            [b.strip() for b in perfil["selected_badges"].split(",") if b.strip()]
            if perfil.get("selected_badges") else []
        )

        # ─── FIX: cache key inclui locale ───
        cache_key = (
            f"rank:{gid}:{uid}:{exp}:{nivel}:{weekly}:{streak}:"
            f"{perfil.get('bio')}:{perfil.get('color')}:{perfil.get('background_url')}:"
            f"{perfil.get('avatar_decoration')}:{perfil.get('font_style')}:"
            f"{perfil.get('opacity')}:{perfil.get('blur')}:{perfil.get('selected_badges')}:"
            f"{interaction.locale}"
        )
        cached_bytes = rank_card_cache.get(cache_key)
        if cached_bytes is not None:
            return await interaction.followup.send(
                file=discord.File(io.BytesIO(cached_bytes), filename="rank.png"),
                view=BadgeInfoView(interaction.locale),
            )

        server_rank, weekly_rank = await self._posicoes(gid, exp, weekly)

        buf = await self._gerar_card(
            alvo, exp, nivel, weekly,
            server_rank, weekly_rank, perfil, badges, streak,
            interaction.locale,
        )
        buf_bytes = buf.getvalue()
        rank_card_cache.set(cache_key, buf_bytes)
        buf.seek(0)
        await interaction.followup.send(
            file=discord.File(buf, filename="rank.png"),
            view=BadgeInfoView(interaction.locale),
        )

    async def badge(self, interaction):
        if not interaction.guild:
            return
        gid, uid = str(interaction.guild.id), str(interaction.user.id)
        await interaction.response.defer(ephemeral=True)
        res = await self.db._run(
            lambda: self.bot.supabase.table("user_badges")
            .select("badge_name").eq("user_id", uid).execute()
        )
        permitidas = [r["badge_name"] for r in res.data] if res.data else []
        if not permitidas:
            return await interaction.followup.send(
                embed=embeds.error("Você não possui nenhuma badge para selecionar."),
                ephemeral=True,
            )
        view = BadgeSelectView(self, uid, gid, permitidas, interaction.locale)
        await interaction.followup.send(
            embed=embeds.info(
                "Escolha quais badges deseja exibir no seu perfil:",
                title="🏅 Badges",
            ),
            view=view,
            ephemeral=True,
        )

    async def bio(self, interaction, texto: str):
        if not interaction.guild:
            return
        await interaction.response.defer(ephemeral=True)
        if len(texto) > 120:
            return await interaction.followup.send(
                embed=embeds.error("Sua biografia não pode exceder 120 caracteres."),
                ephemeral=True,
            )
        gid, uid = str(interaction.guild.id), str(interaction.user.id)
        if await asyncio.to_thread(bloqueio, self.bot.supabase, uid):
            return await interaction.followup.send(embed=embeds.error("Seu perfil está bloqueado para edição por uso indevido."), ephemeral=True)
        perfil = await self._get_profile(gid, uid)
        perfil["bio"] = texto
        try:
            await self.db.upsert_profile(perfil)
            await interaction.followup.send(
                embed=embeds.success(f"Biografia atualizada para:\n*{texto}*"),
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"Cog: Profile | bio | {uid}", exc_info=e)
            await interaction.followup.send(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."),
                ephemeral=True,
            )

    async def moldura(self, interaction):
        if not interaction.guild:
            return
        await interaction.response.defer(ephemeral=True)
        if not await self._is_premium_buyer(interaction.guild.id, interaction.user.id):
            return await interaction.followup.send(
                embed=embeds.error(
                    "<:y_gema:1585488812648173610> Este recurso é exclusivo para quem comprou o Premium para este servidor."
                ),
                ephemeral=True,
            )
        view = AvatarDecorationView(
            self, str(interaction.user.id), str(interaction.guild.id),
            interaction.locale,
        )
        await interaction.followup.send(
            embed=embeds.info("Selecione a moldura do seu avatar:", title="🎨 Molduras"),
            view=view,
            ephemeral=True,
        )

    async def cor(self, interaction, cor: str):
        if not interaction.guild:
            return
        await interaction.response.defer(ephemeral=True)
        if not await self._is_premium_buyer(interaction.guild.id, interaction.user.id):
            return await interaction.followup.send(
                embed=embeds.error(
                    "<:y_gema:1585488812648173610> Este recurso é exclusivo para quem comprou o Premium para este servidor."
                ),
                ephemeral=True,
            )
        cor = cor.strip()
        if not re.match(r"^#(?:[0-9a-fA-F]{3}){1,2}$", cor):
            return await interaction.followup.send(
                embed=embeds.error(
                    "Cor HEX inválida! Exemplo: `#FF5733` ou `#F53`."
                ),
                ephemeral=True,
            )
        if len(cor) == 4:  # #F53 -> #FF5533 (mesmo formato do site)
            cor = "#" + "".join(ch * 2 for ch in cor[1:])
        cor = cor.upper()
        await self.enviar_previa(interaction, {"color": cor}, f"🎨 Cor do card **{cor}**.")

    async def fonte(self, interaction, valor: str):
        if not interaction.guild:
            return
        await interaction.response.defer(ephemeral=True)
        if not await self._is_premium_buyer(interaction.guild.id, interaction.user.id):
            return await interaction.followup.send(
                embed=embeds.error(
                    "<:y_gema:1585488812648173610> Este recurso é exclusivo para quem comprou o Premium para este servidor."
                ),
                ephemeral=True,
            )
        nome = FONTES[valor]
        if not (_FONTS_DIR / valor).exists():
            return await interaction.followup.send(
                embed=embeds.warn(
                    f"A fonte **{nome}** está indisponível no momento. Escolha outra."
                ),
                ephemeral=True,
            )
        await self.enviar_previa(interaction, {"font_style": valor}, f"✍️ Fonte **{nome}**.")

    async def opacidade(self, interaction, valor: str):
        if not interaction.guild:
            return
        await interaction.response.defer(ephemeral=True)
        if not await self._is_premium_buyer(interaction.guild.id, interaction.user.id):
            return await interaction.followup.send(
                embed=embeds.error(
                    "<:y_gema:1585488812648173610> Este recurso é exclusivo para quem comprou o Premium para este servidor."
                ),
                ephemeral=True,
            )
        if not valor.strip().isdecimal() or not 0 <= int(valor) <= 100:
            return await interaction.followup.send(
                embed=embeds.error("A opacidade deve estar entre 0 e 100."),
                ephemeral=True,
            )
        await self.enviar_previa(interaction, {"opacity": int(valor)}, f"🌫️ Opacidade do fundo **{int(valor)}%**.")

    async def fundo(self, interaction):
        if not interaction.guild:
            return
        await interaction.response.defer(ephemeral=True)
        if not await self._is_premium_buyer(interaction.guild.id, interaction.user.id):
            return await interaction.followup.send(
                embed=embeds.error(
                    "<:y_gema:1585488812648173610> Este recurso é exclusivo para quem comprou o Premium para este servidor."
                ),
                ephemeral=True,
            )
        gid, uid = str(interaction.guild.id), str(interaction.user.id)

        view = BackgroundSelectView(self, uid, gid, interaction.locale)
        await interaction.followup.send(
            embed=embeds.info(
                "**Escolha um plano de fundo:**\n"
                "Selecione uma das opções abaixo para aplicar no seu card.",
                title="🖼️ Personalização",
            ),
            view=view,
            ephemeral=True,
        )

    async def resetar(self, interaction):
        if not interaction.guild:
            return
        await interaction.response.defer(ephemeral=True)
        await self.enviar_previa(
            interaction, dict(PERFIL_VISUAL_PADRAO),
            "♻️ Voltar cor, fundo, opacidade, fonte e moldura para o padrão.\n"
            "Sua bio e suas insígnias continuam iguais.",
            exige_premium=False,
        )

    @profile_group.command(
        name="editar",
        description=locale_str("[Todos] Muda bio, insígnias e o visual do seu card.", en="[Everyone] Changes your bio, badges and card look."),
    )
    @app_commands.guild_only()
    async def editar(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            embed=embeds.info(
                "Escolha o que mudar. O visual mostra uma **prévia** antes de salvar.\n"
                "-# <:y_gema:1585488812648173610> = para quem comprou o Premium deste servidor. A página pública é editada pelo site.",
                title="<:y_editar:1585488781035708517> Editar perfil",
            ),
            view=EditarPerfilView(self, interaction.guild.id), ephemeral=True,
        )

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
            return await _avisar("Você não tem permissão para usar este comando.")

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(f"Comando em cooldown. Tente em {original.retry_after:.1f}s.")

        await _avisar("Ocorreu um erro interno. A equipe já foi notificada.")
        cmd = interaction.command.name if interaction.command else "?"
        logger.error(f"Cog: Profile | Cmd: /{cmd} | Autor: {interaction.user.id}", exc_info=original)


async def setup(bot):
    await bot.add_cog(ProfileCog(bot))