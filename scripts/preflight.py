# scripts/preflight.py
"""Script de verificação (Preflight) de integridade do bot, banco e código."""
import os
import sys
import re
from pathlib import Path
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

REQUIRED_ENVS = ["DISCORD_TOKEN", "SUPABASE_URL", "SUPABASE_KEY", "MP_ACCESS_TOKEN", "BASE_URL"]
REQUIRED_FOLDERS = ["cogs", "shared", "utils", "templates", "static", "fonts", "deco"]

# Nomes dos arquivos (o script buscará em qualquer subpasta de cogs/)
REQUIRED_COGS = [
    "profile.py", "economy.py", 
    "logs.py", "analytics.py", "core.py", "settings.py"
]

# Tabelas e colunas obrigatórias
REQUIRED_TABLES = {
    "guild_settings": ["guild_id", "poinmod_role_id", "announce_author_name"],
    "reaction_role_messages": ["menu_mode", "temp_time", "temp_unit", "require_role_id", "voice_channel_id"],
    "user_profiles": ["blur", "opacity", "font_style", "avatar_decoration", "background_url"],
    "guild_analytics": ["guild_id", "date", "messages_count", "coins_earned"]
}

def check_env():
    print("--- 1. Variáveis de Ambiente ---")
    missing = [env for env in REQUIRED_ENVS if not os.getenv(env)]
    if missing:
        print(f"[ERRO] Variáveis faltando no .env: {', '.join(missing)}")
        return False
    print("[OK] Todas as variáveis de ambiente configuradas.")
    return True

def check_files():
    print("\n--- 2. Estrutura de Arquivos ---")
    ok = True
    for folder in REQUIRED_FOLDERS:
        if not Path(folder).exists():
            print(f"[ERRO] Pasta ausente: {folder}")
            ok = False
            
    for cog in REQUIRED_COGS:
        # Busca recursivamente dentro da pasta cogs/
        found = list(Path("cogs").rglob(cog))
        if not found:
            print(f"[ERRO] Cog ausente: {cog}")
            ok = False
        else:
            # Mostra o caminho relativo encontrado
            print(f"[OK] Cog encontrado: {found[0]}")
            
    if ok: print("[OK] Estrutura de pastas e cogs validada.")
    return ok

def check_code_implementations():
    print("\n--- 3. Implementações de Código ---")
    ok = True
            
    # Logs
    logs_path = next(Path("cogs").rglob("logs.py"), None)
    if logs_path:
        content = logs_path.read_text(encoding="utf-8")
        if "log_channels.get" not in content:
            print("[ERRO] Logs: Sistema de canais subdivididos não encontrado.")
            ok = False

    # Flask Profile
    web_path = Path("bot/web.py")
    if web_path.exists():
        content = web_path.read_text(encoding="utf-8")
        if "/meu-perfil" not in content:
            print("[ERRO] Flask: Rota /meu-perfil não implementada.")
            ok = False

    if ok: print("[OK] Implementações de código verificadas.")
    return ok

def check_db():
    print("\n--- 4. Tabelas e Colunas no Supabase ---")
    url, key = os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY")
    if not url or not key:
        print("[ERRO] Credenciais do Supabase ausentes. Pulando DB.")
        return False
        
    supabase = create_client(url, key)
    ok = True
    
    for table, columns in REQUIRED_TABLES.items():
        try:
            supabase.table(table).select(",".join(columns)).limit(1).execute()
            print(f"[OK] Tabela e colunas validadas: {table}")
        except Exception as e:
            print(f"[ERRO] Falha na tabela {table}: {str(e)}")
            ok = False
            
    return ok

if __name__ == "__main__":
    print("🦦 Iniciando Preflight do PoinBot...\n")
    env_ok = check_env()
    files_ok = check_files()
    code_ok = check_code_implementations()
    db_ok = check_db()
    
    print("\n--- RESUMO ---")
    if all([env_ok, files_ok, code_ok, db_ok]):
        print("✅ Tudo pronto! O bot está sincronizado e sem pendências.")
    else:
        print("❌ Existem pendências. Verifique os erros acima.")