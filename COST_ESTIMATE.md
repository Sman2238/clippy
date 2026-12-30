# Cost estimate

Everything except Claude runs on your server for free. Prices are first-party Claude API rates checked December 2026 (`config/pricing.py`).
Per million tokens: Opus 5.6 $4 in / $20 out · Sonnet 5.6 $2 / $10 · Haiku 5.5 $0.10 / $0.50 (5× above 100K-token prompts).

## Example: 1-hour podcast, 15 clips

**Estimated, not yet measured with a real API key.** The bot reports the actual cost after each job; replace these numbers with yours.

| Step | Calls | Tokens in / out (approx.) | Opus 5.6 |
|---|---|---|---|
| Chat | 2 | 8K / 0.5K | $0.04 |
| Selection | 1 | 18K / 6K | $0.19 |
| Ranking | 1 | 6K / 3K | $0.08 |
| Review, incl. corrections | ~22 | 2.5K / 1K each | $0.66 |
| **Total** | | | **about $1.00** |

About $0.50 with `CLAUDE_MODEL=claude-sonnet-5-6`. Setting `QC_VISION=false` saves a little; `QC_ENABLED=false` removes the review cost but also the quality loop.

At 20 such jobs a month: roughly $20 in API usage. Built-in limits: `DAILY_BUDGET_USD=10`, `JOB_BUDGET_USD=3`.

## Time, on 4 CPU cores without a GPU

Measured on an Intel Xeon 2.1 GHz: Whisper `small` 5.3× real time, diarization about 11×, 1080×1920 rendering about 3×.
For the example above that means roughly 12 + 6 + 5 minutes of analysis and 15–25 minutes for the clips: **about 40–50 minutes**.
A second job on the same video skips the analysis.

## Server

Nothing to buy if the existing server has 4+ cores, 8+ GB RAM and free disk. Plan about 2 GB for software and models, plus your videos (1–5 GB per
hour of source) and 5–50 MB per clip.
