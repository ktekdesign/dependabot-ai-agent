"""Parsing e seleção dos alertas do Dependabot (sem dependências externas)."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

SEVERITY_ORDER = {"low": 0, "medium": 1, "moderate": 1, "high": 2, "critical": 3}
DEPENDABOT_LOGIN = "dependabot[bot]"


@dataclass
class Alert:
    number: int
    package: str
    ecosystem: str
    manifest: str
    scope: str | None
    severity: str
    ghsa: str
    summary: str
    vulnerable_range: str
    patched_version: str | None
    url: str
    created_at: str = ""  # ISO 8601, ex.: 2026-12-07T09:00:00Z
    # Preenchido quando o Dependabot só resolve este alerta com uma atualização MAJOR:
    # o agente tenta uma alternativa que não quebre o projeto.
    dependabot_major_pr: dict | None = None  # {"number", "url", "title", "bumps"}


def parse_alert(raw: dict) -> Alert:
    dep = raw.get("dependency") or {}
    pkg = dep.get("package") or {}
    adv = raw.get("security_advisory") or {}
    vuln = raw.get("security_vulnerability") or {}
    patched = (vuln.get("first_patched_version") or {}).get("identifier")
    return Alert(
        number=raw["number"],
        package=pkg.get("name", ""),
        ecosystem=pkg.get("ecosystem", ""),
        manifest=dep.get("manifest_path", ""),
        scope=dep.get("scope"),
        severity=(vuln.get("severity") or adv.get("severity") or "low").lower(),
        ghsa=adv.get("ghsa_id", ""),
        summary=adv.get("summary", ""),
        vulnerable_range=vuln.get("vulnerable_version_range", ""),
        patched_version=patched,
        url=raw.get("html_url", ""),
        created_at=raw.get("created_at") or "",
    )


# ---------------------------------------------------------------- convivência com o Dependabot

def dependabot_pulls(open_pulls: list[dict]) -> list[dict]:
    """PRs abertos pelo próprio Dependabot (individuais ou agrupados)."""
    return [
        pr for pr in open_pulls
        if (pr.get("user") or {}).get("login") == DEPENDABOT_LOGIN
        or (pr.get("head") or {}).get("ref", "").startswith("dependabot/")
    ]


def _mentions_package(text: str, package: str) -> bool:
    # Nome exato: não casa "lodash" dentro de "lodash.merge", "lodash-es" ou "@x/lodash",
    # mas aceita "lodash" seguido de espaço, crase, pontuação ou versão ("lodash-4.17.21").
    pattern = rf"(?<![\w@/.\-]){re.escape(package)}(?![\w/]|[.\-][A-Za-z_])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def _pr_text(pr: dict) -> str:
    return f"{pr.get('title') or ''}\n{pr.get('body') or ''}"


def covering_pulls(alert: Alert, pulls: list[dict]) -> list[dict]:
    """PRs do Dependabot que ATUALIZAM o pacote do alerta.

    Conta só quando o pacote aparece numa atualização ("Bump lodash from 4.17.20 to 4.17.21",
    "Updates `postcss` from 8.4.31 to 8.5.23"); menções soltas nas release notes não contam.
    """
    if not alert.package:
        return []
    name = alert.package.lower()
    return [pr for pr in pulls
            if any(pkg.lower() == name for pkg, _, _ in bumps(_pr_text(pr)))]


def covering_pull(alert: Alert, pulls: list[dict]) -> dict | None:
    """Primeiro PR do Dependabot que atualiza o pacote do alerta (ou None)."""
    found = covering_pulls(alert, pulls)
    return found[0] if found else None


_BUMP = re.compile(
    r"`?(?P<pkg>[@\w./\-]+)`?\]?(?:\([^)]*\))?\s+from\s+v?(?P<from>\d+\.\d+[\w.\-+]*)"
    r"\s+to\s+v?(?P<to>\d+\.\d+[\w.\-+]*)",
    flags=re.IGNORECASE,
)


def _major_minor(version: str) -> tuple[int, int]:
    parts = re.findall(r"\d+", version)
    return int(parts[0]), int(parts[1]) if len(parts) > 1 else 0


def is_breaking(from_v: str, to_v: str) -> bool:
    """Semver: muda a major, ou a minor quando a major é 0 (0.26 → 0.27 também quebra)."""
    (fmaj, fmin), (tmaj, tmin) = _major_minor(from_v), _major_minor(to_v)
    return tmaj > fmaj or (fmaj == 0 and tmaj == 0 and tmin != fmin)


# PRs agrupados grandes listam as atualizações numa tabela:
# | Package | From | To |
# | [next](https://github.com/vercel/next.js) | `15.5.29` | `16.5.1` |
_TABLE_ROW = re.compile(
    r"^\|\s*\[?`?(?P<pkg>[@\w./\-]+)`?\]?(?:\([^)]*\))?\s*\|"
    r"\s*`?v?(?P<from>\d+\.\d+[\w.\-+]*)`?\s*\|\s*`?v?(?P<to>\d+\.\d+[\w.\-+]*)`?\s*\|",
    flags=re.MULTILINE,
)


def bumps(text: str) -> list[tuple[str, str, str]]:
    """Atualizações citadas num PR do Dependabot: [(pacote, de, para), ...].

    Reconhece frases ("Bump next from 15.5.29 to 16.5.1", "Updates `next` from ... to ...")
    e linhas de tabela dos PRs agrupados.
    """
    found = []
    for m in [*_BUMP.finditer(text), *_TABLE_ROW.finditer(text)]:
        # O ponto final da frase ("... to 16.5.1.") não faz parte da versão.
        item = (m["pkg"].lstrip("[`"), m["from"].rstrip("."), m["to"].rstrip("."))
        if item not in found:
            found.append(item)
    return found


def major_bumps(text: str) -> list[str]:
    """Atualizações MAJOR citadas num PR do Dependabot ("Bump next from 15.5.29 to 16.5.1",
    "Updates `next` from 15.5.29 to 16.5.1"). Devolve ex.: ["next 15.5.29 → 16.5.1"]."""
    return [f"{pkg} {f} → {t}" for pkg, f, t in bumps(text) if is_breaking(f, t)]


def split_dev_alerts(alerts: list[Alert], include_dev: bool) -> tuple[list[Alert], list[dict]]:
    """Separa alertas de dependências de desenvolvimento, que não chegam à produção.

    Com include_dev=False (padrão), eles ficam com o Dependabot e não geram custo de IA.
    Escopo desconhecido conta como produção, por segurança.
    """
    if include_dev:
        return alerts, []
    keep = [a for a in alerts if a.scope != "development"]
    dev = [{"number": a.number, "package": a.package} for a in alerts if a.scope == "development"]
    return keep, dev


def skipped_summary(skipped: dict | None) -> str:
    """Texto curto sobre o que ficou com o Dependabot; vazio se nada foi pulado."""
    skipped = skipped or {}
    lines = []
    for s in skipped.get("dependabot_pr", []):
        title = f" \"{s['pr_title']}\"" if s.get("pr_title") else ""
        lines.append(f"- #{s['number']} `{s['package']}`: PR do Dependabot já aberto{title} "
                     f"({s['pr_url']})")
    dev = skipped.get("dev", [])
    if dev:
        pkgs = ", ".join(f"#{s['number']} `{s['package']}`" for s in dev[:10])
        more = f" e mais {len(dev) - 10}" if len(dev) > 10 else ""
        lines.append(f"- {len(dev)} alerta(s) de dependências de desenvolvimento ignorados "
                     f"(INCLUDE_DEV_ALERTS=false): {pkgs}{more}")
    for s in skipped.get("too_recent", []):
        lines.append(f"- #{s['number']} `{s['package']}`: alerta com {s['age_hours']}h, "
                     "aguardando o Dependabot tentar primeiro")
    return "\n".join(lines)


def _age_hours(created_at: str, now: datetime) -> float | None:
    if not created_at:
        return None
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (now - created) / timedelta(hours=1)


def leave_to_dependabot(alerts: list[Alert], pulls: list[dict], min_age_hours: float = 24,
                        skip_dependabot_prs: bool = True,
                        now: datetime | None = None) -> tuple[list[Alert], dict[str, list[dict]]]:
    """Separa os alertas que o Dependabot já está tratando (ou ainda pode tratar).

    Devolve (alertas para o agente, {"dependabot_pr": [...], "too_recent": [...]}).
    """
    now = now or datetime.now(timezone.utc)
    pulls = dependabot_pulls(pulls) if skip_dependabot_prs else []
    mine: list[Alert] = []
    skipped: dict[str, list[dict]] = {"dependabot_pr": [], "too_recent": []}
    for a in alerts:
        prs = covering_pulls(a, pulls)
        safe = [pr for pr in prs if not major_bumps(_pr_text(pr))]
        if safe:
            # O Dependabot tem uma correção sem major: fica com ele.
            pr = safe[0]
            skipped["dependabot_pr"].append(
                {"number": a.number, "package": a.package, "pr_url": pr.get("html_url", ""),
                 "pr_title": pr.get("title", "")})
            continue
        if prs and a.scope == "development":
            # PR major cobrindo ferramenta de desenvolvimento: não vale o custo de uma
            # alternativa (não vai para produção). Fica com o Dependabot.
            pr = prs[0]
            skipped["dependabot_pr"].append(
                {"number": a.number, "package": a.package, "pr_url": pr.get("html_url", ""),
                 "pr_title": pr.get("title", ""), "dev_major": True})
            continue
        if prs:
            # Todos os PRs dele são major e o alerta é de produção:
            # o agente procura uma alternativa que não quebre.
            pr = prs[0]
            a.dependabot_major_pr = {
                "number": pr.get("number"), "url": pr.get("html_url", ""),
                "title": pr.get("title", ""), "bumps": major_bumps(_pr_text(pr)),
            }
            mine.append(a)
            continue
        age = _age_hours(a.created_at, now)
        if min_age_hours > 0 and age is not None and age < min_age_hours:
            skipped["too_recent"].append(
                {"number": a.number, "package": a.package, "age_hours": round(age, 1)})
            continue
        mine.append(a)
    return mine, skipped


def select_alerts(alerts: list[Alert], min_severity: str = "low", max_alerts: int = 10) -> list[Alert]:
    """Filtra por severidade mínima e ignora alertas sem versão corrigida.

    Ordem: dependências de produção primeiro (o que vai para o site/app), depois as de
    desenvolvimento; dentro de cada grupo, da mais grave para a menos grave.
    """
    floor = SEVERITY_ORDER.get(min_severity.lower(), 0)
    eligible = [
        a for a in alerts
        if a.patched_version and SEVERITY_ORDER.get(a.severity, 0) >= floor
    ]
    eligible.sort(key=lambda a: (a.scope == "development", -SEVERITY_ORDER.get(a.severity, 0),
                                 a.number))
    return eligible[:max_alerts]


def alerts_table(alerts: list[Alert]) -> str:
    scopes = {"runtime": "produção", "development": "dev"}
    rows = [
        "| # | Pacote | Escopo | Ecossistema | Manifesto | Severidade | Vulnerável | Corrigido em | Advisory |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for a in alerts:
        rows.append(
            f"| {a.number} | `{a.package}` | {scopes.get(a.scope or '', a.scope or '?')} "
            f"| {a.ecosystem} | `{a.manifest}` | {a.severity} "
            f"| `{a.vulnerable_range}` | `{a.patched_version}` | [{a.ghsa}]({a.url}) |"
        )
    return "\n".join(rows)
