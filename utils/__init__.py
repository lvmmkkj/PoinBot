"""Utils package — helpers compartilhados do PoinBot."""

from shared.cache import guild_cache, afk_cache, xp_cooldowns, emoji_image_cache
from shared.supabase_client import Database, build_database
from shared.constants import GSF, xp_for_level, level_from_exp

from .checks import check_admin_or_poinmod, is_admin_or_poinmod
from .xp_math import xp_por_mensagem, xp_necessario_nivel, calcular_novo_nivel

# ⚠️ processar_level_up NÃO é re-exportado daqui.
# Ele vive em `cogs.leveling.rewards.processar_level_up`.
# Motivo: importá-lo aqui gera ciclo:
#   utils → cogs.leveling.rewards → utils.components → utils
# Importe direto do módulo original quando precisar.

__all__ = [
    "guild_cache", "afk_cache", "xp_cooldowns", "emoji_image_cache",
    "Database", "build_database", "GSF", "xp_for_level", "level_from_exp",
    "check_admin_or_poinmod", "is_admin_or_poinmod",
    "xp_por_mensagem", "xp_necessario_nivel", "calcular_novo_nivel",
]