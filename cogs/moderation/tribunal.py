# cogs/moderation/tribunal.py
"""Tribunal: denúncias com votação da staff.

A staff abre um caso com /denunciar escolhendo um motivo pré-definido.
O caso vira um tópico no fórum configurado e a staff vota. Quando um lado
atinge os votos exigidos pelo motivo, o bot aplica (ou arquiva) a punição.
Com o tribunal ligado, os comandos punitivos diretos ficam restritos aos
cargos superiores.
"""
from __future__ import annotations

import asyncio
import logging
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from shared import mensagens as msgs
from utils import embeds

logger = logging.getLogger(__name__)

ACOES = {
    "warn": "Advertência",
    "timeout": "Castigo",
    "kick": "Expulsão",
    "ban": "Banimento",
}

MOTIVOS_PADRAO = [
    {"id": "spam", "label": "Spam ou flood", "action": "warn", "duration": 0, "votes": 2},
    {"id": "ofensa", "label": "Ofensa a membros", "action": "timeout", "duration": 60, "votes": 2},
    {"id": "divulgacao", "label": "Divulgação sem permissão", "action": "timeout", "duration": 1440, "votes": 3},
    {"id": "nsfw", "label": "Conteúdo impróprio (NSFW)", "action": "ban", "duration": 0, "votes": 3},
]

COR_STATUS = {
    "open": embeds.WARN,
    "approved": embeds.ERROR,
    "rejected": embeds.SUCCESS,
    "expired": embeds.NEUTRAL,
}
TXT_STATUS = {
    "open": "Em votação",
    "approved": "Punição aplicada",
    "rejected": "Absolvido",
    "expired": "Expirado sem decisão",
}


def config_tribunal(settings: dict) -> dict:
    """Config do tribunal com valores padrão preenchidos."""
    cfg = deepcopy(settings.get("tribunal_config") or {})  # o original fica em cache
    cfg.setdefault("enabled", False)
    cfg.setdefault("forum_channel_id", None)
    cfg.setdefault("staff_role_ids", [])
    cfg.setdefault("superior_role_ids", [])
    cfg.setdefault("vote_hours", 24)
    if not cfg.get("reasons"):
        cfg["reasons"] = [dict(r) for r in MOTIVOS_PADRAO]
    return cfg


def _fmt_duracao(minutos: int) -> str:
    d, resto = divmod(int(minutos or 0), 1440)
    h, m = divmod(resto, 60)
    partes = [f"{d}d" if d else "", f"{h}h" if h else "", f"{m}min" if m else ""]
    return " ".join(p for p in partes if p) or "0min"


def _desc_acao(caso: dict) -> str:
    txt = ACOES.get(caso["action"], caso["action"])
    if caso["action"] == "timeout":
        txt += f" de {_fmt_duracao(caso.get('duration_min') or 0)}"
    return txt


class TribunalCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self._locks: dict[int, asyncio.Lock] = {}
        self.expirar_casos.start()

    def cog_unload(self):
        self.expirar_casos.cancel()

    # ═══════════════════════════════════════════════════════
    # Permissões
    # ═══════════════════════════════════════════════════════
    async def _cfg(self, guild_id: int) -> dict:
        return config_tribunal(await self.db.get_guild_settings(str(guild_id)))

    @staticmethod
    def _tem_cargo(membro: discord.Member, ids: list) -> bool:
        ids = {str(i) for i in ids or []}
        return any(str(r.id) in ids for r in membro.roles)

    def _e_superior(self, membro: discord.Member, cfg: dict) -> bool:
        return (
            membro.id == membro.guild.owner_id
            or membro.guild_permissions.administrator
            or self._tem_cargo(membro, cfg["superior_role_ids"])
        )

    def _e_staff(self, membro: discord.Member, cfg: dict) -> bool:
        return self._e_superior(membro, cfg) or self._tem_cargo(membro, cfg["staff_role_ids"])

    async def pode_punir_direto(self, membro: discord.abc.User) -> bool:
        """Usado pelo ModeracaoCog: com o tribunal ligado, só superiores punem direto."""
        if not isinstance(membro, discord.Member):
            return True
        cfg = await self._cfg(membro.guild.id)
        if not cfg["enabled"]:
            return True
        return self._e_superior(membro, cfg)

    # ═══════════════════════════════════════════════════════
    # Banco
    # ═══════════════════════════════════════════════════════
    async def _caso(self, caso_id: int) -> dict | None:
        res = await self.db._run(
            lambda: self.bot.supabase.table("tribunal_cases").select("*")
            .eq("id", caso_id).limit(1).execute()
        )
        return res.data[0] if res.data else None

    async def _votos(self, caso_id: int) -> list[dict]:
        res = await self.db._run(
            lambda: self.bot.supabase.table("tribunal_votes").select("*")
            .eq("case_id", caso_id).execute()
        )
        return res.data or []

    async def _atualizar_caso(self, caso_id: int, dados: dict) -> None:
        await self.db._run(
            lambda: self.bot.supabase.table("tribunal_cases").update(dados)
            .eq("id", caso_id).execute()
        )

    # ═══════════════════════════════════════════════════════
    # Visual
    # ═══════════════════════════════════════════════════════
    def _embed(self, caso: dict, votos: list[dict]) -> discord.Embed:
        punir = [v for v in votos if v["vote"] == "punir"]
        absolver = [v for v in votos if v["vote"] == "absolver"]
        status = caso["status"]
        e = discord.Embed(
            title=f"Caso #{caso['id']} · {caso['reason_label']}",
            color=COR_STATUS.get(status, embeds.NEUTRAL),
        )
        e.add_field(name="Denunciado", value=f"<@{caso['target_id']}> (`{caso['target_id']}`)", inline=True)
        e.add_field(name="Aberto por", value=f"<@{caso['reporter_id']}>", inline=True)
        e.add_field(name="Punição prevista", value=_desc_acao(caso), inline=True)
        if caso.get("details"):
            e.add_field(name="Detalhes", value=caso["details"][:1000], inline=False)
        req = caso["votes_required"]
        e.add_field(
            name="Votos",
            value=f"Punir: **{len(punir)}/{req}**\nAbsolver: **{len(absolver)}/{req}**",
            inline=True,
        )
        if status == "open" and caso.get("expires_at"):
            exp = datetime.fromisoformat(str(caso["expires_at"]).replace("Z", "+00:00"))
            e.add_field(name="Prazo", value=f"<t:{int(exp.timestamp())}:R>", inline=True)
        e.add_field(name="Situação", value=TXT_STATUS.get(status, status), inline=True)
        if caso.get("result_note"):
            e.add_field(name="Observação", value=caso["result_note"][:500], inline=False)
        e.set_footer(text="Poin · Tribunal")
        return e

    @staticmethod
    def _botoes(caso_id: int) -> ui.View:
        v = ui.View(timeout=None)
        v.add_item(ui.Button(label="Punir", style=discord.ButtonStyle.danger, custom_id=f"trib:{caso_id}:punir"))
        v.add_item(ui.Button(label="Absolver", style=discord.ButtonStyle.secondary, custom_id=f"trib:{caso_id}:absolver"))
        return v

    # ═══════════════════════════════════════════════════════
    # /denunciar
    # ═══════════════════════════════════════════════════════
    async def _motivo_autocomplete(
        self, interaction: discord.Interaction, atual: str,
    ) -> list[app_commands.Choice[str]]:
        if not interaction.guild:
            return []
        cfg = await self._cfg(interaction.guild.id)
        atual = (atual or "").lower()
        return [
            app_commands.Choice(name=f"{r['label']} ({_desc_acao({'action': r['action'], 'duration_min': r.get('duration')})})"[:100], value=r["id"])
            for r in cfg["reasons"] if atual in r["label"].lower()
        ][:25]

    @app_commands.command(name="denunciar", description="[Staff] Abre um caso no tribunal da staff.")
    @app_commands.guild_only()
    @app_commands.describe(
        membro="Membro denunciado",
        motivo="Motivo (definido pelo servidor)",
        provas="Print ou arquivo com a prova",
        detalhes="Contexto do ocorrido",
    )
    @app_commands.autocomplete(motivo=_motivo_autocomplete)
    @app_commands.checks.cooldown(3, 60.0)
    async def denunciar(
        self, interaction: discord.Interaction,
        membro: discord.Member, motivo: str,
        provas: discord.Attachment | None = None,
        detalhes: app_commands.Range[str, 1, 900] | None = None,
    ):
        await self.abrir_caso(interaction, membro, motivo, provas, detalhes)

    async def abrir_caso(
        self, interaction: discord.Interaction, membro: discord.Member, motivo: str,
        provas: discord.Attachment | None = None, detalhes: str | None = None,
    ) -> tuple[int, discord.Thread] | None:
        """Usado pelo /denunciar e pelo relatório de denúncia por reação. None = não abriu."""
        assert interaction.guild is not None and isinstance(interaction.user, discord.Member)
        cfg = await self._cfg(interaction.guild.id)

        if not cfg["enabled"]:
            return await interaction.response.send_message(
                embed=embeds.error("O tribunal não está ativado neste servidor."), ephemeral=True)
        if not self._e_staff(interaction.user, cfg):
            return await interaction.response.send_message(
                embed=embeds.error("Apenas a staff pode abrir casos."), ephemeral=True)
        if membro.bot or membro.id == interaction.user.id or membro.id == interaction.guild.owner_id:
            return await interaction.response.send_message(
                embed=embeds.error("Esse membro não pode ser denunciado."), ephemeral=True)

        forum = interaction.guild.get_channel(int(cfg["forum_channel_id"] or 0))
        if not isinstance(forum, discord.ForumChannel):
            return await interaction.response.send_message(
                embed=embeds.error("Canal de fórum do tribunal não configurado. Defina no [painel](https://poin.yngs.dev/meus-servidores) ou utilizando `/config tribunal`."), ephemeral=True)

        regra = next((r for r in cfg["reasons"] if r["id"] == motivo), None)
        if not regra:
            return await interaction.response.send_message(
                embed=embeds.error("Motivo inválido. Escolha um da lista."), ephemeral=True)

        await interaction.response.defer(ephemeral=True)

        agora = datetime.now(timezone.utc)
        dados = {
            "guild_id": str(interaction.guild.id),
            "target_id": str(membro.id),
            "reporter_id": str(interaction.user.id),
            "reason_id": regra["id"],
            "reason_label": regra["label"],
            "action": regra["action"],
            "duration_min": int(regra.get("duration") or 0),
            "votes_required": max(1, int(regra.get("votes") or 1)),
            "details": detalhes,
            "status": "open",
            "created_at": agora.isoformat(),
            "expires_at": (agora + timedelta(hours=int(cfg["vote_hours"] or 24))).isoformat(),
        }
        res = await self.db._run(lambda: self.bot.supabase.table("tribunal_cases").insert(dados).execute())
        caso = res.data[0]

        arquivos = []
        if provas:
            try:
                arquivos.append(await provas.to_file())
            except discord.HTTPException:
                pass

        try:
            criado = await forum.create_thread(
                name=f"#{caso['id']} · {membro.display_name} · {regra['label']}"[:100],
                embed=self._embed(caso, []),
                view=self._botoes(caso["id"]),
                files=arquivos,
                reason=f"Tribunal: caso #{caso['id']}",
            )
        except discord.HTTPException as e:
            await self._atualizar_caso(caso["id"], {"status": "expired", "result_note": "Falha ao criar o tópico."})
            logger.warning("[tribunal] create_thread: %s", e)
            return await interaction.followup.send(
                embed=embeds.error("Não consegui criar o tópico no fórum. Verifique minhas permissões."), ephemeral=True)

        await self._atualizar_caso(caso["id"], {
            "thread_id": str(criado.thread.id),
            "message_id": str(criado.message.id),
        })
        await interaction.followup.send(
            embed=embeds.success(f"Caso **#{caso['id']}** aberto em {criado.thread.mention}.", title="Caso aberto"),
            ephemeral=True,
        )
        return caso["id"], criado.thread

    # ═══════════════════════════════════════════════════════
    # Votação (botões persistentes)
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type != discord.InteractionType.component:
            return
        cid = (interaction.data or {}).get("custom_id", "")
        if not cid.startswith("trib:"):
            return
        try:
            _, caso_id, voto = cid.split(":")
            caso_id = int(caso_id)
        except ValueError:
            return
        if voto not in ("punir", "absolver") or not isinstance(interaction.user, discord.Member):
            return
        try:
            await self._votar(interaction, caso_id, voto)
        except Exception as e:
            logger.exception("[tribunal] voto caso=%s: %s", caso_id, e)
            if not interaction.response.is_done():
                await interaction.response.send_message(embed=embeds.error("Erro ao registrar o voto."), ephemeral=True)

    async def _votar(self, interaction: discord.Interaction, caso_id: int, voto: str) -> None:
        membro = interaction.user
        assert isinstance(membro, discord.Member)
        # Punir pode levar mais que os 3s que o Discord espera por uma resposta
        await interaction.response.defer()
        cfg = await self._cfg(membro.guild.id)

        if not self._e_staff(membro, cfg):
            return await interaction.followup.send(
                embed=embeds.error("Apenas a staff pode votar."), ephemeral=True)

        lock = self._locks.setdefault(caso_id, asyncio.Lock())
        async with lock:
            caso = await self._caso(caso_id)
            if not caso or caso["guild_id"] != str(membro.guild.id):
                return await interaction.followup.send(embed=embeds.error("Caso não encontrado."), ephemeral=True)
            if caso["status"] != "open":
                return await interaction.followup.send(embed=embeds.error("Este caso já foi encerrado."), ephemeral=True)
            if str(membro.id) in (caso["target_id"], caso["reporter_id"]):
                return await interaction.followup.send(
                    embed=embeds.error("Quem abriu o caso ou foi denunciado não vota."), ephemeral=True)

            await self.db._run(
                lambda: self.bot.supabase.table("tribunal_votes").upsert({
                    "case_id": caso_id,
                    "voter_id": str(membro.id),
                    "vote": voto,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }, on_conflict="case_id,voter_id").execute()
            )
            votos = await self._votos(caso_id)
            punir = sum(1 for v in votos if v["vote"] == "punir")
            absolver = sum(1 for v in votos if v["vote"] == "absolver")
            req = caso["votes_required"]

            if punir >= req:
                nota = await self._aplicar(membro.guild, caso)
                caso.update(status="approved", result_note=nota)
            elif absolver >= req:
                caso.update(status="rejected", result_note=None)

            if caso["status"] != "open":
                caso["closed_at"] = datetime.now(timezone.utc).isoformat()
                await self._atualizar_caso(caso_id, {
                    "status": caso["status"], "result_note": caso.get("result_note"), "closed_at": caso["closed_at"],
                })

            view = self._botoes(caso_id) if caso["status"] == "open" else None
            await interaction.edit_original_response(embed=self._embed(caso, votos), view=view)
            await interaction.followup.send(f"Voto registrado: **{voto}**.", ephemeral=True)

            if caso["status"] != "open":
                await self._fechar_topico(interaction.channel)
        if caso["status"] != "open":
            self._locks.pop(caso_id, None)

    async def _fechar_topico(self, canal) -> None:
        if isinstance(canal, discord.Thread):
            try:
                await canal.edit(archived=True, locked=True)
            except discord.HTTPException:
                pass

    async def _aplicar(self, guild: discord.Guild, caso: dict) -> str | None:
        """Aplica a punição. Retorna uma observação se algo falhar."""
        uid = int(caso["target_id"])
        acao = caso["action"]
        motivo = f"[Tribunal #{caso['id']}] {caso['reason_label']}"
        audit = f"Tribunal caso #{caso['id']}: {caso['reason_label']}"[:512]
        membro = guild.get_member(uid)
        if membro is None:
            try:
                membro = await guild.fetch_member(uid)
            except discord.HTTPException:
                membro = None

        if membro and membro.top_role >= guild.me.top_role:
            return "Não consegui punir: o cargo do membro está acima do meu."

        try:
            acao_msg = {"ban": "BAN", "kick": "KICK", "warn": "WARN"}.get(acao, "TIMEOUT")
            dm = msgs.da_acao(await msgs.carregar(self.bot.db, guild.id), acao_msg)
            if membro and dm.get("dm_on") is not False:
                corpo = f"**Servidor:** {guild.name}\n**Decisão da staff:** {_desc_acao(caso)}\n**Motivo:** {caso['reason_label']}"
                titulo = "Decisão do tribunal"
                valores = {
                    "usuario": membro.mention, "usuario_nome": str(membro), "moderador": "Tribunal da staff",
                    "motivo": caso["reason_label"], "servidor": guild.name, "caso": caso.get("id"),
                    "duracao": _fmt_duracao(caso.get("duration_min") or 0) if acao == "timeout" else None,
                }
                if dm.get("dm_texto"):
                    corpo = msgs.preencher(dm["dm_texto"], valores, 4000)
                if dm.get("dm_titulo"):
                    titulo = msgs.preencher(dm["dm_titulo"], valores, 256)
                try:
                    await membro.send(embed=embeds.warn(corpo, title=titulo))
                except discord.HTTPException:
                    pass

            if acao == "ban":
                await guild.ban(discord.Object(id=uid), reason=audit)
            elif acao == "kick":
                if not membro:
                    return "O membro saiu do servidor antes da expulsão."
                await membro.kick(reason=audit)
            elif acao == "timeout":
                if not membro:
                    return "O membro saiu do servidor antes do castigo."
                minutos = min(int(caso.get("duration_min") or 60), 40320)
                await membro.timeout(timedelta(minutes=minutos), reason=audit)
        except discord.Forbidden:
            return "Sem permissão para aplicar a punição."
        except discord.HTTPException as e:
            return f"Erro do Discord ao punir: {e.text[:150]}"

        mod_cog = self.bot.get_cog("ModeracaoCog")
        if mod_cog:
            tipo = {"ban": "BAN", "kick": "KICK", "timeout": "TIMEOUT", "warn": "WARN"}[acao]
            await mod_cog._registrar_infracao(
                str(guild.id), str(uid), caso["reporter_id"], tipo, motivo,
            )
        return None

    # ═══════════════════════════════════════════════════════
    # Expiração
    # ═══════════════════════════════════════════════════════
    @tasks.loop(minutes=10)
    async def expirar_casos(self):
        agora = datetime.now(timezone.utc).isoformat()
        try:
            res = await self.db._run(
                lambda: self.bot.supabase.table("tribunal_cases").select("*")
                .eq("status", "open").lt("expires_at", agora).limit(50).execute()
            )
        except Exception as e:
            logger.warning("[tribunal] expirar: %s", e)
            return
        for caso in res.data or []:
            try:
                await self._expirar(caso, agora)
            except Exception as e:  # um caso com problema não pode parar o loop
                logger.warning("[tribunal] expirar caso %s: %s", caso.get("id"), e)

    async def _expirar(self, caso: dict, agora: str) -> None:
        caso.update(status="expired", closed_at=agora)
        await self._atualizar_caso(caso["id"], {"status": "expired", "closed_at": agora})
        if not caso.get("thread_id"):
            return
        tid = int(caso["thread_id"])
        # Tópico arquivado sai do cache do bot
        canal = self.bot.get_channel(tid) or await self.bot.fetch_channel(tid)
        if not isinstance(canal, discord.Thread):
            return
        if canal.archived:
            canal = await canal.edit(archived=False)
        try:
            msg = await canal.fetch_message(int(caso["message_id"]))
            await msg.edit(embed=self._embed(caso, await self._votos(caso["id"])), view=None)
        except (discord.HTTPException, TypeError, ValueError):
            pass
        await self._fechar_topico(canal)

    @expirar_casos.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        texto = "Ocorreu um erro interno."
        if isinstance(error, app_commands.CommandOnCooldown):
            texto = f"Aguarde **{error.retry_after:.0f}s** para abrir outro caso."
        else:
            logger.exception("[tribunal] %s", error)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=embeds.error(texto), ephemeral=True)
            else:
                await interaction.response.send_message(embed=embeds.error(texto), ephemeral=True)
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(TribunalCog(bot))
