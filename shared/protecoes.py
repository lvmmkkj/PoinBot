"""Travas contra configuração que estraga o servidor. Usado pelo bot e pelo site."""
from __future__ import annotations

import time
from collections import defaultdict, deque

import regex

# cargo com qualquer uma destas nunca é entregue sozinho pelo bot, nem a pedido de admin
_PERMS_GRAVES = {
    "administrator": "Administrador", "manage_guild": "Gerenciar servidor", "manage_roles": "Gerenciar cargos",
    "manage_channels": "Gerenciar canais", "ban_members": "Banir membros", "kick_members": "Expulsar membros",
    "manage_webhooks": "Gerenciar webhooks", "mention_everyone": "Mencionar @everyone",
}
_PERMS_STAFF = ("administrator", "ban_members", "kick_members", "moderate_members", "manage_messages")
# emojis do dia a dia: como gatilho de denúncia, todo "curtir" viraria relatório
EMOJIS_COMUNS = {"👍", "👎", "❤", "😂", "🔥", "✅", "❌", "😀", "👀", "🎉", "💀", "😭", "🤣", "⭐", "🙏"}
_FRASES_INOCENTES = ("oi", "bom dia pessoal", "123")


def permissoes_graves(cargo) -> list[str]:
    return [nome for p, nome in _PERMS_GRAVES.items() if getattr(getattr(cargo, "permissions", None), p, False) is True]


def e_da_equipe(membro) -> bool:
    return any(getattr(membro.guild_permissions, p, False) is True for p in _PERMS_STAFF)


def canal_publico(canal) -> bool:
    return canal.permissions_for(canal.guild.default_role).view_channel is True


def _pega_tudo(padrao: str) -> bool:
    try:
        r = regex.compile(padrao, regex.IGNORECASE)
        return all(r.search(f, timeout=0.1) for f in _FRASES_INOCENTES)
    except (regex.error, TimeoutError):
        return False  # regex inválida já é recusada em outro lugar


def riscos_automod(cfg: dict, nomes: dict[str, str]) -> tuple[list[str], list[str]]:
    """(erros que nunca salvam, riscos que só salvam com confirmação)."""
    erros, riscos = [], []
    if not cfg.get("enabled"):
        return erros, riscos
    for chave, m in (cfg.get("modules") or {}).items():
        if not m.get("enabled"):
            continue
        nome = nomes.get(chave, chave)
        if chave == "words":
            if curtas := [w for w in m.get("banned") or [] if len(w) < 2]:
                erros.append(f"A palavra proibida “{curtas[0]}” tem 1 letra: quase toda mensagem seria punida.")
            if m.get("regex") and _pega_tudo(m["regex"]):
                erros.append("A regex das palavras proibidas pega mensagens comuns como “oi”: puniria todo mundo.")
        if {"ban", "kick"} & set(m.get("actions") or []):
            riscos.append(f"O filtro {nome} expulsa ou bane já na primeira infração.")
        if chave == "spam" and m.get("threshold", 5) < 3:
            riscos.append("O filtro Spam com menos de 3 mensagens pega conversa normal.")
        if chave in ("emoji", "newlines", "mentions") and m.get("limit", 5) < 2:
            riscos.append(f"O filtro {nome} com limite 1 pega mensagens normais.")
    if cfg.get("escalation_enabled"):
        for r in cfg.get("escalation_rules") or []:
            if r.get("action") in ("ban", "kick") and r.get("warns", 3) < 3:
                riscos.append(f"Escalonamento expulsa ou bane com só {r['warns']} advertência(s).")
    return erros, riscos


class Disjuntor:
    """Freia punições em massa: no máximo `limite` expulsões/banimentos por servidor a cada `janela` s."""

    def __init__(self, limite: int = 5, janela: float = 60.0):
        self.limite, self.janela = limite, janela
        self._usos: defaultdict[int, deque] = defaultdict(deque)

    def permitir(self, guild_id: int) -> bool:
        fila, agora = self._usos[guild_id], time.monotonic()
        while fila and agora - fila[0] > self.janela:
            fila.popleft()
        if len(fila) >= self.limite:
            return False
        fila.append(agora)
        return True
