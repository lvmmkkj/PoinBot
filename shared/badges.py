"""Insígnias criadas pelo dono (/dev insignia). As fixas continuam no código."""
import io
import logging
import re

from PIL import Image

logger = logging.getLogger(__name__)

FIXAS = ("Staff", "Bug", "Beta", "Premium", "Dev", "Apoiador", "Campeão de Evento", "Artista", "Parceiro")
EXTRAS: dict[str, dict] = {}  # nome -> {"desc", "url"}; bot e site rodam no mesmo processo
BUCKET = "artes"
_NOME = re.compile(r"^[\w][\w -]{1,23}$")  # sem vírgula: selected_badges é separado por vírgula


def _caminho(nome: str) -> str:
    return "badges/" + re.sub(r"\W+", "-", nome.lower()) + ".png"


def carregar(sb) -> None:
    try:
        linhas = sb.table("badges_extras").select("nome,descricao,url").execute().data or []
    except Exception as e:  # sem a tabela, só as fixas
        logger.warning("[badges] %s", e)
        return
    EXTRAS.clear()
    EXTRAS.update({r["nome"]: {"desc": r["descricao"], "url": r["url"]} for r in linhas})


def preparar(dados: bytes) -> bytes:
    """Valida e regrava como PNG de até 128 px."""
    if len(dados) > 1024 * 1024:
        raise ValueError("A imagem passa de 1 MB.")
    try:
        img = Image.open(io.BytesIO(dados))
        if img.format not in ("PNG", "JPEG", "WEBP") or img.width * img.height > 4096 * 4096:
            raise ValueError
        img = img.convert("RGBA")
    except Exception:
        raise ValueError("Envie uma imagem PNG, JPG ou WEBP.")
    img.thumbnail((128, 128), Image.Resampling.LANCZOS)
    saida = io.BytesIO()
    img.save(saida, format="PNG")
    return saida.getvalue()


def criar(sb, nome: str, desc: str, dados: bytes) -> str:
    nome, desc = " ".join(nome.split()), desc.strip()[:80]
    if not _NOME.match(nome):
        raise ValueError("Nome de 2 a 24 caracteres: letras, números, espaço ou hífen.")
    carregar(sb)
    if _caminho(nome) in {_caminho(n) for n in (*FIXAS, *EXTRAS)}:
        raise ValueError("Já existe uma insígnia com esse nome.")
    png = preparar(dados)
    loja = sb.storage.from_(BUCKET)
    loja.upload(_caminho(nome), png, {"content-type": "image/png", "upsert": "true"})
    url = loja.get_public_url(_caminho(nome)).rstrip("?")
    sb.table("badges_extras").insert({"nome": nome, "descricao": desc, "url": url}).execute()
    EXTRAS[nome] = {"desc": desc, "url": url}
    return nome


def apagar(sb, nome: str) -> None:
    carregar(sb)
    if nome not in EXTRAS:
        raise ValueError("Só dá para apagar insígnias criadas por este comando.")
    if sb.table("user_badges").select("user_id").eq("badge_name", nome).limit(1).execute().data:
        raise ValueError("Alguém ainda tem essa insígnia. Tire com /dev removerbadge antes.")
    sb.table("badges_extras").delete().eq("nome", nome).execute()
    sb.storage.from_(BUCKET).remove([_caminho(nome)])
    del EXTRAS[nome]
