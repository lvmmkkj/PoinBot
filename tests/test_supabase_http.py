"""O cliente do Supabase roda em várias threads: não pode voltar para HTTP/2 (Errno 11)."""
import os

os.environ["SUPABASE_URL"] = "https://exemplo.supabase.co"
os.environ["SUPABASE_KEY"] = "a.b.c"

from shared.supabase_client import _build_sync_client

sb = _build_sync_client()
for sessao in (sb.postgrest.session, sb.table("x").session):
    assert sessao._transport._pool._http2 is False
    assert sessao.follow_redirects
print("ok")
