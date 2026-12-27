# bot/bootstrap.py
"""LevelBot — classe principal."""
import asyncio
import logging
import os
import signal
import threading
import time
from pathlib import Path

import aiohttp
import discord
from discord.ext import commands, tasks

from bot.organizar import organizar
from utils import emojis_app
from utils.artes import COMUNIDADE_ID
from bot.errors import install as install_error_handler, report_error
from shared.novidades import publicar_novidades
from shared.supabase_client import build_database

logger = logging.getLogger(__name__)

EXTENSIONS = [
    "cogs.leveling.core",
    "cogs.leveling.voice",
    "cogs.leveling.rewards",
    "cogs.commands.leaderboard",
    "cogs.commands.profile",
    "cogs.commands.admin_xp",
    "cogs.config.quick",
    "cogs.config.settings",
    "cogs.config.blacklist",
    "cogs.config.joinrole",
    "cogs.config.boas_vindas",
    "cogs.reputacao",
    "cogs.automacoes",
    "cogs.config.command_block",
    "cogs.config.logs",
    "cogs.config.logs_panel",
    "cogs.moderation.moderation",
    "cogs.moderation.protecao",
    "cogs.moderation.armadilha",
    "cogs.moderation.automod",
    "cogs.moderation.tribunal",
    "cogs.moderation.tribunal_panel",    
    "cogs.utility.help",
    "cogs.utility.info",
    "cogs.utility.utils",
    "cogs.utility.afk",
    "cogs.utility.dm",
    "cogs.premium",
    "cogs.owner",
    "cogs.entrada",
    "cogs.config.setup",
    "cogs.economy",
    "cogs.mass_actions",
    "cogs.shop",
    "cogs.analytics",
    "cogs.conquistas",
    "cogs.missoes",
    "cogs.prestigio",
    "cogs.destaques",
    "cogs.sorteios",
    "cogs.represa",
    "cogs.minigames",
    "cogs.fun",
    "cogs.discordforge",
    "cogs.artes",
    "cogs.aparencia",
    "cogs.retrospectiva",
]


async def sync_commands_to_dbl(bot) -> None:
    """Sincroniza comandos de barra com a DiscordBotList."""
    dbl_token = os.getenv("DBL_API_TOKEN")
    bot_id = os.getenv("BOT_ID")

    if not dbl_token or not bot_id:
        logger.info(
            "[DBL] DBL_API_TOKEN ou BOT_ID não configurados. Pulando sincronização."
        )
        return

    commands = bot.tree.get_commands()
    if not commands:
        logger.warning("[DBL] Nenhum comando de barra encontrado para enviar à DBL.")
        return

    commands_data = [
        {"name": cmd.name, "description": cmd.description, "type": 1}
        for cmd in commands
    ]

    url = f"https://discordbotlist.com/api/v1/bots/{bot_id}/commands"
    headers = {
        "Authorization": f"Bot {dbl_token}",
        "Content-Type": "application/json",
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                url, headers=headers, json=commands_data,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                if response.status == 200:
                    logger.info("✅ Lista de comandos enviada com sucesso para a DBL!")
                else:
                    body = (await response.text())[:300]
                    logger.error(
                        "[DBL] Erro ao enviar comandos. Status: %s | %s",
                        response.status, body,
                    )
    except Exception as e:
        logger.exception("[DBL] Erro na requisição: %s", e)


class LevelBot(commands.AutoShardedBot):
    def __init__(self) -> None:
        owner_raw = (os.getenv("BOT_OWNER_ID") or "").strip()
        super().__init__(
            # O bot só usa comandos slash; menção como prefixo evita que
            # QUALQUER mensagem seja interpretada como comando.
            command_prefix=commands.when_mentioned,
            intents=self._build_intents(),
            help_command=None,
            owner_id=int(owner_raw) if owner_raw.isdigit() else None,
            # Segurança: mensagens configuradas por usuários (level up,
            # boas-vindas...) nunca podem pingar @everyone/@here ou cargos.
            allowed_mentions=discord.AllowedMentions(
                everyone=False, roles=False, users=True, replied_user=True,
            ),
            max_messages=1000,
        )
        self._registrar_emojis()
        self.supabase, self.db = build_database()
        self._started_at = time.time()
        self.extensions_falhas: list[str] = []
        self._shutdown_started = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._status_idx: int = 0
        self._dbl_synced: bool = False

    @staticmethod
    def _build_intents() -> discord.Intents:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.guilds = True
        intents.invites = True
        intents.voice_states = True
        return intents

    def _registrar_emojis(self) -> None:
        self.correct = "<:positive:1566274397466009691>"
        self.incorrect = "<:negative:1566274395603738634>"
        self.warning = "<:warning:1566274393787731978>"
        self.star = "<:y_parceiro:1585486266441662474>"
        self.premium = "<:y_gema:1585488812648173610>"
        self.heart = "<:y_apoiador:1585486245927059456>"
        self.loading = "<:y_tempo:1585488774459039787>"
        self.streak = "<:y_fogo:1585488804310032395>"
        self.badge_staff = "<:staff:1566274391774601277>"
        self.badge_bug = "<:bug_hunter:1566274388846706788>"
        self.badge_beta = "<:beta_user:1566274386892427284>"
        self.badge_premium = "<:premium:1566274385025704088>"
        self.badge_dev = "<:y_yngs_dev:1585486283403436053>"
        self.badge_apoiador = "<:y_apoiador:1585486245927059456>"

    def _install_signal_handlers(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            logger.info("Bot em thread secundária — signal handlers ignorados")
            return
        loop = asyncio.get_running_loop()

        def _shutdown() -> None:
            if self._shutdown_started:
                return
            self._shutdown_started = True
            logger.info("🛑 Encerrando...")
            self._task_close = asyncio.create_task(self.close())

        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, _shutdown)
            except NotImplementedError:
                pass

    async def setup_hook(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._install_signal_handlers()
        install_error_handler(self)

        for ext in EXTENSIONS:
            try:
                await self.load_extension(ext)
                logger.info("✔️ %s", ext)
            except Exception as e:
                self.extensions_falhas.append(ext)
                logger.exception("❌ %s: %s", ext, e)

        organizar(self)

        try:
            synced = await self.tree.sync()
            logger.info("✨ %s comandos slash sincronizados!", len(synced))
        except Exception as e:
            logger.exception("❌ Erro ao sincronizar slash: %s", e)

        try:  # /arte existe só na comunidade oficial
            await self.tree.sync(guild=discord.Object(id=COMUNIDADE_ID))
        except discord.HTTPException as e:
            logger.warning("⚠️ Sync do /arte na comunidade falhou: %s", e)

        # Emojis próprios (assets/emojis) no lugar dos comuns; sobe os que faltam em segundo plano
        self._task_emojis = asyncio.create_task(emojis_app.instalar(
            self, Path(__file__).resolve().parent.parent / "assets" / "emojis"))

        # Posts novos da pasta novidades/ vão para a aba Novidades do site
        self._task_novidades = asyncio.create_task(publicar_novidades(self))

        if self.extensions_falhas:
            logger.warning(
                "⚠️ %s extensões falharam: %s",
                len(self.extensions_falhas), self.extensions_falhas,
            )

    async def on_ready(self) -> None:
        logger.info("✔️ Bot conectado como %s!", self.user)

        if not self.status_loop.is_running():
            self.status_loop.start()

        if not self._dbl_synced:
            try:
                await sync_commands_to_dbl(self)
            except Exception as e:
                logger.exception("⚠️ Sync DBL falhou: %s", e)
            self._dbl_synced = True

    async def on_message(self, message: discord.Message) -> None:
        # Intencionalmente vazio: os Cogs cuidam dos listeners próprios
        return

    async def on_error(self, event_method: str, /, *args, **kwargs) -> None:
        """Erros não tratados em listeners (on_message, on_member_join...)."""
        import sys
        error = sys.exc_info()[1]
        if error is None:
            return await super().on_error(event_method, *args, **kwargs)
        await report_error(self, error, context=f"evento {event_method}")

    def _statuses(self) -> list[discord.BaseActivity]:
        """Monta a lista de status dinamicamente (evita referência stale a len(self.guilds))."""
        return [
            discord.Activity(
                type=discord.ActivityType.watching,
                name="você subir de nível 🦦",
            ),
            discord.Activity(
                type=discord.ActivityType.listening,
                name="/ajuda para ver meus comandos",
            ),
            discord.Activity(
                type=discord.ActivityType.playing,
                name="esconde-esconde no rio 🌊",
            ),
            discord.Activity(
                type=discord.ActivityType.watching,
                name=f"{len(self.guilds)} servidores felizes ✨",
            ),
            # Status "custom" exige CustomActivity (Activity(type=custom) não aparece)
            discord.CustomActivity(name="Me manda um /daily! 🪙"),
            discord.CustomActivity(name="Vota em mim com /info votar 💜"),
            discord.CustomActivity(name="Sua arte no Poin: /arte enviar na comunidade 🎨"),
            discord.CustomActivity(name="Monte seu perfil com /perfil ✨"),
            discord.CustomActivity(name="Gaste suas moedas na /loja 🛒"),
        ]

    @tasks.loop(seconds=45)
    async def status_loop(self) -> None:
        if self.is_closed():
            return
        try:
            statuses = self._statuses()
            status = statuses[self._status_idx % len(statuses)]
            self._status_idx += 1
            await self.change_presence(activity=status, status=discord.Status.online)
        except Exception as e:
            logger.warning("⚠️ status loop: %s", e)

    @status_loop.before_loop
    async def before_status_loop(self) -> None:
        await self.wait_until_ready()


def create_bot() -> LevelBot:
    return LevelBot()