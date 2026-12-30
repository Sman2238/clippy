# Development roadmap

| Phase | State | Evidence |
|---|---|---|
| 1 Inspection | done for the build machine; **your server not yet inspected** | `deploy/inspect.sh` |
| 2 Foundation | done | migrations, `test_security.py` |
| 3 Telegram | done against a local API stand-in; not yet with a real token | `test_processes.py` |
| 4 Ingestion | done | `test_security.py`, upload test |
| 5 Transcription and analysis | done with real Whisper on synthetic speech | `test_whisper.py` |
| 6 Selection and ranking | logic done; Claude's judgment not yet evaluated on real videos | `test_pipeline.py` |
| 7 Rendering | done on CPU; GPU encoders untested | `test_pipeline.py` |
| 8 Captions, cropping, tracking | done on synthetic footage | `test_core.py`, `test_pipeline.py` |
| 9 Quality control | done | `test_pipeline.py` |
| 10 Memory and recovery | done, including kill -9 and cold boot | `test_processes.py` |
| 11 Discord | message handling tested with stand-in objects; never connected to Discord | `test_discord.py` |
| 12 Deployment | installer, reboot, crash restart, backup and restore tested under systemd in a container | |

## TODO

- [ ] Install on the real server; send one real podcast through and tune prompts on the result
- [ ] Verify with real Telegram, Discord and Anthropic credentials
- [ ] Replace estimates in COST_ESTIMATE.md with measured numbers
- [ ] Test NVENC / Quick Sync / VAAPI on real hardware
- [ ] HDR sources (phones) are not tone-mapped and may look pale
- [ ] Emoji and non-Latin captions: bundled fonts are Latin; others use system fonts and are unchecked
- [ ] Optional: jump cuts that remove pauses inside a clip
- [ ] Optional: split screen when two people talk over each other
