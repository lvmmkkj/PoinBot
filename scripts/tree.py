"""Imprime a árvore de arquivos do projeto — útil para debug e documentação.

Uso:
    python scripts/tree.py                  # árvore completa
    python scripts/tree.py --depth 2        # limita a 2 níveis
    python scripts/tree.py --ignore venv    # ignora pastas específicas
    python scripts/tree.py --dirs-only      # só diretórios
    python scripts/tree.py --ascii          # força ASCII (Windows antigo)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# ---------- Configuração de encoding (Windows) ----------
# No Windows, stdout pode ser cp1252 e quebra ao imprimir ├──. Força UTF-8
# quando possível; o fallback ASCII cobre consoles ainda mais antigos.
def _reconfigure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


DEFAULT_IGNORE = {
    ".git", ".venv", "venv", "env", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "node_modules", ".idea", ".vscode",
    ".DS_Store", "dist", "build", ".next",
}

IGNORE_EXTS = {".pyc", ".pyo", ".log", ".tmp", ".swp"}


# ---------- Glifos (UTF-8 ou ASCII fallback) ----------
class Glyphs:
    def __init__(self, ascii_mode: bool = False):
        if ascii_mode:
            self.tee = "|-- "
            self.elbow = "`-- "
            self.pipe = "|   "
            self.space = "    "
        else:
            self.tee = "├── "
            self.elbow = "└── "
            self.pipe = "│   "
            self.space = "    "


# ---------- Cores ----------
class Colors:
    def __init__(self, enabled: bool = True):
        if enabled:
            self.blue = "\033[94m"
            self.cyan = "\033[96m"
            self.green = "\033[92m"
            self.yellow = "\033[93m"
            self.muted = "\033[90m"
            self.reset = "\033[0m"
            self.bold = "\033[1m"
        else:
            self.blue = self.cyan = self.green = self.yellow = ""
            self.muted = self.reset = self.bold = ""


# ---------- Utilidades ----------
def _deve_ignorar(path: Path, ignore: set[str]) -> bool:
    if path.name in ignore:
        return True
    if path.suffix in IGNORE_EXTS:
        return True
    return False


def _fmt_size(b: int) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.0f} {u}" if u == "B" else f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} TB"


def _contar(path: Path, ignore: set[str]) -> tuple[int, int]:
    dirs = files = 0
    try:
        for p in path.iterdir():
            if _deve_ignorar(p, ignore):
                continue
            if p.is_dir():
                dirs += 1
                d, f = _contar(p, ignore)
                dirs += d
                files += f
            else:
                files += 1
    except PermissionError:
        pass
    return dirs, files


def _imprimir(
    path: Path,
    prefix: str,
    ignore: set[str],
    g: Glyphs,
    c: Colors,
    max_depth: int | None,
    current_depth: int,
    dirs_only: bool,
) -> None:
    if max_depth is not None and current_depth > max_depth:
        return

    try:
        entries = sorted(
            [p for p in path.iterdir() if not _deve_ignorar(p, ignore)],
            key=lambda p: (not p.is_dir(), p.name.lower()),
        )
    except PermissionError:
        return

    if dirs_only:
        entries = [e for e in entries if e.is_dir()]

    total = len(entries)
    for i, entry in enumerate(entries):
        ultimo = i == total - 1
        conector = g.elbow if ultimo else g.tee
        extensao = g.space if ultimo else g.pipe

        if entry.is_dir():
            try:
                n_sub = sum(
                    1 for sub in entry.iterdir()
                    if not _deve_ignorar(sub, ignore)
                )
            except PermissionError:
                n_sub = 0
            rotulo = f"{c.blue}{entry.name}/{c.reset}"
            if n_sub:
                rotulo += f" {c.muted}({n_sub}){c.reset}"
            print(f"{prefix}{conector}{rotulo}")
            _imprimir(
                entry, prefix + extensao, ignore, g, c,
                max_depth, current_depth + 1, dirs_only,
            )
        else:
            try:
                tamanho = entry.stat().st_size
            except OSError:
                tamanho = 0
            nome = entry.name
            if entry.suffix == ".py":
                nome = f"{c.green}{nome}{c.reset}"
            elif entry.suffix in (".json", ".md", ".txt", ".yml", ".yaml", ".toml"):
                nome = f"{c.yellow}{nome}{c.reset}"
            print(f"{prefix}{conector}{nome} {c.muted}({_fmt_size(tamanho)}){c.reset}")


# ---------- CLI ----------
def main() -> None:
    _reconfigure_stdout()

    parser = argparse.ArgumentParser(description="Árvore de arquivos do projeto")
    parser.add_argument("--depth", "-d", type=int, default=None,
                        help="Profundidade máxima (padrão: ilimitada)")
    parser.add_argument("--ignore", "-i", nargs="*", default=[],
                        help="Pastas/arquivos extras para ignorar")
    parser.add_argument("--root", "-r", default=".",
                        help="Raiz do projeto (padrão: cwd)")
    parser.add_argument("--dirs-only", action="store_true",
                        help="Mostra apenas diretórios")
    parser.add_argument("--no-color", action="store_true",
                        help="Desativa cores ANSI")
    parser.add_argument("--ascii", action="store_true",
                        help="Usa caracteres ASCII (|-- e `--) em vez de ├──")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not root.exists():
        print(f"ERRO: {root} não existe", file=sys.stderr)
        sys.exit(1)

    ignore = DEFAULT_IGNORE | set(args.ignore)
    g = Glyphs(ascii_mode=args.ascii)
    c = Colors(enabled=not args.no_color)

    dirs, files = _contar(root, ignore)

    print(f"{c.bold}{root.name}/{c.reset}")
    _imprimir(
        root, prefix="", ignore=ignore, g=g, c=c,
        max_depth=args.depth, current_depth=0,
        dirs_only=args.dirs_only,
    )
    print(f"\n{c.muted}{dirs} diretórios · {files} arquivos{c.reset}")


if __name__ == "__main__":
    main()