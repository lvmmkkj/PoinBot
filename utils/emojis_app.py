"""Emojis próprios do aplicativo no lugar dos comuns, trocados na hora do envio.

As artes ficam em uma pasta de PNGs (nome do arquivo = nome do emoji). O que ainda não subiu
sai como emoji comum. Texto escrito por usuários vai intacto com `with texto_original():`.
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
from contextlib import contextmanager
from pathlib import Path

import discord
from discord.http import HTTPClient
from discord.webhook.async_ import AsyncWebhookAdapter

logger = logging.getLogger("bot.emojis")

_original = contextvars.ContextVar("texto_original", default=False)
_ativos: dict[str, tuple[str, str]] = {}  # nome da arte -> (nome no Discord, id)
_mapa: dict[str, str] = {}
_app_id: int | None = None

COMUNS = {
    # retorno e avisos
    "✅": "msg_sucesso", "✔": "msg_sucesso", "❌": "msg_erro", "✖": "msg_erro", "🚫": "msg_erro",
    "⚠": "msg_aviso", "ℹ": "msg_info", "⏳": "msg_carregando", "⌛": "msg_carregando",
    "⏰": "msg_recarga", "⏱": "msg_recarga", "🎁": "msg_presente", "📢": "msg_novidade",
    "📣": "msg_novidade", "👋": "msg_boas_vindas", "🆘": "msg_suporte", "💬": "conq_conversa", "🗨": "conq_falante",
    # medalhas, conquistas e perfil
    "🥇": "medalha_ouro", "🥈": "medalha_prata", "🥉": "medalha_bronze", "🏆": "trofeu_ouro", "👑": "coroa",
    "⭐": "estrela_ouro", "🌟": "conq_prestigio", "✨": "estrela_ouro", "☆": "estrela_vazia",
    "🌱": "conq_inicio", "🌿": "conq_crescimento", "🌳": "conq_veterano", "🏔": "conq_lenda",
    "🌠": "conq_ascendido", "🌌": "conq_ascendido", "♾": "conq_maximo", "🎧": "conq_voz", "🎙": "conq_voz_alta",
    "🔥": "conq_sequencia", "☄": "conq_sequencia_longa", "🌋": "conq_sequencia_maxima", "🏁": "conq_temporada",
    "🎮": "conq_jogador", "🕹": "conq_mestre_jogos", "🧠": "conq_quiz", "🪙": "conq_moedas", "💰": "conq_rico",
    "💎": "conq_gemas", "💪": "conq_ataque", "🛡": "conq_defesa", "⚔": "conq_batalha", "💀": "conq_chefe",
    "🧭": "conq_explorador", "💼": "conq_trabalho", "❤": "badge_apoiador", "🍀": "sorte",
    "🏅": "medalha_participou", "🎖": "fita_campeao", "⬆": "subiu", "⬇": "desceu",
    # interface
    "🔗": "y_link", "🔍": "y_lupa", "🔎": "y_lupa", "📁": "y_pasta", "📂": "y_pasta", "🗂": "y_pasta",
    "📋": "y_prancheta", "📌": "y_fixado", "📍": "y_fixado", "💡": "y_ideia", "🎛": "y_controles",
    "🎚": "y_controles", "🛠": "y_ferramentas", "🐛": "y_bug", "🚀": "y_foguete", "🖼": "y_imagem", "➖": "y_menos",
    "🔓": "y_destrancado", "🔄": "y_atualizar", "⚡": "y_raio", "🧹": "y_limpar", "💾": "y_salvar", "🎨": "y_arte",
    "🖌": "y_arte", "🔨": "y_banido", "🔇": "y_silenciado", "🚪": "y_porta", "👢": "y_porta", "📤": "y_saiu",
    "📥": "y_entrou", "🔀": "y_trocar", "🔁": "y_repetir", "📅": "y_calendario", "🎯": "y_alvo", "🚨": "y_sirene",
    "⚖": "y_balanca", "📎": "y_anexo", "🏷": "y_etiqueta", "💳": "y_cartao", "🛒": "y_carrinho", "🆔": "y_id",
    "🎫": "y_ticket", "🎟": "y_ticket", "🟢": "y_online", "🟡": "y_instavel", "🔴": "y_offline", "⚪": "y_neutro",
    "🛑": "y_parar", "⏹": "y_parar", "🔕": "y_sino_mudo", "📰": "y_jornal", "🆕": "y_novo", "😀": "y_emoji",
    "👀": "y_previa", "❓": "y_ajuda", "📄": "y_documento", "📡": "y_antena", "🩺": "y_saude", "🪤": "y_armadilha",
    "🧱": "y_blocos", "🏗": "y_blocos", "✉": "y_carta", "📏": "y_regras", "💤": "y_dormindo", "😴": "y_dormindo",
    "🤝": "y_acordo", "⚙": "y_dev", "🔧": "y_dev", "📖": "y_docs", "📚": "y_docs", "📜": "y_docs", "➕": "y_helper",
    "🔔": "y_novidades", "🌐": "y_site", "💻": "y_yngs_dev", "🗑": "y_lixeira", "🔒": "y_cadeado", "🔐": "y_cadeado",
    "✏": "y_editar", "📝": "y_editar", "✍": "y_editar", "👤": "y_usuario", "👥": "y_usuario", "📊": "y_grafico",
    "📈": "y_grafico", "🧩": "y_modulo", "🎉": "y_festa", "🎊": "y_festa", "⛏": "y_picareta", "🎣": "y_pesca",
    "🧪": "y_pocao", "📦": "y_caixa", "🎭": "y_cargo", "🤖": "y_bot", "🔊": "y_som", "🎲": "rs_guerreiro",
    # Poin
    "🦦": "poin_feliz", "🤔": "poin_desconfiado", "😕": "poin_confuso", "🥲": "poin_triste", "😎": "poin_convencido",
    "🙂": "poin_feliz", "🫥": "poin_neutro", "😬": "poin_bravo", "🦫": "represa_andar", "🪵": "represa_tora",
    "🌊": "represa_agua", "🗿": "med_sigma", "😏": "med_rizz", "🐂": "med_gado", "🦥": "med_preguica",
    "🤗": "acao_abracar", "🥰": "acao_cafune", "🙌": "acao_highfive", "👉": "acao_cutucar", "💃": "acao_dancar",
    "☕": "acao_cafe", "🪢": "jogo_forca",
    "🔢": "conq_quiz", "🎶": "acao_dancar", "🖐": "acao_highfive", "🧊": "poin_triste", "🐾": "poin_feliz",
    # sentidos próximos
    "💗": "badge_apoiador", "💞": "badge_apoiador", "💘": "badge_apoiador", "💕": "badge_apoiador", "💖": "badge_apoiador",
    "💛": "badge_apoiador", "💸": "conq_generoso", "↩": "conq_falante", "🎒": "y_caixa", "♻": "y_atualizar",
    "🐌": "msg_recarga", "🎱": "msg_nao_encontrado", "🏳": "conq_temporada", "👮": "badge_mod", "🪪": "y_id", "🏠": "y_porta",
    "🏛": "y_balanca", "🪟": "y_previa", "🗳": "estrela_ouro", "📻": "conq_voz_alta", "🛋": "conq_voz", "🏰": "y_site",
    "🌎": "y_site", "🌍": "y_site", "🔜": "y_calendario", "🖥": "y_yngs_dev", "🕳": "msg_vazio", "🔘": "y_controles",
    "💣": "y_lixeira", "🧙": "rs_guerreiro", "☠": "conq_chefe",
}
# emojis personalizados antigos que ganharam arte nova
ANTIGOS = {
    "positive": "msg_sucesso", "y_acesso_total": "msg_sucesso", "negative": "msg_erro", "y_ban_x": "msg_erro",
    "warning": "msg_aviso", "y_aviso": "msg_aviso", "y_tempo": "msg_carregando", "y_mod": "conq_defesa",
    "y_novidades": "msg_novidade", "y_owner": "coroa", "y_parceiro": "estrela_ouro", "y_apoiador": "badge_apoiador",
    "y_poin": "poin_feliz", "y_suporte": "conq_conversa", "y_yin_client": "conq_jogador", "y_presente": "msg_presente",
    "y_trofeu": "trofeu_ouro", "y_fogo": "conq_sequencia", "y_moeda": "conq_moedas", "y_gema": "conq_gemas",
    "y_espadas": "conq_batalha", "y_red_study": "rs_guerreiro", "staff": "badge_mod", "bug_hunter": "badge_bug",
    "beta_user": "badge_beta", "premium": "badge_premium", "badge_dev": "badge_dev",
}

_CUSTOM = r"<a?:(?P<nome>\w+):\d+>"
_CODIGO = re.compile(r"(```.*?```|`[^`\n]*`)", re.S)  # dentro de código o emoji viraria texto cru
_alvo = _inicio = _fim = re.compile(r"(?!)")


@contextmanager
def texto_original():
    """O que for enviado aqui dentro é de usuário: nenhum emoji é trocado."""
    marca = _original.set(True)
    try:
        yield
    finally:
        _original.reset(marca)


def ativar(emojis: dict[str, str], app_id: int | None, extras: dict[str, str] | None = None) -> None:
    """`emojis`: nome da arte -> "<:nome:id>". Pode ser chamada de novo a cada emoji que sobe."""
    global _app_id, _alvo, _inicio, _fim
    _app_id = app_id
    _ativos.clear()
    for nome, texto in emojis.items():
        if m := re.fullmatch(r"<a?:(\w+):(\d+)>", texto):
            _ativos[nome] = (m[1], m[2])
    _mapa.clear()
    _mapa.update({u: n for u, n in {**COMUNS, **(extras or {})}.items() if n in _ativos})
    uni = "|".join(map(re.escape, sorted(_mapa, key=len, reverse=True))) or "(?!)"
    # não quebra sequências (👨‍💻), tons de pele nem emoji pedido em texto (︎)
    uni = f"(?<!\u200d)(?P<uni>{uni})\ufe0f?(?![\u200d\ufe0e\U0001F3FB-\U0001F3FF])"
    _alvo = re.compile(f"{_CUSTOM}|{uni}")
    _inicio, _fim = re.compile(rf"\s*{uni}\s*"), re.compile(rf"\s*{uni}\s*$")
    _instalar_gancho()


def _novo(m: re.Match) -> str:
    nome = m["nome"]
    alvo = ANTIGOS.get(re.sub(r"_v\d+$", "", nome)) if nome else _mapa[m["uni"]]
    achado = _ativos.get(alvo or "")
    return f"<:{achado[0]}:{achado[1]}>" if achado else m[0]


def trocar(texto, limite: int = 4096, folga: int | None = None):
    """Troca enquanto couber em `limite` (cada emoji próprio gasta uns 30 caracteres)."""
    if not isinstance(texto, str) or not texto:
        return texto
    sobra = limite - len(texto) if folga is None else min(folga, limite - len(texto))

    def um(m):
        nonlocal sobra
        novo = _novo(m)
        custo = len(novo) - len(m[0])
        if custo > sobra:
            return m[0]
        sobra -= custo
        return novo

    partes = _CODIGO.split(texto)
    partes[::2] = [_alvo.sub(um, p) for p in partes[::2]]
    return "".join(partes)


def _emoji(e):
    if not isinstance(e, dict):
        return e
    nome = e.get("name") or ""
    if e.get("id"):
        alvo = ANTIGOS.get(re.sub(r"_v\d+$", "", nome))
    else:
        alvo = _mapa.get(nome.rstrip("\ufe0f"))
    achado = _ativos.get(alvo or "")
    return {"name": achado[0], "id": achado[1], "animated": False} if achado else e


def _rotulo(d: dict) -> dict:
    """Botão e opção não aceitam emoji próprio no texto: vai para o campo de emoji."""
    d = {**d}
    if d.get("emoji"):
        d["emoji"] = _emoji(d["emoji"])
    rotulo = d.get("label")
    if isinstance(rotulo, str) and (m := _inicio.match(rotulo) or _fim.search(rotulo)):
        resto = (rotulo[:m.start()] + rotulo[m.end():]).strip()
        if resto:
            d["label"] = resto
            d["emoji"] = d.get("emoji") or _emoji({"name": m["uni"]})
    return d


def _embed(e: dict, folga: list) -> dict:
    e = {**e}

    def por(dono, chave, limite):
        antes = dono.get(chave)
        if isinstance(antes, str):
            dono[chave] = trocar(antes, limite, folga[0])
            folga[0] -= len(dono[chave]) - len(antes)

    por(e, "title", 256)
    por(e, "description", 4096)
    if e.get("fields"):
        e["fields"] = [{**f} for f in e["fields"]]
        for f in e["fields"]:
            por(f, "name", 256)
            por(f, "value", 1024)
    return e


def _tamanho_embed(e: dict) -> int:
    return sum(len(e.get(c) or "") for c in ("title", "description")) + len((e.get("footer") or {}).get("text") or "") \
        + len((e.get("author") or {}).get("name") or "") \
        + sum(len(f.get("name") or "") + len(f.get("value") or "") for f in e.get("fields") or [])


def _textos(c) -> int:
    if isinstance(c, list):
        return sum(map(_textos, c))
    if not isinstance(c, dict):
        return 0
    return (len(c.get("content") or "") if c.get("type") == 10 else 0) + _textos(c.get("components"))


def _componente(c, folga: list):
    if isinstance(c, list):
        return [_componente(x, folga) for x in c]
    if not isinstance(c, dict):
        return c
    c, tipo = {**c}, c.get("type")
    if tipo == 10:
        antes = c.get("content") or ""
        c["content"] = trocar(antes, 4000, folga[0])
        folga[0] -= len(c["content"]) - len(antes)
    elif tipo == 2:
        c = _rotulo(c)
    elif tipo == 3 and c.get("options"):
        c["options"] = [_rotulo(o) for o in c["options"]]
    if tipo in (3, 5, 6, 7, 8) and isinstance(c.get("placeholder"), str):
        c["placeholder"] = _inicio.sub("", c["placeholder"], count=1) or c["placeholder"]
    if c.get("components"):
        c["components"] = _componente(c["components"], folga)
    if c.get("accessory"):
        c["accessory"] = _componente(c["accessory"], folga)
    return c


def converter(p):
    """Corpo de mensagem do Discord com os emojis próprios (devolve cópia)."""
    if not isinstance(p, dict) or _original.get() or not _ativos:
        return p
    p = {**p}
    if "type" in p and isinstance(p.get("data"), dict):  # resposta de interação
        if p["type"] in (4, 7):
            p["data"] = converter(p["data"])
        elif p["type"] == 9:
            t = p["data"].get("title") or ""
            p["data"] = {**p["data"], "title": _inicio.sub("", t, count=1) or t}
        return p
    if isinstance(p.get("message"), dict):  # postagem de fórum
        p["message"] = converter(p["message"])
        return p
    if p.get("content"):
        p["content"] = trocar(p["content"], 2000)
    if p.get("embeds"):
        folga = [6000 - sum(map(_tamanho_embed, p["embeds"]))]
        p["embeds"] = [_embed(e, folga) for e in p["embeds"]]
    if p.get("components"):
        p["components"] = _componente(p["components"], [4000 - _textos(p["components"])])
    return p


def _converter_form(partes):
    novas = []
    for x in partes:
        if x.get("name") == "payload_json":
            x = {**x, "value": json.dumps(converter(json.loads(x["value"])), ensure_ascii=False)}
        novas.append(x)
    return novas


def _instalar_gancho():
    if getattr(HTTPClient, "_emojis_app", False):
        return
    HTTPClient._emojis_app = True
    normal, por_webhook = HTTPClient.request, AsyncWebhookAdapter.request

    def request(self, route, *, form=None, **kw):
        if route.method in ("POST", "PATCH") and re.search(r"/(messages(/\{\w+\})?|threads)$", route.path):
            try:
                if kw.get("json") is not None:
                    kw["json"] = converter(kw["json"])
                if form:
                    form = _converter_form(form)
            except Exception:  # emoji nunca pode impedir uma mensagem
                logger.exception("Troca de emojis falhou; enviando como estava")
        return normal(self, route, form=form, **kw)

    def request_webhook(self, route, session, *, payload=None, multipart=None, **kw):
        # webhook comum não enxerga os emojis do aplicativo
        do_app = "/interactions/" in route.path or str(getattr(route, "webhook_id", "")) == str(_app_id)
        if do_app and route.method in ("POST", "PATCH"):
            try:
                payload = converter(payload) if payload else payload
                multipart = _converter_form(multipart) if multipart else multipart
            except Exception:
                logger.exception("Troca de emojis falhou; enviando como estava")
        return por_webhook(self, route, session, payload=payload, multipart=multipart, **kw)

    HTTPClient.request, AsyncWebhookAdapter.request = request, request_webhook


async def instalar(bot, pasta: Path, extras: dict[str, str] | None = None) -> None:
    """Usa os emojis que o aplicativo já tem e envia os que faltam, em segundo plano."""
    try:
        atuais = {e.name: str(e) for e in await bot.fetch_application_emojis()}
        ativar(atuais, bot.application_id, extras)
        faltam = [p for p in sorted(pasta.glob("*.png")) if p.stem not in atuais]
        for i, p in enumerate(faltam, 1):
            try:
                atuais[p.stem] = str(await bot.create_application_emoji(name=p.stem, image=p.read_bytes()))
            except discord.HTTPException as e:
                logger.warning("Emoji %s não enviado: %s", p.stem, e)
            if i % 25 == 0 or i == len(faltam):
                ativar(atuais, bot.application_id, extras)
        logger.info("%d emojis do aplicativo prontos (%d enviados agora)", len(atuais), len(faltam))
    except discord.HTTPException as e:
        logger.warning("Emojis do aplicativo indisponíveis: %s", e)
