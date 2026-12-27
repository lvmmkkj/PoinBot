# cogs/moderation/moderation.py
"""Sistema de moderação completo com resposta visual V2."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone, timedelta

import discord
from discord import app_commands, ui
from discord.ext import commands

from shared import mensagens as msgs
from utils import embeds, components as comp

logger = logging.getLogger(__name__)

# Limite do Discord para o "reason" do registro de auditoria é 512
Motivo = app_commands.Range[str, 1, 400]

_APAGAR_CHOICES = [
    app_commands.Choice(name="Não apagar", value=0),
    app_commands.Choice(name="Última hora", value=3600),
    app_commands.Choice(name="Últimas 24 horas", value=86400),
    app_commands.Choice(name="Últimos 7 dias", value=604800),
]


def _fmt_reason(reason: str | None, default: str = "Não especificado") -> str:
    """Normaliza reason pra exibição segura (nunca None)."""
    if reason is None:
        return default
    txt = str(reason).strip()
    return txt or default


def _fmt_date(iso: str | None) -> str:
    """Formata ISO para timestamp relativo do Discord, tolerando None."""
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return f"<t:{int(dt.timestamp())}:d>"
    except ValueError:
        return str(iso)[:10]


def _audit(autor: discord.abc.User, motivo: str) -> str:
    """Reason do audit log com o moderador (o Discord mostra só o bot)."""
    return f"{autor} ({autor.id}): {motivo}"[:512]


def _fmt_duracao(minutos: int) -> str:
    d, resto = divmod(minutos, 1440)
    h, m = divmod(resto, 60)
    partes = []
    if d:
        partes.append(f"{d}d")
    if h:
        partes.append(f"{h}h")
    if m or not partes:
        partes.append(f"{m}min")
    return " ".join(partes)


PUNITIVOS = {"banir", "expulsar", "silenciar", "advertir"}


class TribunalBloqueio(app_commands.CheckFailure):
    """Tribunal ativo: só cargos superiores punem direto."""


class ModeracaoCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        cmd = interaction.command
        if not interaction.guild or not cmd or cmd.name not in PUNITIVOS:
            return True
        tribunal = self.bot.get_cog("TribunalCog")
        if tribunal and not await tribunal.pode_punir_direto(interaction.user):
            raise TribunalBloqueio()
        return True

    # ═══════════════════════════════════════════════════════
    # Helpers
    # ═══════════════════════════════════════════════════════
    async def _registrar_infracao(
        self, guild_id: str, user_id: str, mod_id: str, tipo: str, motivo: str,
        *, minutos: int | None = None, prova: discord.Attachment | None = None,
    ) -> int | None:
        """Registra a infração no banco e dispara o log (best-effort).

        Retorna o ID da infração criada (ou None se falhar).
        """
        infracao_id: int | None = None
        gravado, duracao = motivo, None
        if minutos:
            gravado = f"{_fmt_duracao(minutos)} · {motivo}"
            fim = discord.utils.utcnow() + timedelta(minutes=minutos)
            duracao = f"{_fmt_duracao(minutos)} (expira <t:{int(fim.timestamp())}:R>)"
        if prova:
            gravado = f"{gravado} · [prova]({prova.url})"
        try:
            res = await self.db._run(
                lambda: self.bot.supabase.table("user_infractions").insert({
                    "guild_id": guild_id,
                    "user_id": user_id,
                    "moderator_id": mod_id,
                    "type": tipo,
                    "reason": gravado,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }).execute()
            )
            if res.data:
                infracao_id = res.data[0].get("numero")  # caso deste servidor, dado pelo banco
        except Exception as e:
            logger.exception(
                "ModeracaoCog._registrar_infracao (Guild: %s, User: %s, Tipo: %s): %s",
                guild_id, user_id, tipo, e,
            )  # segue: o log do servidor sai mesmo sem o número do caso

        try:
            guild = self.bot.get_guild(int(guild_id))
            log_cog = self.bot.get_cog("LoggingCog")
            if guild and log_cog:
                autor = guild.get_member(int(mod_id)) or mod_id
                alvo = guild.get_member(int(user_id))
                if not alvo:
                    try:
                        alvo = await self.bot.fetch_user(int(user_id))
                    except Exception:
                        alvo = f"<@{user_id}>"
                await log_cog.log_mod_action(
                    guild, autor, alvo, tipo, motivo, duracao, caso=infracao_id,
                    prova=prova.url if prova else None,
                )
        except Exception as e:
            logger.warning("[mod log] %s", e)
        return infracao_id

    @staticmethod
    def _linha_caso(caso: int | None) -> str:
        return f"\n**Caso:** `#{caso}`" if caso else ""

    def _registrar_em_background(self, *args) -> None:
        """Registra sem atrasar a resposta da interação."""
        task = asyncio.create_task(self._registrar_infracao(*args))
        task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)

    def _checar_alvo(
        self, interaction: discord.Interaction, membro: discord.Member, acao: str,
        *, bot_age: bool = True,
    ) -> str | None:
        """Valida hierarquia. Retorna mensagem de erro ou None se pode punir.

        `bot_age=False`: o bot não mexe no membro, então o cargo dele não importa.
        """
        guild = interaction.guild
        assert guild is not None
        autor = interaction.user
        assert isinstance(autor, discord.Member)

        if membro.id == autor.id:
            return f"Você não pode {acao} a si mesmo(a)."
        if self.bot.user and membro.id == self.bot.user.id:
            return f"Não posso {acao} a mim mesmo(a)."
        if membro.id == guild.owner_id:
            return f"Não é possível {acao} o dono do servidor."
        if autor.id != guild.owner_id and membro.top_role >= autor.top_role:
            return f"Você não pode {acao} alguém com cargo **maior ou igual** ao seu."
        if bot_age and membro.top_role >= guild.me.top_role:
            return (
                f"Não consigo {acao} este membro: o cargo dele está **acima ou no mesmo "
                f"nível** do meu. Mova meu cargo para cima nas configurações do servidor."
            )
        return None

    async def _avisar_dm(
        self, membro: discord.abc.User, guild: discord.Guild,
        titulo: str, motivo: str, extra: str = "", *, acao: str = "WARN", **valores,
    ) -> bool | None:
        """Avisa o membro por DM (antes de ban/kick, senão não há servidor em comum).

        None = o servidor desligou o aviso desta punição.
        """
        cfg = msgs.da_acao(await msgs.carregar(self.db, guild.id), acao)
        if cfg.get("dm_on") is False:
            return None
        texto = f"**Servidor:** {guild.name}\n**Motivo:** {_fmt_reason(motivo)}{extra}"
        valores |= {"usuario": membro.mention, "usuario_nome": str(membro),
                    "servidor": guild.name, "motivo": _fmt_reason(motivo)}
        if cfg.get("dm_texto"):
            texto = msgs.preencher(cfg["dm_texto"], valores, 4000)
        if cfg.get("dm_titulo"):
            titulo = msgs.preencher(cfg["dm_titulo"], valores, 256)
        try:
            await membro.send(embed=embeds.warn(texto, title=titulo))
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    async def _adiar(self, interaction: discord.Interaction) -> None:
        modo, _ = msgs.resposta(await msgs.carregar(self.db, interaction.guild.id))
        await interaction.response.defer(ephemeral=modo == "efemera")

    async def _responder(
        self, interaction: discord.Interaction, acao: str, padrao: ui.LayoutView, cor: int,
        alvo: discord.abc.User, motivo: str, *, caso: int | None = None, duracao: str | None = None,
    ) -> None:
        """Manda a confirmação no canal do jeito que o servidor configurou."""
        cfg = await msgs.carregar(self.db, interaction.guild.id)
        textos = msgs.da_acao(cfg, acao)
        view = padrao
        if textos.get("texto"):
            valores = {
                "usuario": alvo.mention, "usuario_nome": str(alvo), "moderador": interaction.user.mention,
                "motivo": _fmt_reason(motivo), "servidor": interaction.guild.name,
                "duracao": duracao, "caso": f"#{caso}" if caso else None,
            }
            titulo = msgs.preencher(textos.get("titulo") or msgs.ACOES[acao], valores, 200)
            view = self._card(
                f"## {titulo}", msgs.preencher(textos["texto"], valores, 3500), cor, alvo.display_avatar.url,
            )
        modo, segundos = msgs.resposta(cfg)
        kwargs = {"view": view, "allowed_mentions": discord.AllowedMentions.none()}
        if interaction.response.is_done():
            enviada = await interaction.followup.send(wait=True, ephemeral=modo == "efemera", **kwargs)
            if modo == "apagar":
                await enviada.delete(delay=segundos)
        else:
            await interaction.response.send_message(
                ephemeral=modo == "efemera", delete_after=segundos if modo == "apagar" else None, **kwargs,
            )

    @staticmethod
    def _card(
        titulo: str, corpo: str, cor: int, avatar: str | None = None,
    ) -> ui.LayoutView:
        c = comp.container(accent=cor)
        c.add_item(comp.text(titulo))
        c.add_item(comp.section(corpo, accessory=comp.thumb(avatar) if avatar else None))
        view = ui.LayoutView()
        view.add_item(c)
        return view

    def _card_punicao(
        self, titulo: str, cor: int, alvo: discord.abc.User, moderador: discord.abc.User, motivo: str,
        *, caso: int | None = None, duracao: str | None = None, fim: datetime | None = None, dm: bool | None = None,
    ) -> ui.LayoutView:
        linhas = [f"**Usuário:** {alvo.mention} (`{alvo}`)", f"**ID:** `{alvo.id}`",
                  f"**Moderador:** {moderador.mention}"]
        if duracao:
            linhas.append(f"**Duração:** {duracao}")
        if fim:
            linhas.append(f"**Termina:** <t:{int(fim.timestamp())}:f> (<t:{int(fim.timestamp())}:R>)")
        if caso:
            linhas.append(f"**Caso:** `#{caso}`")
        c = comp.container(accent=cor)
        c.add_item(comp.text(titulo))
        c.add_item(comp.section("\n".join(linhas), accessory=comp.thumb(alvo.display_avatar.url)))
        c.add_item(comp.separator())
        c.add_item(comp.text(f"**📝 Motivo**\n{embeds.destaque(_fmt_reason(motivo))}"))
        rodape = f"<t:{int(discord.utils.utcnow().timestamp())}:f>"
        if dm is not None:
            rodape += " · " + ("📨 Avisado(a) por DM" if dm else "📪 Não foi possível avisar por DM")
        c.add_item(comp.text(f"-# {rodape}"))
        view = ui.LayoutView()
        view.add_item(c)
        return view

    def _marcar(self, guild_id: int, user_id: int, acao: str) -> None:
        if log_cog := self.bot.get_cog("LoggingCog"):
            log_cog.marcar_comando(guild_id, user_id, acao)

    # ═══════════════════════════════════════════════════════
    # Punições
    # ═══════════════════════════════════════════════════════
    @app_commands.command(name="banir", description="[Mod] Bane um membro do servidor.")
    @app_commands.guild_only()
    @app_commands.describe(
        membro="Membro a ser banido",
        motivo="Motivo do banimento",
        prova="Print que justifica a punição",
        apagar_mensagens="Apagar mensagens recentes do membro",
    )
    @app_commands.choices(apagar_mensagens=_APAGAR_CHOICES)
    @app_commands.default_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    @app_commands.checks.cooldown(2, 10.0)
    async def ban(
        self, interaction: discord.Interaction,
        membro: discord.Member, motivo: Motivo = "Não especificado",
        apagar_mensagens: int = 0, prova: discord.Attachment | None = None,
    ):
        assert interaction.guild is not None
        if erro := self._checar_alvo(interaction, membro, "banir"):
            return await interaction.response.send_message(embed=embeds.error(erro), ephemeral=True)

        await self._adiar(interaction)
        dm_ok = await self._avisar_dm(membro, interaction.guild, "🔨 Você foi banido(a)", motivo, acao="BAN")
        self._marcar(interaction.guild.id, membro.id, "BAN")
        await membro.ban(
            reason=_audit(interaction.user, motivo),
            delete_message_seconds=apagar_mensagens,
        )
        caso = await self._registrar_infracao(
            str(interaction.guild.id), str(membro.id), str(interaction.user.id), "BAN", motivo, prova=prova,
        )

        await self._responder(
            interaction, "BAN", self._card_punicao(
            "## 🔨 Membro Banido", embeds.ERROR, membro, interaction.user, motivo, caso=caso, dm=dm_ok,
        ),
            embeds.ERROR, membro, motivo, caso=caso,
        )

    @app_commands.command(name="desbanir", description="[Mod] Desbane um usuário pelo ID.")
    @app_commands.guild_only()
    @app_commands.describe(user_id="ID ou menção do usuário banido", motivo="Motivo")
    @app_commands.rename(user_id="usuario")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    async def unban(
        self, interaction: discord.Interaction,
        user_id: str, motivo: Motivo = "Não especificado",
    ):
        assert interaction.guild is not None
        user_id = user_id.strip().strip("<@!>")
        if not user_id.isdigit():
            return await interaction.response.send_message(
                embed=embeds.error("ID inválido. Use o ID numérico do usuário."), ephemeral=True,
            )

        await self._adiar(interaction)
        try:
            user = await self.bot.fetch_user(int(user_id))
        except discord.NotFound:
            return await interaction.followup.send(
                embed=embeds.error("Usuário não encontrado."), ephemeral=True,
            )

        try:
            self._marcar(interaction.guild.id, user.id, "UNBAN")
            await interaction.guild.unban(user, reason=_audit(interaction.user, motivo))
        except discord.NotFound:
            return await interaction.followup.send(
                embed=embeds.error("Não há banimento ativo para esse usuário."), ephemeral=True,
            )

        self._registrar_em_background(
            str(interaction.guild.id), str(user.id), str(interaction.user.id), "UNBAN", motivo,
        )
        await self._responder(
            interaction, "UNBAN", self._card_punicao(
            "## 🔓 Membro Desbanido", embeds.SUCCESS, user, interaction.user, motivo,
        ),
            embeds.SUCCESS, user, motivo,
        )

    @app_commands.command(name="expulsar", description="[Mod] Expulsa um membro do servidor.")
    @app_commands.guild_only()
    @app_commands.describe(membro="Membro a ser expulso", motivo="Motivo", prova="Print que justifica a punição")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    @app_commands.checks.bot_has_permissions(kick_members=True)
    @app_commands.checks.cooldown(2, 10.0)
    async def kick(
        self, interaction: discord.Interaction,
        membro: discord.Member, motivo: Motivo = "Não especificado",
        prova: discord.Attachment | None = None,
    ):
        assert interaction.guild is not None
        if erro := self._checar_alvo(interaction, membro, "expulsar"):
            return await interaction.response.send_message(embed=embeds.error(erro), ephemeral=True)

        await self._adiar(interaction)
        dm_ok = await self._avisar_dm(membro, interaction.guild, "👢 Você foi expulso(a)", motivo, acao="KICK")
        self._marcar(interaction.guild.id, membro.id, "KICK")
        await membro.kick(reason=_audit(interaction.user, motivo))
        caso = await self._registrar_infracao(
            str(interaction.guild.id), str(membro.id), str(interaction.user.id), "KICK", motivo, prova=prova,
        )

        await self._responder(
            interaction, "KICK", self._card_punicao(
            "## 👢 Membro Expulso", embeds.WARN, membro, interaction.user, motivo, caso=caso, dm=dm_ok,
        ),
            embeds.WARN, membro, motivo, caso=caso,
        )

    @app_commands.command(name="silenciar", description="[Mod] Aplica castigo (timeout) em um membro.")
    @app_commands.guild_only()
    @app_commands.describe(
        membro="Membro a ser silenciado",
        minutos="Duração em minutos (1 a 40320 = 28 dias)",
        motivo="Motivo",
        prova="Print que justifica a punição",
    )
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.bot_has_permissions(moderate_members=True)
    @app_commands.checks.cooldown(2, 10.0)
    async def timeout(
        self, interaction: discord.Interaction,
        membro: discord.Member,
        minutos: app_commands.Range[int, 1, 40320],
        motivo: Motivo = "Não especificado", prova: discord.Attachment | None = None,
    ):
        assert interaction.guild is not None
        if erro := self._checar_alvo(interaction, membro, "silenciar"):
            return await interaction.response.send_message(embed=embeds.error(erro), ephemeral=True)
        if membro.guild_permissions.administrator:
            return await interaction.response.send_message(
                embed=embeds.error("Administradores não podem receber castigo."), ephemeral=True,
            )

        await self._adiar(interaction)
        self._marcar(interaction.guild.id, membro.id, "TIMEOUT")
        await membro.timeout(timedelta(minutes=minutos), reason=_audit(interaction.user, motivo))
        duracao = _fmt_duracao(minutos)
        caso = await self._registrar_infracao(
            str(interaction.guild.id), str(membro.id), str(interaction.user.id),
            "TIMEOUT", motivo, minutos=minutos, prova=prova,
        )
        dm_ok = await self._avisar_dm(
            membro, interaction.guild, "🔇 Você foi silenciado(a)", motivo,
            extra=f"\n**Duração:** {duracao}", acao="TIMEOUT", duracao=duracao,
        )

        fim = discord.utils.utcnow() + timedelta(minutes=minutos)
        await self._responder(
            interaction, "TIMEOUT", self._card_punicao(
            "## 🔇 Membro Silenciado", embeds.WARN, membro, interaction.user, motivo,
            caso=caso, duracao=duracao, fim=fim, dm=dm_ok,
        ),
            embeds.WARN, membro, motivo, caso=caso, duracao=duracao,
        )

    @app_commands.command(name="desilenciar", description="[Mod] Remove o castigo (timeout) de um membro.")
    @app_commands.guild_only()
    @app_commands.describe(membro="Membro", motivo="Motivo")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.bot_has_permissions(moderate_members=True)
    async def untimeout(
        self, interaction: discord.Interaction, membro: discord.Member,
        motivo: Motivo = "Não especificado",
    ):
        assert interaction.guild is not None
        # O bot age com o cargo dele: sem isto, um cargo baixo tira o castigo de um superior
        if erro := self._checar_alvo(interaction, membro, "desilenciar"):
            return await interaction.response.send_message(embed=embeds.error(erro), ephemeral=True)
        if not membro.is_timed_out():
            return await interaction.response.send_message(
                embed=embeds.error(f"{membro.mention} não está silenciado(a)."), ephemeral=True,
            )

        await membro.timeout(None, reason=_audit(interaction.user, motivo))
        self._registrar_em_background(
            str(interaction.guild.id), str(membro.id), str(interaction.user.id), "UNTIMEOUT", motivo,
        )
        await self._responder(
            interaction, "UNTIMEOUT", self._card_punicao(
            "## <:y_som:1585488837625520163> Castigo Removido", embeds.SUCCESS, membro, interaction.user, motivo,
        ),
            embeds.SUCCESS, membro, motivo,
        )

    @app_commands.command(name="advertir", description="[Mod] Aplica uma advertência a um membro.")
    @app_commands.guild_only()
    @app_commands.describe(membro="Membro", motivo="Motivo", prova="Print que justifica a advertência")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.checks.cooldown(3, 10.0)
    async def warn(
        self, interaction: discord.Interaction,
        membro: discord.Member, motivo: Motivo, prova: discord.Attachment | None = None,
    ):
        assert interaction.guild is not None
        if membro.bot:
            return await interaction.response.send_message(
                embed=embeds.error("Não é possível advertir bots."), ephemeral=True,
            )
        # Sem isto, um cargo baixo adverte um superior e dispara o ban do escalonamento
        if erro := self._checar_alvo(interaction, membro, "advertir", bot_age=False):
            return await interaction.response.send_message(embed=embeds.error(erro), ephemeral=True)

        await self._adiar(interaction)
        infracao_id = await self._registrar_infracao(
            str(interaction.guild.id), str(membro.id), str(interaction.user.id), "WARN", motivo, prova=prova,
        )
        if infracao_id is None:
            return await interaction.followup.send(
                embed=embeds.error("Não foi possível registrar a advertência. Tente novamente."),
                ephemeral=True,
            )

        dm_ok = await self._avisar_dm(membro, interaction.guild, "<:warning:1566274393787731978> Advertência Recebida", motivo, caso=f"#{infracao_id}")
        linha_dm = "" if dm_ok is None else f"\n-# {'Avisado por DM.' if dm_ok else 'Não foi possível avisar por DM.'}"
        await self._responder(
            interaction, "WARN", self._card(
                "## <:warning:1566274393787731978> Advertência Aplicada",
                f"**Usuário:** {membro.mention}\n**Motivo:** {_fmt_reason(motivo)}\n**Caso:** `#{infracao_id}`{linha_dm}",
                embeds.WARN, membro.display_avatar.url,
            ),
            embeds.WARN, membro, motivo, caso=infracao_id,
        )

        # Escalonamento automático (configurado no AutoMod do painel)
        automod = self.bot.get_cog("AutoMod")
        if automod and hasattr(automod, "_check_escalation"):
            try:
                cfg = await automod._get_config(str(interaction.guild.id))
                await automod._check_escalation(interaction.guild, membro, cfg)
            except Exception as e:
                logger.warning("[warn] escalonamento falhou: %s", e)

    @app_commands.command(name="caso", description="[Mod] Mostra os detalhes de um caso de moderação.")
    @app_commands.guild_only()
    @app_commands.describe(numero="Número do caso")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def caso(self, interaction: discord.Interaction, numero: app_commands.Range[int, 1]):
        assert interaction.guild is not None
        gid = str(interaction.guild.id)
        await interaction.response.defer(ephemeral=True)
        res = await self.db._run(  # filtra pelo servidor: o número é global
            lambda: self.bot.supabase.table("user_infractions")
            .select("*").eq("id", numero).eq("guild_id", gid).execute()
        )
        if not res.data:
            return await interaction.followup.send(
                embed=embeds.error(f"Caso `#{numero}` não encontrado neste servidor."), ephemeral=True,
            )
        it = res.data[0]
        await interaction.followup.send(embed=embeds.log(f"Caso #{numero}: {it.get('type', '?')}", embeds.WARN, [
            ("👤", "Usuário", f"<@{it.get('user_id')}>"),
            ("👮", "Moderador", f"<@{it.get('moderator_id')}>"),
            ("📅", "Quando", _fmt_date(it.get("created_at"))),
            ("📝", "Motivo", _fmt_reason(it.get("reason"))[:1000]),
        ]), ephemeral=True)

    @app_commands.command(name="remover-infracao", description="[Mod] Remove uma infração pelo número do caso.")
    @app_commands.guild_only()
    @app_commands.describe(id_infracao="Número do caso (veja em /advertencias)")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def rm_infraction(
        self, interaction: discord.Interaction,
        id_infracao: app_commands.Range[int, 1],
    ):
        assert interaction.guild is not None
        gid = str(interaction.guild.id)

        await interaction.response.defer(ephemeral=True)

        # SEGURANÇA: filtra pelo servidor — sem isso, um moderador de qualquer
        # servidor poderia apagar infrações de outros servidores pelo ID.
        res = await self.db._run(
            lambda: self.bot.supabase.table("user_infractions")
            .delete().eq("numero", id_infracao).eq("guild_id", gid).execute()
        )
        if not res.data:
            return await interaction.followup.send(
                embed=embeds.error(f"Infração `#{id_infracao}` não encontrada neste servidor."),
                ephemeral=True,
            )

        removida = res.data[0]
        c = comp.container(accent=embeds.SUCCESS)
        c.add_item(comp.text(
            f"## <:positive:1566274397466009691> Infração Removida\n"
            f"`#{id_infracao}` · **{removida.get('type', '?')}** de <@{removida.get('user_id')}>\n"
            f"**Motivo original:** {_fmt_reason(removida.get('reason'))[:200]}"
        ))
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view, ephemeral=True)

    @app_commands.command(name="advertencias", description="[Todos] Mostra o histórico de advertências.")
    @app_commands.guild_only()
    @app_commands.describe(membro="Membro (padrão: você)")
    async def warns(self, interaction: discord.Interaction, membro: discord.Member | None = None):
        assert interaction.guild is not None
        alvo = membro or interaction.user

        # Membros comuns só podem ver o próprio histórico
        if (
            alvo.id != interaction.user.id
            and isinstance(interaction.user, discord.Member)
            and not interaction.user.guild_permissions.manage_messages
        ):
            return await interaction.response.send_message(
                embed=embeds.error("Você só pode ver as suas próprias advertências."),
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)
        res = await self.db._run(
            lambda: self.bot.supabase.table("user_infractions")
            .select("numero, reason, created_at, moderator_id")
            .eq("guild_id", str(interaction.guild.id))
            .eq("user_id", str(alvo.id)).eq("type", "WARN")
            .order("created_at", desc=True).limit(50).execute()
        )

        if not res.data:
            return await interaction.followup.send(
                embed=embeds.success(f"**{alvo.display_name}** não possui advertências."),
                ephemeral=True,
            )

        linhas: list[str] = []
        tamanho = 0
        for it in res.data:
            linha = (
                f"`#{it['numero']}` · {_fmt_reason(it.get('reason'))[:120]} · "
                f"{_fmt_date(it.get('created_at'))}"
            )
            if tamanho + len(linha) > 3800:
                linhas.append(f"*… e mais {len(res.data) - len(linhas)}*")
                break
            linhas.append(linha)
            tamanho += len(linha) + 1

        emb = embeds.base(
            f"<:warning:1566274393787731978> Advertências de {alvo.display_name} ({len(res.data)})",
            "\n".join(linhas),
            color=embeds.WARN,
        )
        emb.set_thumbnail(url=alvo.display_avatar.url)
        await interaction.followup.send(embed=emb, ephemeral=True)

    # ═══════════════════════════════════════════════════════
    # Canal
    # ═══════════════════════════════════════════════════════
    @app_commands.command(name="limpar", description="[Mod] Apaga mensagens do canal (1-100).")
    @app_commands.guild_only()
    @app_commands.describe(quantidade="Quantidade de mensagens", usuario="Apagar só deste usuário")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.checks.bot_has_permissions(manage_messages=True, read_message_history=True)
    @app_commands.checks.cooldown(1, 5.0)
    async def clear(
        self, interaction: discord.Interaction,
        quantidade: app_commands.Range[int, 1, 100],
        usuario: discord.Member | None = None,
    ):
        channel = interaction.channel
        if not hasattr(channel, "purge"):
            return await interaction.response.send_message(
                embed=embeds.error("Não é possível limpar mensagens neste tipo de canal."),
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)

        # Com filtro, varre mais mensagens para achar `quantidade` do usuário
        limite = min(quantidade * 5, 500) if usuario else quantidade
        selecionadas = 0

        def check(m: discord.Message) -> bool:
            nonlocal selecionadas
            if m.pinned or selecionadas >= quantidade:
                return False
            if usuario and m.author.id != usuario.id:
                return False
            selecionadas += 1
            return True

        deleted = await channel.purge(  # type: ignore[union-attr]
            limit=limite, check=check, reason=_audit(interaction.user, "/limpar"),
        )

        aviso = ""
        if len(deleted) < quantidade:
            aviso = "\n-# Mensagens fixadas ou com mais de 14 dias não podem ser apagadas em massa."

        c = comp.container(accent=embeds.SUCCESS)
        c.add_item(comp.text(
            f"## 🧹 Limpeza Concluída\n"
            f"Foram apagadas **{len(deleted)}** mensagens."
            + (f"\n*Filtro:* {usuario.mention}" if usuario else "")
            + aviso
        ))
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view, ephemeral=True)

    async def _alternar_bloqueio(self, interaction: discord.Interaction, bloquear: bool) -> None:
        assert interaction.guild is not None
        channel = interaction.channel
        if not isinstance(channel, (discord.TextChannel, discord.VoiceChannel, discord.StageChannel)):
            return await interaction.response.send_message(
                embed=embeds.error("Use este comando em um canal de texto (não em tópicos)."),
                ephemeral=True,
            )

        everyone = interaction.guild.default_role
        overwrite = channel.overwrites_for(everyone)
        bloqueado = overwrite.send_messages is False
        if bloquear == bloqueado:
            estado = "bloqueado" if bloqueado else "desbloqueado"
            return await interaction.response.send_message(
                embed=embeds.error(f"Este canal já está {estado}."), ephemeral=True,
            )

        overwrite.send_messages = False if bloquear else None
        overwrite.send_messages_in_threads = False if bloquear else None
        overwrite.create_public_threads = False if bloquear else None
        await channel.set_permissions(
            everyone, overwrite=overwrite,
            reason=_audit(interaction.user, "Canal bloqueado" if bloquear else "Canal desbloqueado"),
        )

        c = comp.container(accent=embeds.ERROR if bloquear else embeds.SUCCESS)
        c.add_item(comp.text(
            "## <:y_cadeado:1585488777357295759> Canal Bloqueado\nOs membros não podem mais enviar mensagens aqui."
            if bloquear else
            "## 🔓 Canal Desbloqueado\nOs membros podem voltar a conversar."
        ))
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.response.send_message(view=view)

    @app_commands.command(name="canal", description="[Mod] Bloqueia, desbloqueia ou ajusta o modo lento do canal atual.")
    @app_commands.guild_only()
    @app_commands.describe(acao="O que fazer no canal", segundos="Modo lento: segundos entre mensagens (0 desliga)")
    @app_commands.choices(acao=[
        app_commands.Choice(name="Bloquear", value="bloquear"),
        app_commands.Choice(name="Desbloquear", value="desbloquear"),
        app_commands.Choice(name="Modo lento", value="lento"),
    ])
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True, manage_roles=True)
    async def canal(
        self, interaction: discord.Interaction,
        acao: app_commands.Choice[str],
        segundos: app_commands.Range[int, 0, 21600] | None = None,
    ):
        if acao.value != "lento":
            return await self._alternar_bloqueio(interaction, acao.value == "bloquear")
        if segundos is None:
            return await interaction.response.send_message(
                embed=embeds.error("Informe **segundos** para o modo lento (0 desliga)."), ephemeral=True,
            )
        channel = interaction.channel
        if not hasattr(channel, "slowmode_delay"):
            return await interaction.response.send_message(
                embed=embeds.error("Este canal não suporta modo lento."), ephemeral=True,
            )

        await channel.edit(slowmode_delay=segundos)  # type: ignore[union-attr]

        if segundos == 0:
            c = comp.container(accent=embeds.SUCCESS)
            c.add_item(comp.text("## 🐌 Modo Lento Desativado\nO canal voltou ao ritmo normal."))
        else:
            c = comp.container(accent=embeds.WARN)
            c.add_item(comp.text(
                f"## 🐌 Modo Lento Ativado\n"
                f"Os membros só podem enviar **1 mensagem a cada {segundos} segundos**."
            ))
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.response.send_message(view=view)

    @app_commands.command(name="historico-staff", description="[Mod] Histórico de punições aplicadas por um membro da equipe.")
    @app_commands.guild_only()
    @app_commands.describe(staff="Staff a auditar")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def modlogs(self, interaction: discord.Interaction, staff: discord.Member):
        assert interaction.guild is not None
        gid = str(interaction.guild.id)
        await interaction.response.defer(ephemeral=True)

        res = await self.db._run(
            lambda: self.bot.supabase.table("user_infractions")
            .select("numero, type, user_id, reason, created_at", count="exact")
            .eq("guild_id", gid)
            .eq("moderator_id", str(staff.id))
            .order("created_at", desc=True).limit(15).execute()
        )

        if not res.data:
            return await interaction.followup.send(
                embed=embeds.info(f"**{staff.display_name}** nunca aplicou nenhuma punição pelo bot."),
                ephemeral=True,
            )

        total = res.count or len(res.data)
        linhas = "\n".join(
            f"`#{it['numero']}` · **{it.get('type', '?')}** · "
            f"<@{it.get('user_id', '?')}> · {_fmt_reason(it.get('reason'))[:60]} · "
            f"{_fmt_date(it.get('created_at'))}"
            for it in res.data
        )
        description = linhas + (f"\n*+ {total - len(res.data)} mais*" if total > len(res.data) else "")

        emb = embeds.base(f"<:y_mod:1585486258589802517> Histórico de {staff.display_name}", description, color=embeds.ERROR)
        emb.set_footer(text=f"Total de {total} punições aplicadas.")
        await interaction.followup.send(embed=emb, ephemeral=True)

    # ═══════════════════════════════════════════════════════
    # Erros
    # ═══════════════════════════════════════════════════════
    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError,
    ):
        original = getattr(error, "original", error)

        async def _avisar(texto: str):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(embed=embeds.error(texto), ephemeral=True)
                else:
                    await interaction.response.send_message(embed=embeds.error(texto), ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(f"Calma! Tente novamente em **{original.retry_after:.1f}s**.")
        if isinstance(original, app_commands.BotMissingPermissions):
            perms = ", ".join(p.replace("_", " ") for p in original.missing_permissions)
            return await _avisar(f"Eu preciso da permissão **{perms}** para fazer isso.")
        if isinstance(original, TribunalBloqueio):
            return await _avisar(
                "O tribunal está ativo: punições passam por votação. Use **/denunciar**."
            )
        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            return await _avisar("Você não tem permissão para usar este comando.")
        if isinstance(original, discord.Forbidden):
            return await _avisar(
                "Não tenho permissão para executar isso. "
                "Verifique se o meu cargo está **acima** do usuário alvo."
            )
        # Erro inesperado: bot/errors.py registra e reporta ao canal de bugs
        await _avisar("Ocorreu um erro interno. A equipe já foi notificada.")


async def setup(bot):
    await bot.add_cog(ModeracaoCog(bot))
