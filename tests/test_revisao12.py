"""Premium temporário não pode impedir a compra do vitalício."""
from shared.supabase_client import vitalicio

assert vitalicio({"status": True, "info": {"expires_at": None}})
assert not vitalicio({"status": True, "info": {"expires_at": "2999-01-01T00:00:00+00:00"}})
assert not vitalicio({"status": False, "info": None})
assert not vitalicio({"status": False, "info": {"expires_at": None}})
assert not vitalicio(None)  # _run_async falhou
print("ok")
