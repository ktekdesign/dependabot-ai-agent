"""Testes de contagem de custo e da regra de escalada."""

import pytest

from dependabot_fixer.digest import build_digest
from dependabot_fixer.policy import escalation_note, should_escalate
from dependabot_fixer.usage import cache_hit_ratio, estimate_cost, format_usage, merge_usage

SONNET, OPUS = "claude-sonnet-5-5", "claude-opus-5-5"


def _meta(total_in, out, read=0, write=0):
    # Formato do usage_metadata do LangChain: input_tokens inclui leitura/escrita do cache.
    return {"input_tokens": total_in, "output_tokens": out,
            "input_token_details": {"cache_read": read, "cache_creation": write}}


def test_merge_usage_separa_cache():
    u = merge_usage(None, SONNET, _meta(10_000, 500, write=9_000))
    u = merge_usage(u, SONNET, _meta(12_000, 300, read=9_000, write=2_500))
    s = u[SONNET]
    assert (s["input"], s["cache_write"], s["cache_read"], s["output"], s["calls"]) == (
        1_500, 11_500, 9_000, 800, 2)


def test_merge_nao_altera_original():
    a = merge_usage(None, SONNET, _meta(100, 10))
    merge_usage(a, SONNET, _meta(100, 10))
    assert a[SONNET]["calls"] == 1


def test_estimate_cost_sonnet():
    u = {SONNET: {"input": 1_000_000, "output": 100_000, "cache_read": 2_000_000,
                  "cache_write": 1_000_000, "calls": 3}}
    # 1M*2 + 0.1M*10 + 1M*2.5 + 2M*0.1 = 2 + 1 + 2.5 + 0.2
    assert estimate_cost(u) == pytest.approx(5.7)


def test_estimate_cost_modelo_desconhecido():
    assert estimate_cost({"modelo-x": {"input": 1, "output": 1, "cache_read": 0,
                                       "cache_write": 0, "calls": 1}}) is None
    assert estimate_cost(None) == 0


def test_cache_hit_ratio_e_format():
    u = merge_usage(None, SONNET, _meta(10_000, 100, read=8_000, write=1_000))
    assert cache_hit_ratio(u) == pytest.approx(0.8)
    assert "80% da entrada veio do cache" in format_usage(u)
    assert format_usage(None) == "Claude não foi chamado"


@pytest.mark.parametrize("state, esperado", [
    ({"status": "no_changes", "model_name": SONNET}, True),
    ({"status": "changes_ready", "test_ok": False, "model_name": SONNET}, True),
    ({"status": "changes_ready", "test_ok": True, "model_name": SONNET}, False),
    ({"status": "changes_ready", "test_ok": None, "model_name": SONNET}, False),
    ({"status": "no_changes", "model_name": SONNET, "escalated": True}, False),
    ({"status": "no_changes", "model_name": OPUS}, False),
    ({"status": "error", "model_name": SONNET}, False),
])
def test_should_escalate(state, esperado):
    assert should_escalate(state, OPUS) is esperado


def test_escalada_desativada():
    assert should_escalate({"status": "no_changes", "model_name": SONNET}, None) is False


def test_escalation_note_inclui_testes():
    note = escalation_note({"model_name": SONNET, "test_ok": False,
                            "agent_summary": "tentei X", "test_output": "FAIL foo"})
    assert SONNET in note and "tentei X" in note and "FAIL foo" in note


def test_digest_mostra_custo_e_escalada():
    usage = merge_usage(None, OPUS, _meta(100_000, 10_000))
    _, body = build_digest([{"repo": "eu/a", "status": "pr_created", "pr_url": "u",
                             "test_ok": True, "usage": usage, "model_name": OPUS,
                             "escalated": True}])
    assert "corrigido por claude-opus-5-5 após escalada" in body
    assert "US$ 0.60" in body  # 0.1M*4 + 0.01M*20
