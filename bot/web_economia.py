"""Painel e páginas públicas da economia.

Importado no fim de bot/web.py (usa o mesmo blueprint e os helpers de lá).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import quote

from flask import abort, flash, redirect, render_template, request, session

from bot.web import (
    _check_csrf, _dashboard_ctx, _get_bot, _run_async, web_bp,
    _resolver_usuarios_ranking, _AVATAR_PADRAO,
)
from shared.economy_service import EconomyService, FRASES_TRABALHO, MULT_MAX
from shared.emoji import emoji_valido
from shared.supabase_client import buscar_tudo
from shared.shop_service import CAMPOS_PREMIUM, LIMITE_ITENS, fmt_duracao, ler_data, preco_atual, promocao_ativa
from utils.checks import validar_cargo_automatico

logger = logging.getLogger(__name__)

# Horário de Brasília (sem horário de verão desde 2019)
BRT = timezone(timedelta(hours=-3))

POR_PAGINA = 50
MAX_FRASES = 20
MAX_MULTIPLICADORES = 10

TIPOS = {
    "daily": "Daily",
    "daily_streak_bonus": "Bônus de sequência",
    "work": "Trabalho",
    "level_up": "Subiu de nível",
    "voice": "Tempo em call",
    "mission": "Missão diária",
    "dam": "Represa da Lontra",
    "pay_out": "Pagamento enviado",
    "pay_in": "Pagamento recebido",
    "pay_refund": "Estorno",
    "bank_in": "Depósito no banco",
    "bank_out": "Saque do banco",
    "rob_win": "Roubo",
    "rob_loss": "Foi roubado(a)",
    "rob_fine": "Multa por roubo",
    "rob_comp": "Indenização por roubo",
    "shop_refund": "Compra cancelada",
    "shop_buy": "Compra na loja",
    "shop_sell": "Venda para a loja",
    "item_use": "Item usado",
    "admin": "Ajuste da staff",
    "admin_add": "Ajuste da staff",
    "admin_remove": "Ajuste da staff",
    "admin_reset": "Economia zerada",
}
FILTROS_TIPO = [
    ("", "Todos"),
    ("daily", "Daily"),
    ("work", "Trabalho"),
    ("level_up", "Subiu de nível"),
    ("voice", "Tempo em call"),
    ("mission", "Missões diárias"),
    ("dam", "Represa da Lontra"),
    ("pay_out", "Pagamentos"),
    ("shop_buy", "Compras na loja"),
    ("shop_sell", "Vendas para a loja"),
    ("item_use", "Itens usados"),
    ("admin", "Ajustes da staff"),
]


# ============================================================
# Helpers
# ============================================================
def _int(valor, padrao: int | None = None) -> int | None:
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return padrao


def _num(form, nome: str, minimo: int, maximo: int, padrao: int, rotulo: str, erros: list) -> int:
    bruto = (form.get(nome) or "").strip()
    if bruto == "":
        return padrao
    valor = _int(bruto)
    if valor is None or not minimo <= valor <= maximo:
        erros.append(f"{rotulo}: use um número entre {minimo:,} e {maximo:,}.".replace(",", "."))
        return padrao
    return valor


def _fmt(n) -> str:
    return f"{int(n or 0):,}".replace(",", ".")


def _guild_obj(guild_id: str):
    bot = _get_bot()
    try:
        return bot.get_guild(int(guild_id)) if bot else None
    except (TypeError, ValueError):
        return None


def _membro_info(guild, user_id) -> dict:
    """Nome e avatar pelo cache do servidor (sem chamar a API)."""
    uid = _int(user_id, 0)
    membro = guild.get_member(uid) if guild and uid else None
    if membro:
        return {"id": str(uid), "name": membro.display_name, "avatar_url": membro.display_avatar.url, "in_guild": True}
    return {"id": str(user_id), "name": f"Usuário {user_id}", "avatar_url": _AVATAR_PADRAO, "in_guild": False}


def _resolver_nomes(guild, ids: list[str]) -> dict[str, dict]:
    """Primeiro o cache do servidor; quem saiu é buscado na API (com cache do ranking)."""
    out = {uid: _membro_info(guild, uid) for uid in ids}
    faltando = [int(uid) for uid, info in out.items() if not info["in_guild"] and uid.isdigit()]
    if faltando:
        bot = _get_bot()
        try:
            dados = _resolver_usuarios_ranking(bot, faltando, timeout=4.0)
        except Exception:
            dados = {}
        for uid_int, info in dados.items():
            if info:
                out[str(uid_int)].update(name=info["name"], avatar_url=info["avatar_url"])
    return out


def _config(guild_id: str) -> dict:
    bot = _get_bot()
    res = bot.supabase.table("guild_config").select("*").eq("guild_id", guild_id).execute()
    salvo = {k: v for k, v in (res.data[0] if res.data else {}).items() if v is not None}
    from shared.economy_service import DEFAULT_CONFIG
    return {**DEFAULT_CONFIG, **salvo}


def _cargos(guild) -> list[dict]:
    if not guild:
        return []
    return [
        {"id": str(r.id), "name": r.name}
        for r in sorted(guild.roles, key=lambda r: r.position, reverse=True)
        if not r.is_default() and not r.managed
    ]


def _canais_texto(guild) -> list[dict]:
    if not guild:
        return []
    return [{"id": str(c.id), "name": c.name} for c in guild.text_channels]


def _para_utc(valor: str) -> str | None:
    """datetime-local (horário de Brasília) -> ISO em UTC."""
    valor = (valor or "").strip()
    if not valor:
        return None
    try:
        dt = datetime.strptime(valor[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=BRT)
    except ValueError:
        return "invalido"
    return dt.astimezone(timezone.utc).isoformat()


def _para_local(valor) -> str:
    """ISO do banco -> valor para <input type=datetime-local>."""
    dt = ler_data(valor)
    return dt.astimezone(BRT).strftime("%Y-%m-%dT%H:%M") if dt else ""


def _data_br(valor, com_hora: bool = True) -> str:
    dt = ler_data(valor)
    if not dt:
        return "—"
    return dt.astimezone(BRT).strftime("%d/%m/%Y %H:%M" if com_hora else "%d/%m/%Y")


def _admin_id() -> str:
    return str((session.get("discord_user") or {}).get("id") or "")


# ============================================================
# Configurações (ganhos)
# ============================================================
def _salvar_config(guild_id: str, form, guild) -> list[str]:
    erros: list[str] = []
    atual = _config(guild_id)

    simbolo = (form.get("currency_symbol") or "").strip() or "🪙"
    if len(simbolo) > 32:
        erros.append("Símbolo da moeda muito longo.")
        simbolo = atual.get("currency_symbol") or "🪙"

    work_min = _num(form, "work_min", 0, 1_000_000, int(atual.get("work_min") or atual.get("work_amount") or 75), "Trabalho mínimo", erros)
    work_max = _num(form, "work_max", 0, 1_000_000, int(atual.get("work_max") or atual.get("work_amount") or 75), "Trabalho máximo", erros)
    if work_min > work_max:
        work_min, work_max = work_max, work_min

    frases = []
    for linha in (form.get("work_messages") or "").splitlines():
        linha = linha.strip()
        if not linha:
            continue
        if len(linha) > 150:
            erros.append("Cada frase do trabalho pode ter até 150 caracteres.")
            continue
        frases.append(linha)
    if len(frases) > MAX_FRASES:
        erros.append(f"Use no máximo {MAX_FRASES} frases de trabalho.")
        frases = frases[:MAX_FRASES]

    cargos_validos = {str(r.id) for r in guild.roles} if guild else set()
    mults: dict[str, float] = {}
    for rid, bruto in zip(form.getlist("mult_role"), form.getlist("mult_value")):
        rid, bruto = (rid or "").strip(), (bruto or "").strip().replace(",", ".")
        if not rid and not bruto:
            continue
        if rid not in cargos_validos:
            erros.append("Um dos cargos do multiplicador não existe mais.")
            continue
        try:
            valor = round(float(bruto), 2)
        except ValueError:
            valor = 0
        if not 1 < valor <= MULT_MAX:
            erros.append(f"Multiplicador precisa ficar entre 1,01 e {int(MULT_MAX)}.")
            continue
        mults[rid] = valor
    if len(mults) > MAX_MULTIPLICADORES:
        erros.append(f"Use no máximo {MAX_MULTIPLICADORES} cargos com multiplicador.")
        mults = dict(list(mults.items())[:MAX_MULTIPLICADORES])

    payload = {
        "guild_id": guild_id,
        "currency_symbol": simbolo,
        "daily_amount": _num(form, "daily_amount", 0, 1_000_000, 100, "Daily", erros),
        "daily_cooldown_hours": _num(form, "daily_cooldown_hours", 1, 168, 24, "Espera do daily", erros),
        "daily_streak_pct": _num(form, "daily_streak_pct", 0, 100, 10, "Bônus por dia de sequência", erros),
        "daily_streak_max_pct": _num(form, "daily_streak_max_pct", 0, 1000, 100, "Bônus máximo", erros),
        "work_min": work_min,
        "work_max": work_max,
        "work_amount": (work_min + work_max) // 2,
        "work_cooldown_hours": _num(form, "work_cooldown_hours", 1, 168, 4, "Espera do trabalho", erros),
        "work_messages": frases,
        "pay_fee_pct": _num(form, "pay_fee_pct", 0, 50, 5, "Taxa do /pagar", erros),
        "level_up_coins": _num(form, "level_up_coins", 0, 100_000, 0, "Moedas por nível", erros),
        "voice_coins_per_minute": _num(form, "voice_coins_per_minute", 0, 1_000, 0, "Moedas por minuto em call", erros),
        "mission_coins": _num(form, "mission_coins", 0, 100_000, 0, "Moedas por missão", erros),
        "role_multipliers": mults,
        "economy_public": form.get("economy_public") == "true",
        "rob_enabled": form.get("rob_enabled") == "true",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if erros:
        return erros
    _get_bot().supabase.table("guild_config").upsert(payload, on_conflict="guild_id").execute()
    EconomyService.invalidate_config(guild_id)
    return []


@web_bp.route("/dashboard/<guild_id>/economy", methods=["GET", "POST"])
def dashboard_economy(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "economy", "Economia & Loja", "coins")
    if err:
        return err
    guild = _guild_obj(guild_id)

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
        else:
            try:
                erros = _salvar_config(guild_id, request.form, guild)
                if erros:
                    for e in erros[:4]:
                        flash(e, "error")
                else:
                    flash("Economia salva!", "success")
            except Exception as e:
                logger.exception("[Dashboard/economy] guild=%s: %s", guild_id, e)
                flash("Erro ao salvar. Tente novamente.", "error")
        return redirect(f"/dashboard/{guild_id}/economy")

    config = _config(guild_id)
    cargos = _cargos(guild)
    nomes_cargos = {c["id"]: c["name"] for c in cargos}
    mults = [
        {"role_id": rid, "value": v, "existe": rid in nomes_cargos}
        for rid, v in (config.get("role_multipliers") or {}).items()
    ]
    return render_template(
        "dashboard/economy.html",
        aba="config", config=config, roles=cargos, mults=mults,
        frases_padrao=FRASES_TRABALHO, max_mult=int(MULT_MAX),
        **ctx,
    )


# ============================================================
# Loja
# ============================================================
def _erro_cargo_loja(guild_id: str, role_id: str) -> str | None:
    """Mesma regra de utils.checks.validar_cargo_automatico, para o painel web."""
    guild = _guild_obj(guild_id)
    role = guild.get_role(int(role_id)) if guild and role_id.isdigit() else None
    if role is None:
        return "Cargo não encontrado neste servidor."
    user_id = _admin_id()
    member = guild.get_member(int(user_id)) if user_id.isdigit() else None
    if member is None and user_id.isdigit():
        member = _run_async(guild.fetch_member(int(user_id)), quiet=True)
    if member is None:
        return "Não consegui confirmar suas permissões neste servidor."
    erro = validar_cargo_automatico(SimpleNamespace(guild=guild, user=member), role)
    # a mensagem é a do Discord: troca a menção pelo nome do cargo
    return erro.replace(role.mention, f"@{role.name}").replace("**", "") if erro else None


def _dados_item_loja(form, guild_id: str, atual: dict | None = None,
                     premium: bool = False) -> tuple[dict | None, str | None]:
    """Valida o formulário de item da loja. Retorna (dados, erro)."""
    atual = atual or {}
    nome = (form.get("name") or "").strip()[:50]
    if not nome:
        return None, "Dê um nome ao item."
    preco = _int(form.get("price"))
    estoque = _int((form.get("stock") or "").strip() or -1)
    if preco is None or estoque is None:
        return None, "Preço e estoque precisam ser números inteiros."
    if not 1 <= preco <= 1_000_000_000:
        return None, "O preço deve ficar entre 1 e 1.000.000.000."
    if not -1 <= estoque <= 1_000_000_000:
        return None, "Estoque inválido: use -1 para ilimitado."

    cargo = (form.get("role_id") or "").strip() or None
    # cargo que já estava no item não é revalidado (permite editar o resto)
    if cargo and cargo != str(atual.get("role_id") or ""):
        erro = _erro_cargo_loja(guild_id, cargo)
        if erro:
            return None, erro

    icone = (form.get("icon") or "").strip() or "📦"
    if len(icone) > 8 or not emoji_valido(icone):
        return None, "O ícone precisa ser um único emoji (ex: 🎁)."

    duracao = _int((form.get("duration") or "").strip() or 0)
    unidade = 24 if form.get("duration_unit") == "dias" else 1
    if duracao is None or not 0 <= duracao * unidade <= 24 * 365:
        return None, "Duração inválida (máximo de 365 dias)."
    duracao_horas = duracao * unidade or None

    # Sem Premium os campos pagos nem vão no formulário: ficam como estavam
    extra = {k: (form.get(k) or "").strip() if premium else str(atual.get(k) or "") for k in CAMPOS_PREMIUM}
    cargo_uso = extra["use_role_id"] or None
    if cargo_uso and cargo_uso != str(atual.get("use_role_id") or ""):
        erro = _erro_cargo_loja(guild_id, cargo_uso)
        if erro:
            return None, erro
    usavel = bool(form.get("usable"))
    if usavel and cargo:
        return None, "Item que entrega cargo na compra não pode ser usável. Use o cargo ao usar (Premium)."
    if duracao_horas and not (cargo or (usavel and cargo_uso)):
        return None, "Duração só vale para itens que entregam cargo."

    venda = _int((form.get("sell_price") or "").strip() or 0)
    if venda is None or not 0 <= venda <= preco:
        return None, "Preço de revenda: de 0 (não revende) até o preço do item."
    if venda and cargo:
        return None, "Item com cargo na compra não pode ser revendido."
    moedas = _int((form.get("use_coins") or "").strip() or 0)
    moedas_max = _int(extra["use_coins_max"] or 0)
    if moedas is None or moedas_max is None or not 0 <= moedas <= 1_000_000_000 or not 0 <= moedas_max <= 1_000_000_000:
        return None, "Moedas ao usar precisam ser um número entre 0 e 1.000.000.000."
    if not premium and moedas_max:
        moedas_max = max(moedas_max, moedas) if moedas else 0
    if moedas_max and not 0 < moedas <= moedas_max:
        return None, "No prêmio aleatório, o máximo precisa ser maior ou igual ao mínimo."

    xp = _int(extra["use_xp"] or 0)
    if xp is None or not 0 <= xp <= 10_000:
        return None, "XP ao usar: de 0 a 10.000."

    cargo_req = extra["required_role_id"] or None
    guild_req = _guild_obj(guild_id)
    if cargo_req and (not cargo_req.isdigit() or not guild_req or not guild_req.get_role(int(cargo_req))):
        return None, "Cargo exigido não encontrado."
    item_req = _int(extra["required_item_id"] or 0) or None
    if item_req and (item_req == atual.get("id") or not _get_bot().supabase.table("shop_items")
                     .select("id").eq("id", item_req).eq("guild_id", guild_id).execute().data):
        return None, "Item exigido não encontrado."

    limite = _int((form.get("per_user_limit") or "").strip() or 0)
    nivel = _int((form.get("min_level") or "").strip() or 0)
    if limite is None or not 0 <= limite <= 1000:
        return None, "Limite por pessoa: use 0 (sem limite) até 1000."
    if nivel is None or not 0 <= nivel <= 1000:
        return None, "Nível mínimo: use 0 (qualquer nível) até 1000."

    canal = (form.get("notify_channel_id") or "").strip() or None
    guild = _guild_obj(guild_id)
    if canal and (not canal.isdigit() or not guild or not guild.get_channel(int(canal))):
        return None, "Canal de aviso não encontrado."

    promo = (form.get("sale_price") or "").strip()
    promo_preco = None
    inicio = fim = None
    if promo:
        promo_preco = _int(promo)
        if promo_preco is None or not 1 <= promo_preco < preco:
            return None, "O preço promocional precisa ser menor que o preço normal."
        inicio, fim = _para_utc(form.get("sale_starts_at")), _para_utc(form.get("sale_ends_at"))
        if "invalido" in (inicio, fim):
            return None, "Data da promoção inválida."
        if inicio and fim and fim <= inicio:
            return None, "A promoção precisa terminar depois de começar."

    # sem limite nem estoque, prêmio médio >= preço vira fábrica de moedas
    if usavel and moedas and not limite and estoque == -1:
        if (moedas + (moedas_max or moedas)) / 2 >= min(preco, promo_preco or preco):
            return None, ("Esse item daria mais moedas do que custa, sem parar. Baixe o prêmio, "
                          "ou ponha limite por pessoa ou estoque.")
    return {
        "name": nome,
        "description": (form.get("description") or "").strip()[:100],
        "price": preco,
        "stock": estoque,
        "role_id": cargo,
        "icon": icone,
        "duration_hours": duracao_horas,
        "per_user_limit": limite,
        "min_level": nivel,
        "notify_channel_id": canal,
        "sale_price": promo_preco,
        "sale_starts_at": inicio,
        "sale_ends_at": fim,
        "listed": bool(form.get("listed")),
        "usable": usavel,
        "use_message": (form.get("use_message") or "").strip()[:300] or None,
        "use_coins": moedas or None,
        "use_coins_max": moedas_max or None,
        "use_role_id": cargo_uso if usavel else None,
        "use_xp": xp or None,
        "sell_price": venda or None,
        "category": extra["category"][:30] or None,
        "required_role_id": cargo_req,
        "required_item_id": item_req,
    }, None


def _item_para_tela(item: dict, cargos: dict, canais: dict) -> dict:
    horas = int(item.get("duration_hours") or 0)
    em_dias = horas and horas % 24 == 0
    regras = []
    estoque = item.get("stock") if item.get("stock") is not None else -1
    regras.append("Estoque ilimitado" if estoque < 0 else "Esgotado" if estoque == 0 else f"{estoque} em estoque")
    rid = str(item.get("role_id") or "")
    if rid:
        regras.append(f"@{cargos[rid]}" if rid in cargos else "cargo indisponível")
    if horas:
        regras.append(f"dura {fmt_duracao(horas)}")
    if item.get("min_level"):
        regras.append(f"nível {item['min_level']}+")
    if item.get("per_user_limit"):
        regras.append(f"máx. {item['per_user_limit']} por pessoa")
    if not item.get("listed", True):
        regras.append("fora da vitrine")
    if item.get("usable"):
        regras.append("usável")
    if item.get("sell_price"):
        regras.append(f"revende por {item['sell_price']}")
    if item.get("category"):
        regras.append(item["category"])
    cid = str(item.get("notify_channel_id") or "")
    if cid:
        regras.append(f"avisa em #{canais.get(cid, 'canal apagado')}")
    promo_txt = ""
    if item.get("sale_price") is not None:
        if promocao_ativa(item):
            promo_txt = "Em promoção"
            if item.get("sale_ends_at"):
                promo_txt += f" até {_data_br(item['sale_ends_at'])}"
        elif ler_data(item.get("sale_starts_at")) and ler_data(item["sale_starts_at"]) > datetime.now(timezone.utc):
            promo_txt = f"Promoção começa {_data_br(item['sale_starts_at'])}"
        else:
            promo_txt = "Promoção encerrada"
    return {
        **item,
        "stock": estoque,
        "role_id": rid,
        "use_role_id": str(item.get("use_role_id") or ""),
        "required_role_id": str(item.get("required_role_id") or ""),
        "notify_channel_id": cid,
        "preco_atual": preco_atual(item),
        "em_promocao": promocao_ativa(item),
        "promo_txt": promo_txt,
        "regras": regras,
        "duration_value": (horas // 24 if em_dias else horas) if horas else "",
        "duration_unit": "dias" if em_dias or not horas else "horas",
        "sale_starts_local": _para_local(item.get("sale_starts_at")),
        "sale_ends_local": _para_local(item.get("sale_ends_at")),
    }


@web_bp.route("/dashboard/<guild_id>/economy/loja", methods=["GET", "POST"])
def dashboard_economy_loja(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "economy", "Economia & Loja", "coins")
    if err:
        return err
    bot = _get_bot()
    destino = f"/dashboard/{guild_id}/economy/loja"
    premium = ctx["premium_info"].get("status", False)
    limite = LIMITE_ITENS[bool(premium)]

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(destino)
        form_type = request.form.get("form_type")
        item_id = _int(request.form.get("item_id"))
        try:
            if form_type == "shop_create":
                total = len(bot.supabase.table("shop_items").select("id").eq("guild_id", guild_id).execute().data or [])
                if total >= limite:
                    dados, erro = None, f"Sua loja chegou ao limite de {limite} itens." + (
                        "" if premium else " Com o Premium são até 200.")
                else:
                    dados, erro = _dados_item_loja(request.form, guild_id, premium=premium)
                if erro:
                    flash(erro, "error")
                else:
                    bot.supabase.table("shop_items").insert({"guild_id": guild_id, **dados}).execute()
                    flash("Item adicionado à loja!", "success")
            elif form_type == "shop_update" and item_id:
                atual = bot.supabase.table("shop_items").select("*") \
                    .eq("id", item_id).eq("guild_id", guild_id).execute().data
                if not atual:
                    flash("Item não encontrado.", "error")
                else:
                    dados, erro = _dados_item_loja(request.form, guild_id, atual[0], premium)
                    if erro:
                        flash(erro, "error")
                    else:
                        bot.supabase.table("shop_items").update(dados) \
                            .eq("id", item_id).eq("guild_id", guild_id).execute()
                        flash("Item atualizado!", "success")
            elif form_type == "shop_delete" and item_id:
                bot.supabase.table("shop_items").delete().eq("id", item_id).eq("guild_id", guild_id).execute()
                flash("Item removido.", "success")
        except Exception as e:
            logger.exception("[Dashboard/economy/loja] guild=%s form=%s: %s", guild_id, form_type, e)
            flash("Erro ao salvar o item. Tente novamente.", "error")
        return redirect(destino)

    guild = _guild_obj(guild_id)
    cargos = _cargos(guild)
    canais = _canais_texto(guild)
    nomes_cargos = {c["id"]: c["name"] for c in cargos}
    nomes_canais = {c["id"]: c["name"] for c in canais}
    itens = bot.supabase.table("shop_items").select("*").eq("guild_id", guild_id) \
        .order("price").execute().data or []

    vendas: dict[int, int] = {}
    try:
        desde = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for r in buscar_tudo(lambda: bot.supabase.table("user_inventory").select("item_id")
                             .eq("guild_id", guild_id).gte("bought_at", desde).order("id")):
            vendas[r["item_id"]] = vendas.get(r["item_id"], 0) + 1
    except Exception as e:
        logger.warning("[Dashboard/economy/loja] vendas guild=%s: %s", guild_id, e)

    itens_tela = [_item_para_tela(i, nomes_cargos, nomes_canais) | {"vendas_30d": vendas.get(i["id"], 0)} for i in itens]
    config = _config(guild_id)
    return render_template(
        "dashboard/economy_loja.html",
        aba="loja", config=config, items=itens_tela, roles=cargos, channels=canais,
        premium=premium, limite_itens=limite,
        **ctx,
    )


# ============================================================
# Membros (saldo, ajustes, zerar)
# ============================================================
@web_bp.route("/dashboard/<guild_id>/economy/membros", methods=["GET", "POST"])
def dashboard_economy_membros(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "economy", "Economia & Loja", "coins")
    if err:
        return err
    bot = _get_bot()
    guild = _guild_obj(guild_id)
    busca = (request.values.get("q") or "").strip()[:60]
    destino = f"/dashboard/{guild_id}/economy/membros" + (f"?q={quote(busca)}" if busca else "")

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(destino)
        form_type = request.form.get("form_type")
        try:
            if form_type == "adjust":
                _ajustar_saldo(guild_id, guild, request.form)
            elif form_type == "reset":
                _zerar_economia(guild_id, guild, request.form)
        except Exception as e:
            logger.exception("[Dashboard/economy/membros] guild=%s form=%s: %s", guild_id, form_type, e)
            flash("Erro ao salvar. Tente novamente.", "error")
        return redirect(destino)

    config = _config(guild_id)
    linhas: list[dict] = []
    if busca:
        termo = busca.lower().lstrip("@")
        achados = []
        if guild:
            for m in guild.members:
                if m.bot:
                    continue
                if termo == str(m.id) or termo in m.name.lower() or termo in m.display_name.lower():
                    achados.append(m)
                    if len(achados) >= 25:
                        break
        ids = [str(m.id) for m in achados]
        saldos = {}
        if ids:
            res = bot.supabase.table("user_economy").select("user_id, balance, daily_streak") \
                .eq("guild_id", guild_id).in_("user_id", ids).execute()
            saldos = {r["user_id"]: r for r in res.data or []}
        for m in achados:
            r = saldos.get(str(m.id), {})
            linhas.append({
                "id": str(m.id), "name": m.display_name, "avatar_url": m.display_avatar.url,
                "balance": int(r.get("balance") or 0), "streak": int(r.get("daily_streak") or 0),
                "in_guild": True,
            })
    else:
        res = bot.supabase.table("user_economy").select("user_id, balance, daily_streak") \
            .eq("guild_id", guild_id).gt("balance", 0).order("balance", desc=True).limit(25).execute()
        dados = res.data or []
        nomes = _resolver_nomes(guild, [r["user_id"] for r in dados])
        for r in dados:
            info = nomes.get(r["user_id"]) or _membro_info(guild, r["user_id"])
            linhas.append({**info, "balance": int(r.get("balance") or 0), "streak": int(r.get("daily_streak") or 0)})

    total = 0
    carteiras = 0
    try:
        saldos_todos = _saldos(bot, guild_id)
        total, carteiras = sum(saldos_todos), len(saldos_todos)
    except Exception as e:
        logger.warning("[Dashboard/economy/membros] total guild=%s: %s", guild_id, e)

    return render_template(
        "dashboard/economy_membros.html",
        aba="membros", config=config, linhas=linhas, busca=busca,
        total=total, carteiras=carteiras,
        **ctx,
    )


def _saldos(bot, guild_id: str) -> list[int]:
    linhas = buscar_tudo(lambda: bot.supabase.table("user_economy").select("balance")
                         .eq("guild_id", guild_id).gt("balance", 0).order("user_id"))
    return [int(r.get("balance") or 0) for r in linhas]


def _ajustar_saldo(guild_id: str, guild, form) -> None:
    bot = _get_bot()
    uid = (form.get("user_id") or "").strip()
    valor = _int(form.get("amount"))
    acao = form.get("action")
    motivo = (form.get("reason") or "").strip()[:100]
    if not uid.isdigit() or valor is None or not 1 <= valor <= 1_000_000_000 or acao not in ("add", "remove"):
        flash("Informe um valor entre 1 e 1.000.000.000.", "error")
        return
    existe = bot.supabase.table("user_economy").select("balance") \
        .eq("guild_id", guild_id).eq("user_id", uid).execute().data
    if not existe and not (guild and guild.get_member(int(uid))):
        flash("Membro não encontrado neste servidor.", "error")
        return
    saldo = int(existe[0]["balance"]) if existe else 0
    if acao == "remove":
        valor = min(valor, saldo)
        if valor <= 0:
            flash("Esse membro não tem moedas para remover.", "error")
            return
    delta = valor if acao == "add" else -valor
    novo = bot.supabase.rpc("econ_add_balance", {
        "p_user_id": uid, "p_guild_id": guild_id, "p_amount": delta,
    }).execute().data
    bot.supabase.table("economy_transactions").insert({
        "user_id": uid, "guild_id": guild_id, "amount": delta,
        "type": "admin_add" if delta > 0 else "admin_remove",
        "meta": {"by": _admin_id(), "reason": motivo, "source": "painel"},
    }).execute()
    nome = _membro_info(guild, uid)["name"]
    verbo = "adicionadas a" if delta > 0 else "removidas de"
    flash(f"{_fmt(valor)} moedas {verbo} {nome}. Saldo agora: {_fmt(novo)}.", "success")


def _zerar_economia(guild_id: str, guild, form) -> None:
    bot = _get_bot()
    if (form.get("confirm") or "").strip().upper() != "ZERAR":
        flash('Digite ZERAR para confirmar.', "error")
        return
    saldos = _saldos(bot, guild_id)
    total = sum(saldos)
    bot.supabase.table("user_economy").update({"balance": 0, "bank": 0, "daily_streak": 0}) \
        .eq("guild_id", guild_id).execute()
    bot.supabase.table("economy_transactions").insert({
        "user_id": _admin_id(), "guild_id": guild_id, "amount": 0, "type": "admin_reset",
        "meta": {"by": _admin_id(), "removed_total": total, "wallets": len(saldos)},
    }).execute()
    flash(f"Economia zerada: {_fmt(total)} moedas removidas de {len(saldos)} carteiras.", "success")


# ============================================================
# Extrato
# ============================================================
def _detalhe_tx(tx: dict, nomes: dict, cfg: dict) -> str:
    meta = tx.get("meta") or {}
    tipo = tx.get("type")
    nome = lambda uid: (nomes.get(str(uid)) or {}).get("name") or f"Usuário {uid}"  # noqa: E731
    if tipo == "shop_buy":
        return str(meta.get("item") or "Item")
    if tipo == "pay_out":
        txt = f"para {nome(meta.get('to'))}"
        return txt + (f" · taxa {_fmt(meta.get('fee'))}" if meta.get("fee") else "")
    if tipo == "pay_in":
        return f"de {nome(meta.get('from'))}"
    if tipo == "level_up":
        return f"nível {meta.get('level')}"
    if tipo == "daily" and meta.get("bonus"):
        return f"sequência de {meta.get('streak')} dias · bônus {_fmt(meta.get('bonus'))}"
    if tipo in ("admin", "admin_add", "admin_remove"):
        por = f"por {nome(meta['by'])}" if meta.get("by") else ""
        return " · ".join(p for p in (meta.get("reason"), por) if p)
    if tipo == "admin_reset":
        return f"{_fmt(meta.get('removed_total'))} moedas de {meta.get('wallets', 0)} carteiras, por {nome(meta.get('by'))}"
    return ""


@web_bp.route("/dashboard/<guild_id>/economy/extrato")
def dashboard_economy_extrato(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "economy", "Economia & Loja", "coins")
    if err:
        return err
    bot = _get_bot()
    guild = _guild_obj(guild_id)
    config = _config(guild_id)

    membro = (request.args.get("membro") or "").strip()
    membro = membro if membro.isdigit() else ""
    tipo = request.args.get("tipo") or ""
    if tipo not in dict(FILTROS_TIPO):
        tipo = ""
    pagina = max(1, _int(request.args.get("p"), 1) or 1)

    transacoes: list[dict] = []
    tem_mais = False
    try:
        q = bot.supabase.table("economy_transactions").select("*").eq("guild_id", guild_id)
        if membro:
            q = q.eq("user_id", membro)
        if tipo == "admin":
            q = q.in_("type", ["admin", "admin_add", "admin_remove", "admin_reset"])
        elif tipo == "pay_out":
            q = q.in_("type", ["pay_out", "pay_in", "pay_refund"])
        elif tipo == "daily":
            q = q.in_("type", ["daily", "daily_streak_bonus"])
        elif tipo:
            q = q.eq("type", tipo)
        inicio = (pagina - 1) * POR_PAGINA
        res = q.order("created_at", desc=True).range(inicio, inicio + POR_PAGINA).execute()
        transacoes = res.data or []
        tem_mais = len(transacoes) > POR_PAGINA
        transacoes = transacoes[:POR_PAGINA]
    except Exception as e:
        logger.exception("[Dashboard/economy/extrato] guild=%s: %s", guild_id, e)
        flash("Não consegui carregar o extrato agora.", "error")

    ids = {str(t["user_id"]) for t in transacoes}
    for t in transacoes:
        meta = t.get("meta") or {}
        ids.update(str(meta[k]) for k in ("to", "from", "by") if meta.get(k))
    if membro:
        ids.add(membro)
    nomes = _resolver_nomes(guild, [i for i in ids if i.isdigit()])

    linhas = [{
        "data": _data_br(t.get("created_at")),
        "membro": nomes.get(str(t["user_id"])) or _membro_info(guild, t["user_id"]),
        "tipo": TIPOS.get(t.get("type"), t.get("type")),
        "amount": int(t.get("amount") or 0),
        "detalhe": _detalhe_tx(t, nomes, config),
    } for t in transacoes]

    fluxo = []
    try:
        fluxo = bot.supabase.rpc("econ_flow", {"p_guild_id": guild_id, "p_days": 30}).execute().data or []
    except Exception as e:
        logger.warning("[Dashboard/economy/extrato] fluxo guild=%s: %s", guild_id, e)
    maior = max([1] + [max(int(f["entrou"]), int(f["saiu"])) for f in fluxo])
    grafico = [{
        "dia": datetime.fromisoformat(str(f["dia"])).strftime("%d/%m"),
        "entrou": int(f["entrou"]), "saiu": int(f["saiu"]),
        "h_entrou": round(int(f["entrou"]) / maior * 100, 1),
        "h_saiu": round(int(f["saiu"]) / maior * 100, 1),
    } for f in fluxo]

    return render_template(
        "dashboard/economy_extrato.html",
        aba="extrato", config=config, linhas=linhas, grafico=grafico,
        total_entrou=sum(g["entrou"] for g in grafico), total_saiu=sum(g["saiu"] for g in grafico),
        filtro_membro=nomes.get(membro) if membro else None, membro=membro,
        tipo=tipo, filtros_tipo=FILTROS_TIPO, pagina=pagina, tem_mais=tem_mais,
        **ctx,
    )


# ============================================================
# Página pública do servidor
# ============================================================
@web_bp.route("/servidor/<guild_id>/economia")
def economia_publica(guild_id: str):
    bot = _get_bot()
    if not bot or not guild_id.isdigit():
        abort(404)
    guild = _guild_obj(guild_id)
    if not guild:
        abort(404)
    config = _config(guild_id)
    if not config.get("economy_public"):
        abort(404)

    ranking = []
    try:
        res = bot.supabase.table("user_economy").select("user_id, balance") \
            .eq("guild_id", guild_id).gt("balance", 0).order("balance", desc=True).limit(30).execute()
        dados = res.data or []
        # Só quem ainda está no servidor aparece no ranking público
        for r in dados:
            membro = guild.get_member(_int(r["user_id"], 0))
            if membro and not membro.bot:
                ranking.append({
                    "id": r["user_id"], "name": membro.display_name,
                    "avatar_url": membro.display_avatar.url, "balance": int(r["balance"]),
                })
            if len(ranking) >= 20:
                break
    except Exception as e:
        logger.exception("[economia_publica] ranking guild=%s: %s", guild_id, e)

    itens = []
    try:
        res = bot.supabase.table("shop_items").select("*").eq("guild_id", guild_id).execute()
        cargos = {str(r.id): r.name for r in guild.roles}
        for i in res.data or []:
            if i.get("listed", True):
                itens.append(_item_para_tela(i, cargos, {}))
        itens.sort(key=lambda i: i["preco_atual"])
    except Exception as e:
        logger.exception("[economia_publica] loja guild=%s: %s", guild_id, e)

    return render_template(
        "economia_servidor.html",
        servidor={
            "id": guild_id, "name": guild.name,
            "icon_url": guild.icon.url if guild.icon else None,
            "members": guild.member_count or 0,
        },
        config=config, ranking=ranking, itens=itens,
    )


def carteira_publica(user_id: str) -> list[dict]:
    """Saldos do usuário nos servidores com economia pública (para o perfil)."""
    bot = _get_bot()
    if not bot:
        return []
    try:
        res = bot.supabase.table("user_economy").select("guild_id, balance") \
            .eq("user_id", str(user_id)).gt("balance", 0).order("balance", desc=True).limit(50).execute()
        saldos = {r["guild_id"]: int(r["balance"]) for r in res.data or []}
        if not saldos:
            return []
        cfgs = bot.supabase.table("guild_config").select("guild_id, currency_symbol") \
            .in_("guild_id", list(saldos)).eq("economy_public", True).execute().data or []
    except Exception as e:
        logger.warning("[carteira_publica] user=%s: %s", user_id, e)
        return []
    out = []
    for c in cfgs:
        guild = _guild_obj(c["guild_id"])
        if not guild:
            continue
        out.append({
            "id": c["guild_id"], "name": guild.name,
            "icon_url": guild.icon.url if guild.icon else None,
            "symbol": c.get("currency_symbol") or "🪙",
            "balance": saldos[c["guild_id"]],
        })
    out.sort(key=lambda s: s["balance"], reverse=True)
    return out[:6]
