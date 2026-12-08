"""Acesso controlado ao clone do repositório: caminhos seguros e comandos permitidos."""

import os
import shlex
import subprocess
from pathlib import Path

SECRET_MARKERS = ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "PRIVATE_KEY", "CREDENTIAL")

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    ".next", "target", "vendor", ".tox", ".mypy_cache", ".pytest_cache",
}

# Binários que o agente pode rodar, e subcomandos proibidos para cada um.
ALLOWED_COMMANDS: dict[str, set[str]] = {
    "npm": {"publish", "exec", "x", "login", "adduser", "token", "owner", "access", "unpublish"},
    "yarn": {"publish", "npm", "dlx", "login"},
    "pnpm": {"publish", "dlx", "exec", "login"},
    "pip": set(),
    "pip3": set(),
    "poetry": {"publish", "config"},
    "uv": {"publish"},
    "pytest": set(),
    "go": set(),
    "cargo": {"publish", "login", "owner", "yank"},
    "bundle": set(),
    "composer": set(),
    "mvn": {"deploy"},
    "gradle": {"publish"},
}
GIT_READONLY = {"diff", "status", "log", "show"}
SHELL_OPERATORS = {"&&", "||", "|", ";", ">", ">>", "<", "&"}


class CommandNotAllowed(ValueError):
    pass


def scrubbed_env() -> dict[str, str]:
    """Ambiente sem variáveis que parecem segredos (tokens, senhas, API keys)."""
    return {k: v for k, v in os.environ.items() if not any(m in k.upper() for m in SECRET_MARKERS)}


def safe_path(workdir: str, rel: str) -> Path:
    root = Path(workdir).resolve()
    p = (root / rel).resolve()
    if p != root and root not in p.parents:
        raise ValueError(f"Caminho fora do repositório: {rel}")
    if ".git" in p.relative_to(root).parts:
        raise ValueError("Acesso ao diretório .git não é permitido")
    return p


def validate_command(command: str) -> list[str]:
    try:
        argv = shlex.split(command)
    except ValueError as e:
        raise CommandNotAllowed(f"Comando inválido: {e}") from e
    if not argv:
        raise CommandNotAllowed("Comando vazio")
    if any(tok in SHELL_OPERATORS for tok in argv):
        raise CommandNotAllowed("Operadores de shell não são permitidos; rode um comando por vez")
    binary = os.path.basename(argv[0])
    sub = argv[1] if len(argv) > 1 else ""
    if binary == "git":
        if sub not in GIT_READONLY:
            raise CommandNotAllowed(f"Só git {sorted(GIT_READONLY)} é permitido")
        return argv
    if binary not in ALLOWED_COMMANDS:
        raise CommandNotAllowed(f"'{binary}' não está na lista de comandos permitidos")
    if sub in ALLOWED_COMMANDS[binary]:
        raise CommandNotAllowed(f"'{binary} {sub}' não é permitido")
    return argv


def truncate(text: str, limit: int = 8000) -> str:
    return text if len(text) <= limit else "...(cortado)...\n" + text[-limit:]


def run_command(command: str, workdir: str, timeout: int = 900) -> str:
    """Roda um comando permitido (sem shell) no clone e devolve código de saída + saída."""
    try:
        argv = validate_command(command)
    except CommandNotAllowed as e:
        return f"BLOQUEADO: {e}"
    try:
        p = subprocess.run(
            argv, cwd=workdir, capture_output=True, text=True, timeout=timeout, env=scrubbed_env()
        )
    except FileNotFoundError:
        return f"Comando não encontrado no sistema: {argv[0]}"
    except subprocess.TimeoutExpired:
        return f"Tempo esgotado após {timeout}s"
    return f"exit code: {p.returncode}\n{truncate((p.stdout or '') + (p.stderr or ''))}"


def run_shell(command: str, workdir: str, timeout: int = 1800) -> tuple[int, str]:
    """Roda o TEST_COMMAND configurado por você (confiável), via shell."""
    try:
        p = subprocess.run(
            command, shell=True, cwd=workdir, capture_output=True, text=True,
            timeout=timeout, env=scrubbed_env(),
        )
    except subprocess.TimeoutExpired:
        return 124, f"Tempo esgotado após {timeout}s"
    return p.returncode, truncate((p.stdout or "") + (p.stderr or ""), 4000)


def list_repo_files(workdir: str, subdir: str = ".", limit: int = 400) -> list[str]:
    root = Path(workdir).resolve()
    start = safe_path(workdir, subdir)
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(start):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for f in sorted(filenames):
            out.append(str((Path(dirpath) / f).relative_to(root)))
            if len(out) >= limit:
                return out
    return out
