"""Artes dos Artistas do Poin: regras, imagem e banco. Usado pelo cog e pelo site."""
from __future__ import annotations

import io
import logging
import uuid

from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

COMUNIDADE_ID = 1578744723126882364  # </> Comunidade yngs.dev
CARGO_ARTISTA = "🖌️ Artistas do Poin"
CARGO_DIRETOR = "🎨 Diretor de Arte"
CANAL_AVALIAR = "avaliar-artes"  # fórum: um post por arte
TAG_PENDENTE, TAG_APROVADA, TAG_RECUSADA = "Pendente", "Aprovada", "Recusada"
CANAL_PACKS = "packs-de-arte"
BUCKET = "artes"
CATEGORIAS = ["Paisagens", "Lontras e Mascotes", "Anime", "Jogos", "Red Study", "Yin Client", "Abstrato", "Temporada"]
MAX_BYTES = 8 * 1024 * 1024
MAX_PENDENTES = 10
MAX_PENDENTES_CANDIDATO = 3  # quem ainda não é Artista


def tem_cargo(member, nome: str) -> bool:
    return any(r.name == nome for r in getattr(member, "roles", []))


def preparar_imagem(dados: bytes) -> bytes:
    """Valida e regrava como JPEG (tira metadados e qualquer coisa que não seja imagem).

    Levanta ValueError com a mensagem para o artista.
    """
    if len(dados) > MAX_BYTES:
        raise ValueError("A imagem passa de 8 MB.")
    try:
        img = Image.open(io.BytesIO(dados))
        if img.format not in ("PNG", "JPEG", "WEBP"):
            raise ValueError("Envie PNG, JPG ou WEBP.")
        w, h = img.size
        if w < 800 or h < 300:
            raise ValueError(f"Imagem pequena demais ({w}x{h}). Mínimo: 800x300.")
        if w * h > 40_000_000:
            raise ValueError("Resolução grande demais.")
        img = ImageOps.exif_transpose(img).convert("RGB")
    except ValueError:
        raise
    except Exception:
        raise ValueError("Não consegui ler esse arquivo como imagem.")
    img.thumbnail((1600, 1600))
    saida = io.BytesIO()
    img.save(saida, "JPEG", quality=90)
    return saida.getvalue()


# ─── Banco (cliente Supabase síncrono: no bot, chame com asyncio.to_thread) ───
def enviar(sb, artista_id: str, artista_nome: str, titulo: str, categoria: str, jpeg: bytes,
           limite: int = MAX_PENDENTES) -> dict:
    pendentes = sb.table("artes").select("id").eq("artista_id", artista_id).eq("status", "pendente").execute().data
    if len(pendentes or []) >= limite:
        raise ValueError(f"Você já tem {limite} artes esperando avaliação.")
    caminho = f"{uuid.uuid4().hex}.jpg"
    loja = sb.storage.from_(BUCKET)
    loja.upload(caminho, jpeg, {"content-type": "image/jpeg"})
    try:
        return sb.table("artes").insert({
            "artista_id": artista_id, "artista_nome": artista_nome, "titulo": titulo,
            "categoria": categoria, "caminho": caminho,
            "url": loja.get_public_url(caminho).rstrip("?"),
        }).execute().data[0]
    except Exception:
        loja.remove([caminho])
        raise


def mudar_status(sb, arte_id: int, de: str, para: str, **extra) -> dict | None:
    """Troca só se ainda estiver em `de`: dois avaliadores clicando juntos, um ganha."""
    res = sb.table("artes").update({"status": para, **extra}).eq("id", arte_id).eq("status", de).execute()
    return res.data[0] if res.data else None


def bloqueio(sb, user_id: str) -> str | None:
    """Motivo do bloqueio de perfil, ou None. A trava de verdade é o gatilho no banco."""
    try:
        res = sb.table("perfil_bloqueios").select("motivo").eq("user_id", str(user_id)).execute()
        return res.data[0]["motivo"] if isinstance(res.data, list) and res.data else None
    except Exception as e:
        logger.warning("[artes] não consultei o bloqueio: %s", e)
        return None


def bloquear(sb, user_id: str, motivo: str, por: str) -> None:
    sb.table("perfil_bloqueios").upsert({"user_id": user_id, "motivo": motivo, "por": por}).execute()
    # regravar dispara o gatilho, que limpa imagem, bio, cursor, links e URL personalizada
    sb.table("user_profiles").update({"background_url": None}).eq("user_id", user_id).execute()
    # o que ainda não saiu em pack não pode ser aprovado nem publicado; o arquivo fica guardado
    for status in ("pendente", "aprovada"):
        sb.table("artes").update({"status": "retirada"}).eq("artista_id", user_id).eq("status", status).execute()


def desbloquear(sb, user_id: str) -> bool:
    return bool(sb.table("perfil_bloqueios").delete().eq("user_id", user_id).execute().data)


def apagar_arquivo(sb, caminho: str) -> None:
    try:
        sb.storage.from_(BUCKET).remove([caminho])
    except Exception:
        logger.warning("[artes] não apaguei %s", caminho, exc_info=True)


def publicar(sb, categoria: str, pack: str) -> list[dict]:
    res = sb.table("artes").update({"status": "publicada", "pack": pack}) \
        .eq("categoria", categoria).eq("status", "aprovada").execute()
    return res.data or []


def packs_publicados(sb) -> dict[str, list[dict]]:
    """{pack: [artes]} para a galeria do site. Falha de banco não derruba o editor."""
    try:
        # shortcut: até 300 artes mais novas na galeria; paginar quando passar disso
        rows = sb.table("artes").select("titulo,artista_nome,pack,url") \
            .eq("status", "publicada").order("id", desc=True).limit(300).execute().data or []
    except Exception as e:
        logger.warning("[artes] galeria indisponível: %s", e)
        return {}
    packs: dict[str, list[dict]] = {}
    for r in rows:
        packs.setdefault(r["pack"], []).append(r)
    return packs
