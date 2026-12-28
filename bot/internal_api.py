# bot/internal_api.py
"""Flask interno — webhook Mercado Pago, Top.gg, DBL e endpoints internos."""
import asyncio
import hashlib
import hmac
import json
import logging
import math
import os
import secrets
import threading
import time
from datetime import datetime, timezone, timedelta
from functools import wraps

import discord
from discord import ui
from flask import Flask, jsonify, request, session

from bot.web import web_bp
from bot.auth import auth_bp
from cogs.leveling.core import vote_boost_cache
from shared.voto import novo_fim
from shared.supabase_client import _invalidate_guild, vitalicio
from shared.webhook import enviar_webhook
from utils import components as comp, embeds
from bot.rate_limit import _client_ip

logger = logging.getLogger(__name__)


# ============================================================
# Config de webhooks de votação
# ============================================================
def _int_env(name: str, default: int = 0) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


VOTE_CHANNEL_ID = _int_env("VOTE_CHANNEL_ID", 0)

# Maior formulário é o do cursor (1 MB) mais os textos do painel e do blog
MAX_CORPO = 4 * 1024 * 1024

# Rate limit in-memory para webhooks (por IP + por evento).
# O Waitress atende com várias threads, então o acesso é protegido por lock.
_WEBHOOK_RL: dict[str, list[float]] = {}
_WEBHOOK_RL_LOCK = threading.Lock()

# Janela aceita para o timestamp assinado do Top.gg (anti-replay)
_TOPGG_MAX_SKEW = 300
# Votos já processados (id do evento) — evita recompensa duplicada em reenvios
_VOTOS_VISTOS: dict[str, float] = {}


def _webhook_rate_ok(key: str, limit: int = 60, window: int = 60) -> bool:
    """Rate limit simples para webhooks (protege contra spam)."""
    now = time.time()
    cutoff = now - window
    with _WEBHOOK_RL_LOCK:
        if len(_WEBHOOK_RL) > 10_000:  # limpa IPs inativos (evita crescer sem limite)
            for k in [k for k, v in _WEBHOOK_RL.items() if not v or v[-1] < cutoff]:
                _WEBHOOK_RL.pop(k, None)
        bucket = [t for t in _WEBHOOK_RL.get(key, []) if t >= cutoff]
        if len(bucket) >= limit:
            _WEBHOOK_RL[key] = bucket
            return False
        bucket.append(now)
        _WEBHOOK_RL[key] = bucket
        return True


def _voto_novo(chave: str, ttl: int = 3600) -> bool:
    """True na primeira vez que um evento de voto é visto (dentro do TTL)."""
    now = time.time()
    with _WEBHOOK_RL_LOCK:
        for k in [k for k, t in _VOTOS_VISTOS.items() if now - t > ttl]:
            _VOTOS_VISTOS.pop(k, None)
        if chave in _VOTOS_VISTOS:
            return False
        _VOTOS_VISTOS[chave] = now
        return True


# ============================================================
# Helpers
# ============================================================
def _require_key(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        expected = os.getenv("BOT_API_KEY", "")
        recebida = request.headers.get("X-API-Key") or ""
        if not expected or not hmac.compare_digest(recebida.encode(), expected.encode()):
            return jsonify({"error": "unauthorized"}), 401
        return f(*args, **kwargs)
    return wrapper


def _get_bot_loop(bot):
    loop = getattr(bot, "_loop", None) or getattr(bot, "loop", None)
    if loop is None or loop.is_closed():
        return None
    return loop


async def revogar_premium(db, payment_id: str) -> None:
    """Estorno ou chargeback: tira só o Premium que este pagamento ativou."""
    res = await db._run(lambda: db.supabase.table("bot_premium")
                        .select("guild_id, user_id").eq("payment_id", payment_id).execute())
    for linha in res.data or []:
        await db.remove_premium(linha["guild_id"])
        dono = linha.get("user_id")
        if not dono:
            continue
        # sem outro servidor Premium, o perfil global também deixa de valer
        outros = await db._run(lambda d=dono: db.supabase.table("bot_premium")
                               .select("guild_id").eq("user_id", str(d)).limit(1).execute())
        if not outros.data:
            await db._run(lambda d=dono: db.supabase.table("user_badges").delete()
                          .eq("user_id", str(d)).eq("badge_name", "Premium").execute())
        logger.warning("[MP WEBHOOK] Premium revogado: guild %s (pagamento %s)", linha["guild_id"], payment_id)


def _validar_assinatura_mp() -> bool:
    secret = os.getenv("MP_WEBHOOK_SECRET", "").strip()
    if not secret:
        logger.warning("[MP WEBHOOK] MP_WEBHOOK_SECRET não configurada.")
        return False

    x_signature = request.headers.get("x-signature", "")
    x_request_id = request.headers.get("x-request-id", "")
    data_id = request.args.get("data.id") or request.args.get("id")

    if not x_signature or not data_id:
        logger.warning(
            "[MP WEBHOOK] Faltando x-signature ou data.id (sig=%s, id=%s)",
            bool(x_signature), data_id,
        )
        return False

    partes = {}
    for item in x_signature.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            partes[k.strip()] = v.strip()

    ts = partes.get("ts")
    v1 = partes.get("v1")
    if not ts or not v1:
        logger.warning("[MP WEBHOOK] x-signature malformado: %s", x_signature)
        return False

    manifest = f"id:{data_id};request-id:{x_request_id};ts:{ts};"

    esperado = hmac.new(
        secret.encode("utf-8"),
        manifest.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    ok = hmac.compare_digest(esperado.encode(), v1.encode())
    if not ok:
        logger.warning("[MP WEBHOOK] Assinatura não bate.")
    return ok


# ============================================================
# App factory
# ============================================================
def create_flask_app(bot) -> Flask:
    app = Flask(__name__, static_folder=None, template_folder=None)
    app.config["JSON_SORT_KEYS"] = False
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 604800

    secret = os.getenv("FLASK_SECRET_KEY", "").strip()
    if not secret or len(secret) < 32:
        raise RuntimeError(
            "FLASK_SECRET_KEY ausente ou muito curta (<32 chars). "
            "Configure uma string aleatória nas variáveis de ambiente."
        )
    app.secret_key = secret

    app.config.update(
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # O token do Discord vale 7 dias e o cookie não se renova: os dois vencem juntos
        PERMANENT_SESSION_LIFETIME=604800,
        SESSION_REFRESH_EACH_REQUEST=False,
        MAX_CONTENT_LENGTH=MAX_CORPO,
    )

    app.discord_bot = bot

    app.register_blueprint(web_bp)
    app.register_blueprint(auth_bp)

    @app.before_request
    def _ensure_csrf():
        # Arquivos não levam cookie: Set-Cookie/Vary: Cookie impede o cache da CDN
        if request.endpoint in ("web.static", "web.serve_fonts", "web.serve_deco"):
            return
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)

    # --------------------------------------------------------
    # Health
    # --------------------------------------------------------
    @app.route("/health", methods=["GET"])
    def health():
        inicio = getattr(bot, "_started_at", time.time())
        uptime_s = int(time.time() - inicio)
        d, resto = divmod(uptime_s, 86400)
        h, resto = divmod(resto, 3600)
        m, _ = divmod(resto, 60)

        try:
            import psutil
            proc = psutil.Process(os.getpid())
            mem_mb = proc.memory_info().rss / (1024 * 1024)
        except Exception:
            mem_mb = None

        falhas = getattr(bot, "extensions_falhas", [])
        pronto = bot.is_ready()
        loop_ok = _get_bot_loop(bot) is not None

        latency = None
        if bot.latency and math.isfinite(bot.latency):
            latency = round(bot.latency * 1000)

        return jsonify({
            "status": "ok" if (not falhas and pronto and loop_ok) else "degraded",
            "bot": str(bot.user) if bot.user else None,
            "ready": pronto,
            "loop_ok": loop_ok,
            "guilds": len(bot.guilds) if bot.guilds else 0,
            "latency_ms": latency,
            "uptime": f"{d}d {h}h {m}m",
            "memory_mb": round(mem_mb, 1) if mem_mb else None,
            "extensions_falhas": falhas,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }), 200

    # --------------------------------------------------------
    # Endpoints internos
    # --------------------------------------------------------
    @app.route("/internal/guild/<guild_id>/channels", methods=["GET"])
    @_require_key
    def internal_channels(guild_id: str):
        try:
            guild = bot.get_guild(int(guild_id))
        except ValueError:
            return jsonify({"error": "invalid guild_id"}), 400
        if not guild:
            return jsonify({}), 404
        return jsonify({
            str(c.id): {
                "name": c.name,
                "type": c.type.value if hasattr(c.type, "value") else int(c.type),
            }
            for c in guild.channels
        }), 200

    @app.route("/internal/cache/invalidate", methods=["POST"])
    @_require_key
    def invalidate_cache():
        data = request.get_json(silent=True) or {}
        guild_id = data.get("guild_id")
        if not guild_id:
            return jsonify({"error": "guild_id required"}), 400
        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        guild_cache.invalidate(f"premium:{guild_id}")
        return jsonify({"ok": True}), 200

    @app.route("/internal/premium/check/<guild_id>", methods=["GET"])
    @_require_key
    def internal_premium_check(guild_id: str):
        loop = _get_bot_loop(bot)
        if loop is None:
            return jsonify({"premium": False, "reason": "loop_unavailable"}), 503
        try:
            fut = asyncio.run_coroutine_threadsafe(
                bot.db.is_premium(str(guild_id)), loop,
            )
            ativo = fut.result(timeout=5)
            return jsonify({"premium": bool(ativo)}), 200
        except Exception as e:
            logger.exception("[premium check] erro: %s", e)
            return jsonify({"premium": False}), 500

    # --------------------------------------------------------
    # Webhook DiscordForge
    # --------------------------------------------------------
    @app.route("/forge/webhook", methods=["POST"])
    def forge_webhook():
        if not _webhook_rate_ok(f"forge:{_client_ip()}", limit=120, window=60):
            return "rate limited", 429

        secret = os.getenv("FORGE_WEBHOOK_SECRET", "").strip()
        if not secret:
            logger.warning("[FORGE WEBHOOK] FORGE_WEBHOOK_SECRET não configurado.")
            return "server configuration error", 500

        signature = request.headers.get("X-Forge-Signature", "")
        raw_body = request.get_data()

        expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()

        if not hmac.compare_digest(signature.encode(), expected.encode()):
            logger.warning("[FORGE WEBHOOK] Assinatura inválida — rejeitado.")
            return "invalid signature", 401

        try:
            event = json.loads(raw_body)
        except Exception:
            return "invalid payload", 400
        if not isinstance(event, dict) or not isinstance(event.get("data") or {}, dict):
            return "invalid payload", 400

        data = event.get("data") or {}
        if event.get("test") or data.get("test"):  # botão de teste do painel: não premia
            logger.info("[FORGE WEBHOOK] Teste recebido com sucesso.")
            return "", 204

        if event.get("type") == "vote.created":
            voter_id = str(data.get("voter_id") or "")
            if not voter_id.isdigit():
                logger.warning("[FORGE WEBHOOK] Voto sem voter_id válido.")
                return "invalid payload", 400
            evento_id = str(event.get("id") or data.get("id") or "")
            loop = _get_bot_loop(bot)
            if loop is None:  # sem marcar como visto, o reenvio ainda vale
                return "bot unavailable", 503
            if _voto_novo(f"forge:{evento_id or voter_id + ':' + str(int(time.time() // 3600))}"):
                logger.info("[FORGE WEBHOOK] Voto recebido de %s", voter_id)
                asyncio.run_coroutine_threadsafe(
                    _processar_recompensa_voto(voter_id, "DiscordForge"), loop
                )

        return "", 204

    # --------------------------------------------------------
    # Webhooks de Votação (Top.gg e DiscordBotList)
    # --------------------------------------------------------

    trava_boost = asyncio.Lock()

    async def _processar_recompensa_voto(user_id: str, site: str):
        """Dá a badge, ativa o boost e notifica o usuário (canal + DM) — tudo com UI V2."""
        try:
            if bot.user is None:
                logger.warning("[VOTE] bot.user None — pulando recompensa de %s", user_id)
                return

            # 1. DAR A BADGE "APOIADOR" (só é anunciada na primeira vez)
            badge_nova = False
            try:
                tem = await bot.db._run(
                    lambda: bot.supabase.table("user_badges").select("badge_name")
                    .eq("user_id", str(user_id)).eq("badge_name", "Apoiador").execute()
                )
                if not tem.data:
                    await bot.db._run(
                        lambda: bot.supabase.table("user_badges").upsert({
                            "user_id": str(user_id),
                            "badge_name": "Apoiador"
                        }, on_conflict="user_id,badge_name").execute()
                    )
                    badge_nova = True
            except Exception as e:
                logger.exception("[VOTE BADGE] Erro ao dar badge: %s", e)

            # 2. SOMAR 12 HORAS AO BOOST DE 1.5x (teto de 24 horas)
            agora = datetime.now(timezone.utc)
            fim = novo_fim(None, agora)
            try:
                async with trava_boost:  # dois sites ao mesmo tempo não podem perder um voto
                    atual = await bot.db._run(
                        lambda: bot.supabase.table("user_profiles").select("vote_boost_until")
                        .eq("user_id", str(user_id)).eq("guild_id", "global").execute()
                    )
                    fim = novo_fim(atual.data[0].get("vote_boost_until") if atual.data else None, agora)
                    await bot.db._run(
                        lambda: bot.supabase.table("user_profiles").upsert({
                            "user_id": str(user_id),
                            "guild_id": "global",
                            "vote_boost_until": fim.isoformat()
                        }, on_conflict="user_id,guild_id").execute()
                    )
            except Exception as e:
                logger.exception("[VOTE BOOST] Erro ao salvar boost: %s", e)
            boost = f"**1.5x XP Global** até <t:{int(fim.timestamp())}:f>"
            vote_boost_cache.invalidate(str(user_id))

            logger.info("[VOTE] Recompensa de %s entregue para o usuário %s", site, user_id)

            # 3. MENSAGEM PÚBLICA (V2): webhook de votos ou, se falhar, o canal
            try:
                c = comp.container(accent=embeds.PRIMARY)
                c.add_item(comp.section(
                    f"## <:poin_parceiro:1586860476606980267> Obrigado por votar!\n"  # webhook: só emoji do servidor, não do app
                    f"<@{user_id}> votou no **{site}** e recebeu:\n\n"
                    + ("<:poin_apoiador:1586860482600640636> Badge **Apoiador**\n" if badge_nova else "")
                    + f"⚡ {boost}",
                    accessory=comp.thumb(
                        bot.user.display_avatar.url
                        if bot.user and bot.user.display_avatar
                        else "https://poin.yngs.dev/static/img/otters/positive.png?v=2"
                    ),
                ))
                v = ui.LayoutView(timeout=None)
                v.add_item(c)
                if not await enviar_webhook("VOTE_WEBHOOK_URL", view=v):
                    canal = bot.get_channel(VOTE_CHANNEL_ID) if VOTE_CHANNEL_ID else None
                    if canal:
                        await canal.send(view=v)
                    else:
                        logger.warning("[VOTE WARNING] Sem webhook nem canal de votos válido.")
            except Exception as e:
                logger.exception("[VOTE ERROR] Erro ao anunciar voto: %s", e)

            # 4. DM PARA O USUÁRIO (V2)
            try:
                user = bot.get_user(int(user_id)) or await bot.fetch_user(int(user_id))
            except Exception:
                user = None

            if user:
                try:
                    c = comp.container(accent=embeds.SUCCESS)
                    c.add_item(comp.text(
                        f"## <:y_parceiro:1585486266441662474> Obrigado por votar!\n"
                        f"Você votou no Poin no **{site}**.\n\n"
                        f"<:y_presente:1585488794344493178> **Recompensas:**\n"
                        + ("• 🏅 Badge **Apoiador**\n" if badge_nova else "")
                        + f"• ⚡ {boost}"
                    ))
                    v = ui.LayoutView(timeout=None)
                    v.add_item(c)
                    await user.send(view=v)
                except Exception:
                    logger.info("[VOTE INFO] Não foi possível enviar DM para %s (DMs fechadas).", user_id)

        except Exception as e:
            logger.exception("[VOTE ERROR] Erro geral ao processar voto de %s: %s", user_id, e)

    @app.route("/webhook/topgg", methods=["POST"])
    def topgg_webhook():
        if not _webhook_rate_ok(f"topgg:{_client_ip()}", limit=120, window=60):
            return jsonify({"error": "rate_limited"}), 429

        webhook_secret = os.getenv("TOPGG_WEBHOOK_SECRET", "").strip()
        if not webhook_secret:
            logger.warning("[TOPGG] TOPGG_WEBHOOK_SECRET não configurado no .env")
            return jsonify({"error": "Server configuration error"}), 500

        signature = request.headers.get("X-TopGG-Signature")
        if not signature:
            return jsonify({"error": "Missing signature"}), 401

        raw_body = request.get_data(as_text=True)

        try:
            partes = dict(p.strip().split("=", 1) for p in signature.split(","))
            timestamp = partes["t"]
            received_sig = partes["v1"]
            ts_int = int(timestamp)
        except Exception:
            return jsonify({"error": "Invalid signature format"}), 400

        # Anti-replay: rejeita assinaturas antigas (um voto capturado não pode
        # ser reenviado depois para ganhar o boost de novo)
        if abs(time.time() - (ts_int / 1000 if ts_int > 10**11 else ts_int)) > _TOPGG_MAX_SKEW:
            logger.warning("[TOPGG] Timestamp fora da janela — rejeitado.")
            return jsonify({"error": "Stale signature"}), 401

        message = f"{timestamp}.{raw_body}"
        expected_sig = hmac.new(
            webhook_secret.encode(), message.encode(), hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(expected_sig.encode(), received_sig.encode()):
            logger.warning("[TOPGG] Assinatura inválida — rejeitado.")
            return jsonify({"error": "Invalid signature"}), 401

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Invalid JSON"}), 400

        if data.get("type") == "vote.create":
            payload = data.get("data") or {}
            voter_id = str((payload.get("user") or {}).get("platform_id") or "")
            if not voter_id.isdigit():
                return jsonify({"error": "Invalid payload"}), 400
            logger.info("[TOPGG] Voto recebido de %s", voter_id)

            loop = _get_bot_loop(bot)
            if loop is None:  # 5xx faz o site reenviar; 200 perderia o voto
                return jsonify({"error": "bot_unavailable"}), 503
            if _voto_novo(f"topgg:{payload.get('id') or voter_id + ':' + timestamp}"):
                asyncio.run_coroutine_threadsafe(
                    _processar_recompensa_voto(voter_id, "Top.gg"), loop
                )

        elif data.get("type") == "webhook.test":
            logger.info("[TOPGG] Teste de webhook recebido com sucesso!")

        return jsonify({"status": "ok"}), 200

    @app.route("/webhook/dbl", methods=["POST"])
    def dbl_webhook():
        if not _webhook_rate_ok(f"dbl:{_client_ip()}", limit=120, window=60):
            return jsonify({"error": "rate_limited"}), 429

        webhook_secret = os.getenv("DBL_WEBHOOK_SECRET", "").strip()
        if not webhook_secret:
            logger.warning("[DBL] DBL_WEBHOOK_SECRET não configurado no .env")
            return jsonify({"error": "Server configuration error"}), 500

        auth_header = request.headers.get("Authorization")
        if not auth_header or not hmac.compare_digest(auth_header.encode(), webhook_secret.encode()):
            logger.warning("[DBL] Assinatura inválida — rejeitado.")
            return jsonify({"error": "Unauthorized"}), 401

        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not str(data.get("id") or "").isdigit():
            return jsonify({"error": "Invalid payload"}), 400

        voter_id = str(data["id"])
        logger.info("[DBL] Voto recebido de %s", voter_id)

        loop = _get_bot_loop(bot)
        if loop is None:
            return jsonify({"error": "bot_unavailable"}), 503
        # DBL permite 1 voto a cada 12h: ignora reenvios do mesmo voto
        if _voto_novo(f"dbl:{voter_id}", ttl=600):
            asyncio.run_coroutine_threadsafe(
                _processar_recompensa_voto(voter_id, "DiscordBotList"), loop
            )

        return jsonify({"status": "ok"}), 200

    # --------------------------------------------------------
    # Webhook Mercado Pago
    # --------------------------------------------------------
    @app.route("/webhook/mercadopago", methods=["POST"])
    def mercadopago_webhook():
        if not _webhook_rate_ok(f"mp:{_client_ip()}", limit=120, window=60):
            return jsonify({"error": "rate_limited"}), 429

        if not _validar_assinatura_mp():
            logger.warning("[MP WEBHOOK] Assinatura inválida — rejeitado.")
            return jsonify({"error": "invalid signature"}), 401

        mp_token = os.getenv("MP_ACCESS_TOKEN")
        data = request.get_json(silent=True) or {}

        topic = data.get("type") or data.get("action")
        if topic != "payment" and "payment" not in str(data.get("resource", "")):
            return jsonify({"status": "ignored"}), 200

        payment_id = (data.get("data") or {}).get("id")
        if not payment_id and "resource" in data:
            try:
                payment_id = str(data["resource"]).split("/")[-1]
            except Exception:
                pass

        if not payment_id or not mp_token:
            return jsonify({"status": "no_payment_id"}), 200

        loop = _get_bot_loop(bot)
        if loop is None:
            logger.warning("[MP WEBHOOK] Loop do bot indisponível — pedindo retry")
            return jsonify({"status": "loop_unavailable"}), 503

        import aiohttp

        async def _fetch_payment():
            headers = {"Authorization": f"Bearer {mp_token}"}
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.get(
                        f"https://api.mercadopago.com/v1/payments/{payment_id}",
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=10),
                    ) as resp:
                        if resp.status == 200:
                            return await resp.json()
                        if resp.status == 404:  # aviso de teste ou pagamento de outra conta
                            return {}
                        logger.warning("[MP WEBHOOK] consulta do pagamento %s: HTTP %s", payment_id, resp.status)
            except Exception as e:
                logger.exception("[MP WEBHOOK] fetch erro: %s", e)
            return None

        try:
            fut = asyncio.run_coroutine_threadsafe(_fetch_payment(), loop)
            payment = fut.result(timeout=15)
        except Exception as e:
            logger.exception("[MP WEBHOOK] thread erro: %s", e)
            payment = None

        if payment is None:  # falha nossa: 5xx faz o Mercado Pago avisar de novo
            return jsonify({"status": "fetch_failed"}), 502
        if payment.get("status") in ("refunded", "charged_back"):
            try:
                asyncio.run_coroutine_threadsafe(
                    revogar_premium(bot.db, str(payment_id)), loop).result(timeout=15)
            except Exception as e:
                logger.exception("[MP WEBHOOK] revogação falhou %s: %s", payment_id, e)
                return jsonify({"status": "revoke_failed"}), 502
            return jsonify({"status": "revoked"}), 200
        if payment.get("status") != "approved":
            return jsonify({"status": "not_approved"}), 200

        # Defesa extra: só ativa se o valor pago e a moeda conferem com o preço
        from shared.constants import PREMIUM_PRICE
        try:
            valor_pago = float(payment.get("transaction_amount") or 0)
        except (TypeError, ValueError):
            valor_pago = 0.0
        if payment.get("currency_id", "BRL") != "BRL" or valor_pago + 0.01 < float(PREMIUM_PRICE):
            logger.warning(
                "[MP WEBHOOK] Pagamento %s com valor/moeda inesperado: %s %s",
                payment_id, valor_pago, payment.get("currency_id"),
            )
            return jsonify({"status": "invalid_amount"}), 200

        meta = payment.get("metadata") or {}
        guild_id = str(meta.get("guild_id") or "").strip()
        user_id = meta.get("user_id")

        if not guild_id:
            logger.warning("[MP WEBHOOK] metadata incompleta: %s", meta)
            return jsonify({"status": "missing_metadata"}), 200

        async def _verificar_e_ativar() -> bool:
            """True se o premium está ativo; False pede novo aviso ao Mercado Pago."""
            try:
                payment_str = str(payment_id)

                try:
                    await bot.db._run(
                        lambda: bot.supabase.table("premium_payments").upsert({
                            "payment_id": payment_str,
                            "guild_id": guild_id,
                            "user_id": str(user_id) if user_id else None,
                            "amount": (float(payment.get("transaction_amount"))
                                       if payment.get("transaction_amount") is not None
                                       else None),
                            "external_reference": payment.get("external_reference"),
                            "created_at": datetime.now(timezone.utc).isoformat(),
                        }, on_conflict="payment_id").execute()
                    )
                except Exception as e:
                    logger.exception("[MP WEBHOOK] Erro ao registrar pagamento %s: %s", payment_str, e)
                    return False

                # Vencido ou temporário não conta: quem pagou leva o vitalício
                if vitalicio(await bot.db.get_premium_status(guild_id)):
                    logger.info("[MP WEBHOOK] Servidor %s já era premium. Ignorando ativação dupla.", guild_id)
                    return True

                await bot.db._run(
                    lambda: bot.supabase.table("bot_premium")
                    .upsert({
                        "guild_id": guild_id,
                        "status": True,
                        "user_id": str(user_id) if user_id else None,
                        "payment_id": payment_str,
                        "expires_at": None,
                    }, on_conflict="guild_id").execute()
                )
                _invalidate_guild(guild_id)
                logger.info("[MP WEBHOOK] Premium Vitalício Ativado: %s (user %s)", guild_id, user_id)
            except Exception as e:
                logger.exception("[MP WEBHOOK DB] erro: %s", e)
                return False

            # Extras: falhar aqui não desfaz a ativação
            try:
                if user_id:
                    try:
                        await bot.db._run(
                            lambda: bot.supabase.table("user_badges").upsert({
                                "user_id": str(user_id),
                                "badge_name": "Premium"
                            }, on_conflict="user_id,badge_name").execute()
                        )
                        logger.info("[MP WEBHOOK] Badge Premium concedida ao usuário %s", user_id)
                    except Exception as e:
                        logger.exception("[MP WEBHOOK] Erro ao conceder badge: %s", e)

                if user_id:
                    try:
                        user = await bot.fetch_user(int(user_id))
                        guild = bot.get_guild(int(guild_id))

                        emb = discord.Embed(
                            title="<:y_festa:1585488798400122950> Premium Ativado!",
                            description=(
                                f"**Servidor:** {guild.name if guild else guild_id}\n\n"
                                f"O Poin Premium foi ativado com sucesso e é **vitalício**!\n"
                                f"<:y_gema:1585488812648173610> Você recebeu a badge **Premium** no seu perfil.\n"
                                f"💡 Aproveite todos os recursos exclusivos."
                            ),
                            color=0x57F287,
                        )
                        await user.send(embed=emb)
                    except Exception as e:
                        logger.exception("[MP DM] falhou: %s", e)

            except Exception as e:
                logger.exception("[MP WEBHOOK] extras: %s", e)
            return True

        try:
            fut = asyncio.run_coroutine_threadsafe(_verificar_e_ativar(), loop)
            ativado = fut.result(timeout=15)
        except Exception as e:
            logger.exception("[MP WEBHOOK DB] thread erro: %s", e)
            ativado = False
        if not ativado:
            return jsonify({"status": "activation_failed"}), 500

        return jsonify({"status": "success"}), 200

    return app