"""Seleção dos repositórios da conta que o agente deve monitorar (sem dependências externas)."""

from fnmatch import fnmatch


def filter_repos(raw_repos: list[dict], include_forks: bool = False,
                 exclude: list[str] | None = None) -> list[str]:
    """Mantém repos ativos em que o token pode dar push. `exclude` aceita padrões: 'eu/old-*'."""
    exclude = exclude or []
    selected = []
    for r in raw_repos:
        name = r["full_name"]
        if r.get("archived") or r.get("disabled"):
            continue
        if r.get("fork") and not include_forks:
            continue
        if not (r.get("permissions") or {}).get("push", True):
            continue
        if any(fnmatch(name.lower(), pat.lower()) for pat in exclude):
            continue
        selected.append(name)
    return sorted(selected)
