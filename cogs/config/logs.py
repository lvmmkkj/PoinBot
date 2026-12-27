"""Sistema completo de audit logs com cache otimizado e rate limit em audit logs."""
import asyncio
import io
import os
from datetime import datetime, timezone
from collections import defaultdict, OrderedDict
import time

import logging
import discord
from discord.ext import commands

from shared.constants import LOG_HERDA
from utils.rate_limiter import rate_limiter
from utils import embeds
from utils.emojis_app import texto_original, trocar

# ═════════════════════════════════════════════════════════
# Constantes
# ═════════════════════════════════════════════════════════
COR_CREATE = embeds.SUCCESS
COR_DELETE = embeds.ERROR
COR_UPDATE = embeds.CLEAN
COR_EDIT = embeds.WARN
COR_BOOST = embeds.PREMIUM

# ═════════════════════════════════════════════════════════
# Rate limit de audit log (evita 429 e slowdown)
# ═════════════════════════════════════════════════════════
_AUDIT_COOLDOWN_SEC = 5.0
_audit_last: dict[tuple[int, int], float] = {}
_audit_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


def _recente(entry: discord.AuditLogEntry) -> bool:
    """Descarta registros antigos: sem isso, quem sai hoje aparece como expulso por um kick do mês passado."""
    # O Discord junta exclusões de mensagem no mesmo registro por até 5 min
    limite = 300 if entry.action is discord.AuditLogAction.message_delete else 15
    return (discord.utils.utcnow() - entry.created_at).total_seconds() <= limite


async def _fetch_executor_safe(
    guild: discord.Guild,
    action: discord.AuditLogAction,
    target_id: int | None = None,
    *,
    cooldown: float = _AUDIT_COOLDOWN_SEC,
) -> "discord.AuditLogEntry | None":
    """Busca audit log com rate limit por (guild, action)."""
    if not guild.me or not guild.me.guild_permissions.view_audit_log:
        return None

    key = (guild.id, int(action.value))
    now = time.time()
    lock = _audit_locks[guild.id]

    async with lock:
        if now - _audit_last.get(key, 0) < cooldown:
            return None
        _audit_last[key] = now

    try:
        try:
            async with asyncio.timeout(5.0):  # type: ignore[attr-defined]
                async for entry in guild.audit_logs(limit=5, action=action):
                    if not _recente(entry):
                        break
                    if target_id is None or getattr(_alvo(entry), "id", None) == target_id:
                        return entry
                    if _alvo(entry) is None and target_id:
                        return entry
        except AttributeError:
            async def _inner():
                async for entry in guild.audit_logs(limit=5, action=action):
                    if not _recente(entry):
                        break
                    if target_id is None or getattr(_alvo(entry), "id", None) == target_id:
                        return entry
                    if _alvo(entry) is None and target_id:
                        return entry
                return None
            return await asyncio.wait_for(_inner(), timeout=5.0)
    except (discord.Forbidden, discord.HTTPException, asyncio.TimeoutError):
        pass
    return None


logger = logging.getLogger(__name__)

# ═════════════════════════════════════════════════════════
# Registro de auditoria: tudo que é mudança no servidor
# ═════════════════════════════════════════════════════════
# prefixo da ação -> (nome, feminino, tipo de log)
_ALVOS = {
    "channel": ("Canal", False, "srv_channel"),
    "overwrite": ("Permissões do Canal", None, "srv_channel"),
    "role": ("Cargo", False, "srv_role"),
    "emoji": ("Emoji", False, "srv_emoji"),
    "sticker": ("Figurinha", True, "srv_emoji"),
    "soundboard_sound": ("Som", False, "srv_emoji"),
    "thread": ("Tópico", False, "srv_thread"),
    "invite": ("Convite", False, "srv_invite"),
    "scheduled_event": ("Evento", False, "srv_event"),
    "guild": ("Servidor", False, "srv_guild"),
    "webhook": ("Webhook", False, "srv_guild"),
    "integration": ("Aplicativo", False, "srv_guild"),
    "app_command_permission": ("Permissão de Comando", True, "srv_guild"),
    "automod_rule": ("Regra do AutoMod", True, "srv_guild"),
    "onboarding_prompt": ("Pergunta do Onboarding", True, "srv_guild"),
}
_VERBOS = {"create": ("Criad", COR_CREATE), "update": ("Atualizad", COR_UPDATE), "delete": ("Excluíd", COR_DELETE)}
_AUTOMOD = {"automod_block_message": "Mensagem bloqueada", "automod_flag_message": "Mensagem sinalizada",
            "automod_timeout_member": "Membro silenciado"}

# atributo do diff -> (ícone, rótulo); o que não está aqui (posição, flags...) não vira log
_CAMPOS = {
    "name": ("✏️", "Nome"), "type": ("🧩", "Tipo"), "channel": ("💬", "Canal"), "code": ("🔗", "Código"),
    "description": ("📝", "Descrição"), "topic": ("📝", "Tópico do canal"), "colour": ("🎨", "Cor"),
    "color": ("🎨", "Cor"), "icon": ("🖼️", "Ícone"), "avatar": ("🖼️", "Avatar"), "banner": ("🖼️", "Banner"),
    "splash": ("🖼️", "Fundo do convite"), "unicode_emoji": ("😀", "Emoji do cargo"), "emoji": ("😀", "Emoji"),
    "tags": ("😀", "Emoji relacionado"), "permissions": ("🛡️", "Permissões"), "hoist": ("📌", "Separado na lista"),
    "mentionable": ("🔔", "Mencionável"), "nsfw": ("🚨", "NSFW"), "slowmode_delay": ("⏱️", "Modo lento (s)"),
    "bitrate": ("🔊", "Bitrate"), "user_limit": ("👥", "Limite de usuários"), "max_age": ("⏳", "Expira em"),
    "max_uses": ("👥", "Usos máximos"), "temporary": ("⏳", "Membro temporário"),
    "auto_archive_duration": ("⏳", "Arquivamento automático"), "archived": ("📁", "Arquivado"),
    "locked": ("🔒", "Trancado"), "volume": ("🔊", "Volume"), "owner": ("👑", "Dono"),
    "system_channel": ("💬", "Canal de sistema"), "rules_channel": ("💬", "Canal de regras"),
    "afk_channel": ("💤", "Canal AFK"), "verification_level": ("🛡️", "Nível de verificação"),
    "vanity_url_code": ("🔗", "URL personalizada"), "location": ("📍", "Local"), "status": ("🧩", "Status"),
    "scheduled_start_time": ("📅", "Começa"), "scheduled_end_time": ("📅", "Termina"), "enabled": ("✅", "Ativado"),
}


def _valor(chave: str, v) -> str:
    """Valor de um diff da auditoria em texto de gente."""
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "Sim" if v else "Não"
    if isinstance(v, datetime):
        return f"<t:{int(v.timestamp())}:f>"
    if chave == "max_age":
        return f"{v // 3600}h" if v >= 3600 else (f"{v // 60}min" if v else "Nunca")
    if chave == "max_uses" and not v:
        return "∞"
    if chave == "auto_archive_duration":
        return f"{v // 1440} dia(s)" if v >= 1440 else f"{v // 60}h"
    if isinstance(v, discord.Asset):
        return f"[ver imagem]({v.url})"
    if getattr(v, "mention", None):
        # o cargo @everyone tem .mention "@@everyone"
        return "@everyone" if getattr(v, "name", None) == "@everyone" else v.mention
    if getattr(v, "name", None):
        return str(v.name)
    if isinstance(v, discord.Object):
        return f"`{v.id}`"
    return str(v)[:1000]


def _diff_overwrite(antes: dict, depois: dict) -> list[str]:
    """Cada permissão do canal que mudou: ➖ neutra, ✅ liberada, ❌ negada."""
    def estado(d):
        nomes = {}
        for chave, sinal in (("allow", "✅"), ("deny", "❌")):
            nomes.update({n: sinal for n, ligado in (d.get(chave) or []) if ligado})
        return nomes
    a, d = estado(antes), estado(depois)
    return [f"`{n.replace('_', ' ')}` {a.get(n, '➖')} → {d.get(n, '➖')}"
            for n in sorted(a.keys() | d.keys()) if a.get(n) != d.get(n)][:20]


def _alvo(entry):
    """entry.target, ou None quando a auditoria vem sem ID (o discord.py quebra ao converter)."""
    try:
        return entry.target
    except TypeError:
        return None


def embed_auditoria(entry: discord.AuditLogEntry, autor=None) -> "tuple[discord.Embed, str] | None":
    """(embed, tipo de log) de uma entrada da auditoria; None = não registramos."""
    acao = entry.action.name
    alvo = _alvo(entry)
    autor = autor or entry.user
    if acao in _AUTOMOD:
        extra = entry.extra
        return embeds.log("Moderação Automática", COR_DELETE, [
            ("👤", "Usuário", getattr(alvo, "mention", None) or f"<@{getattr(alvo, 'id', '?')}>"),
            ("📋", "Regra", getattr(extra, "automod_rule_name", None)),
            ("💬", "Canal", getattr(getattr(extra, "channel", None), "mention", None)),
            ("🛡️", "Ação", _AUTOMOD[acao]),
        ]), "mod"

    prefixo, _, verbo = acao.rpartition("_")
    # bot adicionado já sai pelo on_member_join
    if prefixo not in _ALVOS or verbo not in _VERBOS or acao == "integration_create":
        return None
    nome, feminino, tipo = _ALVOS[prefixo]
    raiz, cor = _VERBOS[verbo]
    if feminino is None:  # permissões: o diff é por bit, mostramos só onde e para quem
        titulo, cor = f"{nome} Atualizadas", COR_UPDATE
    else:
        titulo = f"{nome} {raiz}{'a' if feminino else 'o'}"

    antes, depois = dict(entry.before), dict(entry.after)
    atual = depois if verbo != "delete" else antes
    linhas = []
    if "name" not in antes and "name" not in depois and getattr(alvo, "name", None):
        linhas.append(("✏️", "Nome", _valor("name", alvo)))
    if getattr(alvo, "id", None):
        linhas.append(("🆔", "ID", f"`{alvo.id}`"))

    mudancas = []
    if feminino is None:
        linhas.append(("👤", "Para", _valor("", entry.extra)))
        if bits := _diff_overwrite(antes, depois):
            mudancas.append(("🛡️", "Mudanças", "\n" + "\n".join(bits)))
    else:
        for chave, (icone, rotulo) in _CAMPOS.items():
            if chave not in antes and chave not in depois:
                continue
            if chave == "permissions":
                a, d = dict(antes.get(chave) or []), dict(depois.get(chave) or [])
                for simbolo, liga in (("✅", True), ("❌", False)):
                    bits = [b.replace("_", " ") for b, on in (d or a).items() if on != a.get(b, False) and on == liga]
                    if verbo == "update" and bits:
                        mudancas.append((simbolo, "Permissões " + ("dadas" if liga else "tiradas"), ", ".join(bits)))
            elif verbo == "update":
                mudancas.append((icone, rotulo, _valor(chave, depois.get(chave))))
                mudancas.append(("🗑️", f"{rotulo} (antes)", _valor(chave, antes.get(chave))))
            elif atual.get(chave) not in (None, ""):
                mudancas.append((icone, rotulo, _valor(chave, atual[chave])))
        if verbo == "update" and not mudancas:  # só posição/flags: ruído
            return None

    imagem = next((v.url for k in ("icon", "avatar", "banner") if isinstance(v := atual.get(k), discord.Asset)), None)
    if prefixo == "emoji" and getattr(alvo, "id", None):
        imagem = f"https://cdn.discordapp.com/emojis/{alvo.id}.png"
    if tipo in ("srv_channel", "srv_role", "srv_emoji"):
        tipo += "_update" if feminino is None else f"_{verbo}"
    return embeds.log(titulo, cor, linhas + mudancas, autor=autor, thumb=imagem), tipo



class BoundedMessageCache:
    def __init__(self, max_per_channel: int = 300):
        self.max_per_channel = max_per_channel
        self._cache = defaultdict(OrderedDict)
        self._lock = asyncio.Lock()

    async def add(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        async with self._lock:
            channel_cache = self._cache[message.channel.id]
            if len(channel_cache) >= self.max_per_channel:
                channel_cache.popitem(last=False)

            channel_cache[message.id] = {
                "id": message.id,
                "author_id": message.author.id,
                "author_name": message.author.name,
                "author_mention": message.author.mention,
                "avatar_url": message.author.display_avatar.url,
                "content": message.content,
                "attachments": [a.url for a in message.attachments],
            }

    async def pop(self, channel_id: int, message_id: int) -> dict | None:
        async with self._lock:
            channel_cache = self._cache.get(channel_id)
            if channel_cache and message_id in channel_cache:
                return channel_cache.pop(message_id)
            return None


class LoggingCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.message_cache = BoundedMessageCache(max_per_channel=300)
        self._exclusoes_vistas: dict[int, int] = {}
        self._votos: OrderedDict[int, list[str]] = OrderedDict()
        self._por_comando: dict[tuple[int, int, str], float] = {}

    def marcar_comando(self, guild_id: int, user_id: int, acao: str) -> None:
        """Punição dada por comando já tem log próprio: os eventos dela não repetem."""
        agora = time.time()
        self._por_comando = {k: v for k, v in self._por_comando.items() if agora - v < 30}
        self._por_comando[(guild_id, user_id, acao)] = agora

    def _foi_comando(self, guild_id: int, user_id: int, acao: str) -> bool:
        return time.time() - self._por_comando.get((guild_id, user_id, acao), 0) < 30

    def marcar_apagada(self, msg_id: int, por: discord.Member) -> None:
        """Quem mandou apagar pelo botão da denúncia: o registro de auditoria só mostraria o bot."""
        self._apagada_por = {**dict(list(getattr(self, "_apagada_por", {}).items())[-50:]), msg_id: por}

    def desmarcar_apagada(self, msg_id: int) -> None:
        getattr(self, "_apagada_por", {}).pop(msg_id, None)

    def _can_send_to_channel(self, guild: discord.Guild, canal) -> bool:
        if canal is None or not hasattr(canal, "permissions_for"):
            return False
        me = guild.me
        if me is None:
            return False
        perms = canal.permissions_for(me)
        return bool(perms.view_channel and perms.send_messages)

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        channel = None
        log_id_raw = (os.getenv("GLOBAL_LOG_CHANNEL_ID") or "").strip()
        if log_id_raw.isdigit():
            try:
                channel = self.bot.get_channel(int(log_id_raw)) or await self.bot.fetch_channel(int(log_id_raw))
            except discord.HTTPException as e:
                logger.warning("[entrada] canal GLOBAL_LOG_CHANNEL_ID inacessível: %s", e)
        else:
            logger.warning("[entrada] GLOBAL_LOG_CHANNEL_ID não definido no .env")

        owner_str = guild.owner.mention if guild.owner else f"<@{guild.owner_id}>"
        emb = discord.Embed(
            title="<:y_caixa:1585488828825731133> Novo Servidor Adicionado",
            description=f"O bot foi adicionado ao servidor **{guild.name}**!",
            color=COR_CREATE,
            timestamp=datetime.now(timezone.utc),
        )
        if guild.icon:
            emb.set_thumbnail(url=guild.icon.url)
        emb.add_field(name="<:y_owner:1585486263920754801> Dono", value=owner_str, inline=True)
        emb.add_field(name="<:y_usuario:1585488784206594089> Membros", value=f"`{guild.member_count}`", inline=True)
        emb.add_field(name="🆔 ID do Servidor", value=f"`{guild.id}`", inline=True)
        emb.set_footer(text="Poin · Global Logger")
        if channel and await rate_limiter.send(channel, embed=emb):
            return
        try:  # sem canal (ou sem permissão): o aviso vai para a DM do dono do bot
            dono = (os.getenv("BOT_OWNER_ID") or "").strip()
            alvo = int(dono) if dono.isdigit() else (await self.bot.application_info()).owner.id
            await (self.bot.get_user(alvo) or await self.bot.fetch_user(alvo)).send(embed=emb)
        except discord.HTTPException as e:
            logger.warning("[entrada] aviso de servidor novo (%s) não entregue: %s", guild.id, e)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        await self.message_cache.add(message)

    async def _get_log_channels(self, guild: discord.Guild) -> dict:
        if not guild:
            return {}
        try:
            cfg = await self.db.get_guild_settings(str(guild.id))
            return cfg.get("log_channels") or {}
        except Exception:
            return {}

    async def _ignorado(self, guild, canal=None, membro=None) -> bool:
        """Canal (ou o pai/categoria dele) ou cargo que o servidor pediu para não registrar."""
        cfg = await self._get_log_channels(guild)
        canais = {str(i) for i in cfg.get("ignore_channels") or ()}
        cargos = {str(i) for i in cfg.get("ignore_roles") or ()}
        ids = (getattr(canal, a, None) for a in ("id", "parent_id", "category_id"))
        if canais and any(str(i) in canais for i in ids):
            return True
        return any(str(r.id) in cargos for r in getattr(membro, "roles", ()))

    async def _enviar(self, guild: discord.Guild, tipos, embed: discord.Embed, completo: str | None = None,
                      nome: str = "mensagem-completa.txt"):
        """`completo`: texto anexado como .txt."""
        if not guild:
            return
        if isinstance(tipos, str):
            tipos = [tipos]

        log_channels = await self._get_log_channels(guild)
        for tipo in (c for t in tipos for c in (t, *LOG_HERDA.get(t, ()))):
            cid = log_channels.get(tipo)
            if not cid:
                continue
            try:
                channel_id = int(cid)
            except (ValueError, TypeError):
                continue

            canal = guild.get_channel(channel_id)
            if not canal:
                try:
                    canal = await guild.fetch_channel(channel_id)
                except discord.NotFound:
                    continue
                except discord.HTTPException as e:
                    logger.warning("[LoggingCog._enviar] fetch_channel: %s", e)
                    continue

            if not self._can_send_to_channel(guild, canal):
                continue

            arquivo = None
            if completo and canal.permissions_for(guild.me).attach_files:  # sem a permissão, vai só o embed
                arquivo = discord.File(io.BytesIO(completo.encode("utf-8")), filename=nome)

            try:
                with texto_original():
                    await rate_limiter.send(
                        canal,
                        embed=embed,
                        file=arquivo,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                break
            except discord.Forbidden:
                continue
            except discord.HTTPException as e:
                logger.warning("[LoggingCog._enviar] envio: %s", e)

    def _exclusao_nova(self, entry: discord.AuditLogEntry, canal_id: int) -> bool:
        """O Discord soma exclusões no mesmo registro: sem o contador ter subido, foi o próprio autor que apagou."""
        if getattr(getattr(entry.extra, "channel", None), "id", canal_id) != canal_id:
            return False
        total = int(getattr(entry.extra, "count", 1))
        nova = total > self._exclusoes_vistas.get(entry.id, 0)
        if len(self._exclusoes_vistas) > 1000:
            self._exclusoes_vistas.clear()
        self._exclusoes_vistas[entry.id] = total
        return nova

    @staticmethod
    def _quem(user) -> str:
        return f"@{user.name} ({user.mention})"

    @staticmethod
    def _cortar(texto: str, limite: int) -> str:
        return texto if len(texto) <= limite else texto[:limite - 3] + "..."

    @staticmethod
    def _anexos(urls: list[str]) -> str | None:
        return ", ".join(f"`{u.split('?')[0].rsplit('/', 1)[-1][:90]}`" for u in urls[:10]) or None

    @staticmethod
    def _txt_apagada(autor, canal_id, msg_id, criada, conteudo, anexos) -> str:
        linhas = [f"Autor: {autor}", f"Canal: {canal_id}", f"ID da mensagem: {msg_id}",
                  f"Criada em: {criada:%d/%m/%Y %H:%M:%S} UTC", "", conteudo or "(sem texto)"]
        if anexos:
            linhas += ["", "Anexos:", *anexos]
        return "\n".join(linhas)

    def _embed_apagada(self, guild_id, titulo, canal_id, msg_id, autor, criada, conteudo, anexos, por=None, extra=(), rodape=None, thumb=None):
        emb = embeds.log(titulo, COR_DELETE, [
            ("💬", "Canal", f"<#{canal_id}>"),
            ("🔗", "Mensagem", f"[Clique para ver](https://discord.com/channels/{guild_id}/{canal_id}/{msg_id})"),
            ("🆔", "ID da mensagem", f"`{msg_id}`"),
            ("👤", "Autor da mensagem", autor),
            ("📅", "Mensagem criada", f"<t:{int(criada.timestamp())}:R>"),
            ("🗑️", "Apagada por", por),
            ("📎", "Anexos", self._anexos(anexos)),
            *extra,
        ], autor=rodape, thumb=thumb)
        texto = embeds.destaque(self._cortar(conteudo, 3000)) if conteudo else "*Sem texto*"
        emb.description = f"{emb.description}\n\n{trocar('📝')} **Conteúdo**\n{texto}"[:4096]
        return emb

    # ═══════════════════════════════════════════════════════
    # Mensagens
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        """Mensagem que o discord.py já esqueceu, mas o nosso cache por canal ainda tem."""
        if payload.cached_message or not payload.guild_id:  # essa o on_message_delete registra
            return
        cached = await self.message_cache.pop(payload.channel_id, payload.message_id)
        guild = self.bot.get_guild(payload.guild_id)
        if not cached or not guild:
            return
        if await self._ignorado(guild, guild.get_channel_or_thread(payload.channel_id), guild.get_member(cached["author_id"])):
            return
        autor = f"@{cached['author_name']} ({cached['author_mention']})"
        criada = discord.utils.snowflake_time(payload.message_id)
        emb = self._embed_apagada(
            guild.id, "Mensagem Apagada", payload.channel_id, payload.message_id, autor, criada,
            cached["content"], cached["attachments"], thumb=cached["avatar_url"],
        )
        completo = self._txt_apagada(f"@{cached['author_name']}", getattr(guild.get_channel_or_thread(payload.channel_id), "name", payload.channel_id), payload.message_id,
                                     criada, cached["content"], cached["attachments"])
        await self._enviar(guild, ["msg_delete", "messages"], emb, completo, "mensagem-apagada.txt")

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        guild = message.guild
        if await self._ignorado(guild, message.channel, message.author):
            return
        por, rodape = None, message.author

        if mod := getattr(self, "_apagada_por", {}).pop(message.id, None):
            por, rodape = f"{self._quem(mod)}, por uma denúncia", mod
        elif guild.me and message.author.id == guild.me.id:
            por = "O próprio Bot"
        else:
            entry = await _fetch_executor_safe(
                guild, discord.AuditLogAction.message_delete, message.author.id,
            )
            if entry and entry.user and self._exclusao_nova(entry, message.channel.id):
                rodape = entry.user
                bot_id = self.bot.user.id if self.bot.user else None
                por = "Poin (filtro automático ou denúncia)" if entry.user.id == bot_id else self._quem(entry.user)
            if not por:
                por = "o autor ou não identificado"

        conteudo = message.content
        anexos = [a.url for a in message.attachments]
        if not conteudo and not anexos:
            cached = await self.message_cache.pop(message.channel.id, message.id)
            if cached:
                conteudo, anexos = cached["content"], cached["attachments"]

        fantasma = bool(message.mention_everyone or message.mentions)
        mencoes = []
        if fantasma:
            alvos = (["`@everyone` / `@here`"] if message.mention_everyone else []) + [u.mention for u in message.mentions[:5]]
            mencoes.append(("🔔", "Menções", " ".join(alvos)))
        emb = self._embed_apagada(
            guild.id, "👻 Mensagem Fantasma Apagada" if fantasma else "Mensagem Apagada",
            message.channel.id, message.id, self._quem(message.author), message.created_at,
            conteudo, anexos, por=por, extra=mencoes, rodape=rodape, thumb=message.author.display_avatar.url,
        )
        completo = self._txt_apagada(f"@{message.author.name}", getattr(message.channel, "name", message.channel.id), message.id,
                                     message.created_at, conteudo, anexos)
        await self._enviar(guild, ["msg_delete", "messages"], emb, completo, "mensagem-apagada.txt")

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages: list[discord.Message]):
        if not messages or not messages[0].guild:
            return
        guild = messages[0].guild
        canal = messages[0].channel
        if await self._ignorado(guild, canal):
            return

        linhas = []
        for msg in messages:
            conteudo = msg.content
            if not conteudo:
                cached = await self.message_cache.pop(canal.id, msg.id)
                if cached:
                    conteudo = cached["content"]
            autor = msg.author.name if not msg.author.bot else "Bot"
            linhas.append(f"• **{autor}**: {conteudo or '*[Sem texto]*'}")

        entry = await _fetch_executor_safe(guild, discord.AuditLogAction.message_bulk_delete)
        emb = embeds.log("Limpeza de Mensagens", COR_DELETE, [
            ("💬", "Canal", canal.mention), ("🧹", "Quantidade", len(messages)),
        ], autor=entry.user if entry else None)
        resumo = self._cortar("\n".join(linhas[:8]), 3500)
        emb.description = f"{emb.description}\n\n{resumo}"[:4096]
        tudo = "\n".join(linhas)
        await self._enviar(guild, ["msg_bulk", "messages"], emb, tudo, "mensagens-apagadas.txt")

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.author.bot or not before.guild or before.content == after.content:
            return
        if await self._ignorado(before.guild, before.channel, before.author):
            return

        emb = embeds.log("Mensagem Editada", COR_EDIT, [
            ("💬", "Canal", before.channel.mention),
            ("🔗", "Mensagem", f"[Clique para ver]({after.jump_url})"),
            ("🆔", "ID da mensagem", f"`{before.id}`"),
            ("👤", "Autor da mensagem", self._quem(before.author)),
            ("📅", "Mensagem criada", f"<t:{int(before.created_at.timestamp())}:R>"),
        ], autor=before.author, thumb=before.author.display_avatar.url)
        for nome, texto in ((f"{trocar('🗑️')} Antes", before.content), (f"{trocar('✏️')} Depois", after.content)):
            emb.add_field(name=nome, inline=False,
                          value=embeds.destaque(self._cortar(texto, 1000)) if texto else "*Vazio*")

        completo = f"=== ANTES ===\n{before.content}\n\n=== DEPOIS ===\n{after.content}"
        await self._enviar(before.guild, ["msg_edit", "messages"], emb, completo, "mensagem-editada.txt")

    async def _voto(self, user, answer, entrou: bool):
        poll = answer.poll
        msg = poll.message
        if not msg or not msg.guild or user.bot or await self._ignorado(msg.guild, msg.channel):
            return
        emb = embeds.log(
            "Voto Adicionado na Enquete" if entrou else "Voto Removido da Enquete",
            COR_CREATE if entrou else COR_DELETE,
            [("📊", "Pergunta", poll.question), ("👤", "Usuário", self._quem(user)),
             ("✅" if entrou else "❌", "Opção", answer.text), ("🔗", "Mensagem", f"[ir até a enquete]({msg.jump_url})")],
        )
        # linha do tempo só em memória: reiniciar o bot recomeça a contagem
        linha = self._votos.setdefault(msg.id, [])
        linha.append(f"<t:{int(discord.utils.utcnow().timestamp())}:T> {user.mention} {'+' if entrou else '−'} {answer.text}")
        del linha[:-8]
        while len(self._votos) > 200:
            self._votos.popitem(last=False)
        emb.add_field(name="Linha do tempo da votação", value="\n".join(linha)[-1024:], inline=False)
        await self._enviar(msg.guild, ["msg_poll", "messages"], emb)

    @commands.Cog.listener()
    async def on_poll_vote_add(self, user, answer):
        await self._voto(user, answer, True)

    @commands.Cog.listener()
    async def on_poll_vote_remove(self, user, answer):
        await self._voto(user, answer, False)

    # ═══════════════════════════════════════════════════════
    # Membros
    # ═══════════════════════════════════════════════════════
    def _embed_membro(self, titulo, cor, user, linhas=(), autor=None):
        return embeds.log(titulo, cor, [
            ("👤", "Usuário", self._quem(user)), ("🆔", "ID", f"`{user.id}`"), *linhas,
        ], autor=autor, thumb=user.display_avatar.url)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild
        criada = ("📅", "Criado", f"<t:{int(member.created_at.timestamp())}:R>")
        total = ("👥", "Membros", guild.member_count)
        if member.bot:
            entry = await _fetch_executor_safe(guild, discord.AuditLogAction.bot_add, member.id)
            emb = self._embed_membro("Aplicativo Adicionado", COR_CREATE, member, [criada],
                                     autor=entry.user if entry else None)
        else:
            emb = self._embed_membro("Usuário Entrou", COR_CREATE, member, [criada, total])
        await self._enviar(guild, ["mem_join", "members"], emb)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        guild = member.guild
        if any(self._foi_comando(guild.id, member.id, a) for a in ("KICK", "BAN")):
            return
        entry = await _fetch_executor_safe(guild, discord.AuditLogAction.kick, member.id)
        linhas = []
        if member.joined_at:
            linhas.append(("📥", "Ingressou", f"<t:{int(member.joined_at.timestamp())}:R>"))
        cargos = [r.mention for r in member.roles[1:]]
        linhas.append(("🏷️", "Cargos", " ".join(cargos[:20])))
        if entry:
            linhas.append(("📝", "Motivo", (entry.reason or "Não especificado")[:1000]))
        linhas.append(("👥", "Membros", guild.member_count))
        if member.bot:
            titulo = "Aplicativo Removido"
        else:
            titulo = "Usuário Expulso" if entry else "Usuário Saiu"
        emb = self._embed_membro(titulo, COR_DELETE, member, linhas, autor=entry.user if entry else None)
        tipos = ["mod", "mem_leave", "members"] if entry and not member.bot else ["mem_leave", "members"]
        await self._enviar(guild, tipos, emb)

    async def _banimento(self, guild, user, titulo, cor, acao):
        entry = await _fetch_executor_safe(guild, acao, user.id)
        linhas = [("📝", "Motivo", (entry.reason or "Não especificado")[:1000])] if entry else []
        emb = self._embed_membro(titulo, cor, user, linhas, autor=entry.user if entry else None)
        await self._enviar(guild, ["mem_ban" if acao is discord.AuditLogAction.ban else "mem_unban", "mod"], emb)

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user):
        if not self._foi_comando(guild.id, user.id, "BAN"):
            await self._banimento(guild, user, "Usuário Banido", COR_DELETE, discord.AuditLogAction.ban)

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user):
        if not self._foi_comando(guild.id, user.id, "UNBAN"):
            await self._banimento(guild, user, "Usuário Desbanido", COR_CREATE, discord.AuditLogAction.unban)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        guild = after.guild

        if before.timed_out_until != after.timed_out_until:
            if after.timed_out_until and not self._foi_comando(guild.id, after.id, "TIMEOUT"):
                entry = await _fetch_executor_safe(guild, discord.AuditLogAction.member_update, after.id)
                linhas = [("⏳", "Expira em", f"<t:{int(after.timed_out_until.timestamp())}:f>")]
                if entry:
                    linhas.append(("📝", "Motivo", (entry.reason or "Não especificado")[:1000]))
                emb = self._embed_membro("Usuário Silenciado", COR_DELETE, after, linhas,
                                         autor=entry.user if entry else None)
                await self._enviar(guild, ["timeout", "mod"], emb)
            return

        if (before.premium_since is None) != (after.premium_since is None):
            entrou = after.premium_since is not None
            emb = self._embed_membro("Novo Impulso" if entrou else "Impulso Removido",
                                     COR_BOOST if entrou else COR_DELETE, after)
            await self._enviar(guild, "mem_boost", emb)
            return

        if before.roles != after.roles:
            add = [r for r in after.roles if r not in before.roles]
            rem = [r for r in before.roles if r not in after.roles]
            if not add and not rem:
                return
            entry = await _fetch_executor_safe(guild, discord.AuditLogAction.member_role_update, after.id)
            if add and rem:
                titulo, cor = "Cargos Atualizados", COR_UPDATE
            else:
                titulo, cor = ("Cargo Adicionado", COR_CREATE) if add else ("Cargo Removido", COR_DELETE)
            emb = self._embed_membro(titulo, cor, after, [
                ("➕", "Adicionado", " ".join(r.mention for r in add[:40])),
                ("➖", "Removido", " ".join(r.mention for r in rem[:40])),
                ("📝", "Motivo", entry.reason if entry else None),
            ], autor=entry.user if entry else None)
            await self._enviar(guild, ["mem_role_add"] * bool(add) + ["mem_role_remove"] * bool(rem), emb)
            return

        if before.nick != after.nick:
            entry = await _fetch_executor_safe(guild, discord.AuditLogAction.member_update, after.id)
            emb = self._embed_membro("Apelido Atualizado", COR_UPDATE, after,
                                     autor=entry.user if entry else None)
            emb.add_field(name=f"{trocar('🗑️')} Antes", value=before.nick or before.name, inline=True)
            emb.add_field(name=f"{trocar('✏️')} Depois", value=after.nick or after.name, inline=True)
            await self._enviar(guild, "mem_nick", emb)

    @commands.Cog.listener()
    async def on_user_update(self, before: discord.User, after: discord.User):
        """Nome de usuário / nome exibido: vale para todos os servidores em comum."""
        mudou = [(rotulo, a, d) for rotulo, a, d in (
            ("Nome de usuário", before.name, after.name),
            ("Nome exibido", before.global_name, after.global_name),
        ) if a != d]
        if not mudou:
            return
        for guild in after.mutual_guilds:
            emb = self._embed_membro("Nome Atualizado", COR_UPDATE, after)
            for rotulo, a, d in mudou:
                emb.add_field(name=f"{trocar('🗑️')} {rotulo} (antes)", value=discord.utils.escape_markdown(a or "—"), inline=True)
                emb.add_field(name=f"{trocar('✏️')} {rotulo} (depois)", value=discord.utils.escape_markdown(d or "—"), inline=True)
                emb.add_field(name="\u200b", value="\u200b", inline=True)
            await self._enviar(guild, "mem_boost", emb)

    @commands.Cog.listener()
    async def on_poin_sorteio(self, guild, titulo: str, s: dict, autor=None, ganhadores: list[str] | None = None):
        premio = s.get("prize", "?")
        if s.get("message_id"):
            premio = f"[{premio}](https://discord.com/channels/{guild.id}/{s.get('channel_id')}/{s['message_id']})"
        linhas = [
            ("🎁", "Prêmio", premio), ("🆔", "ID", f"`{s.get('id')}`"),
            ("💬", "Canal", f"<#{s['channel_id']}>" if s.get("channel_id") else None),
            ("👮", "Por", self._quem(autor) if autor else None),
        ]
        if ganhadores is not None:
            linhas.append(("🏆", "Ganhadores", " ".join(f"<@{g}>" for g in ganhadores[:40]) or "ninguém participou"))
        cor = COR_DELETE if "Cancelado" in titulo else (COR_CREATE if "Criado" in titulo else COR_UPDATE)
        await self._enviar(guild, ["srv_event", "server"], embeds.log(titulo, cor, linhas, autor=autor))

    # ═══════════════════════════════════════════════════════
    # Servidor (canais, cargos, emojis, convites, tópicos...)
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry):
        autor = entry.user or (self.bot.get_user(entry.user_id) if entry.user_id else None)
        feito = embed_auditoria(entry, autor)
        if not feito:
            return
        emb, tipo = feito
        grupo = ["mod"] if tipo == "mod" else [tipo, "server"]
        await self._enviar(entry.guild, grupo, emb)

    async def _inscricao(self, event, user, entrou: bool):
        if not event.guild:
            return
        emb = embeds.log(
            "Usuário inscrito no evento" if entrou else "Usuário cancelou inscrição no evento",
            COR_CREATE if entrou else COR_DELETE,
            [("📅", "Evento", event.name), ("👤", "Usuário", self._quem(user))],
            thumb=user.display_avatar.url,
        )
        await self._enviar(event.guild, ["srv_event", "server"], emb)

    @commands.Cog.listener()
    async def on_scheduled_event_user_add(self, event, user):
        await self._inscricao(event, user, True)

    @commands.Cog.listener()
    async def on_scheduled_event_user_remove(self, event, user):
        await self._inscricao(event, user, False)

    # ═══════════════════════════════════════════════════════
    # Voz e níveis
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before, after):
        if member.bot or before.channel == after.channel:
            return

        canal = after.channel or before.channel
        if await self._ignorado(member.guild, canal):
            return
        linhas = [("👤", "Usuário", self._quem(member))]
        if before.channel and after.channel:
            titulo, cor = "Usuário Mudou de Canal", COR_UPDATE
            linhas.append(("🔀", "Canal", f"{before.channel.mention} → {after.channel.mention}"))
        else:
            titulo, cor = (("Usuário Entrou no Canal", COR_CREATE) if after.channel
                           else ("Usuário Saiu do Canal", COR_DELETE))
            linhas.append(("🔊", "Canal", canal.mention))
        linhas.append(("👥", "Usuários", f"{len(canal.members)}/{getattr(canal, 'user_limit', 0) or '∞'}"))
        emb = embeds.log(titulo, cor, linhas, thumb=member.display_avatar.url)
        tipo = "voice_move" if before.channel and after.channel else "voice_join" if after.channel else "voice_leave"
        await self._enviar(member.guild, tipo, emb)

    @commands.Cog.listener()
    async def on_poin_level_up(
        self, guild: discord.Guild, member: discord.Member,
        channel: discord.TextChannel, novo_nivel: int, settings: dict,
    ):
        emb = self._embed_membro("Subida de Nível", COR_CREATE, member, [("📊", "Novo nível", novo_nivel)])
        await self._enviar(guild, "leveling", emb)

    async def log_mod_action(
        self, guild: discord.Guild, autor, alvo, acao: str,
        motivo: str, duracao: str = None, *, caso: int | None = None, prova: str | None = None,
    ):
        titulo, cor, tipos = {
            "WARN": ("⚠️ Membro Advertido", COR_EDIT, ["mod"]),
            "TIMEOUT": ("🔇 Membro Silenciado", COR_DELETE, ["timeout", "mod"]),
            "UNTIMEOUT": ("🔊 Castigo Removido", COR_CREATE, ["timeout", "mod"]),
            "KICK": ("👢 Membro Expulso", COR_DELETE, ["mod", "mem_leave", "members"]),
            "BAN": ("🔨 Membro Banido", COR_DELETE, ["mem_ban", "mod"]),
            "UNBAN": ("🔓 Membro Desbanido", COR_CREATE, ["mem_unban", "mod"]),
        }.get(acao, (f"Moderação: {acao}", COR_DELETE, ["mod"]))
        avatar = getattr(alvo, "display_avatar", None)
        emb = embeds.log(titulo, cor, [
            ("👤", "Usuário", self._quem(alvo) if hasattr(alvo, "mention") else alvo),
            ("🆔", "ID", f"`{alvo.id}`" if hasattr(alvo, "id") else None),
            ("📋", "Caso", f"`#{caso}`" if caso else None),
            ("👮", "Moderador", getattr(autor, "mention", f"<@{autor}>")),
            ("⏳", "Duração", duracao),
            ("📝", "Motivo", motivo or "Não especificado"),
        ], autor=autor, thumb=avatar.url if avatar else None)
        if prova:
            emb.set_image(url=prova)
        await self._enviar(guild, tipos, emb)


async def setup(bot):
    await bot.add_cog(LoggingCog(bot))
