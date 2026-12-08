"""Operações git. O token vai só no header HTTP do comando, nunca fica salvo no .git/config."""

import base64
import subprocess

from dependabot_fixer.workspace import scrubbed_env

IDENTITY = [
    "-c", "user.name=dependabot-ai-fixer",
    "-c", "user.email=dependabot-ai-fixer@users.noreply.github.com",
]


def _auth_args(token: str) -> tuple[list[str], str]:
    b64 = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return ["-c", f"http.https://github.com/.extraheader=AUTHORIZATION: basic {b64}"], b64


def _git(label: str, args: list[str], cwd: str | None = None, token: str | None = None) -> str:
    auth, b64 = _auth_args(token) if token else ([], "")
    env = {**scrubbed_env(), "GIT_TERMINAL_PROMPT": "0"}
    p = subprocess.run(
        ["git", *auth, *args], cwd=cwd, capture_output=True, text=True, timeout=600, env=env
    )
    if p.returncode != 0:
        msg = (p.stderr or p.stdout or "").strip()
        if token:
            msg = msg.replace(token, "***").replace(b64, "***")
        raise RuntimeError(f"git {label} falhou: {msg[-2000:]}")
    return p.stdout


def clone(repo: str, token: str, base_branch: str, dest: str) -> None:
    _git("clone", ["clone", "--depth", "1", "--branch", base_branch,
                   f"https://github.com/{repo}.git", dest], token=token)


def create_branch(workdir: str, branch: str) -> None:
    _git("checkout", ["checkout", "-b", branch], cwd=workdir)


def has_changes(workdir: str) -> bool:
    return bool(_git("status", ["status", "--porcelain", "--untracked-files=no"], cwd=workdir).strip())


def changed_files(workdir: str) -> list[str]:
    return _git("diff", ["diff", "--name-only"], cwd=workdir).split()


def reset_hard(workdir: str) -> None:
    """Descarta todas as mudanças (para uma nova tentativa a partir do estado original)."""
    _git("reset", ["reset", "--hard", "HEAD"], cwd=workdir)
    _git("clean", ["clean", "-fd"], cwd=workdir)


def commit(workdir: str, message: str) -> None:
    # Só arquivos já versionados (manifestos/lockfiles); evita commitar lixo gerado.
    _git("add", ["add", "-u"], cwd=workdir)
    _git("commit", [*IDENTITY, "commit", "-m", message], cwd=workdir)


def push(repo: str, token: str, workdir: str, branch: str) -> None:
    _git("push", ["push", f"https://github.com/{repo}.git", f"HEAD:refs/heads/{branch}"],
         cwd=workdir, token=token)
