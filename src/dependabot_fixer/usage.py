"""Contagem de tokens por modelo e custo estimado (sem dependências externas).

Preços em USD por milhão de tokens, conforme platform.claude.com/docs/en/about-claude/pricing
(dez/2026). Ajuste aqui se mudarem.
"""

# modelo: (entrada, saída, escrita no cache 5min, leitura do cache)
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-fable-5-2": (8.00, 40.00, 10.00, 0.20),
}

EMPTY = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "calls": 0}


def merge_usage(acc: dict | None, model: str, usage_metadata: dict | None) -> dict:
    """Soma o uso de uma chamada (usage_metadata do LangChain) ao acumulado por modelo."""
    acc = {m: dict(u) for m, u in (acc or {}).items()}
    u = acc.setdefault(model, dict(EMPTY))
    meta = usage_metadata or {}
    details = meta.get("input_token_details") or {}
    read = details.get("cache_read") or 0
    write = details.get("cache_creation") or 0
    # No LangChain, input_tokens já inclui os tokens lidos e escritos no cache.
    u["input"] += max((meta.get("input_tokens") or 0) - read - write, 0)
    u["output"] += meta.get("output_tokens") or 0
    u["cache_read"] += read
    u["cache_write"] += write
    u["calls"] += 1
    return acc


def estimate_cost(usage: dict | None) -> float | None:
    """Custo em USD; None se algum modelo usado não estiver na tabela de preços."""
    total = 0.0
    for model, u in (usage or {}).items():
        if model not in PRICES:
            return None
        p_in, p_out, p_write, p_read = PRICES[model]
        total += (u["input"] * p_in + u["output"] * p_out
                  + u["cache_write"] * p_write + u["cache_read"] * p_read) / 1_000_000
    return total


def cache_hit_ratio(usage: dict | None) -> float | None:
    read = sum(u["cache_read"] for u in (usage or {}).values())
    total = sum(u["input"] + u["cache_read"] + u["cache_write"] for u in (usage or {}).values())
    return read / total if total else None


def format_usage(usage: dict | None) -> str:
    if not usage:
        return "Claude não foi chamado"
    cost = estimate_cost(usage)
    ratio = cache_hit_ratio(usage)
    parts = []
    for model, u in usage.items():
        parts.append(f"{model}: {u['calls']} chamada(s), "
                     f"{u['input'] + u['cache_read'] + u['cache_write']:,} tokens de entrada, "
                     f"{u['output']:,} de saída")
    cost_txt = f"US$ {cost:.2f}" if cost is not None else "custo n/d"
    ratio_txt = f", {ratio:.0%} da entrada veio do cache" if ratio is not None else ""
    return f"{cost_txt}{ratio_txt} ({'; '.join(parts)})"
