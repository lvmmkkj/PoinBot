# cogs/utility/dm.py
"""Assistente do Poin na DM: sugestões, bugs e links úteis.

Não é uma IA de verdade: reconhece palavras-chave e responde com um menu.
Sugestões vão para SUGGESTION_CHANNEL_ID e bugs para BUG_LOG_CHANNEL_ID. Se o
canal falhar, tenta a webhook e depois a DM do dono.
"""
from __future__ import annotations

import logging
import os
import re
import unicodedata

import discord
from discord import ui
from discord.ext import commands

from shared.cache import TTLCache
from shared.constants import BOT_INVITE, DISCORD_INVITE, WEBSITE_URL
from utils import components as comp, embeds
from utils.rate_limiter import rate_limiter
from shared.webhook import enviar_webhook

logger = logging.getLogger(__name__)

_resposta_cd: TTLCache = TTLCache(ttl=3, max_size=20_000)
_envio_cd: TTLCache = TTLCache(ttl=60, max_size=20_000)

_TIPOS = {
    "sugestao": ("💡", "Sugestão", "Qual é a sua ideia?", embeds.PRIMARY),
    "bug": ("🐛", "Bug", "O que aconteceu? O que você esperava?", embeds.ERROR),
}

# A ordem importa: vale a primeira intenção que combinar com a mensagem.
_INTENCOES: tuple[tuple[str, str], ...] = (
    ("bug", r"\b(bugs?|bugad\w*|erros?|problemas?|falh\w+|quebr\w+|travou|travando)\b|nao (funciona|funcionou|ta funcionando)"),
    ("sugestao", r"\b(sugest\w+|sugerir|sugiro|ideias?)\b"),
    ("suporte", r"\b(suporte|servidor oficial|comunidade|atendimento|humano|equipe|staff)\b|(convite|link|entrar)( \w+)? (do|no) (seu )?servidor"),
    ("convite", r"\b(convite|convidar|adicionar|adiciono|instalar|colocar)\b"),
    ("premium", r"\b(premium|assinar|assinatura|vip)\b"),
    ("votar", r"\b(votar|voto|votacao)\b"),
    ("site", r"\b(site|painel|dashboard|website|documentacao|docs)\b"),
    ("xp", r"\b(xp|niveis|nivel|rank|ranking|perfil)\b"),
    ("ajuda", r"\b(ajuda|ajudar|help|comandos?|menu|duvidas?)\b"),
    ("obrigado", r"\b(obrigad\w+|valeu|vlw|brigad\w+)\b"),
    ("oi", r"\b(oi+|ola|eai|e ai|salve|bom dia|boa tarde|boa noite|hello|hi)\b"),
)

_RESPOSTAS = {
    "bug": "Poxa, vamos resolver! 🐛 Clique em **Reportar bug** e me conte o que aconteceu.",
    "sugestao": "Adoro ideias! 💡 Clique em **Enviar sugestão** e escreva a sua.",
    "suporte": f"Aqui está o convite do **servidor de suporte**: {DISCORD_INVITE}",
    "convite": f"Para me adicionar ao seu servidor, use [este link]({BOT_INVITE}). <:y_helper:1585486256023011338>",
    "premium": f"O **Premium** é ativado por servidor: use `/premium comprar` lá ou veja em {WEBSITE_URL}/premium <:y_gema:1585488812648173610>",
    "votar": "Para votar em mim, use `/votar` no servidor. Obrigado pela força! <:y_apoiador:1585486245927059456>",
    "site": f"Painel e documentação: {WEBSITE_URL} <:y_site:1585486273995481158>",
    "xp": "XP, níveis e perfil são por servidor: use `/rank` ou `/ranking` no servidor. <:y_grafico:1585488787985797170>",
    "ajuda": "Posso receber sugestões e bugs ou te passar os links. Para a lista de comandos, use `/ajuda`.",
    "obrigado": "Por nada! <:y_poin:1585486269125886153>💛",
    "oi": "Oi! <:y_poin:1585486269125886153> Eu sou o Poin. Como posso ajudar?",
    None: "Não entendi muito bem 🤔 Escolha uma opção abaixo ou peça ajuda no servidor de suporte.",
}


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(texto.lower().split())


def detectar_intencao(texto: str) -> str | None:
    norm = _normalizar(texto)
    for nome, padrao in _INTENCOES:
        if re.search(padrao, norm):
            return nome
    return None


def _canal_destino(tipo: str = "sugestao") -> int:
    nomes = ("BUG_LOG_CHANNEL_ID",) if tipo == "bug" else ("SUGGESTION_CHANNEL_ID", "BUG_LOG_CHANNEL_ID")
    for nome in nomes:
        raw = (os.getenv(nome) or "").strip()
        if raw.isdigit() and int(raw):
            return int(raw)
    return 0


async def entregar_equipe(bot, embed: discord.Embed, webhook: str = "DM_WEBHOOK_URL", tipo: str = "sugestao") -> bool:
    """Manda para o canal do tipo (sugestao/bug); se não der, webhook ou DM do dono."""
    canal_id = _canal_destino(tipo)
    if canal_id:
        try:
            canal = bot.get_channel(canal_id) or await bot.fetch_channel(canal_id)
            if await rate_limiter.send(canal, embed=embed, allowed_mentions=discord.AllowedMentions.none()):
                return True
        except Exception as e:
            logger.warning("[entrega] canal %s indisponível: %s", canal_id, e)
    if await enviar_webhook(webhook, embed=embed):
        return True
    if bot.owner_id:
        try:
            dono = bot.get_user(bot.owner_id) or await bot.fetch_user(bot.owner_id)
            await dono.send(embed=embed)
            return True
        except Exception as e:
            logger.warning("[entrega] DM do dono indisponível: %s", e)
    return False


class EnvioModal(ui.Modal):
    def __init__(self, tipo: str) -> None:
        emoji, nome, pergunta, _ = _TIPOS[tipo]
        super().__init__(title=f"{emoji} {nome}")
        self.tipo = tipo
        self.texto = ui.TextInput(
            label=pergunta[:45], style=discord.TextStyle.paragraph,
            min_length=10, max_length=1500,
        )
        self.add_item(self.texto)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        chave = f"{self.tipo}:{interaction.user.id}"
        if _envio_cd.get(chave):
            return await interaction.response.send_message(
                embed=embeds.warn("Espere um minutinho antes de enviar outra."), ephemeral=True,
            )
        _envio_cd.set(chave, True)
        await interaction.response.defer(ephemeral=True, thinking=True)

        emoji, nome, _, cor = _TIPOS[self.tipo]
        emb = embeds.base(
            f"{emoji} {nome} pela DM", self.texto.value[:1500], color=cor,
            footer_text="🦦 Poin • Assistente na DM",
        )
        emb.add_field(name="Autor", value=f"{interaction.user.mention}\n`{interaction.user.id}`")
        emb.set_thumbnail(url=interaction.user.display_avatar.url)

        enviado = await entregar_equipe(interaction.client, emb, tipo=self.tipo)

        if not enviado:
            _envio_cd.invalidate(chave)
            return await interaction.followup.send(
                embed=embeds.error(f"Não consegui entregar agora. Envie no servidor de suporte: {DISCORD_INVITE}"),
                ephemeral=True,
            )
        await interaction.followup.send(
            embed=embeds.success(f"{nome} enviada para a equipe. Obrigado! <:y_poin:1585486269125886153>" if self.tipo == "sugestao"
                                 else "Bug enviado para a equipe. Obrigado! <:y_poin:1585486269125886153>"),
            ephemeral=True,
        )


class MenuDM(ui.LayoutView):
    """Menu persistente: os botões continuam funcionando depois de reiniciar."""

    def __init__(self, mensagem: str = "") -> None:
        super().__init__(timeout=None)
        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.text(mensagem or "Como posso ajudar?"))
        c.add_item(comp.separator())

        sugestao = ui.Button(label="Enviar sugestão", emoji="💡",
                             style=discord.ButtonStyle.primary, custom_id="poin:dm:sugestao")
        sugestao.callback = self._sugestao
        bug = ui.Button(label="Reportar bug", emoji="🐛",
                        style=discord.ButtonStyle.secondary, custom_id="poin:dm:bug")
        bug.callback = self._bug
        c.add_item(ui.ActionRow(sugestao, bug))
        c.add_item(ui.ActionRow(
            comp.link_button("Servidor de suporte", DISCORD_INVITE, "🛠️"),
            comp.link_button("Adicionar o Poin", BOT_INVITE, "<:y_helper:1585486256023011338>"),
            comp.link_button("Site", WEBSITE_URL, "<:y_site:1585486273995481158>"),
        ))
        self.add_item(c)

    async def _sugestao(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(EnvioModal("sugestao"))

    async def _bug(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(EnvioModal("bug"))


class DMAssistantCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_view(MenuDM())

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild is not None or message.author.bot:
            return
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        if _resposta_cd.get(message.author.id):
            return
        _resposta_cd.set(message.author.id, True)
        try:
            await message.channel.send(view=MenuDM(_RESPOSTAS[detectar_intencao(message.content)]))
        except discord.HTTPException as e:
            logger.warning("[DM] não consegui responder %s: %s", message.author.id, e)


async def setup(bot):
    await bot.add_cog(DMAssistantCog(bot))
