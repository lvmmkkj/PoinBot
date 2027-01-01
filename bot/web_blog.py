"""Blog: editor, redatores e páginas públicas.

Importado no fim de bot/web.py (usa o mesmo blueprint e os helpers de lá).
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone

import bleach
import markdown
from flask import abort, jsonify, redirect, render_template, request, session

from bot.web import _check_csrf, _get_bot, _is_owner, _run_async, _safe_url, web_bp, parse_emojis

logger = logging.getLogger(__name__)
_BRASILIA = timezone(timedelta(hours=-3))  # o banco guarda em UTC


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
            p["data_fmt"] = dt.astimezone(_BRASILIA).strftime("%d/%m/%Y")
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
            post["data_fmt"] = dt.astimezone(_BRASILIA).strftime("%d/%m/%Y")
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
        post["data_fmt"] = dt.astimezone(_BRASILIA).strftime("%d/%m/%Y")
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
