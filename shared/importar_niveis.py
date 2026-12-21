"""Lê níveis de outros bots: ranking público do MEE6 ou arquivo CSV/JSON."""
import asyncio
import csv
import io
import json

import aiohttp

from shared.constants import level_from_exp, xp_acumulado, xp_for_level

NIVEL_MAX = 4_000  # mesmo teto do /xp definir-nivel
_ID = ("user_id", "userid", "id", "user", "uid", "member_id", "discord_id")
_NIVEL = ("level", "lvl", "nivel", "nível")
_XP = ("xp", "exp", "total_xp", "totalxp", "experience")
MEE6_URL = "https://mee6.xyz/api/plugins/levels/leaderboard/{gid}"


class ErroImportacao(Exception):
    """Mensagem pronta para mostrar a quem usou o comando."""


def xp_do_nivel(nivel: int, fracao: float = 0.0) -> int:
    """XP no Poin para o mesmo nível do outro bot, mantendo a fração do caminho até o próximo."""
    nivel = max(0, min(NIVEL_MAX, nivel))
    dentro = min(int(xp_for_level(nivel) * max(0.0, fracao)), xp_for_level(nivel) - 1)
    return xp_acumulado(nivel) + dentro


def _numero(valor) -> int | None:
    try:
        n = float(str(valor).strip())
        return int(n) if 0 <= n < 1e15 else None
    except (ValueError, TypeError):
        return None


def _campo(linha: dict, nomes: tuple[str, ...]):
    return next((linha[n] for n in nomes if linha.get(n) not in (None, "")), None)


def ler_arquivo(conteudo: bytes) -> tuple[dict[str, int], int]:
    """({user_id: xp no Poin}, linhas ignoradas). Aceita CSV com cabeçalho ou JSON."""
    try:
        texto = conteudo.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        raise ErroImportacao("O arquivo precisa estar em UTF-8.") from None
    if texto[:1] in ("[", "{"):
        try:
            dados = json.loads(texto)
        except (ValueError, RecursionError):
            raise ErroImportacao("Este JSON está inválido.") from None
        if isinstance(dados, dict):
            lista = next((v for v in dados.values() if isinstance(v, list)), None)
            # Também aceita {"id": {...}}
            dados = lista if lista is not None else [
                {"user_id": k, **v} for k, v in dados.items() if isinstance(v, dict)
            ]
        linhas = dados
    else:
        cabecalho = texto.split("\n", 1)[0]
        separador = max(",;\t", key=cabecalho.count)
        linhas = list(csv.DictReader(io.StringIO(texto), delimiter=separador))

    niveis, ignoradas = {}, 0
    for bruta in linhas:
        if not isinstance(bruta, dict):
            ignoradas += 1
            continue
        linha = {str(k).strip().lower(): v for k, v in bruta.items()}
        uid = str(_campo(linha, _ID) or "").strip()
        nivel, xp = _numero(_campo(linha, _NIVEL)), _numero(_campo(linha, _XP))
        if not (uid.isascii() and uid.isdigit() and 15 <= len(uid) <= 20) or (nivel is None and xp is None):
            ignoradas += 1
        else:
            niveis[uid] = xp_do_nivel(nivel) if nivel is not None else min(xp, xp_acumulado(NIVEL_MAX))
    if not niveis:
        raise ErroImportacao("Não achei nenhum membro. O arquivo precisa das colunas `user_id` e `level` (ou `xp`).")
    return niveis, ignoradas


async def ler_mee6(guild_id: int) -> dict[str, int]:
    """Ranking público do MEE6. Não é uma API oficial: pode mudar sem aviso."""
    niveis: dict[str, int] = {}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as sessao:
        for pagina in range(50):  # até 50 mil membros
            try:
                async with sessao.get(MEE6_URL.format(gid=guild_id), params={"limit": 1000, "page": pagina}) as r:
                    if r.status in (401, 403):
                        raise ErroImportacao(
                            "O ranking do MEE6 deste servidor é privado. No painel do MEE6, em **Levels**, "
                            "deixe o ranking público e tente de novo.",
                        )
                    if r.status == 404:
                        raise ErroImportacao("O MEE6 não tem ranking deste servidor.")
                    if r.status == 429:
                        raise ErroImportacao("O MEE6 pediu para esperar. Tente de novo em alguns minutos.")
                    if r.status != 200:
                        raise ErroImportacao("O MEE6 não respondeu como esperado. Use a importação por arquivo.")
                    jogadores = (await r.json(content_type=None))["players"]
                for j in jogadores:
                    atual, preciso = (list(j.get("detailed_xp") or []) + [0, 0])[:2]
                    niveis[str(j["id"])] = xp_do_nivel(int(j["level"]), atual / preciso if preciso else 0)
            except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError, TypeError):
                raise ErroImportacao("Não consegui ler o ranking do MEE6 agora. Use a importação por arquivo.") from None
            if len(jogadores) < 1000:
                break
            await asyncio.sleep(1)
    if not niveis:
        raise ErroImportacao("O ranking do MEE6 deste servidor está vazio.")
    return niveis


def planejar(niveis: dict[str, int], atuais: dict[str, dict], gid: str, membros: set[str]) -> list[dict]:
    """Linhas a gravar: só quem está no servidor e só para cima. Não conta para a temporada."""
    linhas = []
    for uid, exp in niveis.items():
        atual = atuais.get(uid) or {}
        antes = int(atual.get("exp") or 0)
        if uid not in membros or exp <= antes or int(atual.get("prestige") or 0):
            continue
        linhas.append({
            "guild_id": gid, "user_id": uid, "exp": exp, "level": level_from_exp(exp),
            "season_base": int(atual.get("season_base") or 0) + exp - antes,
        })
    return linhas
