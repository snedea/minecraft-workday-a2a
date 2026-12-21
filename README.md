# minecraft-workday-a2a

Ask Workday's agents questions from Minecraft chat. A player types

    @payroll when is my next pay?

and a few seconds later the Workday Payroll Agent answers in chat, to that player only. It works the same for the
Self-Service Agent ("@selfservice request time off on Thursday") and for agents you build yourself.

It is about 500 lines of plain Python: no packages to install and no server plugin. It works with any Minecraft
Java Edition server (vanilla, Paper or Spigot).

This is the code behind the A2A episode of Minepad, the world's first Minecraft server running on Workday.
The step-by-step guide, with the Workday screens, is on the Workday Developer Forum (free developer account):
https://forum.developer.workday.com/t/workday-agents-in-minecraft-call-workdays-agents-over-a2a-guide-code/51868

## How it works

```
Minecraft chat --> server log --> relay.py --A2A--> Workday agent
      ^                                                 |
      +-------- /tellraw over RCON <-- answer ----------+
```

- **Two agents, one conversation.** The Workday agent (Payroll, Self-Service, or your own custom agent) does the
  work. The **Caller agent** is an outside agent registered in Workday, like an API client. It has no brain of its
  own: it only lets this relay talk to Workday's agents over A2A (Agent2Agent).
- **Whose permissions?** The person who signs in once with `workday_auth.py`. Every answer runs with that person's
  Workday security, whoever asks in game. Keep the server private, or list who may ask under `"players"`.

| File | What it does |
|---|---|
| `workday_auth.py` | The one-time Workday sign-in (OAuth with PKCE) and the saved token |
| `a2a.py` | Reads an agent card and sends a question over A2A (`message/send`, then `tasks/get`) |
| `relay.py` | Reads `@agent` lines from the server log and answers the player through RCON |
| `rcon.py` | A minimal Minecraft RCON client |

## What you need

- A Workday tenant with agents turned on. A Workday developer tenant works: sign up at the Workday Developer
  Site, https://developer.workday.com
- Python 3.10 or newer.
- A Minecraft Java Edition server you run yourself, with RCON on.

## Set it up in Workday

These steps follow Tony Gilfillan's guide (videos below) and Workday's admin guide topic
*Connect Custom Agents to External Agents Using A2A*.

1. **Find the agents to call.** Search for *Agent Management Hub*. On the *Agent Registry* tab, open each agent
   (for example the Payroll Agent and the Self-Service Agent) and note its ID. For your own custom agent, deploy it
   first.
2. **Register the Caller agent.** POST `caller-agent.example.json` to the Agent System of Record
   (`POST /asor/v1/agentDefinition`) with your agent IDs filled in. Each skill points at one agent, in
   *Delegate* mode. Posting again with the same name updates it in place.
3. **Give the Caller agent its sign-in details.** View Agent (the Caller agent) > *Credentials* > Edit:
   - Redirect URI `https://localhost:8765/callback`: Workday refuses plain http.
   - Tick PKCE.
   - Generate a client secret.

   Copy the client ID, the secret and the agent host into `config.json`.
4. **Turn the skills on.** View Agent > *Configure Agent*. On each skill row, turn Status on and set *Available To*
   to a group the signing-in person belongs to. Do this for the Caller agent and for each agent it calls:
   - The **Payroll Agent** is open only to Payroll Administrator groups out of the box.
   - The **Self-Service Agent**'s skills serve *Employee As Self* and *Contingent Worker As Self*, so the person
     signing in needs a worker record.
5. **Activate.** View Agent > *Activate Agent*. Workday's own agents are already active. A custom agent answers
   404 on its card until you activate it, and again after every redeploy.

## Set it up on your computer

```
cp config.example.json config.json      # fill in tenant, agent_host, client_id, agent IDs, server_dir
export WORKDAY_CLIENT_SECRET=...         # or put it in config.json (which git ignores)
python3 workday_auth.py                  # sign in once in the browser and press Allow
python3 a2a.py card payroll              # the agent card: proves the setup
python3 relay.py --test "@payroll when is my next pay?"   # one question, no Minecraft needed
```

The sign-in opens Workday in your browser. Sign in as the person the game should act as and press **Allow**. The
browser then lands on `https://localhost:8765/callback?code=...` and shows an error page. That is expected: copy
that address and paste it into the terminal.

## Connect Minecraft

1. In `server.properties`, set `enable-rcon=true`, `rcon.port=25575` and a long random `rcon.password`, then
   restart the server. Keep port 25575 closed to the internet.
2. Put the password in `config.json` (or `export MINECRAFT_RCON_PASSWORD=...`), and set `server_dir` to the
   folder that holds `server.properties`.
3. Run `python3 relay.py` on the same machine as the server, and type `@payroll hello` in game.

The names after `@` are the keys under `"agents"` in `config.json`. Each player keeps one conversation per agent,
so follow-up questions work.

### One custom agent, many characters

Give an agent a `"skill"` in `config.json` and the relay starts each message with `Skill: <name>.`. Your custom
agent can then hold one skill per character (for example `steve-morgan`, a CEO) and answer in that character's
voice. The agent's instructions should make it open each reply with `[<skill>]`: the relay checks that tag and
asks again when it is missing or wrong, so one character can't answer as another.

## When it breaks

| Symptom | Likely cause and fix |
|---|---|
| 403 "Error with agent configuration" | The Caller agent does not list that agent, or the signed-in person is in no *Available To* group. |
| 404 on the agent card | The agent is not active: *Activate Agent*. |
| "Enter a valid Redirect URI" | You used http. Use `https://localhost:8765/callback`. |
| Payroll Agent: "could not retrieve pay groups" | It reads with the signed-in person's security, and that person has no payroll access. |
| Self-Service: "No access to the Guide & Navigation features" | The signed-in person has no worker record. |
| "...looks up, distracted" in game | The relay's terminal shows the HTTP error. Often the sign-in ran out: run `python3 workday_auth.py`. |

Tip: send Workday's own agents the player's words as the person's own question. Told the question came from "a
player in our Minecraft town", the Payroll Agent refused to help.

## Learn more

- Tony Gilfillan, *Skydive Alternative Builds a React App with A2A*: Part 1 https://youtu.be/QVEjR3RXpfk,
  Part 2 https://youtu.be/BHNeCecewD0
- How to get a Workday developer tenant and start building: https://youtu.be/oO2r0djrHQo
- The Workday Developer Site (sign up, docs, Developer Forum): https://developer.workday.com
- Workday Developers on YouTube: https://www.youtube.com/@WorkdayDevelopers
- The A2A protocol: https://a2a-protocol.org

There's never been a better time to be a Workday developer.

## License

MIT. See `LICENSE`.
