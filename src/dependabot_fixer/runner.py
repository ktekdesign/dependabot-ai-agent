"""Roda o agente em vários repositórios e manda UM email de resumo."""

import os

from dependabot_fixer.alerts import skipped_summary
from dependabot_fixer.config import load_settings
from dependabot_fixer.digest import build_digest
from dependabot_fixer.github_client import GitHub
from dependabot_fixer.notify import send_email
from dependabot_fixer.repos import filter_repos
from dependabot_fixer.usage import estimate_cost

KEEP = ("status", "pr_url", "pr_number", "error", "test_ok", "agent_summary",
        "usage", "model_name", "escalated", "skipped", "still_vulnerable")
# Com escalada, são até 2 tentativas de 40 passos (fixer + tools) além dos nós fixos.
RECURSION_LIMIT = 250


def resolve_repos(explicit: list[str] | None = None) -> list[str]:
    """Repos informados (argumentos ou REPOS); vazio ou 'all' = todos os repos da conta."""
    explicit = explicit or [r.strip() for r in os.getenv("REPOS", "").split(",") if r.strip()]
    if explicit and [r.lower() for r in explicit] != ["all"]:
        return explicit
    s = load_settings()
    raw = GitHub(s.github_token).list_account_repos(s.repo_affiliation)
    return filter_repos(raw, s.include_forks, s.exclude_repos)


def run(repos: list[str] | None = None) -> int:
    from dependabot_fixer.graph import graph  # import tardio: só carrega LangGraph quando precisa

    s = load_settings()
    repos = resolve_repos(repos)
    print(f"Monitorando {len(repos)} repositório(s)")

    results = []
    for repo in repos:
        try:
            out = graph.invoke({"repo": repo, "send_email": False},
                               {"recursion_limit": RECURSION_LIMIT})
        except Exception as e:  # noqa: BLE001 - um repo com problema não para os outros
            out = {"status": "error", "error": f"{type(e).__name__}: {e}"}
        result = {"repo": repo, **{k: out.get(k) for k in KEEP}}
        results.append(result)
        detail = result.get("pr_url") or result.get("error") or ""
        cost = estimate_cost(result.get("usage"))
        extra = ""
        if result.get("usage"):
            extra = f" [{result.get('model_name')}" + (", escalado" if result.get("escalated") else "")
            extra += f", US$ {cost:.2f}]" if cost is not None else "]"
        print(f"- {repo}: {result['status']} {detail}".rstrip() + extra)
        if left := skipped_summary(result.get("skipped")):
            print("  Deixados para o Dependabot:\n" + "\n".join(f"  {line}" for line in left.splitlines()))

    total = sum(estimate_cost(r.get("usage")) or 0 for r in results)
    print(f"Custo estimado do Claude nesta execução: US$ {total:.2f}")

    digest = build_digest(results, s.notify_when_clean)
    if digest:
        try:
            send_email(s, *digest)
            print(f"Email enviado: {digest[0]}")
        except Exception as e:  # noqa: BLE001
            print(f"Aviso: email não enviado ({type(e).__name__}: {e})")
    else:
        print("Nada que precise da sua atenção; email não enviado.")

    return 1 if any(r["status"] == "error" for r in results) else 0


def list_repos() -> int:
    repos = resolve_repos()
    print(f"{len(repos)} repositório(s) seriam monitorados:")
    for r in repos:
        print(f"- {r}")
    return 0
