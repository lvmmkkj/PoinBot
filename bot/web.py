# bot/web.py
"""Landing page + loja premium + dashboard do Poin."""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
import unicodedata
import uuid
import markdown  # type: ignore
import bleach  # type: ignore
from bleach.css_sanitizer import CSSSanitizer  # type: ignore
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from flask import flash, url_for, send_from_directory
from markupsafe import Markup
from PIL import Image
import time as _time
from shared.cache import guild_cache

import aiohttp
import discord
from flask import (
    Blueprint, abort, current_app, jsonify, redirect, render_template,
    request, session,
)

from shared.command_utils import contar_comandos_folha, OWNER_ONLY
from bot.docs_data import DOCS_DB
from bot.rate_limit import _rate_limit
from bot.rbac import require_guild_access
from cogs.leveling.rewards import testar_anuncio, validar_anuncio
from cogs.moderation.automod import _compiled
from shared.supabase_client import buscar_tudo

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════
# Sanitização defensiva de campos do perfil (contra XSS via CSS)
# ═══════════════════════════════════════════════════════════
_ALLOWED_FONTS = {
    "Segoe UI Gras 700.ttf", "Orbitron-Medium.ttf", "Orbitron-Black.ttf",
    "Montserrat-Medium.ttf", "Fredoka-Medium.ttf", "PlayfairDisplay-Bold.ttf",
    "MPLUSRounded1c-Bold.ttf", "Minecraftia-Regular.ttf", "DancingScript-Bold.ttf",
    "Poppins-Bold.ttf", "PressStart2P-Regular.ttf", "UnifrakturCook-Bold.ttf",
    "JetBrainsMono-Bold.ttf", "Baloo2-Bold.ttf", "Verdana Regular.ttf",
    "DejaVuSerifCondensed.ttf",
}

_ALLOWED_DECOS = {
    "anjinho_deco", "flores_deco", "ninja_deco", "rgb_deco", "gato_fome_deco",
    "caveiras_azul_deco", "caveiras_vermelho_deco", "vampiro_deco", "olho_deco",
    "fantasma_deco", "espinhos_preto_deco", "lua_branca_deco", "lua_vermelha_deco",
    "tarot_deco", "dragao_rosa_deco", "nuvem_deco", "louros_deco",
    "rosas_brancas_deco", "rosas_pretas_deco", "outono_deco", "folhas_outono_deco",
    "borboletas_deco", "gatinho_listrado_deco", "gatinha_lacinho_deco",
    "gatinho_rosa_deco", "coracoes_pixel_deco", "raiva_deco", "skill_issue_deco",
}

_ALLOWED_ANIMS = {"none", "fadeIn", "slideUp", "pulse", "float"}
_HEX_RE = re.compile(r"^#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")


def _safe_hex_color(raw: str | None, fallback: str = "#3498DB") -> str:
    """Valida cor HEX. Normaliza #FFF → #FFFFFF. Retorna fallback se inválida."""
    if not raw:
        return fallback
    raw = str(raw).strip()
    if _HEX_RE.match(raw):
        if len(raw) == 4:
            raw = "#" + raw[1] + raw[1] + raw[2] + raw[2] + raw[3] + raw[3]
        return raw.upper()
    return fallback


def _safe_url(raw: str | None) -> str | None:
    """Valida URL (http/https ou /static/). Retorna None se inválida."""
    if not raw:
        return None
    raw = str(raw).strip()
    if len(raw) > 500:
        return None
    # A URL vai parar dentro de CSS (url('...')) no perfil público:
    # bloqueia caracteres que poderiam fechar a string/regra.
    if any(c in raw for c in "'\"()\\<>{};") or any(c.isspace() for c in raw):
        return None
    if raw.startswith(("http://", "https://", "/static/")):
        return raw
    return None


def _safe_slug(raw: str | None) -> str | None:
    """Valida custom_slug (apenas a-z, 0-9, _ e -)."""
    if not raw:
        return None
    raw = str(raw).strip().lower()
    raw = re.sub(r"[^a-z0-9_-]", "", raw)
    return raw[:30] or None


BASE_DIR = Path(__file__).resolve().parent.parent

web_bp = Blueprint(
    "web", __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
    static_url_path="/static",
)

# Cursores enviados ficam em data/ (preservado entre deploys), não em static/
_CURSOR_DIR = BASE_DIR / "data" / "uploads" / "cursors"
_CURSOR_RE = re.compile(r"^/uploads/cursors/(\d+_cursor_\d+\.png)$")
_FUNDOS_PADRAO_RE = re.compile(r"^(?:https://(?:(?:www\.)?poinbot\.xyz|poin\.yngs\.dev))?/static/img/backgrounds/default_[1-5]\.jpg$")
_SOCIAL_NOMES = {
    "twitter": "Twitter / X", "github": "GitHub", "youtube": "YouTube", "twitch": "Twitch",
    "tiktok": "TikTok", "instagram": "Instagram", "site": "Website",
}


@web_bp.route("/uploads/cursors/<path:filename>")
def serve_cursor(filename):
    return send_from_directory(str(_CURSOR_DIR), filename, max_age=86400)


def _apagar_cursor(caminho: str | None) -> None:
    m = _CURSOR_RE.match(caminho or "")
    if not m:
        return
    try:
        (_CURSOR_DIR / m.group(1)).unlink(missing_ok=True)
    except OSError:
        pass


def _validar_form_perfil(form, guild_id: str, perfil_salvo: dict) -> tuple[dict, dict]:
    """Valida o formulário do editor. Retorna (erros por campo, valores).

    valores["_exibir"] guarda o que a pessoa digitou, para reexibir o
    formulário sem perder nada quando houver erro.
    """
    from utils.imagem_url import checar_imagem_url

    erros: dict[str, str] = {}
    v: dict[str, Any] = {}
    exibir: dict[str, Any] = {}

    bio = (form.get("bio") or "").strip()
    exibir["bio"] = bio
    if len(bio) > 120:
        erros["bio"] = f"A biografia tem {len(bio)} caracteres; o máximo é 120."
    v["bio"] = bio[:120]

    cor = (form.get("color") or "").strip()
    exibir["color"] = cor or "#3498DB"
    if cor and not _HEX_RE.match(cor):
        erros["color"] = "Cor inválida. Use o formato #RRGGBB, por exemplo #FF5733."
    v["color"] = _safe_hex_color(cor, "#3498DB")

    for campo, padrao, maximo in (("blur", 0, 20), ("opacity", 100, 100)):
        bruto = (form.get(campo) or "").strip()
        exibir[campo] = bruto or padrao
        try:
            n = int(bruto) if bruto else padrao
        except ValueError:
            erros[campo] = "Valor inválido."
            n = padrao
        v[campo] = max(0, min(maximo, n))

    fundo = (form.get("bg_url") or "").strip()
    exibir["background_url"] = fundo
    if not fundo:
        v["background_url"] = None
    elif _FUNDOS_PADRAO_RE.match(fundo):
        v["background_url"] = fundo
    elif fundo == (perfil_salvo.get("background_url") or ""):
        v["background_url"] = _safe_url(fundo)  # já validado antes: não baixa de novo
    else:
        msg = checar_imagem_url(fundo)
        if msg:
            erros["bg_url"] = msg
        v["background_url"] = None if msg else fundo

    deco = form.get("avatar_decoration", "none")
    exibir["avatar_decoration"] = deco
    exibir["font_style"] = form.get("font")
    exibir["profile_font"] = form.get("profile_font")
    exibir["profile_animation"] = form.get("profile_animation")

    if guild_id == "global":
        slug_bruto = (form.get("custom_slug") or "").strip()
        exibir["custom_slug"] = slug_bruto
        if slug_bruto and not re.fullmatch(r"[A-Za-z0-9_-]{1,30}", slug_bruto):
            erros["custom_slug"] = "Use só letras sem acento, números, - e _ (até 30)."
        v["custom_slug"] = _safe_slug(slug_bruto)

        links, links_exibir = {}, {}
        for p, nome in _SOCIAL_NOMES.items():
            bruto = (form.get(f"social_{p}") or "").strip()
            links_exibir[p] = bruto
            if not bruto:
                continue
            url = _safe_url(bruto)
            if url and url.startswith(("http://", "https://")):
                links[p] = url
            else:
                erros[f"social_{p}"] = f"Link do {nome} inválido. Cole o endereço completo, começando com https://."
        v["social_links"] = links
        exibir["social_links"] = links_exibir

        arquivo = request.files.get("cursor_file")
        if arquivo and arquivo.filename and form.get("remove_cursor") != "true":
            arquivo.seek(0, os.SEEK_END)
            tamanho = arquivo.tell()
            arquivo.seek(0)
            ext = os.path.splitext(arquivo.filename)[1].lower()
            if ext not in (".png", ".cur", ".ico"):
                erros["cursor_file"] = "Formato não aceito. Envie um arquivo .png, .cur ou .ico."
            elif tamanho > 1024 * 1024:
                erros["cursor_file"] = f"Arquivo grande demais ({tamanho // 1024} KB). O máximo é 1 MB."
            else:
                try:
                    with Image.open(arquivo) as src:
                        if src.width * src.height > 4096 * 4096:
                            raise ValueError("imagem grande demais")
                        img = src.convert("RGBA")
                    if img.width > 32 or img.height > 32:
                        img.thumbnail((32, 32), Image.Resampling.LANCZOS)
                    v["_cursor_img"] = img
                except Exception:
                    erros["cursor_file"] = "Não consegui ler essa imagem. Tente outro arquivo."

    v["_exibir"] = exibir
    return erros, v

# Dicionário com os emojis customizados do Poin
POIN_EMOJIS = {
    "positive": "1566274397466009691",
    "negative": "1566274395603738634",
    "warning": "1566274393787731978",
    "staff": "1566274391774601277",
    "bug_hunter": "1566274388846706788",
    "beta_user": "1566274386892427284",
    "premium": "1566274385025704088",
    "homeicon": "1562655710813356052",
    "searchicon": "1562655698314330112",
    "devicon": "1562655706493227008",
    "boostericon": "1562655715896856586",
    "stafficon": "156265568483906600",
    "plusicon": "1562655690542153748",
    "minusicon": "156265568856767677",
    "linkicon": "1562655693947805786",
    "gifticon": "15626556855657564989",
    "mediaicon": "1562655683231621160",
    "ticketicon": "1562655692077142146",
}


def parse_emojis(text):
    def replace_discord_emoji(match):
        animated = match.group(1) == 'a'
        name = match.group(2)
        emoji_id = match.group(3)
        ext = 'gif' if animated else 'png'
        return f'<img class="discord-emoji" src="https://cdn.discordapp.com/emojis/{emoji_id}.{ext}?size=48" alt="{name}">'

    text = re.sub(r'<(a?):([a-zA-Z0-9_]+):(\d+)>', replace_discord_emoji, text)

    for shortcode, emoji_id in POIN_EMOJIS.items():
        img_tag = f'<img class="discord-emoji" src="https://cdn.discordapp.com/emojis/{emoji_id}.png?size=48" alt="{shortcode}">'
        text = text.replace(f":{shortcode}:", img_tag)

    return text


# Cache de invites por guild (id → (url, expires_at))
_invite_cache: dict[str, tuple[str | None, float]] = {}
_INVITE_CACHE_TTL = 3600  # 1 hora


def _get_invite_cached(guild: discord.Guild) -> str | None:
    """Retorna invite URL do cache ou busca (com TTL de 1h)."""
    gid = str(guild.id)
    now = _time.time()

    cached = _invite_cache.get(gid)
    if cached and cached[1] > now:
        return cached[0]

    url: str | None = None
    me = guild.me

    if me and me.guild_permissions.manage_guild:
        invites = _run_async(guild.invites(), quiet=True)
        if invites:
            url = invites[0].url

    if not url and me:
        for ch in guild.text_channels:
            if not ch.permissions_for(me).create_instant_invite:
                continue
            new_inv = _run_async(
                ch.create_invite(max_age=0, max_uses=0, reason="Vitrine do site"),
                quiet=True,
            )
            if new_inv:
                url = new_inv.url
                break

    _invite_cache[gid] = (url, now + _INVITE_CACHE_TTL)
    return url


# ============================================================
# Helpers
# ============================================================
@web_bp.app_template_global()
def static_url(filename):
    filepath = os.path.join(web_bp.static_folder or "", filename)
    try:
        mtime = int(os.path.getmtime(filepath))
    except OSError:
        mtime = 0
    return url_for("web.static", filename=filename, v=mtime)


DISCORD_INVITE = "https://discord.gg/gYxQ292WGW"
GITBOOK_URL = "https://poin.yngs.dev/docs"
BOT_INVITE = (
    "https://discord.com/oauth2/authorize"
    "?client_id=1545972933669818450"
    "&permissions=8&scope=bot%20applications.commands"
)

from shared.constants import PREMIUM_PRICE  # noqa: E402
MP_WEBHOOK_PATH = "/webhook/mercadopago"


def _get_bot() -> Any:
    return (
        getattr(current_app, "discord_bot", None)
        or getattr(current_app, "bot", None)
        or current_app.extensions.get("discord_bot")
    )


def _run_async(coro, timeout: float = 20.0, quiet: bool = False) -> Any:
    bot = _get_bot()
    if bot is None:
        return None
    loop = getattr(bot, "_loop", None)
    if loop is None or loop.is_closed():
        if not quiet:
            logger.warning("[web] _run_async: loop do bot indisponível")
        return None
    fut = asyncio.run_coroutine_threadsafe(coro, loop)
    try:
        return fut.result(timeout=timeout)
    except Exception as e:
        if not quiet:
            logger.exception("[web] _run_async erro: %s", e)
        return None


def _check_csrf() -> bool:
    enviado = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    esperado = session.get("csrf_token") or ""
    # compare_digest: comparação em tempo constante
    return bool(esperado) and hmac.compare_digest(str(enviado), str(esperado))


class ErroFormulario(ValueError):
    """Valor inválido no formulário; o texto é mostrado ao usuário."""


def _num(raw, padrao, lo, hi, nome: str, tipo=int):
    """Número do formulário dentro de [lo, hi]. Vazio vira o padrão."""
    raw = str(raw or "").strip().replace(",", ".")
    if not raw:
        return padrao
    try:
        valor = tipo(raw)
    except ValueError:
        valor = None
    if valor is None or not lo <= valor <= hi:  # nan também cai aqui
        raise ErroFormulario(f"{nome}: use um número de {lo} a {hi}.")
    return valor


def _flash_erro(e: Exception) -> None:
    flash(str(e) if isinstance(e, ErroFormulario) else "Não foi possível salvar. Tente novamente em instantes.", "error")


def _get_settings_cached(guild_id: str) -> dict:
    """guild_settings do cache (60s) ou do banco. Falha do banco sobe como erro: uma página com
    os valores padrão, se salva, apagaria a configuração de verdade."""
    cache_key = f"settings:{guild_id}"
    cached = guild_cache.get(cache_key)
    if cached is not None:
        return cached

    bot = _get_bot()
    if not bot:
        return {}

    res = bot.supabase.table("guild_settings").select("*").eq("guild_id", guild_id).execute()
    data = res.data[0] if res.data else {}
    guild_cache.set(cache_key, data)
    return data


# ============================================================
# Filtro de Markdown e Emojis para Templates (Jinja2)
# ============================================================
css_sanitizer = CSSSanitizer(allowed_css_properties=['color', 'background-color', 'border-color'])


@web_bp.app_template_filter('markdown')
def render_markdown(text):
    """Converte Markdown, Emojis, Menções reais e limpa tags <p> soltas."""
    if not text:
        return Markup("")

    text = str(text)

    text = re.sub(r'</?p>', '', text)

    bot = _get_bot()

    def resolve_channel(match):
        channel_id = int(match.group(1))
        if bot:
            channel = bot.get_channel(channel_id)
            if channel:
                return f'<span class="discord-mention channel">{channel.name}</span>'
        return f'<span class="discord-mention channel">canal</span>'

    def resolve_role(match):
        role_id = int(match.group(1))
        if bot:
            for guild in bot.guilds:
                role = guild.get_role(role_id)
                if role:
                    color_style = ""
                    if role.color.value != 0:
                        hex_color = f"#{role.color.value:06x}"
                        color_style = f' style="color: {hex_color}; border-color: {hex_color}40; background-color: {hex_color}15;"'

                    return f'<span class="discord-mention role"{color_style}>@{role.name}</span>'

        return f'<span class="discord-mention role">@cargo</span>'

    text = re.sub(r'<#(\d+)>', resolve_channel, text)
    text = re.sub(r'<@&(\d+)>', resolve_role, text)
    text = re.sub(r'<@!?(\d+)>', r'<span class="discord-mention user">@membro</span>', text)
    text = re.sub(r'(?<!\w)#([a-zA-Z0-9_.-]+)', r'<span class="discord-mention channel">\1</span>', text)
    text = re.sub(r'(?<!\w)@([a-zA-Z0-9_.-]+)', r'<span class="discord-mention role">\1</span>', text)

    texto_com_emojis = parse_emojis(text)

    html_bruto = markdown.markdown(
        texto_com_emojis,
        extensions=["fenced_code", "tables", "nl2br"]
    )

    tags_permitidas = [
        "h1", "h2", "h3", "h4", "h5", "h6", "p", "b", "i", "strong", "em",
        "ul", "ol", "li", "a", "img", "code", "pre", "blockquote", "table",
        "thead", "tbody", "tr", "th", "td", "br", "hr", "span"
    ]
    atributos_permitidos = {
        "a": ["href", "title", "target"],
        "img": ["src", "alt", "title", "class"],
        "code": ["class"],
        "span": ["class", "style"]
    }

    html_limpo = bleach.clean(
        html_bruto,
        tags=tags_permitidas,
        attributes=atributos_permitidos,
        css_sanitizer=css_sanitizer,
        strip=True
    )

    return Markup(html_limpo)


# ============================================================
# Headers de segurança
# ============================================================
@web_bp.after_app_request
def _security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "interest-cohort=()")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "img-src 'self' data: https: "
            "https://*.googleusercontent.com "
            "https://*.gstatic.com; "
        "style-src 'self' 'unsafe-inline' "
            "https://cdn.jsdelivr.net "
            "https://unpkg.com "
            "https://fonts.googleapis.com; "
        "script-src 'self' 'unsafe-eval' 'unsafe-inline' "
            "https://cdn.jsdelivr.net "
            "https://unpkg.com; "
        "font-src 'self' data: "
            "https://cdn.jsdelivr.net "
            "https://fonts.gstatic.com; "
        "connect-src 'self' "
            "https://unpkg.com; "
        "frame-src 'none'; "
        "form-action 'self' "
            "https://www.mercadopago.com.br "
            "https://www.mercadopago.com; "
        "frame-ancestors 'none'; "
        "base-uri 'self';",
    )
    return resp


# ============================================================
# Contexto global
# ============================================================
@web_bp.app_context_processor
def _inject_globals():
    bot = _get_bot()
    bot_avatar = "/static/img/favicon.ico"

    if bot and getattr(bot, "user", None) and getattr(bot.user, "display_avatar", None):
        bot_avatar = bot.user.display_avatar.url

    return {
        "discord_invite": DISCORD_INVITE,
        "bot_invite": BOT_INVITE,
        "gitbook_url": GITBOOK_URL,
        "premium_price": PREMIUM_PRICE,
        "current_year": datetime.now(timezone.utc).year,
        "site_name": "Poin",
        "csrf_token": session.get("csrf_token", ""),
        "bot_avatar_url": bot_avatar,
        "is_site_owner": _is_owner(),
    }


@web_bp.app_template_filter("brl")
def _fmt_brl(valor) -> str:
    """15.0 -> '15,00' / 1234.5 -> '1.234,50' (formato brasileiro)."""
    try:
        txt = f"{float(valor):,.2f}"
    except (TypeError, ValueError):
        return str(valor)
    return txt.replace(",", "X").replace(".", ",").replace("X", ".")


# ============================================================
# Páginas principais
# ============================================================
@web_bp.route("/")
def index():
    bot = _get_bot()
    stats = {"guilds": 0, "users": 0, "commands": 0}
    if bot is not None and getattr(bot, "user", None):
        try:
            stats["guilds"] = len(bot.guilds)
            stats["users"] = sum((g.member_count or 0) for g in bot.guilds)
            stats["commands"] = contar_comandos_folha(bot.tree, exclude=OWNER_ONLY)
        except Exception as e:
            logger.exception("[web] erro montando stats: %s", e)

    latest_posts = []
    if bot:
        try:
            res = bot.supabase.table("blog_posts") \
                .select("title, slug, cover_url") \
                .order("created_at", desc=True).limit(3).execute()
            latest_posts = res.data or []
        except Exception as e:
            logger.exception("[web] erro buscando posts da home: %s", e)

    return render_template("index.html", stats=stats, latest_posts=latest_posts)


@web_bp.route("/deco/<path:filename>")
def serve_deco(filename):
    return send_from_directory(str(BASE_DIR / "deco"), filename)


@web_bp.route("/fonts/<path:filename>")
def serve_fonts(filename):
    return send_from_directory(str(BASE_DIR / "fonts"), filename)


@web_bp.route("/calculadora")
def calculadora():
    return render_template("calculadora.html")


_TIPOS_PARAM = {
    "string": "Texto", "integer": "Número", "number": "Número", "boolean": "Sim/Não",
    "user": "Membro", "channel": "Canal", "role": "Cargo", "mentionable": "Membro ou cargo",
    "attachment": "Arquivo",
}
_params_cache: dict[str, Any] = {"t": 0.0, "data": {}}


def _params_da_tree() -> dict[str, list[dict]]:
    """Parâmetros reais de cada comando slash (nome, tipo, obrigatório, descrição).

    Lidos da CommandTree do bot em execução; cache de 5 min.
    """
    agora = _time.monotonic()
    if _params_cache["data"] and agora - _params_cache["t"] < 300:
        return _params_cache["data"]
    bot = _get_bot()
    data: dict[str, list[dict]] = {}
    if bot is not None:
        try:
            for cmd in bot.tree.walk_commands():
                if isinstance(cmd, discord.app_commands.Group):
                    continue
                data[cmd.qualified_name] = [
                    {
                        "nome": p.display_name,
                        "tipo": _TIPOS_PARAM.get(p.type.name, "Texto"),
                        "obrigatorio": bool(p.required),
                        "desc": "" if p.description in ("…", "...") else p.description,
                    }
                    for p in cmd.parameters
                ]
        except Exception as e:
            logger.warning("[web] não consegui ler parâmetros da tree: %s", e)
    _params_cache.update(t=agora, data=data)
    return data


def _uso(nome: str, args: list[dict]) -> str:
    partes = [f"/{nome}"]
    for a in args or []:
        n = a.get("nome", "")
        partes.append(f"<{n}>" if a.get("obrigatorio") else f"[{n}]")
    return " ".join(partes)


def _agrupar_comandos(raw: dict | None = None) -> dict:
    if not raw:
        return {}
    params = _params_da_tree()
    try:
        from cogs.utility.help import DETALHES, PAIS
    except Exception:
        DETALHES, PAIS = {}, {}

    grouped: dict[str, list[dict]] = {}
    for cat, itens in raw.items():
        por_base: dict[str, dict] = {}
        for nome, desc, emoji in itens:
            partes = nome.split(" ", 1)
            base = partes[0]
            sub = partes[1] if len(partes) > 1 else None
            det = dict(DETALHES.get(nome, {}) or {})
            if not det.get("args") and params.get(nome):
                det["args"] = params[nome]

            if base not in por_base:
                por_base[base] = {
                    "name": base, "emoji": emoji, "desc": PAIS.get(base) or desc,
                    "resumo": det.get("resumo") or "",
                    "explicacao": det.get("explicacao") or "",
                    "args": det.get("args", []),
                    "exemplos": det.get("exemplos", []),
                    "notas": det.get("notas") or "",
                    "subcommands": [],
                }

            if sub is not None:
                por_base[base]["subcommands"].append({
                    "name": sub, "desc": desc, "emoji": emoji, "full": nome,
                    "uso": _uso(nome, det.get("args", [])),
                    "resumo": det.get("resumo") or "",
                    "explicacao": det.get("explicacao") or "",
                    "args": det.get("args", []),
                    "exemplos": det.get("exemplos", []),
                    "notas": det.get("notas") or "",
                })
            else:
                por_base[base].update({
                    "emoji": emoji, "desc": desc,
                    "uso": _uso(nome, det.get("args", [])),
                    "resumo": det.get("resumo") or "",
                    "explicacao": det.get("explicacao") or "",
                    "args": det.get("args", []),
                    "exemplos": det.get("exemplos", []),
                    "notas": det.get("notas") or "",
                })
        grouped[cat] = list(por_base.values())
    return grouped


@web_bp.route("/comandos")
def comandos():
    try:
        from cogs.utility.help import COMANDOS, CATEGORIAS
        grupos = _agrupar_comandos(COMANDOS)
        return render_template("comandos.html", grupos=grupos, categorias=CATEGORIAS)
    except Exception as e:
        logger.exception("[web] falha lendo help.py: %s", e)
        return render_template("comandos.html", grupos={}, categorias={})


@web_bp.route("/faq")
def faq():
    return render_template("faq.html")


@web_bp.route("/termos")
def termos():
    return render_template("termos.html")


@web_bp.route("/privacidade")
def privacidade():
    return render_template("privacidade.html")


# ============================================================
# API: calculadora
# ============================================================
@web_bp.route("/api/calc", methods=["POST"])
@_rate_limit(limit=60, window=60)
def api_calc():
    data = request.get_json(silent=True) or {}
    modo = str(data.get("modo") or "por_nivel").strip()

    def _int(v, default=0):
        try:
            return int(v)
        except Exception:
            return default

    if modo == "por_nivel":
        nivel = max(0, _int(data.get("nivel")))
        xp_no_nivel = max(0, _int(data.get("xp_no_nivel")))
        total = 100 * nivel * (nivel + 1) + 500 * nivel + xp_no_nivel
        restante = max(0, (nivel + 1) * 200 + 500 - xp_no_nivel)
        return jsonify({"nivel": nivel, "xp_no_nivel": xp_no_nivel, "xp_total": total, "para_proximo": restante, "xp_total_proximo": total + restante})

    if modo == "por_total":
        total = max(0, _int(data.get("xp_total")))
        import math
        delta = 360_000 + 400 * total
        lvl = int((-600 + math.isqrt(delta)) // 200)
        while 100 * lvl * (lvl + 1) + 500 * lvl > total:
            lvl -= 1
        while 100 * (lvl + 1) * (lvl + 2) + 500 * (lvl + 1) <= total:
            lvl += 1
        inicio = 100 * lvl * (lvl + 1) + 500 * lvl
        dentro = total - inicio
        necessario = (lvl + 1) * 200 + 500
        return jsonify({"nivel": lvl, "xp_no_nivel": dentro, "xp_total": total, "para_proximo": max(0, necessario - dentro), "xp_total_proximo": total + max(0, necessario - dentro)})

    if modo == "para_nivel":
        alvo = max(0, _int(data.get("nivel_alvo")))
        total_alvo = 100 * alvo * (alvo + 1) + 500 * alvo
        msgs = total_alvo / 20
        horas = (msgs * 60) / 3600
        return jsonify({"nivel_alvo": alvo, "xp_total_necessario": total_alvo, "mensagens_estimadas": int(msgs), "horas_estimadas": round(horas, 1)})

    return jsonify({"error": "modo_invalido"}), 400


# ============================================================
# Ranking, Status e Perfil
# ============================================================
# Cache de nome/avatar do ranking para quem não está no cache do bot.
# uid -> (expira_em, dados | None). None = conta apagada/inexistente.
_RANK_USER_CACHE: dict[int, tuple[float, dict | None]] = {}
_RANK_USER_FALHA: dict[int, float] = {}  # uid -> até quando não tentar de novo
_RANK_USER_TTL = 3600
_RANK_USER_FALHA_TTL = 120
_AVATAR_PADRAO = "https://cdn.discordapp.com/embed/avatars/0.png"


def _dados_usuario(user) -> dict | None:
    nome = getattr(user, "name", "") or ""
    # Contas apagadas voltam da API como "deleted_user_xxxx"
    if nome.startswith("deleted_user_"):
        return None
    return {
        "name": getattr(user, "global_name", None) or nome,
        "avatar_url": user.display_avatar.url,
    }


def _resolver_usuarios_ranking(bot, ids: list[int], timeout: float = 6.0) -> dict[int, dict | None]:
    """Nome/avatar de cada id. Valor None = usuário não existe mais.
    Id ausente no retorno = falha temporária (a página usa o fallback)."""
    agora = _time.time()
    resultado: dict[int, dict | None] = {}
    faltando: list[int] = []

    for uid in ids:
        cached = _RANK_USER_CACHE.get(uid)
        if cached and cached[0] > agora:
            resultado[uid] = cached[1]
            continue
        user = bot.get_user(uid)
        if user is not None:
            dados = _dados_usuario(user)
            _RANK_USER_CACHE[uid] = (agora + _RANK_USER_TTL, dados)
            resultado[uid] = dados
        elif _RANK_USER_FALHA.get(uid, 0) > agora:
            continue  # falhou há pouco: não insiste
        else:
            faltando.append(uid)

    loop = getattr(bot, "_loop", None)
    if not faltando or loop is None or loop.is_closed():
        return resultado

    async def _buscar_todos():
        return await asyncio.gather(
            *(bot.fetch_user(uid) for uid in faltando), return_exceptions=True,
        )

    try:
        fut = asyncio.run_coroutine_threadsafe(_buscar_todos(), loop)
        respostas = fut.result(timeout=timeout)
    except Exception as e:
        logger.warning("[web/ranking] fetch_user falhou: %s", e)
        for uid in faltando:
            _RANK_USER_FALHA[uid] = agora + _RANK_USER_FALHA_TTL
        return resultado

    for uid, resp in zip(faltando, respostas):
        if isinstance(resp, discord.NotFound):
            _RANK_USER_CACHE[uid] = (agora + _RANK_USER_TTL, None)
            resultado[uid] = None
        elif isinstance(resp, BaseException):
            _RANK_USER_FALHA[uid] = agora + _RANK_USER_FALHA_TTL
        else:
            dados = _dados_usuario(resp)
            _RANK_USER_CACHE[uid] = (agora + _RANK_USER_TTL, dados)
            _RANK_USER_FALHA.pop(uid, None)
            resultado[uid] = dados

    if len(_RANK_USER_CACHE) > 2000:
        for k, (exp, _) in list(_RANK_USER_CACHE.items()):
            if exp <= agora:
                _RANK_USER_CACHE.pop(k, None)
    return resultado


@web_bp.route("/ranking")
def ranking():
    bot = _get_bot()
    if not bot:
        return render_template("ranking.html", top_users=[], top_servers=[], total_servers=0, total_users=0)

    limite = 10
    try:
        # Folga para repor quem apagou a conta
        res = bot.supabase.table("global_ranking") \
            .select("user_id, total_xp") \
            .order("total_xp", desc=True).limit(limite + 10).execute()

        candidatos = res.data or []
        top_users = []
        idx = 0
        # Resolve só quem vai aparecer; busca o próximo apenas se alguém sair
        while len(top_users) < limite and idx < len(candidatos):
            lote = candidatos[idx: idx + (limite - len(top_users))]
            idx += len(lote)
            validos = []
            for u in lote:
                try:
                    validos.append((int(u["user_id"]), u))
                except (TypeError, ValueError, KeyError):
                    pass
            info = _resolver_usuarios_ranking(bot, [uid for uid, _ in validos])
            for uid_int, u in validos:
                if uid_int in info and info[uid_int] is None:
                    continue  # conta apagada: fora do ranking
                dados = info.get(uid_int)
                u["name"] = dados["name"] if dados else "Usuário Desconhecido"
                u["avatar_url"] = dados["avatar_url"] if dados else _AVATAR_PADRAO
                top_users.append(u)

        for u in top_users:
            uid = str(u["user_id"])
            u["guild_name"] = "—"
            u["guild_icon_url"] = None
            try:
                res_guild = bot.supabase.table("user_levels") \
                    .select("guild_id") \
                    .eq("user_id", uid) \
                    .order("exp", desc=True).limit(1).execute()
                if res_guild.data:
                    guild = bot.get_guild(int(res_guild.data[0]["guild_id"]))
                    if guild:  # sem guild = bot saiu do servidor: fica o traço
                        u["guild_name"] = guild.name
                        u["guild_icon_url"] = guild.icon.url if guild.icon else None
            except Exception:
                pass

            u["level"] = int((u["total_xp"] / 10) ** 0.5)
            u["exp"] = u["total_xp"]

    except Exception as e:
        logger.exception("[web/ranking] Erro users: %s", e)
        top_users = []

    try:
        res_ign = bot.supabase.table("featured_servers_ignore").select("guild_id").execute()
        ignored_ids = {r["guild_id"] for r in res_ign.data} if res_ign.data else set()

        valid_guilds = [g for g in bot.guilds if str(g.id) not in ignored_ids]
        top_guilds = sorted(valid_guilds, key=lambda g: g.member_count or 0, reverse=True)[:6]

        top_servers = [
            {
                "id": str(g.id),
                "name": g.name,
                "icon_url": g.icon.url if g.icon else None,
                "members": g.member_count or 0,
                "invite_url": _get_invite_cached(g),
            }
            for g in top_guilds
        ]
    except Exception as e:
        logger.exception("[web/ranking] Erro top_servers: %s", e)
        top_servers = []

    total_servers = len(bot.guilds)
    total_users = sum((g.member_count or 0) for g in bot.guilds)

    return render_template(
        "ranking.html",
        top_users=top_users,
        top_servers=top_servers,
        total_servers=total_servers,
        total_users=total_users,
    )


_DISCLOUD_CACHE: dict = {"ts": 0.0, "apps": [], "erro": None}


def _discloud_apps() -> list[dict]:
    """Status dos apps na Discloud (cache de 60s). Precisa de DISCLOUD_TOKEN no .env."""
    token = os.getenv("DISCLOUD_TOKEN")
    if not token:
        _DISCLOUD_CACHE["erro"] = "DISCLOUD_TOKEN não encontrado no .env"
        return []
    if _time.time() - _DISCLOUD_CACHE["ts"] < 60:
        return _DISCLOUD_CACHE["apps"]
    import json
    import urllib.request

    def _get(url):
        req = urllib.request.Request(url, headers={"api-token": token, "User-Agent": "Poin"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode())
        apps = data.get("apps") or []
        return apps if isinstance(apps, list) else [apps]

    try:
        nomes = {a.get("id"): a.get("name") or a.get("id") for a in _get("https://api.discloud.app/v2/app/all")}
        apps = []
        for a in _get("https://api.discloud.app/v2/app/all/status"):
            usado, _, total = str(a.get("memory") or "").partition("/")
            pct = 0
            try:
                pct = round(float(re.sub(r"[^0-9.]", "", usado)) / float(re.sub(r"[^0-9.]", "", total)) * 100)
            except (ValueError, ZeroDivisionError):
                pass
            apps.append({
                "nome": nomes.get(a.get("id"), a.get("id")),
                "online": str(a.get("container", "")).lower() == "online",
                "cpu": a.get("cpu") or "—",
                "ram": a.get("memory") or "—",
                "ram_pct": max(0, min(pct, 100)),
                "desde": a.get("last_restart") or "—",
            })
        apps.sort(key=lambda x: str(x["nome"]).lower())
        _DISCLOUD_CACHE.update(ts=_time.time(), apps=apps, erro=None if apps else "A API da Discloud não retornou apps")
    except Exception as e:
        logger.warning("[status] discloud: %s", e)
        _DISCLOUD_CACHE["erro"] = f"{type(e).__name__}: {e}"[:200]
        _DISCLOUD_CACHE["ts"] = _time.time() - 30  # tenta de novo em 30s
    return _DISCLOUD_CACHE["apps"]


@web_bp.route("/status")
def status():
    bot = _get_bot()
    dados = {"online": False, "ping": "0ms", "uptime": "Offline", "guilds": 0, "users": 0}

    if bot and bot.is_ready():
        dados["online"] = True
        dados["ping"] = f"{round(bot.latency * 1000)}ms"
        dados["guilds"] = len(bot.guilds)
        dados["users"] = sum((g.member_count or 0) for g in bot.guilds)

        if hasattr(bot, "_started_at"):
            segs = int(datetime.now(timezone.utc).timestamp() - bot._started_at)
            d, resto = divmod(segs, 86400)
            h, resto = divmod(resto, 3600)
            m, s = divmod(resto, 60)
            partes = []
            if d > 0: partes.append(f"{d}d")
            if h > 0: partes.append(f"{h}h")
            if m > 0: partes.append(f"{m}m")
            dados["uptime"] = " ".join(partes) if partes else f"{s}s"

    dono = _is_owner()
    apps = _discloud_apps() if dono else []
    erro = _DISCLOUD_CACHE.get("erro") if dono and not apps else None
    return render_template("status.html", dados=dados, apps=apps, discloud_erro=erro)


# ============================================================
# Perfil Público (Bio-Link)
# ============================================================
@web_bp.route("/perfil/<param>")
def perfil_publico(param):
    bot = _get_bot()
    if not bot:
        return render_template("404.html"), 404

    user_id = None
    perfil = {}

    if param.isdigit():
        user_id = param
        try:
            res_perfil = bot.supabase.table("user_profiles").select("*") \
                .eq("user_id", user_id).eq("guild_id", "global").execute()
            perfil = res_perfil.data[0] if res_perfil.data else {}
        except Exception:
            perfil = {}
    else:
        try:
            res_perfil = bot.supabase.table("user_profiles").select("*") \
                .eq("custom_slug", param.lower()).eq("guild_id", "global").execute()
            if res_perfil.data:
                perfil = res_perfil.data[0]
                user_id = perfil.get("user_id")
        except Exception:
            pass

    if not user_id:
        return render_template("404.html"), 404

    if "social_links" not in perfil or not isinstance(perfil["social_links"], dict):
        perfil["social_links"] = {}
    # Links salvos antes da validação: descarta o que não for http(s)
    perfil["social_links"] = {
        k: v for k, v in perfil["social_links"].items()
        if isinstance(v, str) and (_safe_url(v) or "").startswith(("http://", "https://"))
    }

    try:
        res_lvl = bot.supabase.table("global_ranking").select("total_xp").eq("user_id", user_id).execute()
        xp = res_lvl.data[0]["total_xp"] if res_lvl.data else 0
    except Exception:
        xp = 0

    is_premium = False
    try:
        res_badge = bot.supabase.table("user_badges").select("badge_name").eq("user_id", user_id).eq("badge_name", "Premium").execute()
        is_premium = bool(res_badge.data)
    except Exception:
        pass

    try:
        user = bot.get_user(int(user_id)) or _run_async(bot.fetch_user(int(user_id)))
        nome = user.name if user else f"Usuário {user_id}"
        avatar = user.display_avatar.url if user else "https://cdn.discordapp.com/embed/avatars/0.png"
    except Exception:
        nome = f"Usuário {user_id}"
        avatar = "https://cdn.discordapp.com/embed/avatars/0.png"

    viewer_id = str(session.get("discord_user", {}).get("id", ""))
    if perfil and user_id != viewer_id:
        vkey = f"pv_{user_id}"
        now_ts = int(datetime.now(timezone.utc).timestamp())
        if now_ts - session.get(vkey, 0) > 3600:
            session[vkey] = now_ts
            try:
                bot.supabase.rpc("increment_profile_views", {"p_user_id": user_id}).execute()
                perfil["views"] = (perfil.get("views") or 0) + 1
            except Exception as e:
                logger.exception("[perfil_publico] erro views: %s", e)

    carteiras = []
    if perfil.get("show_wallet"):
        from bot.web_economia import carteira_publica
        carteiras = carteira_publica(user_id)

    conquistas = []
    try:
        from shared.conquistas import CONQUISTAS
        res_c = bot.supabase.table("user_achievements").select("ach_id").eq("user_id", user_id).execute()
        ids = {r["ach_id"] for r in (res_c.data or [])}
        conquistas = [{"emoji": c[1], "nome": c[2], "desc": c[3]} for c in CONQUISTAS if c[0] in ids]
    except Exception as e:
        logger.warning("[perfil_publico] conquistas: %s", e)

    return render_template(
        "perfil_publico.html",
        conquistas=conquistas,
        usuario={"id": user_id, "name": nome, "avatar_url": avatar},
        perfil=perfil,
        xp=xp,
        is_premium=is_premium,
        carteiras=carteiras,
    )


# ============================================================
# Premium via site
# ============================================================
@web_bp.route("/premium")
def premium():
    return render_template("premium.html")


@web_bp.route("/premium/checkout", methods=["POST"])
@_rate_limit(limit=5, window=60)
def premium_checkout():
    if not _check_csrf():
        return render_template("premium.html", erro="Sessão expirada. Recarregue a página."), 400

    user = session.get("discord_user")
    token = session.get("discord_token")

    if not user or not token:
        return render_template("premium.html", erro="Você precisa fazer login com o Discord para continuar."), 401

    guild_id = (request.form.get("guild_id") or "").strip()
    user_id = str(user.get("id"))

    if not guild_id.isdigit() or not (17 <= len(guild_id) <= 20):
        return render_template("premium.html", erro="ID do servidor inválido.")

    bot = _get_bot()
    if bot is None or not getattr(bot, "db", None):
        return render_template("premium.html", erro="Bot indisponível no momento.")

    from bot.auth import _get_candidatas
    try:
        candidatas = _get_candidatas(token, bot)
        has_perm = any(str(g["id"]) == str(guild_id) for g in candidatas)
    except Exception as e:
        logger.exception("[web/premium] Erro ao verificar permissões: %s", e)
        return render_template("premium.html", erro="Erro ao verificar suas permissões. Tente novamente."), 500

    if not has_perm:
        return render_template("premium.html", erro="Você não tem permissão para gerenciar este servidor ou o bot não está nele."), 403

    g = bot.get_guild(int(guild_id))
    if not g:
        return render_template("premium.html", erro="O Poin não está nesse servidor.", erro_invite=True), 400

    mp_token = os.getenv("MP_ACCESS_TOKEN")
    if not mp_token:
        return render_template("premium.html", erro="Pagamento indisponível no momento.")

    base_url = (os.getenv("BASE_URL") or "").rstrip("/")
    guild_name = g.name
    ext_ref = f"poin_web_{guild_id}_{uuid.uuid4().hex[:10]}"

    payload = {
        "items": [{"title": f"Poin Premium — {guild_name} (Vitalício)", "quantity": 1, "unit_price": float(PREMIUM_PRICE), "currency_id": "BRL"}],
        "external_reference": ext_ref,
        "metadata": {"guild_id": guild_id, "guild_name": guild_name, "user_id": user_id or None, "origem": "site"},
        "back_urls": {
            "success": f"{base_url}/premium/sucesso?ref={ext_ref}" if base_url else "https://discord.com",
            "failure": f"{base_url}/premium?erro=1" if base_url else "https://discord.com",
            "pending": f"{base_url}/premium/sucesso?ref={ext_ref}" if base_url else "https://discord.com",
        },
        "auto_return": "approved",
    }
    if base_url:
        payload["notification_url"] = f"{base_url}{MP_WEBHOOK_PATH}"

    headers = {"Authorization": f"Bearer {mp_token}", "Content-Type": "application/json"}

    async def _criar():
        async with aiohttp.ClientSession() as s:
            async with s.post("https://api.mercadopago.com/checkout/preferences", json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 201:
                    body = (await r.text())[:200]
                    logger.error("[web/premium] MP %s: %s", r.status, body)
                    return None
                return await r.json()

    data = _run_async(_criar(), timeout=20)
    if not data:
        return render_template("premium.html", erro="Falha ao gerar pagamento. Tente novamente.")

    init_point = data.get("init_point") or data.get("sandbox_init_point")
    if not init_point:
        return render_template("premium.html", erro="Pagamento não pôde ser iniciado.")

    return redirect(init_point, code=302)


@web_bp.route("/premium/sucesso")
def premium_sucesso():
    return render_template("premium_sucesso.html", ref=request.args.get("ref", "").strip())


@web_bp.route("/meus-servidores")
def meus_servidores():
    from bot.auth import _get_candidatas
    user = session.get("discord_user")
    token = session.get("discord_token")

    if not user or not token:
        return redirect("/auth/discord")
    bot = _get_bot()
    if not bot:
        return render_template("premium.html", erro="Bot indisponível."), 500

    try:
        candidatas = _get_candidatas(token, bot)
    except Exception as e:
        logger.exception("[meus-servidores] erro: %s", e)
        return redirect("/auth/discord")

    return render_template("premium_escolher_servidor.html", user=user, guilds=candidatas)


# ============================================================
# Dashboard — overview
# ============================================================
@web_bp.route("/dashboard/<guild_id>", methods=["GET"])
def dashboard(guild_id):
    if not session.get("discord_user") or not session.get("discord_token"):
        return redirect("/auth/discord")

    bot = _get_bot()
    if not bot:
        return _pagina_erro(*_BOT_OFFLINE)

    guild_data = require_guild_access(guild_id)
    if not guild_data:
        return _pagina_erro(*_SEM_ACESSO)

    guild = bot.get_guild(int(guild_id))
    if not guild:
        return _pagina_erro(404, "O Poin não está neste servidor", "Adicione o Poin de novo para usar o painel.")

    settings = _get_settings_cached(guild_id)

    try:
        res_rewards = bot.supabase.table("level_rewards").select("level_required, role_id").eq("guild_id", guild_id).order("level_required").execute()
        rewards_db = res_rewards.data or []
    except Exception as e:
        logger.exception("[dashboard] Erro ao buscar rewards: %s", e)
        rewards_db = []

    log_channels_db = settings.get("log_channels") or {}
    log_channels = {}
    if isinstance(log_channels_db, dict):
        log_channels = {k: str(v) for k, v in log_channels_db.items() if v is not None}

    try:
        premium_info = _run_async(bot.db.get_premium_info(guild_id)) or {}
        if premium_info:
            premium_info["status"] = bool(_run_async(bot.db.is_premium(guild_id)))
    except Exception:
        premium_info = {}

    text_channels = list(guild.text_channels)
    roles = [r for r in guild.roles if not r.is_default() and not r.managed]
    role_dict = {str(r.id): r.name for r in roles}

    return render_template(
        "dashboard/overview.html",
        guild=guild_data,
        settings=settings,
        premium_info=premium_info,
        text_channels=text_channels,
        roles=roles,
        role_dict=role_dict,
        rewards_db=rewards_db,
        log_channels=log_channels,
        active_page="overview",
        title="Visão Geral",
        page_icon="layout-dashboard",
    )


@web_bp.route("/dashboard/<guild_id>/", methods=["GET"])
def dashboard_root(guild_id: str):
    return redirect(f"/dashboard/{guild_id}")


# ============================================================
# Dashboard helpers
# ============================================================
_BOT_OFFLINE = (503, "O Poin está reiniciando", "Espere alguns segundos e recarregue a página.")
_SEM_ACESSO = (403, "Sem acesso a este servidor",
               "Você precisa da permissão Gerenciar Servidor. Se você já tem, seu login pode ter expirado: saia e entre de novo.")


def _pagina_erro(codigo: int, titulo: str, texto: str):
    return render_template("404.html", codigo=codigo, titulo=titulo, texto=texto), codigo


def _dashboard_ctx(guild_id: str, active_page: str, title: str, page_icon: str, **extra):
    bot = _get_bot()
    if not bot:
        return None, _pagina_erro(*_BOT_OFFLINE)
    if not session.get("discord_user"):
        return None, redirect("/auth/discord")
    guild = require_guild_access(guild_id)
    if not guild:
        return None, _pagina_erro(*_SEM_ACESSO)

    premium_info = {}
    try:
        info = _run_async(bot.db.get_premium_info(guild_id)) or {}
        is_prem = _run_async(bot.db.is_premium(guild_id)) or False
        if info:
            info["status"] = is_prem
            premium_info = info
    except Exception as e:
        logger.exception("[Dashboard] Erro ao checar premium: %s", e)

    ctx = {
        "guild": guild, "premium_info": premium_info,
        "active_page": active_page, "title": title, "page_icon": page_icon,
    }
    ctx.update(extra)
    return ctx, None


def _exigir_cargo_permitido(guild_id: str, role_id: str) -> None:
    """Impede distribuir, pelo painel, um cargo que o usuário não poderia dar no Discord."""
    from bot.web_economia import _erro_cargo_loja  # web_economia importa este módulo
    if erro := _erro_cargo_loja(guild_id, role_id):
        raise ErroFormulario(erro)


def _exigir_admin(guild_id: str) -> None:
    """O cargo de staff dá ban/kick pelo Poin: quem só tem Gerenciar Servidor não pode se promover."""
    guild = _get_bot().get_guild(int(guild_id))
    uid = int((session.get("discord_user") or {}).get("id") or 0)
    membro = guild and (guild.get_member(uid) or _run_async(guild.fetch_member(uid), quiet=True))
    if not membro or not (membro.guild_permissions.administrator or membro.id == guild.owner_id):
        raise ErroFormulario("Só administradores do servidor podem mudar o cargo de staff.")


def _exigir_canal(guild_id: str, canal_id: str) -> None:
    """O canal existe neste servidor e o Poin consegue escrever nele."""
    guild = _get_bot().get_guild(int(guild_id))
    canal = guild.get_channel(int(canal_id)) if guild and canal_id.isdigit() else None
    if not isinstance(canal, discord.TextChannel):
        raise ErroFormulario("Canal não encontrado neste servidor.")
    p = canal.permissions_for(guild.me)
    if not (p.view_channel and p.send_messages and p.embed_links):
        raise ErroFormulario(f"Preciso de Ver Canal, Enviar Mensagens e Inserir Links em #{canal.name}.")


def _campos_engajamento(guild_id: str, form, atuais: dict) -> dict:
    """Temporada, prestígio e destaques: os mesmos ajustes de /config no Discord."""
    cargo = form.get("season_role_id") or None
    if cargo and cargo != str(atuais.get("season_role_id") or ""):
        _exigir_cargo_permitido(guild_id, cargo)
    canal_id = form.get("starboard_channel_id") or None
    if canal_id and canal_id != str(atuais.get("starboard_channel_id") or ""):
        _exigir_canal(guild_id, canal_id)
    return {
        "season_role_id": cargo,
        "dam_prize": _num(form.get("dam_prize"), 0, 0, 100_000, "Prêmio da represa"),
        "prestige_level": _num(form.get("prestige_level"), 0, 0, 4000, "Nível do prestígio"),
        "starboard_channel_id": canal_id,
        "starboard_min": _num(form.get("starboard_min"), 5, 2, 100, "Mínimo de ⭐"),
    }


async def _testar_anuncio_dm(bot, guild_id: str, user_id: str, settings: dict) -> str:
    """Manda o anúncio de exemplo na DM de quem clicou. Retorna o erro, ou "" se deu certo."""
    guild = bot.get_guild(int(guild_id))
    if guild is None:
        return "O bot não está neste servidor."
    try:
        member = guild.get_member(int(user_id)) or await guild.fetch_member(int(user_id))
    except discord.HTTPException:
        return "Não encontrei você neste servidor."
    try:
        return await testar_anuncio(member.send, member, settings) or ""
    except Exception as e:
        logger.exception("[Dashboard/levels] teste de anúncio falhou guild=%s: %s", guild_id, e)
        return "Não foi possível enviar o teste agora. Tente novamente em instantes."


# ============================================================
# Dashboard — XP & Níveis
# ============================================================
@web_bp.route("/dashboard/<guild_id>/levels", methods=["GET", "POST"])
def dashboard_levels(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "levels", "XP & Níveis", "bar-chart-2")
    if err:
        return err
    assert ctx is not None

    bot = _get_bot()

    if request.method == "POST":
        testar = request.form.get("acao") == "testar"
        if not _check_csrf():
            if testar:
                return jsonify(erro="Sessão expirada. Recarregue a página."), 403
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/levels")

        form_type = request.form.get("form_type")

        try:
            if form_type == "general":
                announce_type = (request.form.get("announce_type") or "embed").lower()
                if announce_type not in ("embed", "modern", "text"):
                    announce_type = "embed"
                announce_channel = (request.form.get("announce_channel") or "").strip() or None
                if announce_channel == "__dm__":
                    announce_mode, announce_channel = "dm", None
                elif announce_channel == "__off__":
                    announce_mode, announce_channel = "off", None
                elif announce_channel and announce_channel.isdigit():
                    announce_mode = "canal"
                else:
                    announce_mode, announce_channel = "atual", None

                if announce_type == "text":
                    announce_message = (request.form.get("announce_message_text") or "").strip() or None
                else:
                    announce_message = (request.form.get("announce_message") or "").strip() or None

                field_names = request.form.getlist("field_name[]")
                field_values = request.form.getlist("field_value[]")
                field_inlines = request.form.getlist("field_inline[]")

                fields = []
                for i in range(len(field_names)):
                    valor = field_values[i].strip() if i < len(field_values) else ""
                    if field_names[i].strip() or valor:
                        fields.append({
                            "name": field_names[i].strip(),
                            "value": valor,
                            "inline": i < len(field_inlines) and field_inlines[i] == "true",
                        })

                atuais = _get_settings_cached(guild_id)
                join_role_id = request.form.get("join_role_id") or None
                # Cargo que já estava salvo não é revalidado (permite editar o resto)
                if not testar and join_role_id and join_role_id != str(atuais.get("join_role_id") or ""):
                    _exigir_cargo_permitido(guild_id, join_role_id)

                payload = {
                    "guild_id": guild_id,
                    "min_xp": _num(request.form.get("min_xp"), 15, 1, 200, "XP mínimo"),
                    "max_xp": _num(request.form.get("max_xp"), 25, 1, 200, "XP máximo"),
                    "cooldown": _num(request.form.get("cooldown"), 60, 2, 3600, "Cooldown"),
                    "join_role_id": join_role_id,
                    "announce_type": announce_type,
                    "announce_channel": announce_channel,
                    "announce_mode": announce_mode,
                    "announce_message": announce_message,
                    "announce_title": (request.form.get("announce_title") or "🎉 Level Up!"),
                    "announce_color": _safe_hex_color(request.form.get("announce_color"), "#F08742"),
                    "announce_author_name": (request.form.get("announce_author_name") or "").strip() or None,
                    "announce_author_icon": (request.form.get("announce_author_icon") or "").strip() or None,
                    "announce_thumbnail": (request.form.get("announce_thumbnail") or "").strip() or None,
                    "announce_image": (request.form.get("announce_image") or "").strip() or None,
                    "announce_footer_text": (request.form.get("announce_footer_text") or "").strip(),  # vazio = sem rodapé
                    "announce_footer_icon": (request.form.get("announce_footer_icon") or "").strip() or None,
                    "announce_fields": fields,
                }
                # Página aberta antes desta versão não tem estes campos: não apaga o que está salvo
                if not testar and "prestige_level" in request.form:
                    payload.update(_campos_engajamento(guild_id, request.form, atuais))
                if payload["min_xp"] > payload["max_xp"]:
                    raise ErroFormulario("O XP mínimo não pode ser maior que o máximo.")
                if erro := validar_anuncio(payload):
                    raise ErroFormulario(erro)
                if testar:
                    # Usa o que está no formulário, sem salvar.
                    erro = _run_async(_testar_anuncio_dm(
                        bot, guild_id, session["discord_user"]["id"],
                        {**atuais, **payload},
                    ))
                    if erro is None:  # _run_async devolve None em timeout ou bot offline
                        erro = "Não foi possível confirmar o envio. Tente novamente em instantes."
                    return jsonify(erro=erro)
                bot.supabase.table("guild_settings").upsert(payload, on_conflict="guild_id").execute()
                flash("Configurações salvas!", "success")

            elif form_type == "reward_create":
                level = _num(request.form.get("level_required"), 1, 1, 1000, "Nível")
                role_id = request.form.get("role_id") or ""
                _exigir_cargo_permitido(guild_id, role_id)
                bot.supabase.table("level_rewards").upsert({
                    "guild_id": guild_id, "level_required": level, "role_id": role_id,
                }, on_conflict="guild_id,level_required").execute()
                flash("Recompensa adicionada!", "success")

            elif form_type == "reward_delete":
                level = int(request.form["level_required"])
                bot.supabase.table("level_rewards").delete() \
                    .eq("guild_id", guild_id).eq("level_required", level).execute()
                flash("Recompensa removida.", "success")

        except Exception as e:
            if testar and isinstance(e, ErroFormulario):
                return jsonify(erro=str(e))
            if testar:
                logger.exception("[Dashboard/levels] erro no teste guild=%s: %s", guild_id, e)
                return jsonify(erro="Confira os valores do formulário e tente de novo."), 400
            logger.exception(
                "[Dashboard/levels] erro ao salvar guild=%s form=%s: %s",
                guild_id, form_type, e,
            )
            _flash_erro(e)

        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/levels")

    settings = _get_settings_cached(guild_id)

    rewards_db = bot.supabase.table("level_rewards").select("*") \
        .eq("guild_id", guild_id).order("level_required").execute().data or []

    guild_obj = bot.get_guild(int(guild_id))
    roles_list = [{"id": str(r.id), "name": r.name}
                  for r in guild_obj.roles if not r.is_default() and not r.managed] if guild_obj else []
    text_channels = list(guild_obj.text_channels) if guild_obj else []

    rewards = []
    for r in rewards_db:
        role = guild_obj.get_role(int(r["role_id"])) if guild_obj else None
        color_hex = f"#{role.color.value:06x}" if role and role.color.value != 0 else "#99aab5"
        rewards.append({
            "level_required": r["level_required"],
            "role_id": r["role_id"],
            "role_exists": role is not None,
            "role_name": role.name if role else "Desconhecido",
            "role_color": color_hex,
        })

    return render_template(
        "dashboard/levels.html",
        settings=settings,
        rewards=rewards,
        roles=roles_list,
        text_channels=text_channels,
        **ctx,
    )


# ============================================================
# Dashboard — Premium
# ============================================================
@web_bp.route("/dashboard/<guild_id>/premium", methods=["GET", "POST"])
def dashboard_premium(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "premium", "Sistema Premium", "gem")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    is_premium = ctx["premium_info"].get("status", False)

    if not is_premium:
        return render_template("dashboard/premium.html", settings={}, is_locked=True, **ctx)

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/premium")

        role_ids = request.form.getlist("role_booster_id[]")
        role_mults = request.form.getlist("role_booster_mult[]")
        channel_ids = request.form.getlist("channel_booster_id[]")
        channel_mults = request.form.getlist("channel_booster_mult[]")

        try:
            payload = {
                "guild_id": guild_id,
                "xp_multiplier": _num(request.form.get("xp_multiplier"), 1.0, 0.1, 10, "Multiplicador global", float),
                "voice_enabled": request.form.get("voice_enabled") == "on",
                "voice_multiplier": _num(request.form.get("voice_multiplier"), 1.0, 0.1, 100, "XP de voz", float),
                "voice_min_users": str(_num(request.form.get("voice_min_users"), 2, 1, 99, "Mínimo de usuários")),
                "role_boosters": [
                    {"role_id": rid, "multiplier": _num(mult, 1.0, 0.1, 10, "Booster de cargo", float)}
                    for rid, mult in zip(role_ids, role_mults) if rid.isdigit() and mult
                ],
                "channel_boosters": [
                    {"channel_id": cid, "multiplier": _num(mult, 1.0, 0.1, 10, "Booster de canal", float)}
                    for cid, mult in zip(channel_ids, channel_mults) if cid.isdigit() and mult
                ],
            }
            bot.supabase.table("guild_settings").upsert(payload, on_conflict="guild_id").execute()
            flash("Configurações Premium salvas!", "success")
        except Exception as e:
            logger.exception("[Dashboard/premium] erro guild=%s: %s", guild_id, e)
            _flash_erro(e)

        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/premium")

    settings = _get_settings_cached(guild_id)
    guild_obj = bot.get_guild(int(guild_id))
    roles = [{"id": str(r.id), "name": r.name} for r in guild_obj.roles if not r.is_default() and not r.managed] if guild_obj else []
    channels = [{"id": str(c.id), "name": c.name} for c in guild_obj.text_channels] if guild_obj else []

    return render_template("dashboard/premium.html", settings=settings, roles=roles, channels=channels, is_locked=False, **ctx)


# ============================================================
# Dashboard — Configurações (Logs e Blacklists)
# ============================================================
# (título, ícone, chave de grupo gravada pelo /setup e pelo painel do Discord, [(chave, rótulo)])
LOGS_SITE = [
    ("Moderação", "shield", None, [
        ("mod", "Punições dadas pelo Poin e expulsões"), ("timeout", "Castigos (timeout)"), ("mem_ban", "Banimentos")]),
    ("Mensagens", "pencil", "messages", [
        ("msg_delete", "Mensagens apagadas"), ("msg_edit", "Mensagens editadas"), ("msg_bulk", "Limpezas em massa")]),
    ("Membros", "user-plus", "members", [
        ("mem_join", "Entradas"), ("mem_leave", "Saídas"), ("mem_update", "Cargos e apelidos")]),
    ("Servidor", "server", "server", [
        ("srv_channel", "Canais criados e apagados"), ("srv_role", "Cargos criados e apagados")]),
    ("Níveis e voz", "bar-chart-2", None, [
        ("leveling", "Subidas de nível"), ("voice", "Entradas e saídas de call")]),
]


def _logs_atuais(settings: dict) -> dict[str, str]:
    """Canal em uso por tipo de log; o tipo sem canal próprio herda o do grupo, como em logs.py."""
    logs = settings.get("log_channels") or {}
    return {chave: str(logs.get(chave) or logs.get(grupo) or "")
            for _, _, grupo, tipos in LOGS_SITE for chave, _ in tipos}


@web_bp.route("/dashboard/<guild_id>/settings", methods=["GET", "POST"])
def dashboard_settings(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "settings", "Configurações de Logs", "settings-2")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/settings")

        form_type = request.form.get("form_type")
        try:
            if form_type == "logs":
                atuais = _logs_atuais(_get_settings_cached(guild_id))
                log_channels = {k: request.form.get(f"log_{k}") or None for k in atuais}
                for chave, canal in log_channels.items():
                    if canal and canal != atuais[chave]:
                        _exigir_canal(guild_id, canal)
                bot.supabase.table("guild_settings").upsert({"guild_id": guild_id, "log_channels": log_channels}).execute()
                flash("Logs configurados!", "success")

            elif form_type == "blacklist":
                bot.supabase.table("guild_settings").upsert({
                    "guild_id": guild_id,
                    "blacklisted_roles": request.form.getlist("bl_roles"),
                    "blacklisted_text_channels": request.form.getlist("bl_channels"),
                    "blacklisted_voice_channels": request.form.getlist("bl_voice"),
                }).execute()
                flash("Lista negra atualizada!", "success")
        except Exception as e:
            logger.exception(
                "[Dashboard/settings] erro guild=%s form=%s: %s",
                guild_id, form_type, e,
            )
            _flash_erro(e)

        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/settings")

    settings = _get_settings_cached(guild_id)
    guild_obj = bot.get_guild(int(guild_id))
    text_channels = list(guild_obj.text_channels) if guild_obj else []
    roles = [{"id": str(r.id), "name": r.name} for r in guild_obj.roles if not r.is_default()] if guild_obj else []

    voice_channels = [*guild_obj.voice_channels, *guild_obj.stage_channels] if guild_obj else []
    listas = {k: {str(i) for i in settings.get(k) or []}
              for k in ("blacklisted_roles", "blacklisted_text_channels", "blacklisted_voice_channels")}

    return render_template("dashboard/settings.html", settings=settings, text_channels=text_channels, roles=roles,
                           voice_channels=voice_channels, listas=listas, logs_site=LOGS_SITE,
                           logs=_logs_atuais(settings), **ctx)


# ============================================================
# Dashboard — AutoMod
# ============================================================
_FILTROS = {
    "link": "Links", "invite": "Convites", "caps": "Maiúsculas", "emoji": "Emojis", "newlines": "Quebras de linha",
    "mentions": "Menções", "repeat": "Repetição", "zalgo": "Zalgo", "phishing": "Phishing", "spam": "Spam",
    "words": "Palavras proibidas",
}


@web_bp.route("/dashboard/<guild_id>/automod", methods=["GET", "POST"])
def dashboard_automod(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "automod", "AutoMod & Proteção", "shield-alert")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/automod")

        try:
            def get_actions(mod_id):
                actions = []
                if request.form.get(f"mod_{mod_id}_action_delete"): actions.append("delete")
                if request.form.get(f"mod_{mod_id}_action_warn"): actions.append("warn")
                if request.form.get(f"mod_{mod_id}_action_timeout"): actions.append("timeout")
                if request.form.get(f"mod_{mod_id}_action_kick"): actions.append("kick")
                if request.form.get(f"mod_{mod_id}_action_ban"): actions.append("ban")
                return actions

            modules = {}
            for m in _FILTROS:
                mod_data = {
                    "enabled": request.form.get(f"mod_{m}_enabled") == "on",
                    "actions": get_actions(m),
                    "ignore_roles": request.form.getlist(f"mod_{m}_ignore_roles"),
                    "ignore_channels": request.form.getlist(f"mod_{m}_ignore_channels"),
                    "timeout_duration": _num(request.form.get(f"mod_{m}_timeout_duration"), 10, 1, 40320, "Duração do castigo (minutos)"),
                }

                if m in ["link", "invite"]:
                    mod_data["whitelist"] = request.form.get(f"mod_{m}_whitelist", "")
                if m in ["caps", "emoji", "newlines", "mentions"]:
                    mod_data["limit"] = _num(request.form.get(f"mod_{m}_limit"), 5, 1, 4000, "Limite do filtro")
                if m == "spam":
                    mod_data["threshold"] = _num(request.form.get("mod_spam_threshold"), 5, 2, 100, "Mensagens para spam")
                    mod_data["timeframe"] = _num(request.form.get("mod_spam_timeframe"), 3, 1, 60, "Intervalo de spam (segundos)")
                if m == "words":
                    mod_data["banned"] = [w.strip().lower() for w in request.form.get("mod_words_banned", "").split(",") if w.strip()]
                    mod_data["regex"] = request.form.get("mod_words_regex", "").strip()
                    if mod_data["regex"] and _compiled(mod_data["regex"]) is None:
                        raise ErroFormulario("A regex das palavras proibidas é inválida ou longa demais.")

                modules[m] = mod_data

            escalation_rules = []
            if request.form.get("escalation_enabled") == "on":
                warns_list = request.form.getlist("esc_warns[]")
                time_list = request.form.getlist("esc_time[]")
                time_unit_list = request.form.getlist("esc_time_unit[]")
                action_list = request.form.getlist("esc_action[]")
                dur_list = request.form.getlist("esc_duration[]")
                dur_unit_list = request.form.getlist("esc_duration_unit[]")

                for i in range(len(warns_list)):
                    escalation_rules.append({
                        "warns": _num(warns_list[i], 3, 1, 100, "Advertências da regra"),
                        "time": _num(time_list[i], 24, 1, 10000, "Prazo da regra"),
                        "time_unit": time_unit_list[i],
                        "action": action_list[i],
                        "duration": _num(dur_list[i] if i < len(dur_list) else "", 10, 1, 40320, "Duração da regra"),
                        "duration_unit": dur_unit_list[i] if i < len(dur_unit_list) else "minutes",
                    })

            automod_data = {
                "enabled": request.form.get("automod_enabled") == "on",
                "alert_channel_id": request.form.get("alert_channel_id") or None,
                "log_channel_id": request.form.get("log_channel_id") or None,
                "global_ignore_roles": request.form.getlist("global_ignore_roles"),
                "global_ignore_channels": request.form.getlist("global_ignore_channels"),
                "escalation_enabled": request.form.get("escalation_enabled") == "on",
                "escalation_rules": escalation_rules,
                "modules": modules
            }

            bot.supabase.table("guild_settings").upsert({
                "guild_id": guild_id,
                "automod_config": automod_data,
            }, on_conflict="guild_id").execute()
            flash("Configurações do AutoMod salvas!", "success")
            sem_acao = [_FILTROS[m] for m, d in modules.items() if d["enabled"] and not d["actions"]]
            if automod_data["enabled"] and sem_acao:
                flash("Sem nenhuma ação marcada, estes filtros não fazem nada: " + ", ".join(sem_acao) + ".", "error")
        except Exception as e:
            logger.exception(
                "[Dashboard/automod] erro guild=%s: %s", guild_id, e,
            )
            _flash_erro(e)

        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/automod")

    settings = _get_settings_cached(guild_id)
    guild_obj = bot.get_guild(int(guild_id))
    text_channels = list(guild_obj.text_channels) if guild_obj else []
    roles = [{"id": str(r.id), "name": r.name} for r in guild_obj.roles if not r.is_default()] if guild_obj else []

    return render_template(
        "dashboard/automod.html",
        settings=settings,
        text_channels=text_channels,
        roles=roles,
        **ctx,
    )


# ============================================================
# Dashboard — Moderação
# ============================================================
@web_bp.route("/dashboard/<guild_id>/moderation", methods=["GET", "POST"])
def dashboard_moderation(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "moderation", "Moderação", "gavel")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/moderation")
        raw = (request.form.get("poinmod_role_id") or "").strip()
        poinmod_role_id = int(raw) if raw.isdigit() else None
        try:
            _exigir_admin(guild_id)
            if poinmod_role_id and not bot.get_guild(int(guild_id)).get_role(poinmod_role_id):
                raise ErroFormulario("Cargo não encontrado neste servidor.")
            bot.supabase.table("guild_settings").upsert({
                "guild_id": guild_id,
                "poinmod_role_id": poinmod_role_id,
            }, on_conflict="guild_id").execute()
            flash("Cargo de PoinMod configurado!", "success")
        except Exception as e:
            logger.exception("[Dashboard/moderation] erro guild=%s: %s", guild_id, e)
            _flash_erro(e)

        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/moderation")

    infractions = bot.supabase.table("user_infractions").select("*") \
        .eq("guild_id", guild_id).order("created_at", desc=True).limit(50).execute().data or []

    guild_obj = bot.get_guild(int(guild_id))
    roles = [{"id": str(r.id), "name": r.name} for r in guild_obj.roles if not r.is_default() and not r.managed] if guild_obj else []

    user_cache = {}
    for inf in infractions:
        for k in ("user_id", "moderator_id"):
            uid = str(inf.get(k, "") or "")
            if uid and uid not in user_cache:
                try:
                    u = bot.get_user(int(uid))
                    user_cache[uid] = u.name if u else f"User {uid}"
                except Exception:
                    user_cache[uid] = f"User {uid}"

    settings = _get_settings_cached(guild_id)

    return render_template("dashboard/moderation.html", infractions=infractions, user_cache=user_cache, roles=roles, settings=settings, **ctx)


# ============================================================
# Dashboard — Travas de comandos (canal + cargo)
# ============================================================
def _travas_nomes_comandos(bot) -> list[str]:
    from shared.travas import RESERVED_COMMANDS
    nomes = {"diversao"}
    try:
        for cmd in bot.tree.walk_commands():
            if cmd.qualified_name.split()[0] not in RESERVED_COMMANDS:
                nomes.add(cmd.qualified_name)
    except Exception:
        pass
    return sorted(nomes)


@web_bp.route("/dashboard/<guild_id>/travas", methods=["GET", "POST"])
def dashboard_travas(guild_id: str):
    import json
    from shared.travas import normalizar_cmds, regras_cargos, MODOS
    ctx, err = _dashboard_ctx(guild_id, "travas", "Travas", "lock")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()
    guild_obj = bot.get_guild(int(guild_id))

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/travas")
        try:
            dados = json.loads(request.form.get("travas_json") or "{}")
            canais_ok = {str(c.id) for c in guild_obj.channels} if guild_obj else set()
            cargos_ok = {str(r.id) for r in guild_obj.roles if not r.managed} if guild_obj else set()
            blocked, wl, regras = {}, {}, {}

            # Mesmas regras do /travas: quem não é admin só mexe em cargos abaixo
            # do seu (e sem Administrador) e não muda o bypass dos admins.
            uid = int((session.get("discord_user") or {}).get("id") or 0)
            membro = guild_obj.get_member(uid) if guild_obj else None
            eh_admin = bool(membro and (membro.guild_permissions.administrator or membro.id == guild_obj.owner_id))
            antes = _get_settings_cached(guild_id)
            regras_antes = regras_cargos(antes)

            def _protegido(rid: str) -> bool:
                if eh_admin:
                    return False
                role = guild_obj.get_role(int(rid)) if guild_obj and rid.isdigit() else None
                if role is None or role.is_default():
                    return False
                return membro is None or role.permissions.administrator or role >= membro.top_role

            for item in (dados.get("canais") or [])[:200]:
                cid, modo = str(item.get("id") or ""), item.get("mode")
                if cid not in canais_ok or modo not in MODOS:
                    continue
                cmds, _ = normalizar_cmds(item.get("commands") or [], permitir_asterisco=modo == "blacklist")
                if modo == "whitelist":
                    wl[cid] = cmds
                elif cmds:
                    blocked[cid] = cmds
            for item in (dados.get("cargos") or [])[:200]:
                rid, modo = str(item.get("id") or ""), item.get("mode")
                if rid not in cargos_ok or modo not in MODOS or _protegido(rid):
                    continue
                cmds, _ = normalizar_cmds(item.get("commands") or [], permitir_asterisco=modo == "blacklist")
                if cmds or modo == "whitelist":
                    regras[rid] = {"mode": modo, "commands": cmds}
            for rid, regra in regras_antes.items():
                if _protegido(rid):
                    regras[rid] = regra
            ignore_admins = bool(dados.get("ignore_admins", True)) if eh_admin \
                else antes.get("cmd_block_ignore_admins", True) is not False
            bot.supabase.table("guild_settings").upsert({
                "guild_id": guild_id,
                "blocked_commands": blocked,
                "whitelisted_channels": wl,
                "role_command_rules": regras,
                "cmd_block_ignore_admins": ignore_admins,
            }, on_conflict="guild_id").execute()
            flash("Travas salvas.", "success")
            enviados = {str(i.get("id") or ""): {"mode": i.get("mode"), "commands": sorted(i.get("commands") or [])}
                         for i in (dados.get("cargos") or [])}
            mexeu = any(
                _protegido(rid) and enviados.get(rid) != (
                    {"mode": regras_antes[rid]["mode"], "commands": sorted(regras_antes[rid]["commands"])}
                    if rid in regras_antes else None)
                for rid in set(enviados) | set(regras_antes)
            ) or (not eh_admin and bool(dados.get("ignore_admins", True)) != ignore_admins)
            if mexeu:
                flash("Cargos iguais ou acima do seu (ou com Administrador) e o bypass dos admins "
                      "só podem ser alterados por administradores.", "error")
        except Exception as e:
            logger.exception("[Dashboard/travas] guild=%s: %s", guild_id, e)
            flash("Não foi possível salvar as travas.", "error")
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/travas")

    settings = _get_settings_cached(guild_id)
    tipos = (discord.TextChannel, discord.VoiceChannel, discord.StageChannel, discord.ForumChannel)
    canais = [{"id": str(c.id), "name": c.name} for c in guild_obj.channels if isinstance(c, tipos)] if guild_obj else []
    cargos = []
    if guild_obj:
        for r in reversed(guild_obj.roles):
            if r.managed:
                continue
            cargos.append({"id": str(r.id), "name": "@everyone" if r.is_default() else r.name})
    atual = {
        "canais": [{"id": k, "mode": "blacklist", "commands": v} for k, v in (settings.get("blocked_commands") or {}).items()]
                + [{"id": k, "mode": "whitelist", "commands": v} for k, v in (settings.get("whitelisted_channels") or {}).items()],
        "cargos": [{"id": k, **v} for k, v in regras_cargos(settings).items()],
        "ignore_admins": settings.get("cmd_block_ignore_admins", True) is not False,
    }
    return render_template(
        "dashboard/travas.html", atual=atual, canais=canais, cargos=cargos,
        comandos=_travas_nomes_comandos(bot), settings=settings, **ctx,
    )


# ============================================================
# Dashboard — Tribunal
# ============================================================
@web_bp.route("/dashboard/<guild_id>/tribunal", methods=["GET", "POST"])
def dashboard_tribunal(guild_id: str):
    from cogs.moderation.tribunal import config_tribunal, ACOES
    ctx, err = _dashboard_ctx(guild_id, "tribunal", "Tribunal", "scale")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/tribunal")
        try:
            motivos = []
            labels = request.form.getlist("r_label[]")
            acoes = request.form.getlist("r_action[]")
            duracoes = request.form.getlist("r_duration[]")
            votos = request.form.getlist("r_votes[]")
            ids_usados = set()
            for i, label in enumerate(labels):
                label = label.strip()[:80]
                if not label:
                    continue
                acao = acoes[i] if i < len(acoes) and acoes[i] in ACOES else "warn"
                rid = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40] or f"motivo-{i}"
                while rid in ids_usados:
                    rid += "-2"
                ids_usados.add(rid)
                motivos.append({
                    "id": rid, "label": label, "action": acao,
                    "duration": _num(duracoes[i], 60, 1, 40320, f"Duração de “{label}” (minutos)") if acao == "timeout" else 0,
                    "votes": _num(votos[i], 2, 1, 25, f"Votos de “{label}”"),
                })
            cfg = {
                "enabled": request.form.get("enabled") == "on",
                "forum_channel_id": request.form.get("forum_channel_id") or None,
                "staff_role_ids": request.form.getlist("staff_role_ids"),
                "superior_role_ids": request.form.getlist("superior_role_ids"),
                "vote_hours": _num(request.form.get("vote_hours"), 24, 1, 336, "Prazo da votação (horas)"),
                "reasons": motivos[:25],
            }
            if cfg["enabled"] and not cfg["forum_channel_id"]:
                raise ErroFormulario("Escolha o fórum dos casos antes de ligar o tribunal.")
            bot.supabase.table("guild_settings").upsert(
                {"guild_id": guild_id, "tribunal_config": cfg}, on_conflict="guild_id",
            ).execute()
            flash("Tribunal salvo.", "success")
        except Exception as e:
            logger.exception("[Dashboard/tribunal] guild=%s: %s", guild_id, e)
            _flash_erro(e)
        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/tribunal")

    cfg = config_tribunal(_get_settings_cached(guild_id))
    guild_obj = bot.get_guild(int(guild_id))
    forums = list(guild_obj.forums) if guild_obj else []
    roles = [{"id": str(r.id), "name": r.name} for r in guild_obj.roles if not r.is_default() and not r.managed] if guild_obj else []

    casos = []
    try:
        casos = bot.supabase.table("tribunal_cases").select("*") \
            .eq("guild_id", guild_id).order("created_at", desc=True).limit(30).execute().data or []
    except Exception as e:
        logger.warning("[Dashboard/tribunal] casos: %s", e)

    nomes = {}
    for c in casos:
        for k in ("target_id", "reporter_id"):
            uid = str(c.get(k) or "")
            if uid and uid not in nomes:
                u = bot.get_user(int(uid)) if uid.isdigit() else None
                nomes[uid] = u.name if u else uid

    return render_template(
        "dashboard/tribunal.html", cfg=cfg, forums=forums, roles=roles,
        casos=casos, nomes=nomes, acoes=ACOES, **ctx,
    )


# ============================================================
# API de insights (Overview)
# ============================================================
@web_bp.route("/api/guilds/<guild_id>/insights", methods=["GET"])
def api_guild_insights(guild_id: str):
    bot = _get_bot()
    if not bot:
        return jsonify({"error": "bot_offline"}), 503
    if not session.get("discord_user"):
        return jsonify({"error": "unauthorized"}), 401
    if not require_guild_access(guild_id):
        return jsonify({"error": "forbidden"}), 403

    try:
        guild = bot.get_guild(int(guild_id))
        total_members = guild.member_count if guild else 0
        online_members = sum(1 for m in guild.members if m.status != discord.Status.offline) if guild else 0

        total_coins = 0
        top_coins = []
        try:
            saldos = buscar_tudo(lambda: bot.supabase.table("user_economy").select("balance")
                                 .eq("guild_id", guild_id).gt("balance", 0).order("user_id"))
            total_coins = sum(int(r.get("balance") or 0) for r in saldos)

            res_top = bot.supabase.table("user_economy").select("user_id, balance") \
                .eq("guild_id", guild_id).order("balance", desc=True).limit(5).execute()
            top_coins = res_top.data or []
        except Exception as e:
            logger.exception("[Insights] Erro economia: %s", e)

        total_bans = total_kicks = total_warns = 0
        try:
            infracoes = buscar_tudo(lambda: bot.supabase.table("user_infractions").select("type")
                                    .eq("guild_id", guild_id).order("id"))
            for i in infracoes:
                t = i.get("type")
                if t == "BAN": total_bans += 1
                elif t == "KICK": total_kicks += 1
                elif t == "WARN": total_warns += 1
        except Exception as e:
            logger.exception("[Insights] Erro moderação: %s", e)

        hoje = datetime.now(timezone.utc).date()
        dias = [(hoje - timedelta(days=i)) for i in range(6, -1, -1)]
        chart_labels = [d.strftime("%d/%m") for d in dias]

        analytics_by_date: dict[str, dict] = {}
        try:
            res_an = bot.supabase.table("guild_analytics").select("*") \
                .eq("guild_id", guild_id).order("date", desc=True).limit(7).execute()
            for row in (res_an.data or []):
                analytics_by_date[str(row.get("date", ""))[:10]] = row
        except Exception as e:
            logger.exception("[Insights] Erro analytics: %s", e)

        chart_messages = []
        chart_coins = []
        for d in dias:
            row = analytics_by_date.get(d.isoformat(), {})
            chart_messages.append(int(row.get("messages_count", 0) or 0))
            chart_coins.append(int(row.get("coins_earned", 0) or 0))

        return jsonify({
            "members": {"total": total_members, "online": online_members},
            "economy": {"total_coins": total_coins, "top_coins": top_coins},
            "moderation": {"bans": total_bans, "kicks": total_kicks, "warns": total_warns},
            "charts": {"labels": chart_labels, "messages": chart_messages, "coins": chart_coins},
        }), 200

    except Exception as e:
        logger.exception("[api/insights] erro crítico: %s", e)
        return jsonify({"error": "internal_error"}), 500


# ============================================================
# Meu Perfil (editor do card de rank)
# ============================================================
@web_bp.route("/meu-perfil", methods=["GET", "POST"])
def meu_perfil():
    if not session.get("discord_user"):
        return redirect("/auth/discord")

    user_id = session["discord_user"]["id"]
    guild_id = request.args.get("guild_id", "global")
    user = session["discord_user"]

    bot = _get_bot()
    if not bot:
        return "Bot offline.", 500

    guild_data = {"id": "global", "name": "Global", "icon_url": None}
    premium_info = {}
    is_guild_premium = False

    is_user_premium = False
    try:
        res_badge = bot.supabase.table("user_badges").select("badge_name").eq("user_id", str(user_id)).eq("badge_name", "Premium").execute()
        is_user_premium = bool(res_badge.data)
    except Exception:
        pass

    can_edit_profile = False

    if guild_id != "global":
        try:
            guild_obj = bot.get_guild(int(guild_id))
            if guild_obj:
                guild_data = {
                    "id": str(guild_obj.id),
                    "name": guild_obj.name,
                    "icon_url": guild_obj.icon.url if guild_obj.icon else None,
                }
                info = _run_async(bot.db.get_premium_info(guild_id)) or {}
                if info:
                    is_guild_premium = bool(_run_async(bot.db.is_premium(guild_id)))
                    info["status"] = is_guild_premium
                    premium_info = info

                    if is_guild_premium and str(info.get("user_id")) == str(user_id):
                        can_edit_profile = True
        except Exception as e:
            logger.exception("[meu-perfil] Erro ao buscar guild: %s", e)
    else:
        can_edit_profile = is_user_premium
        is_guild_premium = True

    erros: dict[str, str] = {}
    rascunho: dict[str, Any] = {}

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(url_for("web.meu_perfil", guild_id=guild_id))

        if not can_edit_profile:
            flash("Apenas quem comprou o Premium para este servidor pode customizar o perfil.", "error")
            return redirect(url_for("web.meu_perfil", guild_id=guild_id))

        # Perfil salvo: base para não revalidar o que não mudou (fundo, cursor)
        try:
            _salvo_res = bot.supabase.table("user_profiles") \
                .select("background_url, profile_cursor") \
                .eq("user_id", str(user_id)).eq("guild_id", str(guild_id)).execute()
            perfil_salvo = _salvo_res.data[0] if _salvo_res.data else {}
        except Exception as e:  # sem o perfil salvo, o cursor atual seria apagado
            logger.exception("[meu-perfil] perfil salvo: %s", e)
            flash("Não foi possível salvar o perfil agora. Tente de novo em instantes.", "error")
            return redirect(url_for("web.meu_perfil", guild_id=guild_id))

        erros, rascunho = _validar_form_perfil(request.form, guild_id, perfil_salvo)

        if erros:
            flash("Alguns campos precisam de ajuste. Veja as mensagens em vermelho abaixo.", "error")
        else:
            try:
                bio = rascunho["bio"]
                color = rascunho["color"]
                bg_url = rascunho["background_url"]
                blur = rascunho["blur"]
                opacity = rascunho["opacity"]
                deco_raw = request.form.get("avatar_decoration", "none")
                deco = deco_raw if deco_raw in _ALLOWED_DECOS else None
                cursor_a_apagar = None

                # Só aceita insígnias que o usuário realmente possui
                res_own = bot.supabase.table("user_badges").select("badge_name").eq("user_id", str(user_id)).execute()
                possui = {b["badge_name"] for b in (res_own.data or [])}
                badges = [b for b in request.form.getlist("badges") if b in possui]
                badges_str = ",".join(badges) if badges else None

                payload = {
                    "guild_id": str(guild_id),
                    "user_id": str(user_id),
                    "bio": bio,
                    "color": color,
                    "background_url": bg_url,
                    "blur": blur,
                    "opacity": opacity,
                    "avatar_decoration": deco,
                    "selected_badges": badges_str,
                }

                if guild_id == "global":
                    font = request.form.get("profile_font", "Poppins")
                    payload["profile_font"] = font if font in _ALLOWED_FONTS else "Poppins"

                    anim = request.form.get("profile_animation", "none")
                    payload["profile_animation"] = anim if anim in _ALLOWED_ANIMS else "none"

                    payload["show_view_counter"] = request.form.get("show_view_counter") == "true"
                    payload["show_wallet"] = request.form.get("show_wallet") == "true"
                    payload["custom_slug"] = rascunho["custom_slug"]
                    payload["social_links"] = rascunho["social_links"]

                    if is_user_premium:
                        cursor_img = rascunho.get("_cursor_img")
                        antigo = perfil_salvo.get("profile_cursor")
                        if request.form.get("remove_cursor") == "true":
                            payload["profile_cursor"] = "default"
                            cursor_a_apagar = antigo
                        elif cursor_img is not None:
                            os.makedirs(_CURSOR_DIR, exist_ok=True)
                            filename = f"{user_id}_cursor_{int(datetime.now().timestamp())}.png"
                            cursor_img.save(_CURSOR_DIR / filename, format="PNG")
                            payload["profile_cursor"] = f"/uploads/cursors/{filename}"
                            cursor_a_apagar = antigo
                        else:
                            payload["profile_cursor"] = antigo or "default"
                    else:
                        payload["profile_cursor"] = "default"
                else:
                    font = request.form.get("font", "Segoe UI Gras 700.ttf")
                    payload["font_style"] = font if font in _ALLOWED_FONTS else "Segoe UI Gras 700.ttf"

                bot.supabase.table("user_profiles").upsert(payload, on_conflict="guild_id,user_id").execute()
                if cursor_a_apagar:
                    _apagar_cursor(cursor_a_apagar)
                flash("Perfil salvo com sucesso!", "success")
                return redirect(url_for("web.meu_perfil", guild_id=guild_id))
            except Exception as e:
                if "duplicate key" in str(e).lower():
                    flash("Essa URL personalizada já está em uso. Escolha outra.", "error")
                else:
                    logger.exception("Erro ao salvar perfil: %s", e)
                    flash("Não foi possível salvar o perfil agora. Confira os campos e tente de novo.", "error")

    perfil_res = bot.supabase.table("user_profiles").select("*") \
        .eq("user_id", str(user_id)).eq("guild_id", str(guild_id)).execute()
    perfil_data = perfil_res.data[0] if perfil_res.data else {}

    if "social_links" not in perfil_data or not isinstance(perfil_data["social_links"], dict):
        perfil_data["social_links"] = {}

    if erros:  # reexibe o que foi digitado para a pessoa só corrigir o campo
        perfil_data.update({k: v for k, v in rascunho.get("_exibir", {}).items() if v is not None})

    available_badges = []
    try:
        res_b = bot.supabase.table("user_badges").select("badge_name").eq("user_id", str(user_id)).execute()
        available_badges = [b["badge_name"] for b in res_b.data] if res_b.data else []
    except Exception:
        pass

    selected_badges = []
    if perfil_data.get("selected_badges"):
        selected_badges = [b.strip() for b in perfil_data["selected_badges"].split(",") if b.strip()]
    if erros:
        selected_badges = [b for b in request.form.getlist("badges") if b in available_badges]

    stats = {"level": 1, "exp": 0, "rank_servidor": 1, "rank_semanal": 1, "streak": 0}
    if guild_id == "global":
        try:
            res_global = bot.supabase.table("global_ranking").select("total_xp").eq("user_id", str(user_id)).execute()
            if res_global.data:
                stats["exp"] = res_global.data[0]["total_xp"]
        except Exception:
            pass
    else:
        try:
            res_lvl = bot.supabase.table("user_levels").select("*") \
                .eq("user_id", str(user_id)).eq("guild_id", str(guild_id)).execute()
            if res_lvl.data:
                row = res_lvl.data[0]
                stats["level"] = row.get("level", 1)
                stats["exp"] = row.get("exp", 0)
                stats["streak"] = row.get("streak", 0)
        except Exception:
            pass

    template = (
        "dashboard/profile_editor.html"
        if guild_id == "global"
        else "dashboard/profile_editor_server.html"
    )

    return render_template(
        template,
        perfil=perfil_data,
        stats=stats,
        user=user,
        guild=guild_data,
        premium_info=premium_info,
        is_guild_premium=is_guild_premium,
        can_edit_profile=can_edit_profile,
        is_user_premium=is_user_premium,
        available_badges=available_badges,
        selected_badges=selected_badges,
        erros=erros,
        active_page="profile",
        title="Meu Perfil",
        page_icon="user-cog",
    )


# ============================================================
# Blog — CMS
# ============================================================
def _is_owner():
    user = session.get("discord_user")
    if not user:
        return False
    dono_id = os.getenv("BOT_OWNER_ID", "418195992605884427")
    return str(user.get("id")) == str(dono_id)


def _can_post():
    if _is_owner():
        return True
    user = session.get("discord_user")
    if not user:
        return False
    bot = _get_bot()
    if not bot:
        return False
    try:
        res = bot.supabase.table("blog_editors").select("user_id") \
            .eq("user_id", str(user.get("id"))).execute()
        return bool(res.data)
    except Exception:
        return False


def _gerar_slug(texto):
    texto = unicodedata.normalize("NFD", texto.lower()).encode("ascii", "ignore").decode()
    texto = re.sub(r"[^a-z0-9]+", "-", texto)
    return texto.strip("-")


@web_bp.route("/admin/blog")
def admin_blog():
    if not _can_post():
        return "Acesso Negado.", 403
    bot = _get_bot()
    if not bot:
        return "Bot offline.", 500

    res = bot.supabase.table("blog_posts").select("*").order("created_at", desc=True).execute()
    posts = res.data or []
    return render_template("admin_blog.html", posts=posts, is_owner=_is_owner())


@web_bp.route("/admin/blog/novo", methods=["GET", "POST"])
@web_bp.route("/admin/blog/editar/<post_id>", methods=["GET", "POST"])
def admin_blog_editor(post_id=None):
    if not _can_post():
        return "Acesso Negado.", 403
    bot = _get_bot()
    if not bot:
        return "Bot offline.", 500

    post = None
    if post_id:
        res = bot.supabase.table("blog_posts").select("*").eq("id", post_id).execute()
        if not res.data:
            abort(404)
        post = res.data[0]

        if not _is_owner() and str(post["author_id"]) != str(session["discord_user"]["id"]):
            return "Você só pode editar seus próprios posts.", 403

    if request.method == "POST":
        titulo = request.form.get("title", "").strip()
        conteudo = request.form.get("content", "")
        capa = request.form.get("cover_url", "").strip() or None
        slug = _gerar_slug(titulo)

        def _de_novo(erro: str, codigo: int):
            """Volta ao editor com o texto digitado, para não perder o post."""
            digitado = {"title": titulo, "content": conteudo, "cover_url": capa or ""}
            return render_template("admin_editor.html", post=digitado, erro=erro, editando=bool(post_id)), codigo

        if not _check_csrf():
            return _de_novo("Sua sessão expirou. Confira o texto e salve de novo.", 400)
        if not titulo or not slug:
            return _de_novo("O título precisa ter letras ou números.", 400)
        if capa and not _safe_url(capa):
            return _de_novo("URL da capa inválida: use um link http(s) sem espaços, aspas ou parênteses.", 400)

        payload = {
            "title": titulo, "content": conteudo, "cover_url": capa,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if not post_id:
            # Só define o autor na criação: editar (ex.: o dono revisando o post
            # de um redator) não deve "roubar" a autoria.
            payload["author_id"] = session["discord_user"]["id"]
            payload["slug"] = slug  # o link não muda ao editar o título

        try:
            if post_id:
                bot.supabase.table("blog_posts").update(payload).eq("id", post_id).execute()
            else:
                bot.supabase.table("blog_posts").insert(payload).execute()
            return redirect("/admin/blog")
        except Exception as e:
            logger.exception("[admin/blog] erro ao salvar post: %s", e)
            return _de_novo("Não foi possível salvar. Veja se já existe um post com o mesmo título.", 500)

    return render_template("admin_editor.html", post=post, editando=bool(post_id))


@web_bp.route("/admin/blog/deletar/<post_id>", methods=["POST"])
def admin_blog_delete(post_id):
    if not _can_post():
        return "Acesso Negado.", 403
    if not _check_csrf():
        return "Sessão expirada ou inválida.", 400

    bot = _get_bot()
    if bot:
        if not _is_owner():
            res = bot.supabase.table("blog_posts").select("author_id").eq("id", post_id).execute()
            if res.data and str(res.data[0]["author_id"]) != str(session["discord_user"]["id"]):
                return "Você não tem permissão para apagar este post.", 403

        bot.supabase.table("blog_posts").delete().eq("id", post_id).execute()
    return redirect("/admin/blog")


@web_bp.route("/admin/blog/redatores")
def admin_blog_editors():
    if not _is_owner():
        return "Acesso Negado.", 403
    bot = _get_bot()
    if not bot:
        return "Bot offline.", 500

    res = bot.supabase.table("blog_editors").select("*").order("added_at", desc=True).execute()
    return render_template("admin_editors.html", editors=res.data or [])


@web_bp.route("/admin/blog/redatores/add", methods=["POST"])
def admin_blog_editors_add():
    if not _is_owner():
        return "Acesso Negado.", 403
    if not _check_csrf():
        return "Sessão expirada.", 400

    user_id = request.form.get("user_id", "").strip()
    tag = request.form.get("tag", "Redator").strip() or "Redator"

    if not user_id.isdigit():
        return "ID inválido.", 400

    bot = _get_bot()
    if not bot:
        return "Bot offline.", 500

    username = "Desconhecido"
    avatar_url = "https://cdn.discordapp.com/embed/avatars/0.png"
    try:
        user = _run_async(bot.fetch_user(int(user_id)))
        if user:
            username = user.global_name or user.name
            avatar_url = user.display_avatar.url
    except Exception as e:
        logger.exception("[editors] Erro ao buscar user %s: %s", user_id, e)

    payload = {
        "user_id": user_id,
        "username": username,
        "avatar_url": avatar_url,
        "tag": tag,
    }

    try:
        bot.supabase.table("blog_editors").upsert(payload).execute()
        return redirect("/admin/blog/redatores")
    except Exception as e:
        logger.exception("[admin/blog/editors] erro ao adicionar %s: %s", user_id, e)
        return "Não foi possível adicionar o redator. Tente novamente em instantes.", 500


@web_bp.route("/admin/blog/redatores/remover/<user_id>", methods=["POST"])
def admin_blog_editors_remove(user_id):
    if not _is_owner():
        return "Acesso Negado.", 403
    if not _check_csrf():
        return "Sessão expirada.", 400

    bot = _get_bot()
    if bot:
        bot.supabase.table("blog_editors").delete().eq("user_id", user_id).execute()
    return redirect("/admin/blog/redatores")


# ============================================================
# Blog — público
# ============================================================
@web_bp.route("/blog")
def blog():
    bot = _get_bot()
    if not bot:
        return render_template("blog.html", posts=[])

    try:
        res = bot.supabase.table("blog_posts") \
            .select("title,slug,cover_url,created_at,author_id") \
            .order("created_at", desc=True).limit(60).execute()
        posts = res.data or []
    except Exception as e:
        # Banco fora do ar não deve derrubar a página inteira
        logger.exception("[blog] erro ao listar posts: %s", e)
        posts = []

    for p in posts:
        try:
            dt = datetime.fromisoformat(p["created_at"].replace("Z", "+00:00"))
            p["data_fmt"] = dt.strftime("%d/%m/%Y")
        except Exception:
            p["data_fmt"] = "Data Indefinida"

        p["author_name"] = "Poin Team"
        if p.get("author_id"):
            try:
                user = bot.get_user(int(p["author_id"]))
                if user:
                    p["author_name"] = user.global_name or user.name
            except Exception:
                pass

    return render_template("blog.html", posts=posts)


@web_bp.route("/api/blog/latest")
def api_blog_latest():
    bot = _get_bot()
    if not bot:
        return jsonify({"error": "bot_offline"}), 500

    try:
        res = bot.supabase.table("blog_posts") \
            .select("title, slug, content, cover_url, created_at") \
            .order("created_at", desc=True).limit(1).execute()

        if not res.data:
            return jsonify({"error": "no_posts"}), 404

        post = res.data[0]

        try:
            dt = datetime.fromisoformat(post["created_at"].replace("Z", "+00:00"))
            post["data_fmt"] = dt.strftime("%d/%m/%Y")
        except Exception:
            post["data_fmt"] = "Data Indefinida"

        return jsonify(post), 200
    except Exception as e:
        logger.exception("[api/blog] erro: %s", e)
        return jsonify({"error": "internal_error"}), 500


def _separar_listas(texto: str) -> str:
    """O Markdown do Python só reconhece uma lista depois de uma linha em branco; o do Discord não exige."""
    return re.sub(r"(?m)^(?![-*+] |\s)(.+)\n(?=[-*+] )", r"\1\n\n", texto.replace("\r\n", "\n"))


@web_bp.route("/blog/<slug>")
def ver_post(slug):
    bot = _get_bot()
    if not bot:
        return render_template("404.html"), 404

    res = bot.supabase.table("blog_posts").select("*").eq("slug", slug).execute()
    if not res.data:
        return render_template("404.html"), 404

    post = res.data[0]
    conteudo_com_emojis = parse_emojis(post["content"])
    html_bruto = markdown.markdown(_separar_listas(conteudo_com_emojis), extensions=["fenced_code", "tables", "nl2br"])
    tags_permitidas = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "b", "i", "strong", "em", "ul", "ol", "li", "a", "img", "code", "pre", "blockquote", "table", "thead", "tbody", "tr", "th", "td", "br", "hr"]
    atributos_permitidos = {
        "a": ["href", "title", "target"],
        "img": ["src", "alt", "title", "class"],
        "code": ["class"]
    }

    post["html"] = bleach.clean(html_bruto, tags=tags_permitidas, attributes=atributos_permitidos, strip=True)

    try:
        dt = datetime.fromisoformat(post["created_at"].replace("Z", "+00:00"))
        post["data_fmt"] = dt.strftime("%d/%m/%Y")
    except Exception:
        post["data_fmt"] = "Data Indefinida"

    author_data = {
        "name": "Poin Team",
        "avatar": "https://cdn.discordapp.com/embed/avatars/0.png",
        "post_count": 0,
        "tag": "Membro",
    }

    if post.get("author_id"):
        try:
            res_editor = bot.supabase.table("blog_editors").select("*") \
                .eq("user_id", str(post["author_id"])).execute()

            if res_editor.data:
                editor = res_editor.data[0]
                author_data["name"] = editor.get("username") or author_data["name"]
                author_data["avatar"] = editor.get("avatar_url") or author_data["avatar"]
                author_data["tag"] = editor.get("tag") or author_data["tag"]
            else:
                user = bot.get_user(int(post["author_id"])) or _run_async(bot.fetch_user(int(post["author_id"])))
                if user:
                    author_data["name"] = user.global_name or user.name
                    author_data["avatar"] = user.display_avatar.url

            res_count = bot.supabase.table("blog_posts").select("id", count="exact") \
                .eq("author_id", post["author_id"]).execute()
            author_data["post_count"] = res_count.count if res_count.count else 0
        except Exception as e:
            logger.exception("[blog] erro ao buscar autor: %s", e)

    post["author"] = author_data
    return render_template("post.html", post=post)


# ============================================================
# Documentação
# ============================================================
@web_bp.route("/docs")
@web_bp.route("/docs/<slug>")
def docs(slug="inicio"):
    raw = DOCS_DB.get(slug)
    if not raw:
        return render_template("404.html"), 404

    page = {
        "title": raw.get("title", ""),
        "icon": raw.get("icon", ""),
        "content": raw.get("content", ""),
    }

    html_content = markdown.markdown(page["content"], extensions=["fenced_code", "tables"])

    keys = list(DOCS_DB.keys())
    idx = keys.index(slug)

    prev_page = None
    next_page = None

    if idx > 0:
        prev_slug = keys[idx - 1]
        prev_page = {"slug": prev_slug, "title": DOCS_DB[prev_slug].get("title", "")}

    if idx < len(keys) - 1:
        next_slug = keys[idx + 1]
        next_page = {"slug": next_slug, "title": DOCS_DB[next_slug].get("title", "")}

    return render_template(
        "docs.html",
        page=page,
        html_content=html_content,
        prev_page=prev_page,
        next_page=next_page,
        current_slug=slug,
    )


# ============================================================
# Erros
# ============================================================
@web_bp.app_errorhandler(404)
def _err_404(e):
    if request.path.startswith("/internal/") or request.path.startswith("/api/"):
        return jsonify({"error": "not_found"}), 404
    return render_template("404.html"), 404


@web_bp.app_errorhandler(500)
def _err_500(e):
    if request.path.startswith("/internal/") or request.path.startswith("/api/"):
        return jsonify({"error": "internal_error"}), 500
    return render_template("500.html"), 500


@web_bp.app_errorhandler(502)
def _err_502(e):
    if request.path.startswith("/internal/") or request.path.startswith("/api/"):
        return jsonify({"error": "bad_gateway"}), 502
    return render_template("502.html"), 502


# Painel e páginas públicas da economia (usa o web_bp acima)
from bot import web_economia  # noqa: E402,F401
