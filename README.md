# clippy – autonomous video clipping agent

Talk to it in Telegram:

- **Clips**: send a long video, say what you want, get finished short clips back.
- **[Story videos](GAMING_STORY_MODE.md)**: send gameplay and a narration or script, get a captioned vertical video.
- **[Autonomous videos](AUTONOMOUS_VIDEOS.md)**: "Make me a 45-second Roblox Christmas story." It writes, speaks, edits and checks it.

Runs entirely on your own Linux server; the only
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
