"""Agente: busca alertas do Dependabot -> corrige num branch -> abre PR -> avisa por email."""

import shutil
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from functools import wraps

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.prebuilt import ToolNode

from dependabot_fixer import gitops
from dependabot_fixer.alerts import (
    Alert,
    alerts_table,
    leave_to_dependabot,
    parse_alert,
    select_alerts,
    skipped_summary,
    split_dev_alerts,
)
from dependabot_fixer.config import load_settings
from dependabot_fixer.audit import check_npm_alerts, format_remaining
from dependabot_fixer.github_client import AlertsUnavailable, GitHub
from dependabot_fixer.notify import send_email
from dependabot_fixer.policy import escalation_note, should_escalate
from dependabot_fixer.prompts import SYSTEM_PROMPT, build_task
from dependabot_fixer.state import FixerState
from dependabot_fixer.tools import WORKSPACE_TOOLS
from dependabot_fixer.usage import format_usage, merge_usage
from dependabot_fixer.workspace import run_shell

BRANCH_PREFIX = "ai/dependabot-fix-"
MAX_FIX_STEPS = 40
# Cache automático: marca o último bloco de cada requisição, então o prompt do sistema,
# as ferramentas e todo o histórico do loop são lidos do cache na chamada seguinte.
CACHE_CONTROL = {"type": "ephemeral"}


def guarded(fn):
    """Qualquer exceção vira status=error, que o grafo encaminha para o email."""

    @wraps(fn)
    def wrapper(state: FixerState) -> dict:
        try:
            return fn(state)
        except Exception as e:  # noqa: BLE001
            return {"status": "error", "error": f"{fn.__name__}: {type(e).__name__}: {e}"}

    return wrapper


def _alerts(state: FixerState) -> list[Alert]:
    return [Alert(**a) for a in state.get("alerts", [])]


def alternative_section(alerts: list[Alert]) -> str:
    """No PR: quais PRs major do Dependabot este PR substitui."""
    prs = {a.dependabot_major_pr["url"]: a.dependabot_major_pr
           for a in alerts if a.dependabot_major_pr}
    if not prs:
        return ""
    lines = ["Para alguns alertas, o Dependabot propõe uma atualização **major**. "
             "Este PR tenta resolvê-los sem ela:\n"]
    for pr in prs.values():
        lines.append(f"- {pr['url']} ({', '.join(pr['bumps'])})")
    lines.append("\nSe a verificação com npm audit acima estiver ✅ e o build passar, "
                 "você pode fechar o(s) PR(s) do Dependabot depois de mergear este. "
                 "Se o resumo do agente disser que não há alternativa sem major, "
                 "a migração fica para um PR planejado.")
    return "\n".join(lines)


def audit_section(state: FixerState) -> str:
    if not state.get("audit_checked"):
        if not any(a.get("ecosystem") == "npm" for a in state.get("alerts", [])):
            return "Não se aplica (nenhum alerta npm)."
        return "⚠️ Não foi possível rodar o `npm audit`; confira manualmente."
    remaining = state.get("still_vulnerable") or []
    if not remaining:
        return "✅ Nenhum dos alertas tratados aparece mais no `npm audit`."
    return ("❌ Estes alertas **continuam vulneráveis** segundo o `npm audit` "
            "(PR em draft):\n\n" + format_remaining(remaining))


# ---------------------------------------------------------------- nós

@guarded
def fetch_alerts(state: FixerState) -> dict:
    s = load_settings()
    gh = GitHub(s.github_token)
    repo = state["repo"]

    pulls = gh.open_pulls(repo)
    for pr in pulls:
        if pr["head"]["ref"].startswith(BRANCH_PREFIX):
            return {"status": "pr_already_open", "pr_url": pr["html_url"], "pr_number": pr["number"]}

    try:
        raw = gh.open_dependabot_alerts(repo)
    except AlertsUnavailable as e:
        return {"status": "alerts_disabled", "error": str(e)}

    # Severidade e versão corrigida primeiro; o limite MAX_ALERTS vale só para o que sobrar.
    candidates = select_alerts([parse_alert(a) for a in raw], s.min_severity, max_alerts=10_000)
    candidates, dev_ignored = split_dev_alerts(candidates, s.include_dev_alerts)
    mine, skipped = leave_to_dependabot(
        candidates, pulls, s.min_alert_age_hours, s.skip_dependabot_prs
    )
    skipped["dev"] = dev_ignored
    candidates = candidates or dev_ignored  # para distinguir "sem alertas" de "deixados"
    alerts = mine[: s.max_alerts]
    if not alerts:
        status = "left_to_dependabot" if candidates else "no_alerts"
        return {"status": status, "skipped": skipped}
    return {"status": "alerts_found", "alerts": [asdict(a) for a in alerts], "skipped": skipped}


@guarded
def prepare_repo(state: FixerState) -> dict:
    s = load_settings()
    repo = state["repo"]
    base = s.base_branch or GitHub(s.github_token).default_branch(repo)
    branch = BRANCH_PREFIX + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    workdir = tempfile.mkdtemp(prefix="dependabot-fixer-")
    try:
        gitops.clone(repo, s.github_token, base, workdir)
        gitops.create_branch(workdir, branch)
    except Exception:
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    return {
        "workdir": workdir,
        "branch": branch,
        "base_branch": base,
        "fix_steps": 0,
        "model_name": s.model_name,
        "messages": [HumanMessage(content=build_task(repo, _alerts(state)))],
    }


@guarded
def fixer(state: FixerState) -> dict:
    model_name = state.get("model_name") or load_settings().model_name
    model = ChatAnthropic(model=model_name, max_tokens=8192).bind_tools(WORKSPACE_TOOLS)
    response = model.invoke(
        [SystemMessage(content=SYSTEM_PROMPT), *state["messages"]],
        cache_control=CACHE_CONTROL,
    )
    return {
        "messages": [response],
        "fix_steps": state.get("fix_steps", 0) + 1,
        "usage": merge_usage(state.get("usage"), model_name, response.usage_metadata),
    }


@guarded
def escalate(state: FixerState) -> dict:
    """Descarta a tentativa anterior e recomeça com o modelo de escalada (ex.: Opus)."""
    s = load_settings()
    gitops.reset_hard(state["workdir"])
    task = build_task(state["repo"], _alerts(state)) + escalation_note(state)
    return {
        "messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), HumanMessage(content=task)],
        "model_name": s.escalation_model,
        "escalated": True,
        "escalated_from": state.get("model_name"),
        "fix_steps": 0,
        "status": "escalating",
        "agent_summary": "",
        "test_ok": None,
        "test_output": "",
    }


@guarded
def verify(state: FixerState) -> dict:
    s = load_settings()
    last = state["messages"][-1] if state.get("messages") else None
    summary = last.text if isinstance(last, AIMessage) else ""
    if isinstance(last, AIMessage) and last.tool_calls:
        summary = f"(Limite de {MAX_FIX_STEPS} passos atingido antes do resumo final.)\n\n{summary}"

    workdir = state["workdir"]
    if not gitops.has_changes(workdir):
        return {"status": "no_changes", "agent_summary": summary}

    # Não confia no resumo do LLM: confere no npm audit se os advisories sumiram.
    remaining = check_npm_alerts(workdir, _alerts(state))

    test_ok, test_output = None, ""
    if s.test_command:
        code, test_output = run_shell(s.test_command, workdir)
        test_ok = code == 0
    return {"status": "changes_ready", "agent_summary": summary,
            "test_ok": test_ok, "test_output": test_output,
            "still_vulnerable": remaining, "audit_checked": remaining is not None}


@guarded
def open_pr(state: FixerState) -> dict:
    s = load_settings()
    repo, workdir, branch = state["repo"], state["workdir"], state["branch"]
    alerts = _alerts(state)
    files = gitops.changed_files(workdir)

    title = f"fix(deps): corrige {len(alerts)} alerta(s) do Dependabot"
    commit_msg = title + "\n\n" + "\n".join(
        f"- #{a.number} {a.package} -> {a.patched_version} ({a.severity}, {a.ghsa})" for a in alerts
    )
    gitops.commit(workdir, commit_msg)
    gitops.push(repo, s.github_token, workdir, branch)

    tests = {
        None: "Nenhum `TEST_COMMAND` configurado; os testes não foram rodados pelo agente.",
        True: f"✅ `{s.test_command}` passou.",
        False: f"❌ `{s.test_command}` falhou:\n\n```\n{state.get('test_output', '')}\n```",
    }[state.get("test_ok")]

    model_line = f"Modelo: `{state.get('model_name')}`"
    if state.get("escalated"):
        model_line += f" (após tentativa sem sucesso com `{state.get('escalated_from')}`)"
    body = "\n\n".join([
        "> PR gerado automaticamente por agente de IA. **Revise antes de aprovar.**",
        f"{model_line}  \nCusto estimado: {format_usage(state.get('usage'))}",
        "## Alertas tratados",
        alerts_table(alerts),
        "## Resumo do agente",
        state.get("agent_summary") or "(sem resumo)",
        "## Testes",
        tests,
        "## Verificação com npm audit",
        audit_section(state),
        "## Arquivos alterados",
        "\n".join(f"- `{f}`" for f in files),
    ])
    if alt := alternative_section(alerts):
        body += "\n\n## Alternativa sem atualização major\n\n" + alt
    if left := skipped_summary(state.get("skipped")):
        body += "\n\n## Deixados para o Dependabot\n\n" + left
    pr = GitHub(s.github_token).create_pull(
        repo, head=branch, base=state["base_branch"], title=title, body=body,
        draft=state.get("test_ok") is False or bool(state.get("still_vulnerable")),
    )
    return {"status": "pr_created", "pr_url": pr["html_url"], "pr_number": pr["number"]}


def notify(state: FixerState) -> dict:
    if not state.get("send_email", True):
        return {}
    try:
        s = load_settings()
    except Exception as e:  # noqa: BLE001
        return {"email_error": str(e)}

    repo, status = state.get("repo", "?"), state.get("status")
    if status in {"no_alerts", "left_to_dependabot"} and not s.notify_when_clean:
        return {}

    tag = "[Dependabot AI]"
    if status == "pr_created":
        tests = {None: "não rodados", True: "passaram", False: "FALHARAM (PR em draft)"}[
            state.get("test_ok")
        ]
        subject = f"{tag} PR pronto para aprovação: {repo} #{state['pr_number']}"
        body = (
            f"O agente abriu um PR corrigindo vulnerabilidades do Dependabot em {repo}.\n\n"
            f"Aprovar/revisar: {state['pr_url']}\n"
            f"Testes: {tests}\n\n---\n{state.get('agent_summary', '')}"
        )
    elif status == "pr_already_open":
        subject = f"{tag} PR ainda aguardando sua aprovação: {repo} #{state['pr_number']}"
        body = (
            f"Já existe um PR do agente aberto em {repo}, então nada novo foi feito.\n\n"
            f"{state['pr_url']}"
        )
    elif status == "no_changes":
        subject = f"{tag} Não consegui corrigir os alertas de {repo}"
        body = (
            "O agente analisou os alertas, mas não aplicou nenhuma mudança.\n\n"
            f"{alerts_table(_alerts(state))}\n\n---\n{state.get('agent_summary', '')}"
        )
    elif status == "alerts_disabled":
        subject = f"{tag} {repo}: alertas do Dependabot desativados"
        body = f"{state.get('error')}\n\nAtive em Settings → Code security → Dependabot alerts."
    elif status == "no_alerts":
        subject = f"{tag} {repo}: nenhum alerta aberto"
        body = "Nenhum alerta do Dependabot com correção disponível. Nada a fazer."
    elif status == "left_to_dependabot":
        subject = f"{tag} {repo}: alertas com o Dependabot"
        body = ("Todos os alertas já estão sendo tratados pelo Dependabot:\n\n"
                + skipped_summary(state.get("skipped")))
    else:
        subject = f"{tag} Erro ao processar {repo}"
        body = f"A execução falhou:\n\n{state.get('error', 'erro desconhecido')}"

    try:
        send_email(s, subject, body)
    except Exception as e:  # noqa: BLE001
        return {"email_error": f"{type(e).__name__}: {e}"}
    return {}


def cleanup(state: FixerState) -> dict:
    if state.get("workdir"):
        shutil.rmtree(state["workdir"], ignore_errors=True)
    return {}


# ---------------------------------------------------------------- roteamento

def after_fetch(state: FixerState) -> str:
    return "prepare_repo" if state.get("status") == "alerts_found" else "notify"


def after_prepare(state: FixerState) -> str:
    return "notify" if state.get("status") == "error" else "fixer"


def after_fixer(state: FixerState) -> str:
    if state.get("status") == "error":
        return "notify"
    last = state["messages"][-1]
    if getattr(last, "tool_calls", None) and state.get("fix_steps", 0) < MAX_FIX_STEPS:
        return "tools"
    return "verify"


def after_verify(state: FixerState) -> str:
    if state.get("status") == "error":
        return "notify"
    if should_escalate(state, load_settings().escalation_model):
        return "escalate"
    return "open_pr" if state.get("status") == "changes_ready" else "notify"


def build_graph(checkpointer=None):
    b = StateGraph(FixerState)
    b.add_node("fetch_alerts", fetch_alerts)
    b.add_node("prepare_repo", prepare_repo)
    b.add_node("fixer", fixer)
    b.add_node("tools", ToolNode(WORKSPACE_TOOLS))
    b.add_node("verify", verify)
    b.add_node("escalate", escalate)
    b.add_node("open_pr", open_pr)
    b.add_node("notify", notify)
    b.add_node("cleanup", cleanup)

    b.add_edge(START, "fetch_alerts")
    b.add_conditional_edges("fetch_alerts", after_fetch, ["prepare_repo", "notify"])
    b.add_conditional_edges("prepare_repo", after_prepare, ["fixer", "notify"])
    b.add_conditional_edges("fixer", after_fixer, ["tools", "verify", "notify"])
    b.add_edge("tools", "fixer")
    b.add_conditional_edges("verify", after_verify, ["open_pr", "escalate", "notify"])
    b.add_conditional_edges("escalate", after_prepare, ["fixer", "notify"])
    b.add_edge("open_pr", "notify")
    b.add_edge("notify", "cleanup")
    b.add_edge("cleanup", END)
    return b.compile(checkpointer=checkpointer, name="dependabot_fixer")


graph = build_graph()
