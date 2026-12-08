"""Ferramentas do agente corretor. Todas operam dentro do clone (state["workdir"])."""

from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from dependabot_fixer.workspace import list_repo_files, run_command as _run, safe_path

MAX_READ = 30_000


@tool
def list_files(state: Annotated[dict, InjectedState], subdir: str = ".") -> str:
    """Lista arquivos do repositório (caminhos relativos), ignorando node_modules, .git etc."""
    files = list_repo_files(state["workdir"], subdir)
    return "\n".join(files) or "(vazio)"


@tool
def read_file(state: Annotated[dict, InjectedState], path: str) -> str:
    """Lê um arquivo do repositório pelo caminho relativo."""
    try:
        text = safe_path(state["workdir"], path).read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError) as e:
        return f"Erro: {e}"
    return text if len(text) <= MAX_READ else text[:MAX_READ] + "\n...(arquivo cortado)"


@tool
def write_file(state: Annotated[dict, InjectedState], path: str, content: str) -> str:
    """Sobrescreve um arquivo do repositório com o conteúdo completo informado."""
    try:
        p = safe_path(state["workdir"], path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    except (OSError, ValueError) as e:
        return f"Erro: {e}"
    return f"OK: {path} ({len(content)} caracteres)"


@tool
def run_command(state: Annotated[dict, InjectedState], command: str) -> str:
    """Roda UM comando na raiz do repositório (sem shell). Permitidos: npm, yarn, pnpm, pip,
    poetry, uv, pytest, go, cargo, bundle, composer, mvn, gradle e git diff/status/log/show.
    Use --prefix/-C ou caminhos para subpastas, pois não há `cd`."""
    return _run(command, state["workdir"])


WORKSPACE_TOOLS = [list_files, read_file, write_file, run_command]
