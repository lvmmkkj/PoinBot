"""Validação de URL de imagem de fundo, usada pelo site e pelo Discord.

Regras iguais nos dois lados:
- só http(s), até 500 caracteres, sem caracteres que quebrem o CSS do perfil público;
- o endereço precisa apontar para a internet pública (nada de localhost/rede interna);
- a resposta precisa ser 200 com Content-Type de imagem.
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request

_CHARS_PROIBIDOS = "'\"()\\<>{};"
_MAX_REDIRECTS = 3
_TIMEOUT = 6


def formato_valido(url: str | None) -> bool:
    if not url:
        return False
    url = url.strip()
    return (
        url.startswith(("http://", "https://"))
        and len(url) <= 500
        and not any(c in url for c in _CHARS_PROIBIDOS)
        and not any(c.isspace() for c in url)
    )


def _host_publico(url: str) -> bool:
    host = urllib.parse.urlsplit(url).hostname
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            return False
    return True


class _SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # redirecionamento é tratado à mão
        return None


_opener = urllib.request.build_opener(_SemRedirect)


def checar_imagem_url(url: str | None) -> str | None:
    """Retorna None se a URL for uma imagem válida, ou a mensagem de erro para o usuário.

    Faz requisição de rede: no bot, chame com asyncio.to_thread.
    """
    if not formato_valido(url):
        return "Use um link começando com http:// ou https://, sem espaços nem aspas."
    atual = url.strip()
    for _ in range(_MAX_REDIRECTS + 1):
        if not _host_publico(atual):
            return "Esse endereço não pode ser usado. Use um link público de imagem."
        req = urllib.request.Request(atual, method="GET", headers={
            "User-Agent": "Mozilla/5.0 (compatible; PoinBot/1.0)",
            "Range": "bytes=0-0",
        })
        try:
            with _opener.open(req, timeout=_TIMEOUT) as r:
                tipo = (r.headers.get("Content-Type") or "").lower()
                if not tipo.startswith("image/"):
                    return "O link não leva direto a uma imagem. Copie o endereço da imagem (termina em .png, .jpg, .gif...)."
                return None
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                atual = urllib.parse.urljoin(atual, e.headers["Location"])
                if not atual.startswith(("http://", "https://")):
                    return "O link redireciona para um endereço inválido."
                continue
            return f"Não consegui abrir a imagem (erro {e.code}). Confira se o link é público."
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return "Não consegui abrir a imagem a tempo. Confira o link e tente de novo."
    return "O link redireciona vezes demais."
