"""Configuração lida de variáveis de ambiente (.env)."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str | None = None) -> str | None:
    """Variável vazia conta como não definida (o GitHub Actions passa vars ausentes como "")."""
    value = (os.getenv(name) or "").strip()
    return value or default


def _escalation_model() -> str | None:
    """ESCALATION_MODEL=none desativa a escalada."""
    value = _env("ESCALATION_MODEL", "claude-opus-5-5")
    return None if value.lower() in {"none", "off", "false", "0"} else value


def _bool(name: str, default: bool = False) -> bool:
    return (_env(name) or str(default)).lower() in {"1", "true", "yes", "sim"}


@dataclass(frozen=True)
class Settings:
    github_token: str
    model_name: str
    escalation_model: str | None
    max_alerts: int
    min_severity: str
    test_command: str | None
    base_branch: str | None
    smtp_host: str | None
    smtp_port: int
    smtp_user: str | None
    smtp_password: str | None
    email_from: str | None
    email_to: str | None
    notify_when_clean: bool
    repo_affiliation: str
    include_forks: bool
    exclude_repos: list[str]
    skip_dependabot_prs: bool
    min_alert_age_hours: float
    include_dev_alerts: bool


def load_settings() -> Settings:
    token = _env("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN não definido no ambiente/.env")
    smtp_user = _env("SMTP_USER")
    return Settings(
        github_token=token,
        model_name=_env("MODEL_NAME", "claude-sonnet-5-5"),
        escalation_model=_escalation_model(),
        max_alerts=int(_env("MAX_ALERTS", "10")),
        min_severity=_env("MIN_SEVERITY", "low"),
        test_command=_env("TEST_COMMAND"),
        base_branch=_env("BASE_BRANCH"),
        smtp_host=_env("SMTP_HOST"),
        smtp_port=int(_env("SMTP_PORT", "587")),
        smtp_user=smtp_user,
        smtp_password=_env("SMTP_PASSWORD"),
        email_from=_env("EMAIL_FROM", smtp_user),
        email_to=_env("EMAIL_TO"),
        notify_when_clean=_bool("NOTIFY_WHEN_CLEAN"),
        repo_affiliation=_env("REPO_AFFILIATION", "owner"),
        include_forks=_bool("INCLUDE_FORKS"),
        exclude_repos=[p.strip() for p in (_env("EXCLUDE_REPOS") or "").split(",") if p.strip()],
        skip_dependabot_prs=_bool("SKIP_DEPENDABOT_PRS", True),
        min_alert_age_hours=float(_env("MIN_ALERT_AGE_HOURS", "24")),
        include_dev_alerts=_bool("INCLUDE_DEV_ALERTS", False),
    )
