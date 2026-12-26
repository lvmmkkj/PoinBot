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

from utils.rate_limiter import rate_limiter
from utils import embeds

# ═════════════════════════════════════════════════════════
# Constantes
# ═════════════════════════════════════════════════════════
COR_CREATE = embeds.SUCCESS
COR_DELETE = embeds.ERROR
COR_UPDATE = embeds.WARN
COR_INFO = embeds.PRIMARY
COR_BOOST = embeds.PREMIUM
COR_WARN = embeds.PRIMARY
COR_GHOST = embeds.NEUTRAL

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
                    if target_id is None or (entry.target and entry.target.id == target_id):
                        return entry
                    if entry.target is None and target_id:
                        return entry
        except AttributeError:
            async def _inner():
                async for entry in guild.audit_logs(limit=5, action=action):
                    if not _recente(entry):
                        break
                    if target_id is None or (entry.target and entry.target.id == target_id):
                        return entry
                    if entry.target is None and target_id:
                        return entry
                return None
            return await asyncio.wait_for(_inner(), timeout=5.0)
    except (discord.Forbidden, discord.HTTPException, asyncio.TimeoutError):
        pass
    return None


logger = logging.getLogger(__name__)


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
        log_id_raw = (os.getenv("GLOBAL_LOG_CHANNEL_ID") or "").strip()
        if not log_id_raw:
            return
        try:
            log_channel_id = int(log_id_raw)
        except ValueError:
            return

        channel = self.bot.get_channel(log_channel_id)
        if not channel:
            try:
                channel = await self.bot.fetch_channel(log_channel_id)
            except discord.HTTPException:
                return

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
        await rate_limiter.send(channel, embed=emb)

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

    async def _enviar(self, guild: discord.Guild, tipos, embed: discord.Embed, completo: str | None = None):
        """`completo`: texto que não coube no embed, vai anexado como .txt."""
        if not guild:
            return
        if isinstance(tipos, str):
            tipos = [tipos]

        log_channels = await self._get_log_channels(guild)
        for tipo in tipos:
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
                arquivo = discord.File(io.BytesIO(completo.encode("utf-8")), filename="mensagem-completa.txt")

            try:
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

    def _set_footer_author(
        self, embed: discord.Embed, executor,
        fallback_text: str = "Poin · Logs de Auditoria",
    ):
        embed.timestamp = datetime.now(timezone.utc)
        if executor and getattr(executor, "user", None):
            user = executor.user
            embed.set_author(name=f"Por: {user.name}", icon_url=user.display_avatar.url)
            embed.set_footer(text=f"ID do Autor: {user.id} · {fallback_text}")
        else:
            embed.set_footer(text=fallback_text)

    # ═══════════════════════════════════════════════════════
    # Mensagens deletadas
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
        conteudo = cached["content"][:1000].replace("```", "'''")
        emb = discord.Embed(title="<:y_lixeira:1585488771611361433> Mensagem Deletada", color=COR_DELETE)
        emb.set_author(name=cached["author_name"], icon_url=cached["avatar_url"])
        emb.add_field(name="<:y_usuario:1585488784206594089> Autor", value=cached["author_mention"], inline=True)
        emb.add_field(name="<:y_novidades:1585486261278212207> Canal", value=f"<#{payload.channel_id}>", inline=True)
        emb.add_field(
            name="<:y_suporte:1585486277640200262> Conteúdo",
            value=f"```\n{conteudo}\n```" if conteudo else "*Nenhum conteúdo de texto registrado*",
            inline=False,
        )
        if cached["attachments"]:
            emb.add_field(
                name=f"📎 Anexos ({len(cached['attachments'])})",
                value="\n".join(f"`{u.split('?')[0].rsplit('/', 1)[-1][:90]}`" for u in cached["attachments"][:10]),
                inline=False,
            )
        emb.timestamp = datetime.now(timezone.utc)
        emb.set_footer(text=f"ID do Autor: {cached['author_id']}")
        completo = cached["content"] if len(cached["content"]) > 1000 else None
        await self._enviar(guild, ["msg_delete", "messages"], emb, completo)

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        guild = message.guild
        deletado_por = None

        if guild.me and message.author.id == guild.me.id:
            deletado_por = "O próprio Bot"
        else:
            entry = await _fetch_executor_safe(
                guild, discord.AuditLogAction.message_delete, message.author.id,
            )
            if entry and entry.user and self._exclusao_nova(entry, message.channel.id):
                bot_id = self.bot.user.id if self.bot.user else None
                if entry.user.id == bot_id:
                    deletado_por = "<:y_mod:1585486258589802517> AutoMod (Filtro Automático)"
                else:
                    deletado_por = entry.user.name
            if not deletado_por:
                deletado_por = "autor ou não identificado"

        is_ghost = bool(message.mention_everyone or message.mentions)

        conteudo_original = message.content
        anexos_lista = [a.url for a in message.attachments]

        if not conteudo_original and not anexos_lista:
            cached = await self.message_cache.pop(message.channel.id, message.id)
            if cached:
                conteudo_original = cached["content"]
                anexos_lista = cached["attachments"]

        emb = discord.Embed(
            title="👻 Mensagem Fantasma Deletada" if is_ghost else "<:y_lixeira:1585488771611361433> Mensagem Deletada",
            color=COR_GHOST if is_ghost else COR_DELETE,
        )
        emb.set_author(name=message.author.name, icon_url=message.author.display_avatar.url)
        emb.add_field(name="<:y_usuario:1585488784206594089> Autor", value=message.author.mention, inline=True)
        emb.add_field(name="<:y_novidades:1585486261278212207> Canal", value=message.channel.mention, inline=True)

        conteudo = (
            conteudo_original[:1000] + "..."
            if len(conteudo_original) > 1000
            else conteudo_original
        ).replace("```", "'''")
        emb.add_field(
            name="<:y_suporte:1585486277640200262> Conteúdo",
            value=f"```\n{conteudo}\n```" if conteudo else "*Nenhum conteúdo de texto registrado*",
            inline=False,
        )

        if is_ghost:
            mencoes = [
                ("`@everyone` / `@here`" if message.mention_everyone else "")
            ]
            if message.mentions:
                mencoes.append(" ".join(u.mention for u in message.mentions[:5]))
            emb.add_field(
                name="<:y_novidades:1585486261278212207> Menções Detectadas",
                value=" ".join(filter(None, mencoes)),
                inline=False,
            )

        if anexos_lista:
            emb.add_field(
                name=f"📎 Anexos ({len(anexos_lista)})",
                value="\n".join(f"`{url.split('?')[0].rsplit('/', 1)[-1][:90]}`" for url in anexos_lista[:10]),
                inline=False,
            )

        emb.timestamp = datetime.now(timezone.utc)
        emb.set_footer(
            text=f"ID do Autor: {message.author.id} · Deletado por: {deletado_por}"
        )

        completo = conteudo_original if len(conteudo_original) > 1000 else None
        await self._enviar(guild, ["msg_delete", "messages"], emb, completo)

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages: list[discord.Message]):
        if not messages or not messages[0].guild:
            return
        guild = messages[0].guild
        canal = messages[0].channel

        linhas_recuperadas = []
        for msg in messages:
            conteudo = msg.content
            if not conteudo:
                cached = await self.message_cache.pop(canal.id, msg.id)
                if cached:
                    conteudo = cached["content"]

            autor_nome = msg.author.name if not msg.author.bot else "Bot"
            texto_msg = f"• **{autor_nome}**: {conteudo or '*[Sem texto]*'}"
            linhas_recuperadas.append(texto_msg)

        resumo_conteudo = "\n".join(linhas_recuperadas[:8]).replace("```", "'''")[:950]
        if len(linhas_recuperadas) > 8:
            resumo_conteudo += (
                f"\n*... e mais {len(linhas_recuperadas) - 8} mensagem(ns).*"
            )

        entry = await _fetch_executor_safe(
            guild, discord.AuditLogAction.message_bulk_delete,
        )

        emb = discord.Embed(
            title="🧹 Limpeza em Massa de Mensagens",
            description=f"Foram limpas **{len(messages)}** mensagens em {canal.mention}.",
            color=COR_DELETE,
        )

        if resumo_conteudo:
            emb.add_field(
                name="<:y_docs:1585486252973625426> Conteúdo Recuperado do Cache",
                value=f"```{resumo_conteudo}```",
                inline=False,
            )

        self._set_footer_author(emb, entry, "Poin Bulk Logger")
        tudo = "\n".join(linhas_recuperadas)
        completo = tudo if len(linhas_recuperadas) > 8 or len(tudo) > 950 else None
        await self._enviar(guild, ["msg_bulk", "messages"], emb, completo)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.author.bot or not before.guild or before.content == after.content:
            return

        guild = before.guild
        emb = discord.Embed(
            title="<:y_editar:1585488781035708517> Mensagem Editada", color=COR_UPDATE, url=after.jump_url,
        )
        emb.set_author(name=before.author.name, icon_url=before.author.display_avatar.url)
        emb.add_field(name="<:y_usuario:1585488784206594089> Autor", value=before.author.mention, inline=True)
        emb.add_field(name="<:y_novidades:1585486261278212207> Canal", value=before.channel.mention, inline=True)

        antes = (
            before.content[:500] + "..."
            if len(before.content) > 500
            else before.content
        )
        depois = (
            after.content[:500] + "..."
            if len(after.content) > 500
            else after.content
        )

        emb.add_field(name="📤 Antes", value=f"```\n{antes.replace('```', "'''") or '*Vazio*'}\n```", inline=False)
        emb.add_field(name="<:y_caixa:1585488828825731133> Depois", value=f"```\n{depois.replace('```', "'''") or '*Vazio*'}\n```", inline=False)

        emb.timestamp = datetime.now(timezone.utc)
        emb.set_footer(text=f"ID do Autor: {before.author.id} · Poin Message Logger")
        completo = None
        if max(len(before.content), len(after.content)) > 500:
            completo = f"=== ANTES ===\n{before.content}\n\n=== DEPOIS ===\n{after.content}"
        await self._enviar(guild, ["msg_edit", "messages"], emb, completo)

    # ═══════════════════════════════════════════════════════
    # Membros
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild
        if member.bot:
            entry = await _fetch_executor_safe(
                guild, discord.AuditLogAction.bot_add, member.id,
            )
            emb = discord.Embed(title="<:y_bot:1585488834827784343> Bot Adicionado ao Servidor", color=COR_CREATE)
            emb.set_thumbnail(url=member.display_avatar.url)
            emb.add_field(
                name="<:y_bot:1585488834827784343> Bot", value=f"{member.mention}\n`{member.id}`", inline=True,
            )
            self._set_footer_author(emb, entry, "Poin Security Logger")
            return await self._enviar(guild, ["mem_join", "members"], emb)

        emb = discord.Embed(title="<:y_caixa:1585488828825731133> Novo Membro Entrou", color=COR_CREATE)
        emb.set_thumbnail(url=member.display_avatar.url)
        emb.add_field(
            name="<:y_usuario:1585488784206594089> Membro", value=f"{member.mention}\n`{member.id}`", inline=True,
        )
        emb.add_field(
            name="📅 Conta Criada",
            value=f"<t:{int(member.created_at.timestamp())}:R>",
            inline=True,
        )
        emb.add_field(
            name="<:y_usuario:1585488784206594089> Total de Membros", value=f"`{guild.member_count}`", inline=True,
        )
        emb.timestamp = datetime.now(timezone.utc)
        emb.set_footer(text=f"ID do Membro: {member.id} · Poin Member Logger")
        await self._enviar(guild, ["mem_join", "members"], emb)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        guild = member.guild
        if member.bot:
            entry = await _fetch_executor_safe(
                guild, discord.AuditLogAction.kick, member.id,
            )
            emb = discord.Embed(title="<:y_bot:1585488834827784343> Bot Removido", color=COR_DELETE)
            emb.add_field(
                name="<:y_bot:1585488834827784343> Bot", value=f"`{member.name}`\n`{member.id}`", inline=True,
            )
            if entry and entry.reason:
                emb.add_field(name="<:y_docs:1585486252973625426> Motivo", value=f"`{entry.reason}`", inline=False)
            self._set_footer_author(emb, entry, "Poin Security Logger")
            return await self._enviar(guild, ["mem_leave", "members"], emb)

        entry = await _fetch_executor_safe(
            guild, discord.AuditLogAction.kick, member.id,
        )
        is_kick = entry is not None

        emb = discord.Embed(
            title="👢 Membro Expulso (Kick)" if is_kick else "📤 Membro Saiu",
            color=COR_DELETE,
        )
        emb.set_thumbnail(url=member.display_avatar.url)
        emb.add_field(
            name="<:y_usuario:1585488784206594089> Membro", value=f"{member.mention}\n`{member.id}`", inline=True,
        )
        if is_kick:
            emb.add_field(
                name="<:y_docs:1585486252973625426> Motivo",
                value=f"`{(entry.reason or 'Não especificado')[:1000]}`",
                inline=False,
            )

        cargos = [r.mention for r in member.roles[1:]]
        if cargos:
            emb.add_field(
                name="🏷️ Cargos Anteriores",
                value=" ".join(cargos[:10]),
                inline=False,
            )

        self._set_footer_author(emb, entry, "Poin Member Logger")
        tipos = ["mod", "mem_leave", "members"] if is_kick else ["mem_leave", "members"]
        await self._enviar(guild, tipos, emb)

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user):
        entry = await _fetch_executor_safe(
            guild, discord.AuditLogAction.ban, user.id,
        )
        emb = discord.Embed(title="🔨 Membro Banido", color=COR_DELETE)
        emb.set_thumbnail(url=user.display_avatar.url)
        emb.add_field(
            name="<:y_usuario:1585488784206594089> Usuário", value=f"{user.mention}\n`{user.id}`", inline=True,
        )
        if entry:
            emb.add_field(
                name="<:y_docs:1585486252973625426> Motivo",
                value=f"`{(entry.reason or 'Não especificado')[:1000]}`",
                inline=True,
            )
        self._set_footer_author(emb, entry, "Poin Moderation Logger")
        await self._enviar(guild, ["mem_ban", "mod"], emb)

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user):
        entry = await _fetch_executor_safe(
            guild, discord.AuditLogAction.unban, user.id,
        )
        emb = discord.Embed(title="🔓 Membro Desbanido", color=COR_CREATE)
        emb.set_thumbnail(url=user.display_avatar.url)
        emb.add_field(
            name="<:y_usuario:1585488784206594089> Usuário", value=f"{user.mention}\n`{user.id}`", inline=True,
        )
        if entry:
            emb.add_field(
                name="<:y_docs:1585486252973625426> Motivo",
                value=f"`{(entry.reason or 'Não especificado')[:1000]}`",
                inline=True,
            )
        self._set_footer_author(emb, entry, "Poin Moderation Logger")
        await self._enviar(guild, ["mem_ban", "mod"], emb)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        guild = after.guild

        if before.timed_out_until != after.timed_out_until:
            if after.timed_out_until:
                entry = await _fetch_executor_safe(
                    guild, discord.AuditLogAction.member_update, after.id,
                )
                emb = discord.Embed(title="🔇 Membro Mutado (Timeout)", color=COR_WARN)
                emb.add_field(
                    name="<:y_usuario:1585488784206594089> Membro",
                    value=f"{after.mention}\n`{after.id}`", inline=True,
                )
                emb.add_field(
                    name="<:y_tempo:1585488774459039787> Expira em",
                    value=f"<t:{int(after.timed_out_until.timestamp())}:F>",
                    inline=True,
                )
                if entry:
                    emb.add_field(
                        name="<:y_docs:1585486252973625426> Motivo",
                        value=f"`{(entry.reason or 'Não especificado')[:1000]}`",
                        inline=False,
                    )
                self._set_footer_author(emb, entry, "Poin Moderation Logger")
                await self._enviar(guild, ["timeout", "mod"], emb)
            return

        if before.premium_since is None and after.premium_since is not None:
            emb = discord.Embed(title="<:y_gema:1585488812648173610> Novo Impulsionador (Boost)", color=COR_BOOST)
            emb.set_thumbnail(url=after.display_avatar.url)
            emb.add_field(
                name="<:y_usuario:1585488784206594089> Membro",
                value=f"{after.mention}\n`{after.id}`", inline=False,
            )
            emb.timestamp = datetime.now(timezone.utc)
            emb.set_footer(text=f"ID: {after.id} · Poin Boost Logger")
            await self._enviar(guild, ["mem_update", "members"], emb)
            return

        if before.premium_since is not None and after.premium_since is None:
            emb = discord.Embed(title="<:y_gema:1585488812648173610> Impulso Removido", color=COR_DELETE)
            emb.set_thumbnail(url=after.display_avatar.url)
            emb.add_field(
                name="<:y_usuario:1585488784206594089> Membro",
                value=f"{after.mention}\n`{after.id}`", inline=False,
            )
            emb.timestamp = datetime.now(timezone.utc)
            emb.set_footer(text=f"ID: {after.id} · Poin Boost Logger")
            await self._enviar(guild, ["mem_update", "members"], emb)
            return

        if before.roles != after.roles:
            add = [r for r in after.roles if r not in before.roles]
            rem = [r for r in before.roles if r not in after.roles]

            if not add and not rem:
                return

            entry = await _fetch_executor_safe(
                guild, discord.AuditLogAction.member_role_update, after.id,
            )
            emb = discord.Embed(title="🏷️ Cargos de Membro Alterados", color=COR_UPDATE)
            emb.add_field(
                name="<:y_usuario:1585488784206594089> Membro",
                value=f"{after.mention}\n`{after.id}`", inline=False,
            )
            if add:
                emb.add_field(
                    name="<:y_helper:1585486256023011338> Cargos Adicionados",
                    value=" ".join(r.mention for r in add[:40]),
                    inline=True,
                )
            if rem:
                emb.add_field(
                    name="➖ Cargos Removidos",
                    value=" ".join(r.mention for r in rem[:40]),
                    inline=True,
                )
            self._set_footer_author(emb, entry, "Poin Roles Logger")
            await self._enviar(guild, ["mem_update", "members"], emb)
            return

        if before.nick != after.nick:
            entry = await _fetch_executor_safe(
                guild, discord.AuditLogAction.member_update, after.id,
            )
            emb = discord.Embed(title="<:y_editar:1585488781035708517> Apelido Alterado", color=COR_UPDATE)
            emb.add_field(
                name="<:y_usuario:1585488784206594089> Membro",
                value=f"{after.mention}\n`{after.id}`", inline=True,
            )
            emb.add_field(
                name="📤 Antes",
                value=f"`{before.nick or before.name}`", inline=True,
            )
            emb.add_field(
                name="<:y_caixa:1585488828825731133> Depois",
                value=f"`{after.nick or after.name}`", inline=True,
            )
            self._set_footer_author(emb, entry, "Poin Profile Logger")
            await self._enviar(guild, ["mem_update", "members"], emb)

    # ═══════════════════════════════════════════════════════
    # Servidor
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        guild = channel.guild
        entry = await _fetch_executor_safe(
            guild, discord.AuditLogAction.channel_create,
        )
        emb = discord.Embed(title="📁 Canal Criado", color=COR_CREATE)
        emb.add_field(name="<:y_novidades:1585486261278212207> Canal", value=channel.mention, inline=True)
        emb.add_field(name="<:y_dev:1585486250889056326> Tipo", value=str(channel.type).title(), inline=True)
        self._set_footer_author(emb, entry, "Poin Server Logger")
        await self._enviar(guild, ["srv_channel", "server"], emb)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        guild = channel.guild
        entry = await _fetch_executor_safe(
            guild, discord.AuditLogAction.channel_delete,
        )
        emb = discord.Embed(title="<:y_lixeira:1585488771611361433> Canal Deletado", color=COR_DELETE)
        emb.add_field(name="📌 Nome", value=f"`#{channel.name}`", inline=True)
        emb.add_field(name="<:y_dev:1585486250889056326> Tipo", value=str(channel.type).title(), inline=True)
        self._set_footer_author(emb, entry, "Poin Server Logger")
        await self._enviar(guild, ["srv_channel", "server"], emb)

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        guild = role.guild
        entry = await _fetch_executor_safe(
            guild, discord.AuditLogAction.role_create, role.id,
        )
        emb = discord.Embed(title="<:y_parceiro:1585486266441662474> Cargo Criado", color=COR_CREATE)
        emb.add_field(name="🏷️ Cargo", value=role.mention, inline=True)
        emb.add_field(name="🎨 Cor", value=str(role.color), inline=True)
        emb.add_field(name="🆔 ID", value=f"`{role.id}`", inline=True)
        self._set_footer_author(emb, entry, "Poin Role Logger")
        await self._enviar(guild, ["srv_role", "server"], emb)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        guild = role.guild
        entry = await _fetch_executor_safe(
            guild, discord.AuditLogAction.role_delete, role.id,
        )
        emb = discord.Embed(title="<:y_lixeira:1585488771611361433> Cargo Deletado", color=COR_DELETE)
        emb.add_field(name="📌 Nome", value=f"`{role.name}`", inline=True)
        emb.add_field(name="🎨 Cor", value=str(role.color), inline=True)
        emb.add_field(name="🆔 ID", value=f"`{role.id}`", inline=True)
        self._set_footer_author(emb, entry, "Poin Role Logger")
        await self._enviar(guild, ["srv_role", "server"], emb)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before, after):
        if member.bot:
            return
        guild = member.guild

        if before.channel is None and after.channel is not None:
            emb = discord.Embed(title="<:y_som:1585488837625520163> Entrou no Canal de Voz", color=COR_CREATE)
            emb.add_field(
                name="<:y_usuario:1585488784206594089> Membro",
                value=f"{member.mention}\n`{member.id}`", inline=True,
            )
            emb.add_field(name="<:y_novidades:1585486261278212207> Canal", value=after.channel.mention, inline=True)
            emb.timestamp = datetime.now(timezone.utc)
            emb.set_footer(text=f"ID: {member.id} · Poin Voice Logger")
            await self._enviar(guild, "voice", emb)
        elif before.channel is not None and after.channel is None:
            emb = discord.Embed(title="🔇 Saiu do Canal de Voz", color=COR_DELETE)
            emb.add_field(
                name="<:y_usuario:1585488784206594089> Membro",
                value=f"{member.mention}\n`{member.id}`", inline=True,
            )
            emb.add_field(name="<:y_novidades:1585486261278212207> Canal", value=before.channel.mention, inline=True)
            emb.timestamp = datetime.now(timezone.utc)
            emb.set_footer(text=f"ID: {member.id} · Poin Voice Logger")
            await self._enviar(guild, "voice", emb)

    @commands.Cog.listener()
    async def on_poin_level_up(
        self, guild: discord.Guild, member: discord.Member,
        channel: discord.TextChannel, novo_nivel: int, settings: dict,
    ):
        emb = discord.Embed(title="<:y_festa:1585488798400122950> Subida de Nível", color=COR_CREATE)
        emb.set_thumbnail(url=member.display_avatar.url)
        emb.add_field(
            name="<:y_usuario:1585488784206594089> Membro",
            value=f"{member.mention}\n`{member.id}`", inline=True,
        )
        emb.add_field(name="<:y_grafico:1585488787985797170> Novo Nível", value=f"`{novo_nivel}`", inline=True)
        emb.timestamp = datetime.now(timezone.utc)
        emb.set_footer(text=f"ID: {member.id} · Poin Level Logger")
        await self._enviar(guild, "leveling", emb)

    async def log_mod_action(
        self, guild: discord.Guild, autor, alvo, acao: str,
        motivo: str, duracao: str = None,
    ):
        cor = COR_DELETE
        if "WARN" in acao:
            cor = COR_WARN
        elif "UNBAN" in acao:
            cor = COR_CREATE
        elif "TIMEOUT" in acao:
            cor = COR_UPDATE

        emb = discord.Embed(title=f"<:y_mod:1585486258589802517> Ação de Moderação: {acao}", color=cor)
        emb.add_field(
            name="👮 Moderador",
            value=(
                f"{autor.mention if hasattr(autor, 'mention') else autor}\n"
                f"`{getattr(autor, 'id', '?' )}`"
            ),
            inline=True,
        )
        emb.add_field(
            name="🎯 Alvo",
            value=(
                f"{alvo.mention if hasattr(alvo, 'mention') else alvo}\n"
                f"`{getattr(alvo, 'id', '?' )}`"
            ),
            inline=True,
        )
        if duracao:
            emb.add_field(name="<:y_tempo:1585488774459039787> Duração", value=duracao, inline=True)
        emb.add_field(name="<:y_docs:1585486252973625426> Motivo", value=motivo or "Não especificado", inline=False)

        if hasattr(autor, "display_avatar"):
            emb.set_author(name=f"Por: {autor.name}", icon_url=autor.display_avatar.url)

        emb.timestamp = datetime.now(timezone.utc)
        emb.set_footer(text=f"ID do Autor: {getattr(autor, 'id', '?')} · Poin Mod System")
        await self._enviar(guild, "mod", emb)


async def setup(bot):
    await bot.add_cog(LoggingCog(bot))