"""Talk to a Workday agent over A2A (Agent2Agent), as the signed-in person.

Workday makes every activated agent A2A-ready at
    <agent host>/v1/a2a/<tenant>/<agent ID>
with its agent card at .../.well-known/agent-card.json. Every answer runs with the signed-in person's Workday
security: the agent sees and does only what that person may.

    python3 a2a.py card payroll                       # print the agent card
    python3 a2a.py ask payroll "When is my next pay?"  # one question, one answer
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid

import workday_auth


class A2A:
    def __init__(self, cfg: dict | None = None, interactive: bool = True) -> None:
        self.cfg = cfg or workday_auth.load_config()
        self.interactive = interactive

    def agent_url(self, agent: str) -> str:
        ids = self.cfg["agents"]
        if agent not in ids:
            raise SystemExit(f"Unknown agent {agent!r}: config.json lists {', '.join(sorted(ids))}")
        return f"{self.cfg['agent_host']}/v1/a2a/{self.cfg['tenant']}/{ids[agent]['id']}"

    def _call(self, url: str, body: dict | None = None, retry: bool = True) -> tuple[int, dict]:
        token = workday_auth.access_token(self.cfg, self.interactive)
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                     method="POST" if body else "GET",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 401 and retry:          # the token ran out early: sign in again once
                workday_auth.forget()
                return self._call(url, body, retry=False)
            raw = e.read().decode(errors="replace")
            try:
                return e.code, json.loads(raw)
            except json.JSONDecodeError:
                return e.code, {"raw": raw[:600]}

    def card(self, agent: str) -> tuple[int, dict]:
        """The agent card: its name, skills and what it accepts. A 404 here usually means the agent is not active."""
        return self._call(self.agent_url(agent) + "/.well-known/agent-card.json")

    def send(self, agent: str, text: str, context_id: str | None = None) -> dict:
        """message/send, then tasks/get every 2 s while Workday is still working (up to about 90 s).
        Pass the contextId of an earlier answer to keep the conversation going."""
        msg = {"role": "user", "messageId": str(uuid.uuid4()), "kind": "message",
               "parts": [{"kind": "text", "text": text}]}
        if context_id:
            msg["contextId"] = context_id
        url = self.agent_url(agent)
        code, out = self._call(url, {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {"message": msg}})
        res = out.get("result") or {}
        for _ in range(45):
            state = (res.get("status") or {}).get("state") if res.get("kind") == "task" else None
            if state not in ("submitted", "working"):
                break
            time.sleep(2)
            code, out = self._call(url, {"jsonrpc": "2.0", "id": 2, "method": "tasks/get",
                                         "params": {"id": res["id"]}})
            res = out.get("result") or res
        return {"http": code, "result": res, "error": out.get("error")}


def text_of(res: dict) -> str:
    """The agent's words, from a message or from a finished task."""
    parts: list[dict] = []
    if res.get("kind") == "message":
        parts = res.get("parts") or []
    else:
        for a in res.get("artifacts") or []:
            parts += a.get("parts") or []
        if not parts:
            parts = ((res.get("status") or {}).get("message") or {}).get("parts") or []
    return "\n".join(p.get("text", "") for p in parts if p.get("kind") == "text").strip()


def chat_text(text: str, limit: int = 390) -> str:
    """An answer made fit for Minecraft chat: no sources block, tables, markdown or headings, one line."""
    text = re.split(r"<!--|<details>", text or "")[0]
    lines = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or re.fullmatch(r"\|?[\s:|-]+\|?", ln):
            continue
        if ln.startswith("|"):
            ln = ", ".join(c.strip() for c in ln.strip("|").split("|") if c.strip())
        lines.append(re.sub(r"^(?:[#>*\-]+\s*|\d+[.)]\s+)+", "", ln))
    out = " ".join(" ".join(lines).replace("**", "").replace("`", "").split())
    if len(out) > limit:
        cut = out[:limit]
        out = cut[:cut.rfind(". ") + 1] if ". " in cut else cut.rsplit(" ", 1)[0] + "..."
    return out


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("card", "ask"):
        raise SystemExit(__doc__)
    a = A2A()
    if sys.argv[1] == "card":
        status, card = a.card(sys.argv[2])
        print(status, json.dumps(card, indent=1)[:3000])
    else:
        r = a.send(sys.argv[2], " ".join(sys.argv[3:]))
        print(r["http"], r["error"] or "", text_of(r["result"]) or json.dumps(r["result"])[:1500])
