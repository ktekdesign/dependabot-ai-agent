"""PRs do Dependabot que só resolvem com atualização major: o agente busca alternativa."""

from dataclasses import asdict
from datetime import datetime, timezone

import pytest

from dependabot_fixer.alerts import Alert, is_breaking, leave_to_dependabot, major_bumps
from dependabot_fixer.prompts import build_task

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def _alert(n, pkg):
    return Alert(number=n, package=pkg, ecosystem="npm", manifest="package-lock.json",
                 scope="runtime", severity="high", ghsa=f"GHSA-{n}", summary="",
                 vulnerable_range="<=8.5.22", patched_version="8.5.23", url="",
                 created_at="2026-12-01T00:00:00Z")


def _pr(number, title, body=""):
    return {"number": number, "title": title, "body": body, "user": {"login": "dependabot[bot]"},
            "head": {"ref": "dependabot/npm_and_yarn/x"},
            "html_url": f"https://github.com/ktekdesign/portfolio/pull/{number}"}


# Formato real de PR do Dependabot que atualiza uma transitiva junto com o "pai"
POSTCSS_NEXT = _pr(
    14, "Bump postcss and next",
    "Bumps [postcss](https://github.com/postcss/postcss) and [next](https://github.com/vercel/next.js). "
    "These dependencies needed to be updated together.\n"
    "Updates `postcss` from 8.4.31 to 8.5.23\n"
    "Updates `next` from 15.5.29 to 16.5.1",
)


@pytest.mark.parametrize("f, t, esperado", [
    ("15.5.29", "16.5.1", True),
    ("8.4.31", "8.5.23", False),
    ("1.2.3", "1.2.4", False),
    ("0.26.1", "0.27.0", True),     # 0.x: minor quebra
    ("0.26.1", "0.26.5", False),
    ("0.33.0", "1.15.0", True),
])
def test_is_breaking(f, t, esperado):
    assert is_breaking(f, t) is esperado


def test_major_bumps_formatos_do_dependabot():
    assert major_bumps("Bump next from 15.5.29 to 16.5.1") == ["next 15.5.29 → 16.5.1"]
    assert major_bumps("Bump lodash from 4.17.20 to 4.17.21") == []
    assert major_bumps(POSTCSS_NEXT["title"] + "\n" + POSTCSS_NEXT["body"]) == [
        "next 15.5.29 → 16.5.1"]
    assert major_bumps("Bump @sendgrid/mail from 7.7.0 to 8.1.6") == [
        "@sendgrid/mail 7.7.0 → 8.1.6"]
    assert major_bumps("Updates [axios](https://x) from 0.26.1 to 1.15.0") == [
        "axios 0.26.1 → 1.15.0"]


def test_pr_major_do_dependabot_vai_para_o_agente_com_contexto():
    alerts = [_alert(160, "postcss"), _alert(161, "lodash")]
    pulls = [POSTCSS_NEXT, _pr(15, "Bump lodash from 4.17.20 to 4.17.21")]
    mine, skipped = leave_to_dependabot(alerts, pulls, 24, now=NOW)

    assert [a.number for a in mine] == [160]                     # postcss: agente tenta sem major
    assert mine[0].dependabot_major_pr["number"] == 14
    assert mine[0].dependabot_major_pr["bumps"] == ["next 15.5.29 → 16.5.1"]
    assert [s["number"] for s in skipped["dependabot_pr"]] == [161]  # lodash: patch, fica com ele


def test_alert_com_pr_major_sobrevive_ao_estado():
    # O grafo guarda os alertas como dict (asdict) e recria com Alert(**a).
    mine, _ = leave_to_dependabot([_alert(160, "postcss")], [POSTCSS_NEXT], 24, now=NOW)
    restored = Alert(**asdict(mine[0]))
    assert restored.dependabot_major_pr["url"].endswith("/pull/14")


def test_prompt_pede_alternativa_sem_major():
    mine, _ = leave_to_dependabot([_alert(160, "postcss")], [POSTCSS_NEXT], 24, now=NOW)
    task = build_task("ktekdesign/portfolio", mine)
    assert "PR #14" in task and "next 15.5.29 → 16.5.1" in task and "#160 postcss" in task
    assert "SEM atualização major" in task and "overrides" in task


def test_prompt_sem_pr_major_nao_muda():
    task = build_task("eu/a", [_alert(1, "axios")])
    assert "ATENÇÃO" not in task


def test_mencao_em_release_notes_nao_cobre():
    # PR do Next 16 cujas release notes citam postcss, sem atualizar o postcss
    pr = _pr(20, "Bump next from 15.5.29 to 16.5.1",
             "Bumps [next](https://github.com/vercel/next.js) from 15.5.29 to 16.5.1.\n"
             "Release notes: ... improved postcss handling ...")
    mine, skipped = leave_to_dependabot([_alert(160, "postcss")], [pr], 24, now=NOW)
    assert [a.number for a in mine] == [160]
    assert mine[0].dependabot_major_pr is None      # não é "o PR do postcss"
    assert skipped["dependabot_pr"] == []


def test_pr_seguro_ganha_de_pr_major():
    safe = _pr(21, "Bump postcss from 8.4.31 to 8.5.23")
    mine, skipped = leave_to_dependabot([_alert(160, "postcss")], [POSTCSS_NEXT, safe], 24, now=NOW)
    assert mine == []
    assert skipped["dependabot_pr"][0]["pr_title"] == "Bump postcss from 8.4.31 to 8.5.23"


def test_bracket_link_format():
    from dependabot_fixer.alerts import bumps
    assert bumps("Bumps [next](https://github.com/vercel/next.js) from 15.5.29 to 16.5.1.") == [
        ("next", "15.5.29", "16.5.1")]


# Formato de PR agrupado grande do Dependabot (como o #14 do portfolio)
GROUPED_TABLE = _pr(
    14, "Bump the npm_and_yarn group across 1 directory with 35 updates",
    "Bumps the npm_and_yarn group with 35 updates in the / directory:\n\n"
    "| Package | From | To |\n"
    "| --- | --- | --- |\n"
    "| [lodash](https://github.com/lodash/lodash) | `4.17.20` | `4.17.21` |\n"
    "| [next](https://github.com/vercel/next.js) | `15.5.29` | `16.5.1` |\n"
    "| [postcss](https://github.com/postcss/postcss) | `8.4.31` | `8.5.23` |\n",
)


def test_tabela_de_pr_agrupado():
    from dependabot_fixer.alerts import bumps
    assert ("next", "15.5.29", "16.5.1") in bumps(GROUPED_TABLE["body"])
    assert major_bumps(GROUPED_TABLE["body"]) == ["next 15.5.29 → 16.5.1"]


def test_pr_agrupado_com_major_vai_para_o_agente():
    # Caso real do portfolio: o grupo #14 cobre o postcss, mas carrega o Next 16 junto.
    mine, skipped = leave_to_dependabot([_alert(188, "postcss")], [GROUPED_TABLE], 24, now=NOW)
    assert [a.number for a in mine] == [188]
    assert mine[0].dependabot_major_pr["number"] == 14
    assert skipped["dependabot_pr"] == []


def test_pr_major_so_assume_alertas_de_producao():
    # Grupo #14 com Next 16: postcss (produção) vai para o agente; eslint (dev) fica com o Dependabot.
    group = _pr(14, GROUPED_TABLE["title"],
                GROUPED_TABLE["body"] + "| [eslint](https://eslint.org) | `8.37.0` | `8.57.1` |\n")
    prod = _alert(188, "postcss")
    dev = _alert(201, "eslint")
    dev.scope = "development"
    mine, skipped = leave_to_dependabot([prod, dev], [group], 24, now=NOW)
    assert [a.number for a in mine] == [188]
    assert skipped["dependabot_pr"][0]["number"] == 201
    assert skipped["dependabot_pr"][0]["dev_major"] is True
