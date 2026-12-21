"""The relay: Minecraft chat in, Workday agent answers out. No server plugin needed.

A player types in chat:   @payroll when is my next pay?
The relay reads the line from the server log, says "Payroll Agent is thinking..." to that player, sends the words
to the Workday agent over A2A, and whispers the answer back with /tellraw through RCON. Each player keeps one
conversation per agent, so follow-up questions work.

    python3 relay.py                # run until stopped (Ctrl+C)
    python3 relay.py --test "@payroll when is my next pay?"   # one question from the terminal, no server

Works with vanilla, Paper and Spigot servers (Java Edition). Every answer runs as the ONE Workday person who signed
in with workday_auth.py, whoever asks in game: list who may ask under "players" (["*"] lets everyone ask).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import a2a
import workday_auth
from rcon import Rcon

# "[12:00:00] [Server thread/INFO]: <Steve> hi" (vanilla) and "[12:00:00 INFO]: <Steve> hi" (Paper, Spigot).
# Anchored at the start of the line, so a player cannot fake another name inside their own message.
CHAT = re.compile(r"^\[\d{2}:\d{2}:\d{2}(?: [A-Z]+)?\](?: \[[^\]]+\])?: (?:\[Not Secure\] )?"
                  r"<([A-Za-z0-9_.]{1,16})> @([A-Za-z0-9_-]+)\s+(.+)$")
PLAYER = re.compile(r"^[A-Za-z0-9_.]{1,16}$")
PLAIN = "\n\n(Answer in plain text in at most 300 characters: no table, no list, no markdown.)"
LOST = "{label} looks up, distracted. Try again in a moment."


def message_for(agent: dict, player: str, said: str) -> str:
    """The A2A text. Workday's own agents get the player's words as the signed-in person's own question.
    A custom agent with skills gets "Skill: <name>." first, so one agent can play several people."""
    if agent.get("skill"):
        return f"Skill: {agent['skill']}.\nThe player {player} says: {said}{PLAIN}"
    return said + PLAIN


def strip_tag(text: str, skill: str) -> tuple[str, bool]:
    """A skilled answer opens with [skill]: remove it and say whether it was the right one."""
    m = re.match(r"^\s*\[([a-z0-9\-]+)\]\s*", text or "")
    if not m:
        return (text or "").strip(), False
    return text[m.end():].strip(), m.group(1) == skill


class Relay:
    def __init__(self, cfg: dict, rcon: Rcon | None) -> None:
        self.cfg, self.rcon = cfg, rcon
        self.client = a2a.A2A(cfg, interactive=False)
        self.contexts: dict[tuple[str, str], str] = {}
        self.players = {p.lower() for p in cfg.get("players") or []}

    def tell(self, player: str, label: str, text: str, color: str = "gold") -> None:
        if not PLAYER.match(player):
            return
        line = json.dumps([{"text": f"[{label}] ", "color": color}, {"text": text, "color": "white"}])
        if self.rcon:
            self.rcon.command(f"tellraw {player} {line}")
        else:
            print(f"[{label}] {text}")

    def ask(self, player: str, name: str, said: str) -> str:
        agent = self.cfg["agents"][name]
        key = (player.lower(), name)
        for _ in range(2):                   # one retry when a skilled answer has the wrong or no [tag]
            res = self.client.send(name, message_for(agent, player, said), context_id=self.contexts.get(key))
            r = res.get("result") or {}
            if r.get("contextId"):
                self.contexts[key] = r["contextId"]
            words = a2a.text_of(r)
            if agent.get("skill"):
                words, right = strip_tag(words, agent["skill"])
                if not right:
                    continue
            words = a2a.chat_text(words)
            if res["http"] == 200 and words:
                return words
            print(f"{name}: HTTP {res['http']} {res.get('error') or ''}", file=sys.stderr, flush=True)
        return LOST.format(label=agent["label"])

    def handle(self, player: str, name: str, said: str) -> None:
        agent = self.cfg["agents"].get(name.lower())
        if agent is None:
            names = ", ".join("@" + n for n in sorted(self.cfg["agents"]))
            self.tell(player, "Workday", f"No agent called @{name}. Try {names}.", "red")
            return
        if "*" not in self.players and player.lower() not in self.players:
            self.tell(player, agent["label"], "Sorry, you are not on the list for this desk.", "red")
            return
        self.tell(player, agent["label"], "is thinking...", "gray")
        t0 = time.time()
        try:
            answer = self.ask(player, name.lower(), said)
        except (Exception, SystemExit) as e:  # noqa: BLE001  one bad question must not stop the relay
            print(f"{name}: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr, flush=True)
            answer = LOST.format(label=agent["label"])
        self.tell(player, agent["label"], answer)
        print(f"{time.strftime('%H:%M:%S')} {player} -> @{name} ({time.time() - t0:.0f} s): {said[:60]!r}", flush=True)

    def line(self, text: str) -> bool:
        """One server log line: when it is an @agent question, answer it in the background."""
        m = CHAT.search(text.rstrip())
        if not m:
            return False
        threading.Thread(target=self.handle, args=m.groups(), daemon=True).start()
        return True


def follow(path: Path):
    """Yield new lines of the server log as they are written; survives the daily log rotation."""
    f = path.open(encoding="utf-8", errors="replace")
    f.seek(0, 2)
    ino = path.stat().st_ino
    while True:
        ln = f.readline()
        if ln:
            yield ln
            continue
        time.sleep(0.5)
        try:
            if path.stat().st_ino != ino or path.stat().st_size < f.tell():
                f.close()
                f = path.open(encoding="utf-8", errors="replace")
                ino = path.stat().st_ino
        except FileNotFoundError:
            pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="relay", description="Minecraft chat to Workday agents over A2A")
    ap.add_argument("--test", metavar="LINE", help='one chat line from the terminal, e.g. "@payroll hi"')
    args = ap.parse_args(argv)
    cfg = workday_auth.load_config()
    workday_auth.access_token(cfg)           # sign in now (once), not when the first player asks
    if args.test:
        m = re.match(r"@([A-Za-z0-9_-]+)\s+(.+)", args.test)
        if not m:
            raise SystemExit('Start the line with an agent name, e.g. "@payroll when is my next pay?"')
        relay = Relay(cfg, None)
        relay.players = {"terminal"}
        relay.handle("terminal", m.group(1), m.group(2))
        return 0
    if not cfg.get("players"):
        raise SystemExit('List who may ask under "players" in config.json (["*"] lets everyone on the server ask).')
    mc = cfg["minecraft"]
    password = os.environ.get("MINECRAFT_RCON_PASSWORD") or mc.get("rcon_password", "")
    rcon = Rcon(mc.get("rcon_host", "127.0.0.1"), int(mc.get("rcon_port", 25575)), password)
    rcon.connect()
    relay = Relay(cfg, rcon)
    log = Path(mc["server_dir"]).expanduser() / "logs" / "latest.log"
    print(f"Listening to {log}. In game, type: @{next(iter(cfg['agents']))} hello", flush=True)
    for ln in follow(log):
        relay.line(ln)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
