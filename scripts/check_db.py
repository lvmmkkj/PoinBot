# scripts/check_db.py
"""Script para auditar e validar o esquema do banco de dados no Supabase."""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

EXPECTED_SCHEMA = {
    "guild_settings": [
        "guild_id", "poinmod_role_id", "cooldown", "min_xp", "max_xp",
        "announce_channel", "announce_mode", "announce_message", "announce_type",
        "announce_title", "announce_color", "announce_image", "announce_show_avatar",
        "announce_author_name", "announce_author_icon", "announce_footer_text", "announce_thumbnail",
        "xp_multiplier", "voice_enabled", "voice_multiplier", "voice_cooldown", "voice_min_users",
        "voice_ignore_muted", "voice_ignore_bots", "join_role_id", "stack_roles", "coleave",
        "weekly_system", "blacklisted_roles", "blacklisted_text_channels", "blacklisted_voice_channels",
        "role_boosters", "channel_boosters", "log_channels", "blocked_commands",
        "cmd_block_ignore_admins", "automod_config"
    ],
    "user_levels": [
        "guild_id", "user_id", "exp", "level", "voice_exp", "weekly_exp", "streak", "last_streak_at"
    ],
    "user_profiles": [
        "guild_id", "user_id", "bio", "color", "font_style", "background_url",
        "blur", "opacity", "avatar_decoration", "selected_badges",
        "profile_font", "profile_animation", "profile_cursor"
    ],
    "level_rewards": [
        "guild_id", "level_required", "role_id"
    ],
    "guild_analytics": [
        "guild_id", "date", "messages_count", "voice_minutes", "coins_earned"
    ],
    "bot_premium": [
        "guild_id", "status", "expires_at", "user_id", "payment_id"
    ],
    "economy_transactions": [
        "user_id", "guild_id", "amount", "type", "meta"
    ],
    "user_infractions": [
        "guild_id", "user_id", "moderator_id", "type", "reason", "created_at"
    ],
}

def get_supabase_client() -> Client | None:
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_KEY")
    if not url or not key:
        print("SUPABASE_URL e SUPABASE_KEY nao encontrados no .env")
        return None
    return create_client(url, key)

def check_tables():
    print("Auditoria do banco de dados Supabase...\n")
    supabase = get_supabase_client()
    if not supabase:
        sys.exit(1)

    missing_tables = []
    missing_columns = {}

    for table, expected_cols in EXPECTED_SCHEMA.items():
        print(f"Verificando tabela: {table}")
        try:
            supabase.table(table).select(",".join(expected_cols)).limit(1).execute()
            print(f"  OK - Tabela e colunas corretas.")
        except Exception as e:
            erro_msg = str(e).lower()
            if "does not exist" in erro_msg or "relation" in erro_msg:
                print(f"  ERRO - Tabela nao encontrada.")
                missing_tables.append(table)
                continue
            if "could not find" in erro_msg and "column" in erro_msg:
                cols_ausentes = []
                for col in expected_cols:
                    try:
                        supabase.table(table).select(col).limit(1).execute()
                    except Exception:
                        cols_ausentes.append(col)
                if cols_ausentes:
                    print(f"  AVISO - Faltam colunas: {', '.join(cols_ausentes)}")
                    missing_columns[table] = cols_ausentes
                else:
                    print(f"  OK - Tabela e colunas OK (aviso do PostgREST).")
            else:
                print(f"  ERRO desconhecido: {e}")

    print("\n" + "="*50)
    print("RESUMO DA AUDITORIA")
    print("="*50)

    if not missing_tables and not missing_columns:
        print("Banco 100% sincronizado com o codigo.")
    else:
        if missing_tables:
            print(f"\nTABELAS FALTANDO ({len(missing_tables)}):")
            for t in missing_tables:
                print(f"  - {t}")
        if missing_columns:
            print(f"\nCOLUNAS FALTANDO ({len(missing_columns)} tabelas):")
            for t, cols in missing_columns.items():
                print(f"  - Tabela '{t}': {', '.join(cols)}")
        print("\nSOLUCAO (SQL para o Supabase):")
        if missing_columns:
            for t, cols in missing_columns.items():
                for c in cols:
                    print(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS {c} TEXT;")
            print("\nNOTIFY pgrst, 'reload schema';")
        if missing_tables:
            print("\nCriar as tabelas listadas acima manualmente ou via script SQL.")

if __name__ == "__main__":
    check_tables()