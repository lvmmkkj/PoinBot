# cogs/fun.py
"""Comandos de diversão: memes, interações e sorteios.

São um extra do Poin, então ficam propositalmente leves:
- nada é salvo no banco e nada mexe em XP ou moedas;
- resultados "do dia" (aura, ship, medidor) saem de um hash, então não adianta
  repetir o comando para tentar a sorte;
- texto digitado pelo usuário nunca vira menção nem link na resposta do bot, e
  passa pelo filtro de palavras do AutoMod (senão serviria para driblá-lo).

Para desligar tudo em um canal: `/config travas com:diversao`.
"""
from __future__ import annotations

import hashlib
import logging
import random
import re
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands, ui
from discord.ext import commands

from cogs.moderation.automod import _compiled
from shared.gifs import escolher_gif
from utils import components as comp, embeds

# Brasília (sem horário de verão desde 2019): o resultado do dia vira à meia-noite.
_FUSO = timezone(timedelta(hours=-3))

_SEM_PING = discord.AllowedMentions.none()
logger = logging.getLogger(__name__)

_LINK_RE = re.compile(
    r"(?:\b[a-z][a-z0-9+.-]*://|\bwww\.)\S+"
    r"|\b(?:discord(?:app)?\.com/invite|discord\.(?:gg|io|me|li))/\S*"
    r"|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|gg|io|me|ly|xyz|br|ru|gift|link)\b(?:/\S*)?",
    re.IGNORECASE,
)


def _hoje() -> str:
    return datetime.now(_FUSO).date().isoformat()


def _numero(*partes: object, minimo: int, maximo: int) -> int:
    """Número estável para as mesmas partes (mesmo dia = mesmo resultado)."""
    bruto = hashlib.sha256(":".join(map(str, partes)).encode()).digest()
    return minimo + int.from_bytes(bruto[:8], "big") % (maximo - minimo + 1)


def _limpar(texto: str, limite: int = 200) -> str:
    """Neutraliza o texto do usuário antes de o bot repeti-lo."""
    texto = " ".join((texto or "").split())[:limite]
    texto = _LINK_RE.sub("[link removido]", texto)
    return discord.utils.escape_mentions(discord.utils.escape_markdown(texto))


def _nome(user: discord.abc.User) -> str:
    return _limpar(user.display_name, 64)


def _barra(pct: int, tamanho: int = 10) -> str:
    cheios = max(0, min(tamanho, round(pct / 100 * tamanho)))
    return "▰" * cheios + "▱" * (tamanho - cheios)


# ── Aura ────────────────────────────────────────────────────
AURA_MIN, AURA_MAX = -1000, 10000

_FAIXAS_AURA = (
    (9500, "🌌 Aura lendária", "O servidor inteiro sentiu quando você entrou."),
    (7500, "<:y_fogo:1585488804310032395> Farmando aura", "Hoje até o silêncio seu tem estilo."),
    (5000, "😎 Aura em dia", "Presença confirmada, respeito garantido."),
    (2500, "🙂 Aura mediana", "Nem protagonista, nem figurante."),
    (0, "🫥 Aura fraquinha", "Melhor não tentar nenhuma gracinha hoje."),
    (AURA_MIN, "💀 Aura negativa", "Você acenou de volta pra quem não era pra você."),
)


def aura_do_dia(guild_id: int, user_id: int) -> int:
    return _numero("aura", guild_id, user_id, _hoje(), minimo=AURA_MIN, maximo=AURA_MAX)


def _faixa_aura(valor: int) -> tuple[str, str]:
    for piso, titulo, frase in _FAIXAS_AURA:
        if valor >= piso:
            return titulo, frase
    return _FAIXAS_AURA[-1][1], _FAIXAS_AURA[-1][2]


# ── Medidores ───────────────────────────────────────────────
_MEDIDORES = {
    "sigma": ("🗿", "Sigma"),
    "rizz": ("😏", "Rizz"),
    "gado": ("🐂", "Gado"),
    "npc": ("🤖", "NPC"),
    "sorte": ("🍀", "Sorte"),
    "preguica": ("🦥", "Preguiça"),
    "fofura": ("🦦", "Fofura"),
}

# ── Interações ──────────────────────────────────────────────
# chave: (emoji, nome no menu, frase, resposta quando o alvo é o Poin)
_ACOES = {
    "abracar": ("🤗", "Abraçar", "{a} abraçou {b}", "Abraço de lontra! Apertadinho. <:y_poin:1585486269125886153>"),
    "cafune": ("🥰", "Fazer cafuné", "{a} fez cafuné em {b}", "Pode continuar, tá ótimo... 💤"),
    "highfive": ("🙌", "High five", "{a} bateu um high five com {b}", "Toca aqui! 🐾"),
    "cutucar": ("👉", "Cutucar", "{a} cutucou {b}", "Oi? Tô aqui, contando XP."),
    "morder": ("😬", "Morder", "{a} deu uma mordidinha em {b}", "Ei! Quem morde aqui é a lontra."),
    "tapa": ("🖐️", "Dar um tapa", "{a} deu um tapa em {b}", "Ai! Vou fingir que foi carinho. 🥲"),
    "dancar": ("💃", "Dançar", "{a} chamou {b} pra dançar", "Bora! *dança de lontra* 🎶"),
    "cafe": ("☕", "Pagar um café", "{a} pagou um café para {b}", "Obrigado! Agora eu não durmo mais."),
}

_BOLA8 = (
    "Com certeza.", "Sim, pode confiar.", "Tudo indica que sim.", "Provavelmente.",
    "As águas do rio dizem que sim. 🌊", "Pergunta de novo mais tarde.",
    "Tô com sono demais pra responder. 💤", "Melhor não contar agora.",
    "Não conte com isso.", "Acho que não.", "Definitivamente não.", "Nem em sonho.",
)


def _cartao(conteudo: str, *, accent: int = embeds.PRIMARY,
            avatar: str | None = None) -> ui.LayoutView:
    c = comp.container(accent=accent)
    c.add_item(comp.section(conteudo, accessory=comp.thumb(avatar) if avatar else None))
    return comp.layout(c)


_GENEROS = {"h": ("♂️", "Homem"), "m": ("♀️", "Mulher")}


async def _ler_genero(bot, user_id: int) -> str | None:
    try:
        res = await bot.db._run(
            lambda: bot.supabase.table("user_genero").select("genero").eq("user_id", str(user_id)).limit(1).execute()
        )
        return res.data[0]["genero"] if res.data else None
    except Exception as e:
        logger.warning("[interagir] gênero %s: %s", user_id, e)
        return None


class EscolherGenero(ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=120)
        for valor, (emoji, nome) in [*_GENEROS.items(), (None, ("🚫", "Não informar"))]:
            botao = ui.Button(label=nome, emoji=emoji, style=discord.ButtonStyle.secondary)
            botao.callback = self._salvar(valor, nome)
            self.add_item(botao)

    @staticmethod
    def _salvar(valor: str | None, nome: str):
        async def callback(interaction: discord.Interaction) -> None:
            bot, uid = interaction.client, str(interaction.user.id)
            tabela = lambda: bot.supabase.table("user_genero")
            try:
                if valor:
                    await bot.db._run(lambda: tabela().upsert({"user_id": uid, "genero": valor}).execute())
                else:
                    await bot.db._run(lambda: tabela().delete().eq("user_id", uid).execute())
            except Exception as e:
                logger.error("[interagir] salvar gênero %s: %s", uid, e)
                return await interaction.response.edit_message(content="Não consegui salvar agora. Tente de novo.", view=None)
            await interaction.response.edit_message(
                content=f"Salvo: **{nome}**. Os próximos GIFs já consideram isso." if valor
                else "Pronto, apaguei. Os GIFs voltam a ser aleatórios.", view=None,
            )
        return callback


async def _cartao_interacao(bot, titulo: str, acao: str, a: discord.abc.User, b: discord.abc.User):
    """(container, botão de gênero) com o GIF que combina com as duas pessoas."""
    genero_a, genero_b = await _ler_genero(bot, a.id), await _ler_genero(bot, b.id)
    c = comp.container(accent=embeds.PRIMARY)
    c.add_item(comp.text(f"### {titulo}"))
    if gif := escolher_gif(acao, genero_a, genero_b):
        c.add_item(comp.gallery(gif))
    if not (genero_a and genero_b):
        c.add_item(comp.text("-# Quer GIFs que combinem com vocês? Cada um escolhe o seu gênero no botão abaixo."))
    botao = ui.Button(label="Meu gênero", emoji="⚙️", style=discord.ButtonStyle.secondary)

    async def abrir(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            "Como você quer aparecer nos GIFs? Isso é opcional e só serve para isso.",
            view=EscolherGenero(), ephemeral=True,
        )

    botao.callback = abrir
    return c, botao


class _ViewTemporaria(ui.LayoutView):
    """View com botão que se desativa quando expira."""

    def __init__(self, timeout: float) -> None:
        super().__init__(timeout=timeout)
        self.origem: discord.Interaction | None = None
        self.botao: ui.Button | None = None

    async def on_timeout(self) -> None:
        if self.origem is None or self.botao is None:
            return
        for item in self.walk_children():
            if isinstance(item, ui.Button):
                item.disabled = True
        try:
            await self.origem.edit_original_response(view=self, allowed_mentions=_SEM_PING)
        except discord.HTTPException:
            pass


class RetribuirView(_ViewTemporaria):
    """Interação com um botão para o alvo devolver (uma única vez)."""

    def __init__(self, autor: discord.abc.User, alvo: discord.abc.User, acao: str, cartao=None) -> None:
        super().__init__(timeout=120)
        self.autor_id = autor.id
        self.alvo_id = alvo.id
        self.acao = acao
        emoji, _, frase, _ = _ACOES[acao]

        if cartao:
            c, genero = cartao
        else:
            c, genero = comp.container(accent=embeds.PRIMARY), None
            c.add_item(comp.text(f"### {emoji} {frase.format(a=autor.mention, b=alvo.mention)}"))
        self.botao = ui.Button(label="Retribuir", emoji="🔁", style=discord.ButtonStyle.primary)
        self.botao.callback = self._retribuir
        c.add_item(ui.ActionRow(*[b for b in (self.botao, genero) if b]))
        self.add_item(c)

    async def _retribuir(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.alvo_id:
            return await interaction.response.send_message(
                "Só quem recebeu pode retribuir. <:y_poin:1585486269125886153>", ephemeral=True,
            )
        if self.botao.disabled:
            return await interaction.response.defer()
        self.botao.disabled = True
        self.stop()
        await interaction.response.edit_message(view=self, allowed_mentions=_SEM_PING)
        emoji, _, frase, _ = _ACOES[self.acao]
        autor = discord.Object(self.autor_id)
        c, genero = await _cartao_interacao(
            interaction.client,
            f"{emoji} {frase.format(a=interaction.user.mention, b=f'<@{self.autor_id}>')} de volta!",
            self.acao, interaction.user, autor,
        )
        c.add_item(ui.ActionRow(genero))
        await interaction.followup.send(view=comp.layout(c), allowed_mentions=_SEM_PING)


class RespeitoView(_ViewTemporaria):
    """O clássico "F para prestar respeito"."""

    def __init__(self, motivo: str) -> None:
        super().__init__(timeout=300)
        self.motivo = motivo
        self.pessoas: set[int] = set()

        c = comp.container(accent=embeds.NEUTRAL)
        self.texto = comp.text(self._conteudo())
        c.add_item(self.texto)
        self.botao = ui.Button(label="F", emoji="🫡", style=discord.ButtonStyle.secondary)
        self.botao.callback = self._respeitar
        c.add_item(ui.ActionRow(self.botao))
        self.add_item(c)

    def _conteudo(self) -> str:
        total = len(self.pessoas)
        quantos = "1 pessoa prestou" if total == 1 else f"{total} pessoas prestaram"
        return f"### 🕯️ Aperte F para prestar respeito\n> {self.motivo}\n\n-# {quantos} respeito"

    async def _respeitar(self, interaction: discord.Interaction) -> None:
        if interaction.user.id in self.pessoas:
            return await interaction.response.send_message(
                "Você já prestou seu respeito. 🫡", ephemeral=True,
            )
        self.pessoas.add(interaction.user.id)
        self.texto.content = self._conteudo()
        await interaction.response.edit_message(view=self, allowed_mentions=_SEM_PING)


async def _barrado_pelo_automod(interaction: discord.Interaction, texto: str) -> bool:
    """Aplica as palavras proibidas do AutoMod ao texto que o bot repetiria.

    Se o texto for barrado, já avisa o usuário (só ele vê) e retorna True.
    """
    automod = interaction.client.get_cog("AutoMod")
    if automod is None or not isinstance(interaction.user, discord.Member):
        return False
    config = await automod._get_config(str(interaction.guild_id))
    if not config.get("enabled"):
        return False
    regra = (config.get("modules") or {}).get("words")
    if not isinstance(regra, dict) or not regra.get("enabled"):
        return False
    if automod._check_ignored(config, regra, interaction.user, interaction.channel):
        return False

    baixo = texto.lower()
    barrado = any(
        p and p in baixo
        for p in (str(w).strip().lower() for w in regra.get("banned") or [])
    )
    if not barrado and regra.get("regex"):
        padrao = _compiled(regra["regex"])
        barrado = bool(padrao and padrao.search(texto))
    if barrado:
        await interaction.response.send_message(
            embed=embeds.error("Esse texto tem algo que o AutoMod deste servidor não permite."),
            ephemeral=True,
        )
    return barrado


def _cooldown():
    return app_commands.checks.cooldown(1, 5.0, key=lambda i: (i.guild_id, i.user.id))


class FunCog(commands.Cog):
    """Erros (cooldown, permissão, falhas) ficam com o handler global (bot/errors.py)."""

    def __init__(self, bot):
        self.bot = bot

    # ── Memes ───────────────────────────────────────────────
    @app_commands.command(name="aura", description="[Todos] Mede a sua aura de hoje (ou a de alguém).")
    @app_commands.guild_only()
    @app_commands.describe(membro="De quem medir a aura (padrão: você)")
    @_cooldown()
    async def aura(self, interaction: discord.Interaction, membro: discord.Member | None = None):
        alvo = membro or interaction.user
        valor = aura_do_dia(interaction.guild_id, alvo.id)
        titulo, frase = _faixa_aura(valor)
        pct = round((valor - AURA_MIN) / (AURA_MAX - AURA_MIN) * 100)
        await interaction.response.send_message(
            view=_cartao(
                f"## {titulo}\n**{_nome(alvo)}** está com **{valor:+,}** de aura hoje.\n"
                f"`{_barra(pct)}`\n*{frase}*\n-# A aura muda todo dia",
                accent=embeds.ERROR if valor < 0 else embeds.PRIMARY,
                avatar=alvo.display_avatar.url,
            ),
            allowed_mentions=_SEM_PING,
        )

    @app_commands.command(name="mog", description="[Todos] Duelo de aura: quem está mogando quem hoje?")
    @app_commands.guild_only()
    @app_commands.describe(membro="Quem você quer desafiar")
    @_cooldown()
    async def mog(self, interaction: discord.Interaction, membro: discord.Member):
        autor = interaction.user
        if membro.id == autor.id:
            return await interaction.response.send_message(
                "Você não pode mogar a si mesmo. Chame outra pessoa. 🗿", ephemeral=True,
            )
        minha = aura_do_dia(interaction.guild_id, autor.id)
        dele = aura_do_dia(interaction.guild_id, membro.id)
        if minha == dele:
            veredito = "🤝 **Empate técnico.** As auras se anularam."
        else:
            vence, perde = (autor, membro) if minha > dele else (membro, autor)
            veredito = f"🗿 **{_nome(vence)}** mogou **{_nome(perde)}** por **{abs(minha - dele):,}** de aura."
        await interaction.response.send_message(
            view=_cartao(
                f"## <:y_espadas:1585488815542509628> Duelo de Aura\n**{_nome(autor)}**: `{minha:+,}`\n"
                f"**{_nome(membro)}**: `{dele:+,}`\n\n{veredito}"
            ),
            allowed_mentions=_SEM_PING,
        )

    @app_commands.command(name="medidor", description="[Todos] Quão sigma, gado ou NPC alguém está hoje?")
    @app_commands.guild_only()
    @app_commands.describe(tipo="O que medir", membro="Quem medir (padrão: você)")
    @app_commands.choices(tipo=[
        app_commands.Choice(name=f"{emoji} {nome}", value=chave)
        for chave, (emoji, nome) in _MEDIDORES.items()
    ])
    @_cooldown()
    async def medidor(
        self, interaction: discord.Interaction,
        tipo: app_commands.Choice[str], membro: discord.Member | None = None,
    ):
        alvo = membro or interaction.user
        emoji, nome = _MEDIDORES[tipo.value]
        pct = _numero(tipo.value, interaction.guild_id, alvo.id, _hoje(), minimo=0, maximo=100)
        await interaction.response.send_message(
            view=_cartao(
                f"## {emoji} Medidor: {nome}\n**{_nome(alvo)}** marcou **{pct}%** hoje.\n`{_barra(pct)}`",
                avatar=alvo.display_avatar.url,
            ),
            allowed_mentions=_SEM_PING,
        )

    @app_commands.command(name="ship", description="[Todos] Calcula a compatibilidade entre duas pessoas.")
    @app_commands.guild_only()
    @app_commands.describe(pessoa="Primeira pessoa", outra="Segunda pessoa (padrão: você)")
    @_cooldown()
    async def ship(
        self, interaction: discord.Interaction,
        pessoa: discord.Member, outra: discord.Member | None = None,
    ):
        outra = outra or interaction.user
        if pessoa.id == outra.id:
            return await interaction.response.send_message(
                "Amor próprio é 100%, mas escolha duas pessoas diferentes. 💛", ephemeral=True,
            )
        # ids ordenados: /ship A B e /ship B A dão o mesmo resultado
        a, b = sorted((pessoa.id, outra.id))
        pct = _numero("ship", interaction.guild_id, a, b, _hoje(), minimo=0, maximo=100)
        if pct >= 85:
            frase = "💞 Já pode marcar o casamento."
        elif pct >= 60:
            frase = "💘 Tem química aí, hein."
        elif pct >= 35:
            frase = "🤔 Com um pouco de esforço, talvez."
        else:
            frase = "🧊 Melhor ficar só na amizade."
        await interaction.response.send_message(
            view=_cartao(
                f"## 💗 {_nome(pessoa)} + {_nome(outra)}\n**{pct}%** de compatibilidade\n"
                f"`{_barra(pct)}`\n{frase}"
            ),
            allowed_mentions=_SEM_PING,
        )

    @app_commands.command(name="f", description="[Todos] Aperte F para prestar respeito.")
    @app_commands.guild_only()
    @app_commands.describe(motivo="Pelo que (ou por quem) prestar respeito")
    @_cooldown()
    async def respeito(
        self, interaction: discord.Interaction,
        motivo: app_commands.Range[str, 1, 150],
    ):
        if await _barrado_pelo_automod(interaction, motivo):
            return
        view = RespeitoView(_limpar(motivo, 150))
        view.origem = interaction
        await interaction.response.send_message(view=view, allowed_mentions=_SEM_PING)

    # ── Interações ──────────────────────────────────────────
    @app_commands.command(name="interagir", description="[Todos] Abrace, cutuque ou pague um café para alguém.")
    @app_commands.guild_only()
    @app_commands.describe(acao="O que você quer fazer", membro="Com quem")
    @app_commands.choices(acao=[
        app_commands.Choice(name=f"{emoji} {nome}", value=chave)
        for chave, (emoji, nome, _, _) in _ACOES.items()
    ])
    @_cooldown()
    async def interagir(
        self, interaction: discord.Interaction,
        acao: app_commands.Choice[str], membro: discord.Member,
    ):
        autor = interaction.user
        emoji, _, frase, resposta_poin = _ACOES[acao.value]
        if membro.id == autor.id:
            return await interaction.response.send_message(
                "Escolha outra pessoa. Se estiver carente, pode escolher o Poin. <:y_poin:1585486269125886153>", ephemeral=True,
            )
        if membro.bot:
            eu = self.bot.user is not None and membro.id == self.bot.user.id
            reacao = resposta_poin if eu else "*bip bop* Bots não sentem nada... eu acho."
            return await interaction.response.send_message(
                view=_cartao(
                    f"### {emoji} {frase.format(a=autor.mention, b=membro.mention)}\n{reacao}",
                    avatar=membro.display_avatar.url,
                ),
                allowed_mentions=_SEM_PING,
            )
        await interaction.response.defer()  # ler os gêneros pode passar dos 3 s
        cartao = await _cartao_interacao(
            self.bot, f"{emoji} {frase.format(a=autor.mention, b=membro.mention)}", acao.value, autor, membro,
        )
        view = RetribuirView(autor, membro, acao.value, cartao)
        view.origem = interaction
        # Só o alvo é notificado
        await interaction.followup.send(
            view=view, allowed_mentions=discord.AllowedMentions(users=[membro]),
        )

    # ── Sorteios ────────────────────────────────────────────
    @app_commands.command(name="sorte", description="[Todos] Deixe o Poin decidir por você.")
    @app_commands.guild_only()
    @app_commands.describe(
        jogo="Bola 8, dado, moeda ou escolher",
        texto="Pergunta (bola 8) ou opções separadas por vírgula (escolher)",
        lados="Lados do dado (padrão: 6)",
        quantidade="Quantos dados (padrão: 1)",
    )
    @app_commands.choices(jogo=[
        app_commands.Choice(name="Bola 8", value="bola8"),
        app_commands.Choice(name="Dado", value="dado"),
        app_commands.Choice(name="Moeda", value="moeda"),
        app_commands.Choice(name="Escolher", value="escolher"),
    ])
    @_cooldown()
    async def sorte(
        self, interaction: discord.Interaction,
        jogo: app_commands.Choice[str],
        texto: app_commands.Range[str, 3, 500] | None = None,
        lados: app_commands.Range[int, 2, 1000] = 6,
        quantidade: app_commands.Range[int, 1, 10] = 1,
    ):
        modo = jogo.value

        if modo == "moeda":
            lado = random.choice(("🙂 Cara", "<:y_owner:1585486263920754801> Coroa"))
            return await interaction.response.send_message(view=_cartao(f"### <:y_moeda:1585488807715803316> Deu **{lado}**!"))

        if modo == "dado":
            rolagens = [random.randint(1, lados) for _ in range(quantidade)]
            res = " · ".join(f"**{r}**" for r in rolagens)
            total = f"\nTotal: **{sum(rolagens)}**" if quantidade > 1 else ""
            return await interaction.response.send_message(
                view=_cartao(f"### <:y_red_study:1585486271109669007> {quantidade}d{lados}\n{res}{total}"),
            )

        if not texto:
            dica = "a sua pergunta" if modo == "bola8" else "as opções separadas por vírgula"
            return await interaction.response.send_message(
                embed=embeds.error(f"Escreva {dica} no campo **texto**."), ephemeral=True,
            )
        if await _barrado_pelo_automod(interaction, texto):
            return

        if modo == "bola8":
            return await interaction.response.send_message(
                view=_cartao(f"### 🎱 {_limpar(texto[:200])}\n{random.choice(_BOLA8)}"),
                allowed_mentions=_SEM_PING,
            )

        itens = [o.strip() for o in texto.split(",") if o.strip()]
        if len(itens) < 2:
            return await interaction.response.send_message(
                embed=embeds.error("Informe pelo menos duas opções separadas por vírgula."),
                ephemeral=True,
            )
        await interaction.response.send_message(
            view=_cartao(f"### 🤔 Eu escolho...\n**{_limpar(random.choice(itens))}**"),
            allowed_mentions=_SEM_PING,
        )

async def setup(bot):
    await bot.add_cog(FunCog(bot))
