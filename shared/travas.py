"""Lógica central das travas de comandos (canal + cargo).

Usado pelo bot (cogs/config/command_block.py) e pelo painel web (bot/web.py),
para que os dois sigam exatamente as mesmas regras.

Formato no banco (guild_settings):
  blocked_commands      {canal_id: [cmds]}                 canal em blacklist
  whitelisted_channels  {canal_id: [cmds]}                 canal em whitelist
  role_command_rules    {cargo_id: {"mode": "blacklist"|"whitelist", "commands": [cmds]}}
  cmd_block_ignore_admins  bool (admins/PoinMod ignoram travas)

Ordem de decisão:
  1. Comandos reservados (/travas, /ajuda) sempre passam.
  2. Admin/PoinMod passam se o bypass estiver ligado.
  3. Cargo em whitelist que LISTA o comando → liberado (passa por cima das travas de canal).
  4. Cargo que bloqueia o comando (blacklist com ele/`*`, ou whitelist sem ele) → bloqueado.
  5. Travas do canal (blacklist/whitelist).
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

CMD_GROUP_NAME = "travas"
RESERVED_COMMANDS = frozenset({CMD_GROUP_NAME, f"config {CMD_GROUP_NAME}", "ajuda", "help"})
MODOS = ("blacklist", "whitelist")
MAX_CMDS = 100

# Nomes antigos dos comandos (antes da reorganização de 12/2026). Travas salvas
# com o nome antigo continuam valendo para o comando novo.
NOMES_ANTIGOS: Dict[str, tuple] = {
    "niveis xp": ("setxp", "niveis cooldown", "setcooldown"),
    "niveis anuncio": ("niveis canal", "setcanal", "niveis mensagem", "setmensagem", "niveis visual", "setanuncio"),
    "niveis multiplicador": ("setmult",), "niveis voz": ("setvoz",),
    "painel": ("config ver", "verconfig", "config resetar", "resetconfig"),
    "boost cargo": ("boost remover-cargo",), "boost canal": ("boost remover-canal",),
    "perfil editar": ("perfil badge", "perfil bio", "perfil moldura", "perfil cor", "perfil fonte",
                      "perfil opacidade", "perfil plano-de-fundo", "perfil resetar", "perfil site"),
    "sorteio gerenciar": ("sorteio encerrar", "sorteio refazer"),
    "canal": ("bloquear-canal", "desbloquear-canal", "modolento"),
    "autorole": ("autorole definir", "autorole remover", "autorole ver"),
    "sorte": ("sorte bola8", "sorte dado", "sorte moeda", "sorte escolher"),
    "ranking": ("lideres",), "historico-staff": ("modlogs",),
    "info usuario": ("info user",), "info servidor": ("info server",),
    "xp definir-nivel": ("xp dar",), "xp adicionar": ("xp modificar",), "xp remover": ("xp modificar",),
}

# nome antigo -> nome atual. bot/organizar.py move os comandos conforme esta tabela.
RENOMEADOS: Dict[str, str] = {
    **{f"niveis {c}": f"config {c}" for c in ("xp", "anuncio", "multiplicador", "voz")},
    **{f"boost {c}": f"config boost {c}" for c in ("cargo", "canal")},
    **{c: f"config {c}" for c in ("autorole", "logs", "listanegra", "travas", "tribunal")},
    "testar-entrada": "dev testar-entrada",
    **{f"{g} {c}": c for g, cs in (("perfil", ("rank",)), ("info", ("avatar", "emoji", "votar")),
                                   ("jogo", ("quiz", "forca", "adivinhar"))) for c in cs},
    "info bot": "botinfo", "info usuario": "usuario", "info servidor": "servidor",
    "dev setarpremium": "dev premium dar", "dev removerpremium": "dev premium remover",
    "dev darbadge": "dev badge dar", "dev removerbadge": "dev badge remover",
    "dev feature-ocultar": "dev feature ocultar", "dev feature-mostrar": "dev feature mostrar",
}
for _antigo, _novo in RENOMEADOS.items():
    _partes = _antigo.split()
    # o nome e o grupo antigos (ex.: "niveis xp" e "niveis") continuam travando o comando novo
    NOMES_ANTIGOS[_novo] = (
        *(" ".join(_partes[:i]) for i in range(len(_partes), 0, -1)),
        *NOMES_ANTIGOS.pop(_antigo, ()),
    )

# os -massa eram um comando só (massa, depois lote e moderar): trava antiga segue valendo
NOMES_ANTIGOS.update({
    novo: ("massa", "lote", "moderar", antigo, f"massa {sub}")
    for novo, antigo, sub in (("banir-massa", "massban", "banir"), ("expulsar-massa", "masskick", "expulsar"),
                              ("silenciar-massa", "massmute", "silenciar"), ("cargo-massa", "massrole", "cargo"))
})

# já foram "/perfil x"
NOMES_ANTIGOS.update({c: (f"perfil {c}", "perfil") for c in ("conquistas", "inventario")})

# já foram "/diversao x": travas salvas com o nome antigo continuam valendo
NOMES_ANTIGOS.update({c: (f"diversao {c}",) for c in ("aura", "mog", "medidor", "ship", "f", "interagir", "sorte")})

# "diversao" numa trava vale para todos os comandos de diversão de uma vez
COMANDOS_DIVERSAO = frozenset({"aura", "mog", "medidor", "ship", "f", "interagir", "sorte", "jogo",
                              "quiz", "forca", "adivinhar"})


def nomes_do_comando(qualified: str, root: str) -> set:
    nomes = {qualified, root, *NOMES_ANTIGOS.get(qualified, ())}
    # "grupo sub" também casa com "grupo" e com o caminho intermediário
    partes = qualified.split()
    for i in range(1, len(partes)):
        nomes.add(" ".join(partes[:i]))
    if root in COMANDOS_DIVERSAO:
        nomes.add("diversao")
    return nomes


def normalizar_cmds(valores: Iterable[str], *, permitir_asterisco: bool = True) -> Tuple[List[str], List[str]]:
    """Limpa uma lista de comandos. Retorna (válidos, inválidos)."""
    ok, ruins = [], []
    for v in valores:
        c = " ".join(str(v or "").strip().lower().lstrip("/").split())
        if not c:
            continue
        if c == "*" and not permitir_asterisco:
            ruins.append("*")
            continue
        if c.split()[0] in RESERVED_COMMANDS or c in RESERVED_COMMANDS:
            ruins.append(c)
            continue
        if c not in ok:
            ok.append(c)
    return sorted(ok)[:MAX_CMDS], ruins


def regras_cargos(settings: dict) -> Dict[str, dict]:
    """Lê role_command_rules tolerando formatos quebrados."""
    bruto = settings.get("role_command_rules") or {}
    out: Dict[str, dict] = {}
    if not isinstance(bruto, dict):
        return out
    for rid, regra in bruto.items():
        if not isinstance(regra, dict):
            continue
        modo = regra.get("mode") if regra.get("mode") in MODOS else "blacklist"
        cmds = [str(c) for c in (regra.get("commands") or []) if c]
        out[str(rid)] = {"mode": modo, "commands": cmds}
    return out


def poinmod_role_id(settings: dict) -> Optional[str]:
    v = settings.get("poinmod_role_id")
    return str(v) if v not in (None, "", 0, "0") else None


# "comandos só nestes canais": guardado em blocked_commands["*"] (lista de IDs), sem coluna nova no banco
SOMENTE = "*"


def canais_somente(settings) -> list:
    return [str(c) for c in ((settings or {}).get("blocked_commands") or {}).get(SOMENTE) or []]


def payload_somente(settings, ids) -> dict:
    blocked = dict((settings or {}).get("blocked_commands") or {})
    blocked.pop(SOMENTE, None)
    if ids:
        blocked[SOMENTE] = [str(i) for i in ids]
    return {"blocked_commands": blocked}


def avaliar(
    settings: dict, *, qualified: str, root: str, channel_ids: Iterable[str],
    role_ids: Iterable[str], is_staff: bool,
) -> Optional[dict]:
    """Retorna None se o comando pode rodar, ou um dict {motivo, ...} se não.

    channel_ids: canal atual + canal pai (threads herdam as travas do canal).
    is_staff: admin ou PoinMod.
    """
    if root in RESERVED_COMMANDS or qualified in RESERVED_COMMANDS:
        return None
    if is_staff and settings.get("cmd_block_ignore_admins", True) is not False:
        return None

    nomes = nomes_do_comando(qualified, root)
    regras = regras_cargos(settings)
    meus = [regras[r] for r in map(str, role_ids) if r in regras]

    # 3) liberação explícita por cargo vence tudo
    if any(r["mode"] == "whitelist" and nomes & set(r["commands"]) for r in meus):
        return None

    # 4) bloqueio por cargo
    for r in meus:
        cmds = set(r["commands"])
        if r["mode"] == "blacklist" and ("*" in cmds or nomes & cmds):
            return {"motivo": "cargo", "tudo": "*" in cmds, "comando": qualified}
        if r["mode"] == "whitelist":
            return {"motivo": "cargo_whitelist", "comando": qualified}

    # 5) canal
    somente = canais_somente(settings)
    if somente and not {str(c) for c in channel_ids} & set(somente):
        return {"motivo": "fora_do_canal", "comando": qualified, "canais": somente}
    wl = settings.get("whitelisted_channels") or {}
    bl = settings.get("blocked_commands") or {}
    for cid in channel_ids:
        cid = str(cid)
        if cid in wl:
            if nomes & set(wl.get(cid) or []):
                return None
            return {"motivo": "canal_whitelist", "comando": qualified}
        lista = bl.get(cid)
        if lista:
            if "*" in lista:
                return {"motivo": "canal", "tudo": True, "comando": qualified}
            if nomes & set(lista):
                return {"motivo": "canal", "tudo": False, "comando": qualified}
            return None
    return None


# Linha de guild_settings que vale para todos os servidores (/dev desligar).
GLOBAL = "0"


async def desligados(db, guild_id) -> set:
    """O que o dono do bot desligou, neste servidor ou em todos."""
    fora: set = set()
    for gid in (GLOBAL, str(guild_id)):
        try:
            fora.update((await db.get_guild_settings(gid)).get("dev_off") or [])
        except Exception:  # banco fora do ar não trava o bot inteiro
            pass
    return fora
