import logging
import os
import sys
import threading

# ─── Fix UnicodeEncodeError no Windows (cp1252 + emoji) ───────────────
for _stream in (sys.stdout, sys.stderr):
    try:
        if _stream.encoding and _stream.encoding.lower() != "utf-8":
            _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass
# ──────────────────────────────────────────────────────────────────────

from dotenv import load_dotenv
from waitress import serve

load_dotenv()

logger = logging.getLogger("poinbot.main")


def setup_logging() -> None:
    """Configura logging global.

    Sem isso, NENHUM `logger.exception(...)` dos cogs aparece no console
    ou nos logs do Discloud. Idempotente.
    """
    root = logging.getLogger()
    if root.handlers:
        return

    root.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    root.addHandler(handler)

    # Reduz spam de libs externas (Discord reconnects, HTTP, etc.)
    for noisy in (
        "discord", "discord.http", "discord.gateway", "discord.client",
        "urllib3", "httpx", "httpcore", "werkzeug", "waitress",
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main() -> None:
    setup_logging()

    token = (os.getenv("DISCORD_TOKEN") or "").strip()
    if not token:
        logger.critical("DISCORD_TOKEN não encontrado no .env!")
        sys.exit(1)

    from bot.bootstrap import create_bot
    from bot.internal_api import create_flask_app

    try:
        bot = create_bot()
    except Exception:
        logger.exception("create_bot falhou")
        sys.exit(1)

    try:
        flask_app = create_flask_app(bot)
    except Exception:
        logger.exception("create_flask_app falhou")
        sys.exit(1)

    if flask_app is None:
        logger.critical(
            "create_flask_app retornou None. Verifique se a função termina "
            "com `return app` em bot/internal_api.py."
        )
        sys.exit(1)

    port = int(os.getenv("PORT", 8080))

    def _run_bot() -> None:
        try:
            bot.run(token, log_handler=None)
        except KeyboardInterrupt:
            logger.info("Bot interrompido por KeyboardInterrupt.")
        except Exception:
            logger.exception("Bot do Discord caiu")
            # Flask continuaria vivo servindo um bot morto.
            # Matar o processo força o Discloud (AUTORESTART=true) a reiniciar tudo.
            os._exit(1)

    bot_thread = threading.Thread(
        target=_run_bot, daemon=True, name="discord-bot",
    )
    bot_thread.start()
    logger.info("🤖 Bot do Discord iniciado em thread separada")

    logger.info("🌐 Poin web rodando (Waitress) na porta %s", port)
    serve(
        flask_app,
        host="0.0.0.0",
        port=port,
        threads=16,
        ident="Poin",
        clear_untrusted_proxy_headers=True,
        max_request_body_size=4 * 1024 * 1024,
    )


if __name__ == "__main__":
    main()