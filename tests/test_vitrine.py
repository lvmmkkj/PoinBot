from types import SimpleNamespace as NS

from bot.web import _get_invite_cached, _servidor_publico


def test_so_servidor_publico_entra_na_vitrine():
    def guild(features=(), vanity=None):
        return NS(id=1, features=list(features), vanity_url_code=vanity)

    assert not _servidor_publico(guild())
    assert not _servidor_publico(guild(["INVITE_SPLASH"]))
    assert _servidor_publico(guild(["COMMUNITY"]))
    assert _servidor_publico(guild(["DISCOVERABLE"]))
    assert _servidor_publico(guild(vanity="poin"))
    assert _get_invite_cached(guild(vanity="poin")) == "https://discord.gg/poin"
