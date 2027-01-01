# shared/mensagens.py
"""Mensagens de punição editáveis e canal armadilha.

Formato no banco (guild_settings):
  mensagens = {"resposta": "publica"|"efemera"|"apagar", "segundos": 10,
               "acoes": {"BAN": {"dm_on": bool, "dm_titulo", "dm_texto", "titulo", "texto"}}}
  armadilha = {"on": bool, "canal": id, "acao": ..., "titulo", "aviso", "dm_texto"}
"""
from __future__ import annotations

import re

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


def preencher(modelo: str, valores: dict, limite: int = 2000) -> str:
    """Troca só as variáveis conhecidas; chaves soltas no texto ficam como estão."""
    for nome in VARIAVEIS:
        modelo = modelo.replace("{" + nome + "}", str(valores.get(nome) or "—"))
    return modelo[:limite]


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
    # uma passada só: um valor com "{premio}" dentro não vira outra variável
    return re.sub(r"\{(\w+)\}", lambda m: str(valores[m[1]]) if m[1] in valores else m[0], modelo)[:2000]


async def carregar(db, guild_id, chave: str = "mensagens") -> dict:
    """Falha do banco vira o padrão: uma punição nunca deixa de acontecer por causa disso."""
    try:
        return (await db.get_guild_settings(str(guild_id))).get(chave) or {}
    except Exception:
        return {}
