# shared/mensagens.py
"""Mensagens de punição editáveis e canal armadilha.

Formato no banco (guild_settings):
  mensagens = {"resposta": "publica"|"efemera"|"apagar", "segundos": 10,
               "acoes": {"BAN": {"dm_on": bool, "dm_titulo", "dm_texto", "titulo", "texto"}}}
  armadilha = {"on": bool, "canal": id, "acao": ..., "titulo", "aviso", "dm_texto"}
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

_BRASILIA = timezone(timedelta(hours=-3))  # sem horário de verão; o Windows não traz tzdata

ACOES = {
    "WARN": "Advertência",
    "TIMEOUT": "Castigo",
    "KICK": "Expulsão",
    "BAN": "Banimento",
    "UNTIMEOUT": "Fim do castigo",
    "UNBAN": "Desbanimento",
}
SEM_DM = ("UNTIMEOUT", "UNBAN")
MODOS = {"publica": "Pública", "efemera": "Só para quem usou o comando", "apagar": "Apagar depois de um tempo"}
VARIAVEIS = ("usuario", "usuario_nome", "moderador", "motivo", "servidor", "duracao", "caso")
ACOES_ARMADILHA = {
    "softban": "Expulsar e apagar as mensagens (recomendado)",
    "ban": "Banir",
    "kick": "Expulsar",
    "timeout": "Castigo de 7 dias",
}
AVISO_PADRAO = (
    "**Não escreva neste canal.**\nEle existe para pegar contas invadidas e bots de spam: "
    "quem mandar mensagem aqui é punido automaticamente."
)


# valem em qualquer mensagem editável: variável -> o que vira
COMUNS = {
    "mention": "marca a pessoa", "display_name": "apelido", "username": "nome de usuário", "id": "ID da pessoa",
    "avatar": "link do avatar", "criado_em": "criação da conta", "entrou_em": "entrada no servidor",
    "server": "nome do servidor", "servidor_id": "ID do servidor", "membros": "total de membros", "data": "data de hoje",
}


def _dia(quando) -> str:
    return quando.strftime("%d/%m/%Y") if isinstance(quando, datetime) else "—"


def comuns(membro=None, guild=None) -> dict[str, str]:
    """Valores das variáveis comuns, com os apelidos em português. Sem membro, só as do servidor."""
    v = {"data": _dia(datetime.now(_BRASILIA))}
    # getattr: User (fora do servidor) e objetos parciais não têm todos os campos
    if guild is not None:
        v["server"] = v["servidor"] = getattr(guild, "name", "—")
        v["servidor_id"] = str(getattr(guild, "id", "—"))
        v["membros"] = str(getattr(guild, "member_count", 0) or 0)
    if membro is not None:
        v["mention"] = v["user"] = v["usuario"] = getattr(membro, "mention", "—")
        v["username"] = v["name"] = v["usuario_nome"] = getattr(membro, "name", "—")
        v["display_name"] = v["nome"] = getattr(membro, "display_name", v["username"])
        v["id"] = v["usuario_id"] = str(getattr(membro, "id", "—"))
        v["avatar"] = getattr(getattr(membro, "display_avatar", None), "url", "")
        v["criado_em"] = _dia(getattr(membro, "created_at", None))
        v["entrou_em"] = _dia(getattr(membro, "joined_at", None))
    return v


def _trocar(modelo: str, valores: dict) -> str:
    # uma passada só: um valor com "{premio}" dentro não vira outra variável
    return re.sub(r"\{(\w+)\}", lambda m: str(valores[m[1]]) if m[1] in valores else m[0], modelo)


def preencher(modelo: str, valores: dict, limite: int = 2000) -> str:
    """Troca só as variáveis conhecidas; chaves soltas no texto ficam como estão."""
    faltando = {nome: "—" for nome in VARIAVEIS}
    return _trocar(modelo, faltando | {k: v for k, v in valores.items() if v})[:limite]


def da_acao(cfg: dict | None, acao: str) -> dict:
    return ((cfg or {}).get("acoes") or {}).get(acao) or {}


def resposta(cfg: dict | None) -> tuple[str, int]:
    """(modo, segundos) da mensagem que aparece no canal depois do comando."""
    cfg = cfg or {}
    modo = cfg.get("resposta") if cfg.get("resposta") in MODOS else "publica"
    try:
        segundos = int(cfg.get("segundos") or 10)
    except (TypeError, ValueError):
        segundos = 10
    return modo, max(3, min(300, segundos))

# outras mensagens editáveis (guild_settings.mensagens["textos"]): chave -> (nome, exemplo, variáveis)
TEXTOS = {
    "sorteio": ("Ganhador do sorteio", "Parabéns {ganhadores}! Prêmio: **{premio}**.", ("ganhadores", "premio", "servidor")),
    "automod": ("Aviso do AutoMod no canal", "{usuario}, sua mensagem quebrou uma regra. Motivo: {motivo}", ("usuario", "motivo", "servidor")),
    "conquista": ("Conquista desbloqueada", "{usuario} desbloqueou {conquista}!", ("usuario", "conquista", "servidor")),
    "missao": ("Missão concluída", "{usuario} concluiu: {missao} (+{moedas} moedas, +{xp} XP)", ("usuario", "missao", "moedas", "xp", "servidor")),
    "loja": ("Compra na loja", "{usuario} comprou **{item}** por {preco}.", ("usuario", "item", "preco", "servidor")),
    "represa_cheia": ("Represa subiu de andar", "Juntaram {total} de {meta} XP: andar {andar}! {pessoas} pessoas ganharam {moedas} moedas.", ("total", "meta", "andar", "pessoas", "moedas", "servidor")),
    "represa_vazia": ("Represa não encheu", "Juntaram {total} de {meta} XP. A represa voltou ao andar {andar}.", ("total", "meta", "andar", "servidor")),
}


async def texto(db, guild_id, chave: str, **valores) -> str | None:
    """Texto que o servidor escreveu para essa mensagem, já preenchido. None = usar o padrão."""
    modelo = ((await carregar(db, guild_id)).get("textos") or {}).get(chave)
    if not modelo:
        return None
    return _trocar(modelo, valores)[:2000]


async def carregar(db, guild_id, chave: str = "mensagens") -> dict:
    """Falha do banco vira o padrão: uma punição nunca deixa de acontecer por causa disso."""
    try:
        return (await db.get_guild_settings(str(guild_id))).get(chave) or {}
    except Exception:
        return {}
