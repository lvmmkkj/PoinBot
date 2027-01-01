# cogs/moderation/automod.py
import logging
import re
import time
from collections import defaultdict
from datetime import datetime, timezone, timedelta

import discord
import regex
from discord.ext import commands

from shared import mensagens as msgs
from shared.cache import TTLCache
from shared.protecoes import Disjuntor, e_da_equipe
from utils import embeds
from utils.emojis_app import texto_original

logger = logging.getLogger(__name__)

_REGEX_CACHE: TTLCache = TTLCache(ttl=3600, max_size=1_000)
_MISSING = object()
_MAX_REGEX_LEN = 300

# "\" vale como "/" no navegador: "site-ruim.com\@youtube.com" abre o site-ruim
_URL_RE = re.compile(r"https?://([^\s/\\?#<>]+)", re.IGNORECASE)
_INVITE_RE = re.compile(
    r"(?:discord(?:app)?\.com/invite|discord\.(?:gg|io|me|li))/[\w-]+", re.IGNORECASE,
)
_PHISHING_RE = re.compile(
    r"(steamcommun[il1]ty|steamcomunlty|stearncommunity|discord-nitro|discordnitro|"
    r"dlscord|disc0rd|discorcl|free-nitro|nitro-free|nitro\.gift|gift-nitro|"
    r"discord-gift|discordgift|nitro-discord)",
    re.IGNORECASE,
)
_ZALGO_RE = re.compile(r"[\u0300-\u036f\u0483-\u0489\u1ab0-\u1aff\u20d0-\u20ff]{3,}")


def _safe_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _ids(values) -> set[str]:
    """Normaliza listas de IDs vindas do painel (int ou str) para set[str]."""
    return {str(v) for v in (values or [])}


def _host_permitido(host: str, whitelist: list[str]) -> bool:
    """True se o domínio (ou um subdomínio dele) está na whitelist."""
    # tira pontuação/markdown colados no link: "(https://youtube.com)." não é outro site
    host = host.lower().split("@")[-1].split(":")[0].rstrip(".,;!)]}*_~|`\"'")
    for w in whitelist:
        w = w.lower().removeprefix("https://").removeprefix("http://").strip("/")
        w = w.removeprefix("www.")
        if host == w or host.endswith("." + w):
            return True
    return False


def _convite_permitido(convite: str, whitelist: list[str]) -> bool:
    """Compara o código exato: "abc" na lista não libera "discord.gg/abc-golpe"."""
    codigo = convite.split("/")[-1]
    return any(w.rstrip("/").split("/")[-1] == codigo for w in whitelist)


def _compiled(pattern: str) -> regex.Pattern | None:
    """Compila e cacheia regex. Retorna None se inválida."""
    if not pattern or len(pattern) > _MAX_REGEX_LEN:
        return None
    cached = _REGEX_CACHE.get(pattern, _MISSING)
    if cached is not _MISSING:
        return cached
    try:
        compiled = regex.compile(pattern, regex.IGNORECASE)
    except regex.error as e:
        logger.warning("[AutoMod] Regex inválida (%r): %s", pattern, e)
        compiled = None
    _REGEX_CACHE.set(pattern, compiled)
    return compiled


class AutoMod(commands.Cog):
    CACHE_CLEANUP_INTERVAL = 300
    CACHE_MAX_AGE = 60
    ESCALATION_COOLDOWN = 60

    def __init__(self, bot):
        self._disjuntor = Disjuntor()
        self._pausa_avisada = TTLCache(ttl=600, max_size=10_000)
        self.bot = bot
        self.db = bot.db
        # Chave (guild_id, user_id): spam em um servidor não conta em outro
        self.message_cache: dict[tuple[int, int], list[dict]] = defaultdict(list)
        self._last_cleanup = time.time()
        self._escalation_cooldowns = TTLCache(ttl=self.ESCALATION_COOLDOWN, max_size=10_000)

    def _cleanup_cache_if_needed(self) -> None:
        """Remove mensagens antigas do cache e usuários inativos (fix memory leak)."""
        now = time.time()
        if now - self._last_cleanup < self.CACHE_CLEANUP_INTERVAL:
            return

        self._last_cleanup = now
        cutoff = now - self.CACHE_MAX_AGE

        empty_users = []
        for user_id, msgs in self.message_cache.items():
            self.message_cache[user_id] = [m for m in msgs if m["time"] >= cutoff]
            if not self.message_cache[user_id]:
                empty_users.append(user_id)

        for uid in empty_users:
            del self.message_cache[uid]

    async def _get_config(self, guild_id: str) -> dict:
        settings = await self.db.get_guild_settings(guild_id)
        if not settings or "automod_config" not in settings:
            return {}
        return settings.get("automod_config") or {}

    def _pode_remover(self, member: discord.Member) -> bool:
        """Freio do AutoMod: nunca remove a equipe, nem vários membros de uma vez."""
        if e_da_equipe(member):
            return False
        if self._disjuntor.permitir(member.guild.id):
            return True
        logger.warning("[AutoMod] disjuntor: expulsões/bans pausados em %s", member.guild.id)
        return False

    async def _avisar_pausa(self, member: discord.Member, config: dict) -> None:
        """A equipe precisa saber que o freio segurou a punição (um aviso a cada 10 min)."""
        guild = member.guild
        canal = guild.get_channel(_safe_int(config.get("alert_channel_id") or config.get("log_channel_id"), 0))
        if not canal or self._pausa_avisada.get(str(guild.id)) is not None:
            return
        self._pausa_avisada.set(str(guild.id), True)
        try:
            await canal.send(embed=embeds.warn(
                "Muitas expulsões e banimentos em 1 minuto: pausei as próximas do AutoMod por segurança. "
                f"{member.mention} **não** foi removido(a). Confira se há um ataque ou uma regra agressiva demais.",
                title="AutoMod em pausa",
            ), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            logger.warning("[AutoMod] aviso de pausa %s: %s", guild.id, e)

    def _check_ignored(
        self, config: dict, mod_config: dict,
        member: discord.Member, channel,
    ) -> bool:
        if member.guild_permissions.administrator:
            return True

        role_ids = {str(r.id) for r in member.roles}
        canais = {str(channel.id)}
        parent_id = getattr(channel, "parent_id", None)
        if parent_id:  # tópicos herdam a configuração do canal pai
            canais.add(str(parent_id))

        if role_ids & _ids(config.get("global_ignore_roles")):
            return True
        if canais & _ids(config.get("global_ignore_channels")):
            return True
        if role_ids & _ids(mod_config.get("ignore_roles")):
            return True
        if canais & _ids(mod_config.get("ignore_channels")):
            return True
        return False

    async def _check_escalation(
        self, guild: discord.Guild, member: discord.Member, config: dict,
    ) -> None:
        rules = config.get("escalation_rules", [])
        if not rules or not config.get("escalation_enabled"):
            return

        cooldown_key = f"esc:{guild.id}:{member.id}"
        if self._escalation_cooldowns.get(cooldown_key) is not None:
            return
        self._escalation_cooldowns.set(cooldown_key, True)

        try:
            res = await self.db._run(
                lambda: self.bot.supabase.table("user_infractions")
                .select("created_at")
                .eq("guild_id", str(guild.id))
                .eq("user_id", str(member.id))
                .eq("type", "WARN")
                .order("created_at", desc=True).execute()
            )
            warns = res.data or []
        except Exception as e:
            logger.warning("[AutoMod Escalation] Erro ao buscar advertências: %s", e)
            return

        now = datetime.now(timezone.utc)
        multipliers = {"minutes": 1, "hours": 60, "days": 1440}

        for rule in rules:
            time_unit = rule.get("time_unit", "hours")
            time_val = _safe_int(rule.get("time"), 24)
            timeframe_minutes = time_val * multipliers.get(time_unit, 60)

            recent_warns = 0
            for w in warns:
                try:
                    w_time = datetime.fromisoformat(w["created_at"].replace("Z", "+00:00"))
                    diff = (now - w_time).total_seconds() / 60
                    if diff <= timeframe_minutes:
                        recent_warns += 1
                except Exception:
                    pass

            if recent_warns < _safe_int(rule.get("warns"), 3):
                continue

            action = rule.get("action", "timeout")
            applied = False

            if action == "timeout":
                dur_val = _safe_int(rule.get("duration"), 1)
                dur_unit = rule.get("duration_unit", "hours")
                # Discord limita o timeout a 28 dias
                duration_minutes = max(1, min(40320, dur_val * multipliers.get(dur_unit, 60)))
                try:
                    await member.timeout(
                        timedelta(minutes=duration_minutes),
                        reason="AutoMod: Excesso de advertências",
                    )
                    applied = True
                except Exception as e:
                    logger.warning("[AutoMod] Erro timeout escalonamento: %s", e)

            elif action in ("kick", "ban") and not self._pode_remover(member):
                if not e_da_equipe(member):
                    await self._avisar_pausa(member, config)

            elif action == "kick":
                try:
                    await member.kick(reason="AutoMod: Excesso de advertências")
                    applied = True
                except Exception as e:
                    logger.warning("[AutoMod] Erro kick escalonamento: %s", e)

            elif action == "ban":
                try:
                    await member.ban(reason="AutoMod: Excesso de advertências")
                    applied = True
                except Exception as e:
                    logger.warning("[AutoMod] Erro ban escalonamento: %s", e)

            log_id = config.get("log_channel_id")
            if applied and log_id:
                try:
                    log_chan = guild.get_channel(_safe_int(log_id, 0))
                    if log_chan:
                        emb = embeds.log("AutoMod: Excesso de Advertências", embeds.ERROR, [
                            ("👤", "Usuário", f"@{member.name} ({member.mention})"),
                            ("🆔", "ID", f"`{member.id}`"),
                            ("🛡️", "Ação", action.upper()),
                            ("📝", "Motivo", f"Atingiu {recent_warns} advertências no período."),
                        ], thumb=member.display_avatar.url)
                        with texto_original():
                            await log_chan.send(embed=emb)
                except Exception:
                    pass

            break

    async def _apply_punishment(
        self, message: discord.Message, config: dict,
        mod_config: dict, reason: str,
    ) -> None:
        guild = message.guild
        member = message.author
        actions = mod_config.get("actions", [])
        if {"kick", "ban"} & set(actions) and not self._pode_remover(member):
            actions = [a for a in actions if a not in ("kick", "ban")]
            if not e_da_equipe(member):
                await self._avisar_pausa(member, config)

        if "delete" in actions:
            try:
                await message.delete()
            except discord.HTTPException as e:
                logger.warning("[AutoMod] Erro ao apagar mensagem: %s", e)

        if "warn" in actions:
            mod_cog = self.bot.get_cog("ModeracaoCog")
            if mod_cog and hasattr(mod_cog, "_registrar_infracao"):
                try:
                    await mod_cog._registrar_infracao(
                        str(guild.id), str(member.id), str(self.bot.user.id),
                        "WARN", f"AutoMod: {reason}",
                    )
                    await self._check_escalation(guild, member, config)
                except Exception as e:
                    logger.warning("[AutoMod] Erro ao registrar advertência: %s", e)

        if "timeout" in actions:
            duration = max(1, min(40320, _safe_int(mod_config.get("timeout_duration"), 10)))
            try:
                await member.timeout(timedelta(minutes=duration), reason=f"AutoMod: {reason}")
            except discord.HTTPException as e:
                logger.warning("[AutoMod] Erro ao aplicar timeout: %s", e)

        if "kick" in actions:
            try:
                await member.kick(reason=f"AutoMod: {reason}")
            except discord.HTTPException as e:
                logger.warning("[AutoMod] Erro ao expulsar: %s", e)

        if "ban" in actions:
            try:
                await member.ban(reason=f"AutoMod: {reason}")
            except discord.HTTPException as e:
                logger.warning("[AutoMod] Erro ao banir: %s", e)

        target_id = config.get("alert_channel_id")
        target_channel = (
            message.channel if target_id == "current"
            else (guild.get_channel(_safe_int(target_id, 0)) if target_id else None)
        )

        if target_channel:
            try:
                aviso = await msgs.texto(
                    self.bot.db, guild.id, "automod",
                    usuario=member.mention, motivo=reason, servidor=guild.name,
                ) or (
                    f"<:warning:1566274393787731978> {member.mention}, sua mensagem "
                    f"{'foi removida' if 'delete' in actions else 'quebrou uma regra do servidor'}. "
                    f"Motivo: *{reason}*"
                )
                msg = await target_channel.send(aviso, allowed_mentions=discord.AllowedMentions(
                    everyone=False, roles=False, users=[member]))
                await msg.delete(delay=6)
            except discord.HTTPException:
                pass

        log_id = config.get("log_channel_id")
        if log_id:
            log_chan = guild.get_channel(_safe_int(log_id, 0))
            if log_chan:
                action_names = {
                    "delete": "Apagar", "warn": "Advertir",
                    "timeout": "Castigo Temporário", "kick": "Expulsar", "ban": "Banir",
                }
                translated = [action_names.get(a, a) for a in actions]

                emb = embeds.log("Moderação Automática", embeds.ERROR, [
                    ("👤", "Usuário", f"@{member.name} ({member.mention})"),
                    ("🆔", "ID", f"`{member.id}`"),
                    ("💬", "Canal", message.channel.mention),
                    ("📝", "Motivo", reason),
                    ("🛡️", "Ações", ", ".join(translated) or "Nenhuma"),
                    ("📄", "Conteúdo", message.content[:900]),
                ], thumb=member.display_avatar.url)
                try:
                    with texto_original():
                        await log_chan.send(embed=emb, allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException:
                    pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        await self._analisar(message)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        # O Discord também avisa "edição" quando só carrega a prévia de um link
        if before.content != after.content:
            await self._analisar(after, editada=True)

    async def _analisar(self, message: discord.Message, editada: bool = False):
        if not message.guild or message.author.bot:
            return
        if not message.guild.me.guild_permissions.manage_messages:
            return

        content = message.content or ""
        if not content.strip():
            return

        self._cleanup_cache_if_needed()

        config = await self._get_config(str(message.guild.id))
        if not config.get("enabled", False):
            return

        modules = config.get("modules", {})
        now = time.time()

        if not isinstance(message.author, discord.Member):
            return

        cache_key = (message.guild.id, message.author.id)
        if not editada:
            historico = [m for m in self.message_cache[cache_key] if now - m["time"] < 15]
            historico.append({"time": now, "content": content})
            self.message_cache[cache_key] = historico[-20:]

        for mod_id, mod_config in modules.items():
            if not isinstance(mod_config, dict) or not mod_config.get("enabled"):
                continue
            if editada and mod_id in ("spam", "repeat"):  # editar não é mandar de novo
                continue

            if self._check_ignored(config, mod_config, message.author, message.channel):
                continue

            reason = None

            whitelist = [
                w.strip().lower()
                for w in str(mod_config.get("whitelist") or "").split(",") if w.strip()
            ]

            if mod_id == "link":
                hosts = _URL_RE.findall(content)
                # Compara o DOMÍNIO de cada link (antes, "site-ruim.com/?youtube.com" passava)
                if any(not _host_permitido(h, whitelist) for h in hosts):
                    reason = "Links não permitidos"

            elif mod_id == "invite":
                convites = [c.lower() for c in _INVITE_RE.findall(content)]
                if not all(_convite_permitido(c, whitelist) for c in convites):
                    reason = "Convite do Discord não permitido"

            elif mod_id == "caps" and len(content) >= 10:
                letters = [c for c in content if c.isalpha()]
                limit = _safe_int(mod_config.get("limit"), 70)
                if len(letters) >= 8 and (sum(1 for c in letters if c.isupper()) / len(letters)) * 100 >= limit:
                    reason = "Uso excessivo de Caps Lock"

            elif mod_id == "emoji":
                limit = _safe_int(mod_config.get("limit"), 6)
                if len(re.findall(r"<a?:\w+:\d+>", content)) > limit:
                    reason = f"Excesso de emojis (Máx: {limit})"

            elif mod_id == "newlines":
                limit = _safe_int(mod_config.get("limit"), 10)
                if content.count("\n") > limit:
                    reason = "Excesso de quebras de linha"

            elif mod_id == "mentions":
                limit = _safe_int(mod_config.get("limit"), 5)
                if len(message.raw_mentions) + len(message.raw_role_mentions) > limit:
                    reason = f"Excesso de menções (Máx: {limit})"

            elif mod_id == "repeat":
                user_msgs = [m["content"] for m in self.message_cache[cache_key][-4:-1]]
                if len(user_msgs) == 3 and all(m == content for m in user_msgs):
                    reason = "Mensagem repetida"

            elif mod_id == "zalgo":
                # 3+ marcas combinantes seguidas (1 acento isolado é português normal)
                if _ZALGO_RE.search(content):
                    reason = "Uso de caracteres Zalgo"

            elif mod_id == "phishing":
                # Só analisa os domínios dos links: frases como "ganhei um gift no
                # discord" não são phishing.
                hosts = " ".join(_URL_RE.findall(content))
                if hosts and _PHISHING_RE.search(hosts):
                    reason = "Link de Phishing detectado"

            elif mod_id == "spam":
                timeframe = _safe_int(mod_config.get("timeframe"), 3)
                threshold = max(2, _safe_int(mod_config.get("threshold"), 5))
                user_msgs = [
                    m for m in self.message_cache[cache_key]
                    if now - m["time"] < timeframe
                ]
                if len(user_msgs) >= threshold:
                    reason = "Spam / Flood de mensagens"

            elif mod_id == "words":
                content_lower = content.lower()
                banned = mod_config.get("banned", []) or []

                for word in banned:
                    w = str(word).strip().lower()
                    if w and w in content_lower:
                        reason = f"Palavra proibida: `{w}`"
                        break

                if not reason and mod_config.get("regex"):
                    pattern = _compiled(mod_config["regex"])
                    try:
                        # O limite de tempo impede que a regex de um servidor trave o bot em todos
                        if pattern and pattern.search(content, timeout=0.1):
                            reason = "Padrão Regex suspeito"
                    except TimeoutError:
                        logger.warning("[AutoMod] Regex lenta demais, ignorada (guild=%s)", message.guild.id)

            if reason:
                if mod_id == "spam":
                    # Zera o histórico para não punir de novo a cada mensagem seguinte
                    self.message_cache[cache_key] = []
                await self._apply_punishment(message, config, mod_config, reason)
                break


async def setup(bot):
    await bot.add_cog(AutoMod(bot))