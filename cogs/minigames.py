"""Mini-games que dão XP: quiz, forca e adivinhação."""
import asyncio
import time
import logging
import random
import unicodedata
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from shared.cache import TTLCache
from utils import embeds

logger = logging.getLogger(__name__)

XP_QUIZ, XP_FORCA, XP_ADIVINHA = 25, 40, 30
# O token da interação vale 15 min; o jogo acaba antes disso.
DURACAO_MAX = 14 * 60
TETO_DIARIO = 300  # XP de mini-games por pessoa, por servidor, por dia

PERGUNTAS = [
    ("Qual é o maior planeta do Sistema Solar?", "Júpiter", ["Saturno", "Netuno", "Terra"]),
    ("Quantos lados tem um hexágono?", "6", ["5", "7", "8"]),
    ("Qual é a capital da Austrália?", "Camberra", ["Sydney", "Melbourne", "Perth"]),
    ("Quem pintou a Mona Lisa?", "Leonardo da Vinci", ["Michelangelo", "Van Gogh", "Picasso"]),
    ("Qual é o símbolo químico do ouro?", "Au", ["Ag", "Go", "Or"]),
    ("Em que ano o Brasil foi descoberto pelos portugueses?", "1500", ["1492", "1822", "1530"]),
    ("Qual é o maior oceano da Terra?", "Pacífico", ["Atlântico", "Índico", "Ártico"]),
    ("Quantos minutos tem um dia?", "1440", ["1240", "1600", "1360"]),
    ("Qual animal é conhecido como rei da selva?", "Leão", ["Tigre", "Elefante", "Gorila"]),
    ("Qual é o menor número primo?", "2", ["1", "3", "0"]),
    ("Qual o idioma mais falado do mundo (nativos)?", "Mandarim", ["Inglês", "Espanhol", "Hindi"]),
    ("Quantos jogadores um time de futebol tem em campo?", "11", ["10", "12", "9"]),
    ("Qual é o planeta mais próximo do Sol?", "Mercúrio", ["Vênus", "Marte", "Terra"]),
    ("Quanto é 7 × 8?", "56", ["54", "64", "48"]),
    ("Qual gás as plantas absorvem na fotossíntese?", "Gás carbônico", ["Oxigênio", "Nitrogênio", "Hélio"]),
    ("Qual é a montanha mais alta do mundo?", "Everest", ["K2", "Aconcágua", "Kilimanjaro"]),
    ("Quantos ossos tem o corpo humano adulto?", "206", ["201", "212", "196"]),
    ("Qual país tem o formato de uma bota?", "Itália", ["Chile", "Portugal", "Grécia"]),
    ("Em Minecraft, qual minério é necessário para fazer um portal do Nether?", "Obsidiana", ["Diamante", "Ferro", "Pedra"]),
    ("Qual é a linguagem que roda nativamente nos navegadores?", "JavaScript", ["Python", "Java", "C#"]),
    ("Quantos bits tem um byte?", "8", ["4", "16", "10"]),
    ("Qual é o maior mamífero do mundo?", "Baleia-azul", ["Elefante", "Girafa", "Tubarão-baleia"]),
    ("Qual é a capital do Canadá?", "Ottawa", ["Toronto", "Vancouver", "Montreal"]),
    ("Quantas cores tem o arco-íris?", "7", ["6", "5", "8"]),
    ("Qual é o rio mais extenso do Brasil?", "Amazonas", ["São Francisco", "Paraná", "Tocantins"]),
    ("Quem escreveu 'Dom Casmurro'?", "Machado de Assis", ["José de Alencar", "Clarice Lispector", "Jorge Amado"]),
    ("Qual é a raiz quadrada de 144?", "12", ["14", "11", "16"]),
    ("Em que ano o Discord foi lançado?", "2015", ["2012", "2017", "2010"]),
    ("Qual é o elemento mais abundante no universo?", "Hidrogênio", ["Oxigênio", "Hélio", "Carbono"]),
    ("Quantos continentes existem (modelo mais usado no Brasil)?", "6", ["5", "7", "4"]),
]

PALAVRAS = [
    "abacaxi", "computador", "girassol", "elefante", "biblioteca", "chocolate", "astronauta",
    "dinossauro", "teclado", "cachoeira", "borboleta", "guitarra", "pinguim", "vulcao",
    "travesseiro", "helicoptero", "melancia", "esqueleto", "foguete", "geladeira", "tartaruga",
    "pirata", "castelo", "relampago", "minecraft", "discord", "servidor", "lontra", "aventura",
    "camaleao", "furacao", "palhaco", "tesouro", "bicicleta", "abelha", "cogumelo",
]

FORCA_DESENHO = [
    "```\n +---+\n |   |\n     |\n     |\n     |\n=====```",
    "```\n +---+\n |   |\n O   |\n     |\n     |\n=====```",
    "```\n +---+\n |   |\n O   |\n |   |\n     |\n=====```",
    "```\n +---+\n |   |\n O   |\n/|   |\n     |\n=====```",
    "```\n +---+\n |   |\n O   |\n/|\\  |\n     |\n=====```",
    "```\n +---+\n |   |\n O   |\n/|\\  |\n/    |\n=====```",
    "```\n +---+\n |   |\n O   |\n/|\\  |\n/ \\  |\n=====```",
]


def _sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


# shortcut: fica na memória e zera se o bot reiniciar; gravar no banco se abusarem disso
_xp_hoje = TTLCache(ttl=86_400, max_size=50_000)


def _sob_o_teto(gid: str, uid: str, xp: int) -> tuple[int, str]:
    """Quanto do prêmio ainda cabe hoje, e a chave para anotar o que foi pago."""
    chave = f"{gid}:{uid}:{datetime.now(timezone.utc).date()}"
    return max(0, min(xp, TETO_DIARIO - _xp_hoje.get(chave, 0))), chave


class QuizView(discord.ui.View):
    def __init__(self, autor_id: int, opcoes: list[str], correta: str):
        super().__init__(timeout=20)
        self.autor_id = autor_id
        self.escolha: str | None = None
        self.correta = correta
        for op in opcoes:
            b = discord.ui.Button(label=op[:80], style=discord.ButtonStyle.secondary)
            b.callback = self._cb(op, b)
            self.add_item(b)

    def _cb(self, op, botao):
        async def cb(interaction: discord.Interaction):
            if interaction.user.id != self.autor_id:
                return await interaction.response.send_message("Esse quiz não é seu!", ephemeral=True)
            self.escolha = op
            for item in self.children:
                item.disabled = True
                if item.label == self.correta[:80]:
                    item.style = discord.ButtonStyle.success
            if op != self.correta:
                botao.style = discord.ButtonStyle.danger
            await interaction.response.edit_message(view=self)
            self.stop()
        return cb


class MiniGames(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self._jogando: set[tuple[int, int]] = set()  # (canal, user)

    async def _sem_xp(self, interaction: discord.Interaction) -> bool:
        """Respeita a lista negra de XP (canais e cargos sem XP)."""
        try:
            config = await self.db.get_guild_settings(str(interaction.guild_id))
        except Exception:
            return False
        canais = {str(interaction.channel_id)}
        parent_id = getattr(interaction.channel, "parent_id", None)
        if parent_id:
            canais.add(str(parent_id))
        if canais & {str(c) for c in (config.get("blacklisted_text_channels") or [])}:
            return True
        cargos = {str(r.id) for r in getattr(interaction.user, "roles", [])}
        return bool(cargos & {str(r) for r in (config.get("blacklisted_roles") or [])})

    async def _premiar(self, interaction: discord.Interaction, xp: int) -> str:
        """Dá XP, registra vitória e dispara level up / conquistas."""
        gid, uid = str(interaction.guild_id), str(interaction.user.id)
        if await self._sem_xp(interaction):
            return "\n-# Sem XP: este canal ou seu cargo não ganha XP neste servidor."
        xp, chave = _sob_o_teto(gid, uid, xp)
        if not xp:
            return f"\n-# Você já ganhou os **{TETO_DIARIO} XP** de mini-games de hoje."
        try:
            result = await self.db.increment_xp(gid, uid, exp=xp, weekly_exp=xp)
        except Exception as e:
            logger.warning("[minigames] xp user=%s: %s", uid, e)
            return "\n<:warning:1566274393787731978> Não consegui salvar o XP agora."
        _xp_hoje.set(chave, _xp_hoje.get(chave, 0) + xp)

        try:
            res = await self.db._run(
                lambda: self.bot.supabase.table("minigame_stats")
                .select("wins,xp_won").eq("guild_id", gid).eq("user_id", uid).execute()
            )
            atual = res.data[0] if res.data else {"wins": 0, "xp_won": 0}
            wins = int(atual["wins"]) + 1
            await self.db._run(
                lambda: self.bot.supabase.table("minigame_stats").upsert({
                    "guild_id": gid, "user_id": uid,
                    "wins": wins, "xp_won": int(atual["xp_won"]) + xp,
                }, on_conflict="guild_id,user_id").execute()
            )
            self.bot.dispatch("poin_minigame_win", interaction.guild, interaction.user, interaction.channel, wins)
        except Exception as e:
            logger.warning("[minigames] stats user=%s: %s", uid, e)

        if result and result.get("leveled_up"):
            try:
                config = await self.db.get_guild_settings(gid)
                self.bot.dispatch(
                    "poin_level_up", interaction.guild, interaction.user,
                    interaction.channel, result["level"], config,
                )
            except Exception as e:
                logger.warning("[minigames] level up: %s", e)
        return f"\n<:y_presente:1585488794344493178> **+{xp} XP**"

    def _ocupado(self, interaction) -> bool:
        return (interaction.channel_id, interaction.user.id) in self._jogando

    async def _esperar_msg(self, interaction, timeout: float):
        def check(m: discord.Message):
            return m.author.id == interaction.user.id and m.channel.id == interaction.channel_id
        try:
            return await self.bot.wait_for("message", check=check, timeout=timeout)
        except asyncio.TimeoutError:
            return None

    jogo = app_commands.Group(name="jogo", description="Mini-games que dão XP", guild_only=True)

    # ─── Quiz ───
    @jogo.command(name="quiz", description="[Todos] Responda uma pergunta de conhecimentos gerais.")
    @app_commands.checks.cooldown(1, 30.0)
    async def quiz(self, interaction: discord.Interaction):
        pergunta, certa, erradas = random.choice(PERGUNTAS)
        opcoes = [certa, *erradas]
        random.shuffle(opcoes)
        view = QuizView(interaction.user.id, opcoes, certa)
        await interaction.response.send_message(
            embed=embeds.info(f"**{pergunta}**\n\n<:y_tempo:1585488774459039787> Você tem 20 segundos.", title="🧠 Quiz"),
            view=view,
        )
        await view.wait()
        if view.escolha is None:
            for i in view.children:
                i.disabled = True
            msg = embeds.error(f"Tempo esgotado! A resposta era **{certa}**.", title="<:y_tempo:1585488774459039787> Quiz")
            await interaction.edit_original_response(embed=msg, view=view)
        elif view.escolha == certa:
            extra = await self._premiar(interaction, XP_QUIZ)
            await interaction.followup.send(embed=embeds.success(f"Acertou! **{certa}**{extra}", title="🧠 Quiz"))
        else:
            await interaction.followup.send(embed=embeds.error(f"Errou! A resposta era **{certa}**.", title="🧠 Quiz"))

    # ─── Forca ───
    @jogo.command(name="forca", description="[Todos] Jogo da forca: digite letras no chat.")
    @app_commands.checks.cooldown(1, 60.0)
    async def forca(self, interaction: discord.Interaction):
        if self._ocupado(interaction):
            return await interaction.response.send_message("Você já tem um jogo rolando neste canal.", ephemeral=True)
        chave = (interaction.channel_id, interaction.user.id)
        self._jogando.add(chave)
        try:
            palavra = random.choice(PALAVRAS)
            certas, erradas = set(), []

            def tela(extra=""):
                mostrada = " ".join(c.upper() if c in certas else "\\_" for c in palavra)
                return (
                    f"{FORCA_DESENHO[len(erradas)]}\n**{mostrada}**\n\n"
                    f"<:negative:1566274395603738634> Erradas: {', '.join(erradas).upper() or '—'}\n"
                    f"Digite uma letra ou a palavra inteira no chat. `sair` para desistir.{extra}"
                )

            await interaction.response.send_message(embed=embeds.info(tela(), title="🪢 Forca"))
            fim_em = time.monotonic() + DURACAO_MAX
            while len(erradas) < 6:
                m = await self._esperar_msg(interaction, min(90, max(1, fim_em - time.monotonic())))
                if m is None or m.content.strip().lower() == "sair":
                    fim = "<:y_tempo:1585488774459039787> Tempo esgotado!" if m is None else "🏳️ Você desistiu."
                    return await interaction.followup.send(embed=embeds.error(f"{fim} A palavra era **{palavra.upper()}**.", title="🪢 Forca"))
                tentativa = _sem_acento(m.content.strip())
                if not tentativa.isalpha():
                    continue
                if len(tentativa) > 1:
                    if tentativa == palavra:
                        certas.update(palavra)
                    else:
                        erradas.append(tentativa[:12])
                elif tentativa in palavra:
                    certas.add(tentativa)
                elif tentativa not in erradas:
                    erradas.append(tentativa)

                if set(palavra) <= certas:
                    extra = await self._premiar(interaction, XP_FORCA)
                    return await interaction.followup.send(embed=embeds.success(f"Você acertou: **{palavra.upper()}**!{extra}", title="🪢 Forca"))
                await interaction.edit_original_response(embed=embeds.info(tela(), title="🪢 Forca"))

            await interaction.edit_original_response(embed=embeds.info(tela(), title="🪢 Forca"))
            await interaction.followup.send(embed=embeds.error(f"Enforcado! A palavra era **{palavra.upper()}**.", title="🪢 Forca"))
        finally:
            self._jogando.discard(chave)

    # ─── Adivinhação ───
    @jogo.command(name="adivinhar", description="[Todos] Adivinhe o número de 1 a 100 em 7 tentativas.")
    @app_commands.checks.cooldown(1, 60.0)
    async def adivinhar(self, interaction: discord.Interaction):
        if self._ocupado(interaction):
            return await interaction.response.send_message("Você já tem um jogo rolando neste canal.", ephemeral=True)
        chave = (interaction.channel_id, interaction.user.id)
        self._jogando.add(chave)
        try:
            alvo = random.randint(1, 100)
            await interaction.response.send_message(embed=embeds.info(
                "Pensei em um número de **1 a 100**. Você tem **7 tentativas**.\nDigite no chat!",
                title="🔢 Adivinhação",
            ))
            fim_em = time.monotonic() + DURACAO_MAX
            for restante in range(7, 0, -1):
                while True:
                    m = await self._esperar_msg(interaction, min(60, max(1, fim_em - time.monotonic())))
                    if m is None:
                        return await interaction.followup.send(embed=embeds.error(f"<:y_tempo:1585488774459039787> Tempo esgotado! Era **{alvo}**.", title="🔢 Adivinhação"))
                    if m.content.strip().isdecimal() and len(m.content.strip()) <= 3:
                        palpite = int(m.content.strip())
                        break
                if palpite == alvo:
                    extra = await self._premiar(interaction, XP_ADIVINHA)
                    return await interaction.followup.send(embed=embeds.success(f"Acertou! Era **{alvo}**.{extra}", title="🔢 Adivinhação"))
                dica = "⬆️ É **maior**" if palpite < alvo else "⬇️ É **menor**"
                try:
                    await m.reply(f"{dica} que {palpite}. Restam **{restante - 1}** tentativas.", mention_author=False)
                except discord.HTTPException:
                    pass
            await interaction.followup.send(embed=embeds.error(f"Acabaram as tentativas! Era **{alvo}**.", title="🔢 Adivinhação"))
        finally:
            self._jogando.discard(chave)


async def setup(bot):
    await bot.add_cog(MiniGames(bot))
