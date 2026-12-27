# shared/mass_actions.py
"""Serviço de Moderação em Massa — processa filas em background."""
import asyncio
import logging
from datetime import timedelta, datetime, timezone

import discord

logger = logging.getLogger(__name__)


_NOMES = {"ban": "Banimento em massa", "kick": "Expulsão em massa", "mute": "Castigo em massa",
          "role_add": "Entrega de cargo", "role_remove": "Retirada de cargo"}


class MassActionService:
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self._tarefas: set[asyncio.Task] = set()

    async def run_job(
        self,
        interaction: discord.Interaction,
        action: str,
        targets: list[discord.Member],
        reason: str,
        duration: int | None = None,
        role: discord.Role | None = None,
    ):
        guild_id = str(interaction.guild.id)
        actor_id = str(interaction.user.id)

        def _create():
            return self.bot.supabase.table("mass_action_logs").insert({
                "guild_id": guild_id,
                "actor_id": actor_id,
                "action": action,
                "target_count": len(targets),
                "status": "running",
            }).execute()

        try:
            res = await self.db._run(_create)
        except Exception as e:
            logger.exception(
                "[MassAction.run_job] insert log falhou guild=%s: %s", guild_id, e,
            )
            res = None

        job_id = res.data[0]["id"] if (res and res.data) else None
        if job_id is None:
            try:
                await interaction.followup.send(
                    embed=discord.Embed(
                        title="<:negative:1566274395603738634> Falha ao iniciar",
                        description="Não foi possível registrar o job no banco. Nenhum alvo foi afetado.",
                        color=0xED4245,
                    ),
                    ephemeral=True,
                )
            except Exception:
                pass
            return

        emb = discord.Embed(
            title=f"<:y_tempo:1585488774459039787> {_NOMES.get(action, action)} em andamento...",
            description=f"Processando 0/{len(targets)}",
            color=0xFEE75C,
        )
        try:
            # reaproveita a mensagem da confirmação: o "Iniciando..." não fica parado
            msg = await interaction.edit_original_response(embed=emb, view=None)
        except Exception as e:
            logger.exception(
                "[MassAction.run_job] followup falhou guild=%s: %s", guild_id, e,
            )
            msg = None

        # Sem uma referência, o Python pode descartar a tarefa no meio do caminho
        tarefa = asyncio.create_task(self._safe_process(
            guild_id, job_id, msg, action, targets, reason, duration, role
        ))
        self._tarefas.add(tarefa)
        tarefa.add_done_callback(self._tarefas.discard)

    async def _safe_process(self, *args, **kwargs):
        """Wrapper que garante que erros em _process não somem silenciosamente."""
        try:
            await self._process(*args, **kwargs)
        except Exception as e:
            job_ref = args[1] if len(args) > 1 else "?"
            logger.exception("[MassAction._process] Job=%s crash: %s", job_ref, e)

    async def _process(
        self,
        guild_id: str,
        job_id,
        msg,
        action: str,
        targets: list[discord.Member],
        reason: str,
        duration: int | None,
        role: discord.Role | None,
    ):
        success = 0
        fail = 0
        report: list[dict] = []

        for i, member in enumerate(targets):
            try:
                if action == "ban":
                    await member.ban(reason=reason)
                elif action == "kick":
                    await member.kick(reason=reason)
                elif action == "mute":
                    if not duration or duration <= 0:
                        raise ValueError("duration inválida para mute")
                    await member.timeout(timedelta(minutes=int(duration)), reason=reason)
                elif action == "role_add":
                    if role is None:
                        raise ValueError("role não informada para role_add")
                    await member.add_roles(role, reason=reason)
                elif action == "role_remove":
                    if role is None:
                        raise ValueError("role não informada para role_remove")
                    await member.remove_roles(role, reason=reason)
                else:
                    raise ValueError(f"ação desconhecida: {action}")
                success += 1
            except Exception as e:
                fail += 1
                report.append({"user_id": str(member.id), "error": str(e)[:100]})

            if msg is not None and ((i + 1) % 10 == 0 or i == len(targets) - 1):
                try:
                    emb = msg.embeds[0]
                    emb.description = f"Processando {i + 1}/{len(targets)} (✅ {success} | ❌ {fail})"
                    await msg.edit(embed=emb)
                except Exception:
                    pass

                await asyncio.sleep(1.5)

        finished_at = datetime.now(timezone.utc).isoformat()

        def _finish():
            return self.bot.supabase.table("mass_action_logs").update({
                "success_count": success,
                "fail_count": fail,
                "report": report,
                "status": "done",
                "finished_at": finished_at,
            }).eq("id", job_id).execute()

        try:
            await self.db._run(_finish)
        except Exception as e:
            logger.exception(
                "[MassAction._process] update log falhou Job=%s: %s", job_id, e,
            )

        if msg is None:
            return

        emb = discord.Embed(
            title=f"<:positive:1566274397466009691> {_NOMES.get(action, action)} Concluído",
            description=(
                f"**Total alvo:** {len(targets)}\n"
                f"**Sucessos:** {success}\n"
                f"**Falhas:** {fail}"
            ),
            color=0x57F287 if fail == 0 else 0xFEE75C,
        )
        if report:
            fail_list = "\n".join(
                f"<@{r['user_id']}>: {r['error']}" for r in report[:10]
            )
            if len(report) > 10:
                fail_list += f"\n*+ {len(report) - 10} outros...*"
            emb.add_field(name="Motivos das Falhas", value=fail_list[:1024], inline=False)

        try:
            await msg.edit(embed=emb)
        except Exception:
            pass