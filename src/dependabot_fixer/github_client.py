"""Cliente mínimo da API REST do GitHub."""

import httpx


class AlertsUnavailable(RuntimeError):
    """Alertas do Dependabot desativados no repo, ou o token não tem permissão para lê-los."""


class GitHub:
    def __init__(self, token: str):
        self._c = httpx.Client(
            base_url="https://api.github.com",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "dependabot-ai-fixer",
            },
            timeout=30,
        )

    def _get_all(self, url: str, params: dict) -> list[dict]:
        out: list[dict] = []
        resp = self._c.get(url, params=params)
        while True:
            resp.raise_for_status()
            out.extend(resp.json())
            nxt = resp.links.get("next", {}).get("url")
            if not nxt:
                return out
            resp = self._c.get(nxt)

    def open_dependabot_alerts(self, repo: str) -> list[dict]:
        try:
            return self._get_all(
                f"/repos/{repo}/dependabot/alerts", {"state": "open", "per_page": 100}
            )
        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            try:
                gh_msg = e.response.json().get("message", "")
            except ValueError:
                gh_msg = e.response.text[:200]
            if status == 403 and "disabled" in gh_msg.lower():
                raise AlertsUnavailable(f"Alertas desativados em {repo} ({gh_msg})") from e
            if status in (401, 403, 404):
                raise PermissionError(
                    f"Token sem acesso aos alertas de {repo}: HTTP {status} '{gh_msg}'. "
                    "Confira se o token tem a permissão 'Dependabot alerts: Read-only' "
                    "e acesso a este repositório."
                ) from e
            raise

    def list_account_repos(self, affiliation: str = "owner") -> list[dict]:
        """Repositórios acessíveis pelo token. affiliation: owner, collaborator, organization_member."""
        return self._get_all(
            "/user/repos", {"affiliation": affiliation, "per_page": 100, "sort": "full_name"}
        )

    def default_branch(self, repo: str) -> str:
        r = self._c.get(f"/repos/{repo}")
        r.raise_for_status()
        return r.json()["default_branch"]

    def open_pulls(self, repo: str) -> list[dict]:
        return self._get_all(f"/repos/{repo}/pulls", {"state": "open", "per_page": 100})

    def create_pull(self, repo: str, head: str, base: str, title: str, body: str,
                    draft: bool = False) -> dict:
        payload = {"title": title, "head": head, "base": base, "body": body, "draft": draft}
        r = self._c.post(f"/repos/{repo}/pulls", json=payload)
        if r.status_code == 422 and draft:
            # Draft PR não é suportado em alguns planos/repos privados: abre normal com aviso.
            payload.update(draft=False, title=f"[testes falhando] {title}")
            r = self._c.post(f"/repos/{repo}/pulls", json=payload)
        r.raise_for_status()
        return r.json()
