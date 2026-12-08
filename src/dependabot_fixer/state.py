from typing import Annotated

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict


class FixerState(TypedDict, total=False):
    # Entrada
    repo: str  # "owner/nome"
    send_email: bool  # False quando o main.py manda um resumo único de vários repos

    # Conversa do agente corretor
    messages: Annotated[list[AnyMessage], add_messages]
    fix_steps: int
    model_name: str          # modelo da tentativa atual
    escalated: bool          # já houve nova tentativa com o modelo de escalada?
    escalated_from: str      # modelo da primeira tentativa
    usage: dict              # tokens por modelo (ver usage.py)

    # Contexto da execução
    alerts: list[dict]
    skipped: dict  # alertas deixados para o Dependabot: {"dependabot_pr": [...], "too_recent": [...]}
    workdir: str
    branch: str
    base_branch: str

    # Resultado
    # alerts_found | no_alerts | left_to_dependabot | alerts_disabled | pr_already_open | no_changes
    # | changes_ready | pr_created | error
    status: str
    error: str
    agent_summary: str
    test_ok: bool | None
    test_output: str
    still_vulnerable: list   # alertas que o npm audit ainda acusa depois das mudanças
    audit_checked: bool
    pr_url: str
    pr_number: int
    email_error: str
