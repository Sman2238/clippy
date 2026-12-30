# clippy – autonomous video clipping agent

Send a long video in Telegram, say what you want, get finished short clips back. Runs entirely on your own Linux server; the only
paid service it needs is the Claude API.

```bash
git clone https://github.com/Sman2238/clippy && cd clippy
bash deploy/inspect.sh        # read-only report about your server
sudo deploy/install.sh        # installs to /opt/auto-clipper
sudo nano /opt/auto-clipper/.env   # add your keys
sudo deploy/install.sh --yes  # starts the bot
```

[Deployment](DEPLOYMENT.md) · [Architecture](ARCHITECTURE.md) · [Agent design](AGENT_DESIGN.md) · [Tools](TOOL_REGISTRY.md) ·
[Database](DATABASE_SCHEMA.md) · [Costs](COST_ESTIMATE.md) · [Roadmap](DEVELOPMENT_ROADMAP.md)
