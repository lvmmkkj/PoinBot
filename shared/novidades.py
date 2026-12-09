"""Publica no blog (aba Novidades) os posts da pasta novidades/.

Cada arquivo .txt (em Markdown) vira um post na primeira vez que o bot liga com ele.
A extensão é .txt porque o .discloudignore ignora *.md no deploy.
O nome do arquivo (sem a data do começo) é o slug do post, então um post
já publicado nunca é postado de novo nem sobrescrito: dá para corrigir o
texto pelo /admin/blog sem o bot desfazer a correção.

Formato do arquivo:

    titulo: 🦦 Título do post
    capa: https://i.imgur.com/xxxx.jpeg      (opcional)
    ---
    Texto em Markdown...
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path

logger = logging.getLogger(__name__)

PASTA = Path(__file__).resolve().parent.parent / "novidades"
_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}-")


def ler_post(caminho: Path) -> dict | None:
    texto = caminho.read_text(encoding="utf-8").replace("\r\n", "\n")
    cabecalho, sep, corpo = texto.partition("\n---\n")
    if not sep:
        logger.warning("[novidades] %s sem a linha '---' depois do cabeçalho", caminho.name)
        return None

    campos = {}
    for linha in cabecalho.splitlines():
        chave, _, valor = linha.partition(":")
        if valor:
            campos[chave.strip().lower()] = valor.strip()

    titulo = campos.get("titulo") or campos.get("título")
    slug = _DATA.sub("", caminho.stem).strip("-").lower()
    if not titulo or not slug or not corpo.strip():
        logger.warning("[novidades] %s sem título ou sem texto", caminho.name)
        return None

    return {
        "title": titulo,
        "slug": slug,
        "content": corpo.strip(),
        "cover_url": campos.get("capa") or None,
    }


def _publicar(supabase) -> list[str]:
    if not PASTA.is_dir():
        return []
    posts = [p for p in (ler_post(c) for c in sorted(PASTA.glob("*.txt"))) if p]
    if not posts:
        return []

    res = supabase.table("blog_posts").select("slug") \
        .in_("slug", [p["slug"] for p in posts]).execute()
    existentes = {r["slug"] for r in (res.data or [])}

    autor = os.getenv("BOT_OWNER_ID", "418195992605884427")
    publicados = []
    for post in posts:
        if post["slug"] in existentes:
            continue
        supabase.table("blog_posts").insert({**post, "author_id": autor}).execute()
        publicados.append(post["slug"])
    return publicados


async def publicar_novidades(bot) -> None:
    try:
        publicados = await asyncio.to_thread(_publicar, bot.supabase)
    except Exception as e:
        logger.exception("[novidades] erro ao publicar: %s", e)
        return
    for slug in publicados:
        logger.info("📰 Novidade publicada no blog: %s", slug)
