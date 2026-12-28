# bot/web.py
"""Landing page + loja premium + dashboard do Poin."""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
import threading
import uuid
import markdown  # type: ignore
import bleach  # type: ignore
from bleach.css_sanitizer import CSSSanitizer  # type: ignore
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from flask import flash, url_for, send_from_directory
from markupsafe import Markup
from PIL import Image
import time as _time
from shared.cache import TTLCache, guild_cache
from shared.supabase_client import premium_ativo
from shared.ranking import lideres_ativos
from shared.supabase_client import vitalicio

import aiohttp
import discord
from flask import (
    Blueprint, abort, current_app, jsonify, redirect, render_template,
    request, session,
)

from shared.command_utils import contar_comandos_folha, OWNER_ONLY
from bot.docs_data import DOCS_DB
from bot.rate_limit import _rate_limit
from bot.rbac import list_user_guilds, require_guild_access
from cogs.leveling.rewards import testar_anuncio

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
    "homeicon": "1562655710813356052",
    "searchicon": "1562655698314330112",
    "devicon": "1562655706493227008",
    "boostericon": "1562655715896856586",
    "stafficon": "1562655684883906600",
    "plusicon": "1562655690542153748",
    "minusicon": "1562655688566767677",
    "linkicon": "1562655693947805786",
    "gifticon": "1562655686557564989",
    "mediaicon": "1562655683231621160",
    "ticketicon": "1562655692077142146",
}


# Os que têm arte própria no site (nome no texto -> arquivo em img/icones)
POIN_ARTES = {
    "positive": "msg_sucesso", "negative": "msg_erro", "warning": "msg_aviso", "staff": "badge_mod",
    "bug_hunter": "badge_bug", "beta_user": "badge_beta", "premium": "badge_premium",
}


def _img_arte(nome):
    return f'<img class="discord-emoji" src="/static/img/icones/{POIN_ARTES[nome]}.webp" alt="{nome}">'


def parse_emojis(text):
    def replace_discord_emoji(match):
        animated = match.group(1) == 'a'
        name = match.group(2)
        emoji_id = match.group(3)
        if name in POIN_ARTES:
            return _img_arte(name)
        ext = 'gif' if animated else 'png'
        return f'<img class="discord-emoji" src="https://cdn.discordapp.com/emojis/{emoji_id}.{ext}?size=48" alt="{name}">'

    text = re.sub(r'<(a?):([a-zA-Z0-9_]+):(\d+)>', replace_discord_emoji, text)

    for shortcode, emoji_id in POIN_EMOJIS.items():
        img_tag = f'<img class="discord-emoji" src="https://cdn.discordapp.com/emojis/{emoji_id}.png?size=48" alt="{shortcode}">'
        text = text.replace(f":{shortcode}:", img_tag)
    for nome in POIN_ARTES:
        text = text.replace(f":{nome}:", _img_arte(nome))

    return text


# Cache de invites por guild (id → (url, expires_at))
_invite_cache: dict[str, tuple[str | None, float]] = {}
_INVITE_CACHE_TTL = 3600  # 1 hora


def _servidor_publico(guild: discord.Guild) -> bool:
    """Só vai para a vitrine quem se abriu ao público: Comunidade, Descoberta ou URL personalizada."""
    return bool(guild.vanity_url_code) or not {"COMMUNITY", "DISCOVERABLE"}.isdisjoint(guild.features)


def _ocultos_da_vitrine(bot) -> set[str] | None:
    """Servidores escondidos pelo admin ou pela equipe. None = não deu para saber."""
    try:
        res = bot.supabase.table("featured_servers_ignore").select("guild_id").execute()
        return {r["guild_id"] for r in res.data or []}
    except Exception as e:
        logger.warning("[vitrine] ocultos: %s", e)
        return None


def _na_vitrine(guild: discord.Guild, ocultos: set[str] | None) -> bool:
    # na dúvida, esconde
    return ocultos is not None and str(guild.id) not in ocultos and _servidor_publico(guild)


def _get_invite_cached(guild: discord.Guild) -> str | None:
    """Retorna invite URL do cache ou busca (com TTL de 1h)."""
    if guild.vanity_url_code:
        return f"https://discord.gg/{guild.vanity_url_code}"
    gid = str(guild.id)
    now = _time.time()

    cached = _invite_cache.get(gid)
    if cached and cached[1] > now:
        return cached[0]

    url: str | None = None
    me = guild.me

    # Nunca reaproveita convite alheio nem abre porta por canal restrito
    if me:
        # Regras primeiro: o topo da lista costuma ser verificação ou canal-armadilha
        for ch in filter(None, [guild.rules_channel, *guild.text_channels]):
            if "armadilha" in ch.name or str(ch.id) == str((_get_settings_cached(gid).get("armadilha") or {}).get("canal")) or not (ch.permissions_for(guild.default_role).view_channel
                    and ch.permissions_for(me).create_instant_invite):
                continue
            new_inv = _run_async(
                ch.create_invite(max_age=0, max_uses=0, unique=False, reason="Vitrine do site"),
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
def selo(nome: str, lancado: str, dias: int = 30) -> str:
    """"Novo" nos primeiros dias do lançamento; depois, o nome do módulo."""
    recente = date.today() - date.fromisoformat(lancado) < timedelta(days=dias)
    return "Novo" if recente else nome


@web_bp.app_template_global()
def static_url(filename):
    filepath = os.path.join(web_bp.static_folder or "", filename)
    try:
        mtime = int(os.path.getmtime(filepath))
    except OSError:
        mtime = 0
    return url_for("web.static", filename=filename, v=mtime)


# Badge do perfil -> arte (a mesma usada nos emojis do bot e no card)
BADGE_ARTES = {"Staff": "badge_mod", "Bug": "badge_bug", "Beta": "badge_beta", "Premium": "badge_premium",
               "Dev": "badge_dev", "Apoiador": "badge_apoiador",
               "Campeão de Evento": "badge_evento", "Artista": "badge_artista", "Parceiro": "badge_parceiro"}


@web_bp.app_template_global()
def badge_img(nome):
    arte = BADGE_ARTES.get((nome or "").strip())
    return static_url(f"img/icones/{arte}.webp" if arte else "img/favicon.png")


@web_bp.app_template_global()
def badge_imgs():
    return {nome: badge_img(nome) for nome in BADGE_ARTES}


DISCORD_INVITE = "https://discord.gg/snGDwy79Rs"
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
        return '<span class="discord-mention channel">canal</span>'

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

        return '<span class="discord-mention role">@cargo</span>'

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
def _adsense() -> tuple[str, str]:
    """(client, slot) do AdSense. Vazios = site sem anúncio."""
    # O ID é público (vai no HTML); o padrão dispensa mexer no .env da hospedagem.
    client = os.getenv("ADSENSE_CLIENT", "ca-pub-9060485262987336").strip()
    slot = (os.getenv("ADSENSE_SLOT") or "").strip()
    if not re.fullmatch(r"ca-pub-\d{10,20}", client):
        return "", ""
    return client, slot if slot.isdigit() else ""


@web_bp.route("/robots.txt")
def robots_txt():
    return current_app.response_class("User-agent: *\nAllow: /\nSitemap: https://poin.yngs.dev/sitemap.xml\n", mimetype="text/plain")


@web_bp.route("/sitemap.xml")
def sitemap_xml():
    paginas = ("/", "/comandos", "/calculadora", "/faq", "/premium", "/blog", "/termos", "/privacidade")
    urls = "".join(f"<url><loc>https://poin.yngs.dev{p}</loc></url>" for p in paginas)
    return current_app.response_class(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>', mimetype="application/xml")


@web_bp.route("/ads.txt")
def ads_txt():
    client, _ = _adsense()
    if not client:
        abort(404)
    linha = f"google.com, {client.removeprefix('ca-')}, DIRECT, f08c47fec0942fa0\n"
    return linha, 200, {"Content-Type": "text/plain; charset=utf-8"}


@web_bp.after_app_request
def _security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "interest-cohort=()")
    # O AdSense carrega de vários domínios que mudam; só o painel com anúncio libera https:.
    ads = " https:" if all(_adsense()) and request.path.startswith("/dashboard/") else ""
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
            f"https://unpkg.com{ads}; "
        "font-src 'self' data: "
            "https://cdn.jsdelivr.net "
            "https://fonts.gstatic.com; "
        "connect-src 'self' "
            f"https://unpkg.com{ads}; "
        f"frame-src {ads.strip() or chr(39) + 'none' + chr(39)}; "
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
    bot_avatar = "/static/img/favicon.png"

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
        "adsense_client": _adsense()[0],
        "adsense_slot": _adsense()[1],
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

    latest_posts = _posts_home_cache.get("posts")
    if latest_posts is None and bot:
        try:
            res = bot.supabase.table("blog_posts") \
                .select("title, slug, cover_url") \
                .order("created_at", desc=True).limit(3).execute()
            latest_posts = res.data or []
            _posts_home_cache.set("posts", latest_posts)
        except Exception as e:
            logger.exception("[web] erro buscando posts da home: %s", e)

    return render_template("index.html", stats=stats, latest_posts=latest_posts or [])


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
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    modo = str(data.get("modo") or "por_nivel").strip()

    def _int(v, default=0):
        try:
            return min(int(v), 10**12)  # número gigante estourava a conta (erro 500)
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


_ranking_cache: dict = {"ts": 0.0, "pagina": None}
_ranking_lock = threading.Lock()
_posts_home_cache = TTLCache(ttl=60, max_size=1)


@web_bp.route("/ranking")
def ranking():
    bot = _get_bot()
    if not bot:
        return render_template("ranking.html", top_users=[], top_servers=[], total_servers=0, total_users=0)

    # Página pública e cara (mais de 10 consultas): só a 1ª visita espera;
    # depois entrega a última versão e atualiza em segundo plano (no máximo 1x/min)
    pagina = _ranking_cache["pagina"]
    if pagina is None:
        pagina = _montar_ranking(bot)
    elif _time.time() - _ranking_cache["ts"] > 60 and _ranking_lock.acquire(blocking=False):
        app = current_app._get_current_object()

        def _atualizar():
            try:
                with app.app_context():
                    _montar_ranking(bot)
            finally:
                _ranking_lock.release()

        threading.Thread(target=_atualizar, daemon=True, name="ranking-refresh").start()
    return render_template("ranking.html", **pagina)


def _montar_ranking(bot) -> dict:
    limite = 10
    try:
        # Folga para repor quem apagou a conta
        pares = lideres_ativos(bot.supabase, bot, limite + 10)
        principal = {str(u["user_id"]): g for u, g in pares}
        candidatos = [u for u, _ in pares]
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

        ocultos = _ocultos_da_vitrine(bot)
        for u in top_users:
            guild = principal[str(u["user_id"])]
            visivel = _na_vitrine(guild, ocultos)
            u["guild_name"] = guild.name if visivel else "Servidor particular"
            u["guild_icon_url"] = guild.icon.url if visivel and guild.icon else None

            u["level"] = int((u["total_xp"] / 10) ** 0.5)
            u["exp"] = u["total_xp"]

    except Exception as e:
        logger.exception("[web/ranking] Erro users: %s", e)
        top_users = []

    try:
        ocultos = _ocultos_da_vitrine(bot)
        valid_guilds = [g for g in bot.guilds if _na_vitrine(g, ocultos)]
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

    pagina = dict(
        top_users=top_users,
        top_servers=top_servers,
        total_servers=total_servers,
        total_users=total_users,
    )
    if top_users:  # falha do banco não fica presa no cache
        _ranking_cache.update(ts=_time.time(), pagina=pagina)
    return pagina


_DISCLOUD_CACHE: dict = {"ts": 0.0, "apps": [], "erro": None}
_discloud_trava = threading.Lock()
# bots que aparecem em yngs.dev/status (id na Discloud -> nome); outros apps da conta ficam de fora
BOTS_PUBLICOS = {"poinbot": "Poin", "1796946507127": "Red Study", "1797189108446": "Cas"}


def _discloud_apps() -> list[dict]:
    """Status dos apps na Discloud (cache de 60s). Precisa de DISCLOUD_TOKEN no .env."""
    token = os.getenv("DISCLOUD_TOKEN")
    if not token:
        _DISCLOUD_CACHE["erro"] = "DISCLOUD_TOKEN não encontrado no .env"
        return []
    if _time.time() - _DISCLOUD_CACHE["ts"] < 60:
        return _DISCLOUD_CACHE["apps"]
    if not _discloud_trava.acquire(blocking=not _DISCLOUD_CACHE["ts"]):  # um só consulta; os outros usam o último
        return _DISCLOUD_CACHE["apps"]
    try:
        if _time.time() - _DISCLOUD_CACHE["ts"] >= 60:
            _consultar_discloud(token)
    finally:
        _discloud_trava.release()
    return _DISCLOUD_CACHE["apps"]


def _consultar_discloud(token: str) -> None:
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
                "id": str(a.get("id")),
                "inicio": a.get("startedAt"),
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


@web_bp.route("/api/status")
def api_status():
    """Lido por yngs.dev/status. Só os bots de BOTS_PUBLICOS, sem o motivo de um erro interno."""
    apps = {a["id"]: a for a in _discloud_apps()}
    bots = []
    for app_id, nome in BOTS_PUBLICOS.items():
        a = apps.get(app_id)
        bots.append({
            "nome": nome,
            "online": a["online"] if a else None,  # None = a Discloud não respondeu
            "ram": a["ram"] if a else None,
            "ram_pct": a["ram_pct"] if a else None,
            "cpu": a["cpu"] if a else None,
            "inicio": a["inicio"] if a else None,
            "desde": a["desde"] if a else None,
        })
    resp = jsonify({"bots": bots, "desatualizado": bool(_DISCLOUD_CACHE.get("erro"))})
    resp.headers["Access-Control-Allow-Origin"] = "https://yngs.dev"
    resp.headers["Cache-Control"] = "public, max-age=30"
    return resp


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
        user = bot.get_user(int(user_id))
        # Só pergunta ao Discord por quem tem dados: ID inventado na URL não gasta o limite da API
        if not user and (perfil.keys() - {"social_links"} or xp):
            user = _run_async(bot.fetch_user(int(user_id)))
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
        destaques = (perfil.get("destaques") or "").split(",")
        conquistas = [{"emoji": c[1], "nome": c[2], "desc": c[3], "destaque": c[0] in destaques}
                      for c in CONQUISTAS if c[0] in ids]
        conquistas.sort(key=lambda c: not c["destaque"])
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

    # Falha na consulta não bloqueia a venda (get_premium_status devolve status False)
    if vitalicio(_run_async(bot.db.get_premium_status(guild_id))):
        return render_template("premium.html", erro="Este servidor já possui o Premium Vitalício.")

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
    user = session.get("discord_user")
    token = session.get("discord_token")

    if not user or not token:
        return redirect("/auth/discord")
    bot = _get_bot()
    if not bot:
        return render_template("premium.html", erro="Bot indisponível."), 500

    # Busca sempre fresco e já deixa em cache: abrir o painel em seguida não chama o Discord de novo
    candidatas = list_user_guilds(use_cache=False)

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
        log_channels = {k: str(v) for k, v in log_channels_db.items() if v and not isinstance(v, list)}

    try:
        premium_info = _premium_do_painel(bot, guild_id)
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
        server_info=_info_servidor(bot, guild_id),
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


_premium_painel_cache = TTLCache(ttl=30, max_size=5_000)


def _premium_do_painel(bot, guild_id: str) -> dict:
    """Uma consulta a cada 30s por servidor, em vez de uma ou duas em toda página aberta."""
    chave = (id(bot), str(guild_id))
    info = _premium_painel_cache.get(chave)
    if info is None:
        info = _run_async(bot.db.get_premium_info(guild_id)) or {}
        if info:
            info["status"] = premium_ativo(info)
        _premium_painel_cache.set(chave, info)
    return info


def _info_servidor(bot, guild_id: str) -> dict:
    """Números do cartão no menu do painel. Vazio se o Poin não está no servidor."""
    g = bot.get_guild(int(guild_id))
    if g is None:
        return {}
    entrou = getattr(g.me, "joined_at", None)
    return {
        "membros": f"{g.member_count or 0:,}".replace(",", "."),
        "criado": g.created_at.strftime("%m/%Y"),
        "dias_poin": (discord.utils.utcnow() - entrou).days if entrou else None,
    }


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
        premium_info = _premium_do_painel(bot, guild_id)
    except Exception as e:
        logger.exception("[Dashboard] Erro ao checar premium: %s", e)

    ctx = {
        "guild": guild, "premium_info": premium_info,
        "active_page": active_page, "title": title, "page_icon": page_icon,
        "server_info": _info_servidor(bot, guild_id),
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
        raise ErroFormulario("Só administradores do servidor podem mudar essa opção.")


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
# Histórico do painel (sql/2026-12-22_painel_audit.sql)
# ============================================================
@web_bp.after_request
def _auditar_painel(resp):
    """Anota quem salvou o quê no painel. Falhar aqui nunca atrapalha o salvamento."""
    partes = request.path.strip("/").split("/")
    if (request.method != "POST" or len(partes) < 2 or partes[0] != "dashboard" or resp.status_code >= 400
            or any(cat == "error" for cat, _ in session.get("_flashes", []))):
        return resp
    try:
        _get_bot().supabase.table("panel_audit").insert({
            "guild_id": partes[1], "user_id": str(session["discord_user"]["id"]),
            "pagina": "/".join(partes[2:]) or "geral",
            "campos": sorted(k for k in request.form if k != "csrf_token"),
        }).execute()
    except Exception as e:
        logger.warning("[painel] histórico guild=%s: %s", partes[1], e)
    return resp


# ============================================================
# Blog — CMS
# ============================================================
def _is_owner():
    user = session.get("discord_user")
    if not user:
        return False
    dono_id = os.getenv("BOT_OWNER_ID", "418195992605884427")
    return str(user.get("id")) == str(dono_id)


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
from bot import web_blog  # noqa: E402,F401
from bot import web_dashboard  # noqa: E402,F401
from bot import web_perfil  # noqa: E402,F401
