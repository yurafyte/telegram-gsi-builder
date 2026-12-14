# MysticGSI Telegram Bot

Telegram bot that builds GSIs with [MysticGSI](https://github.com/MysticGSI/mysticgsi) and uploads the result to Pixeldrain and/or SourceForge.

## Commands

```
/build <gsiname> <firmware link> [ostype]
/status
/cancel
```

Example: `/build my_gsi https://example.com/fw.zip ColorOS`

This runs `.venv/bin/python cli.py build my_gsi <link> --type ColorOS --compress` inside your MysticGSI folder. Output is read from `<MYSTICGSI_DIR>/out/<gsiname>`.

## Setup

1. Install MysticGSI and run its `setup_host.py`:
   ```
   git clone https://github.com/MysticGSI/mysticgsi.git
   cd mysticgsi && ./setup_host.py
   ```
2. Create a bot with [@BotFather](https://t.me/BotFather) and get your numeric user ID (e.g. from @userinfobot).
3. Install and configure the bot:
   ```
   git clone <this repo> gsi-bot && cd gsi-bot
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   cp .env.example .env && nano .env
   .venv/bin/python gsi_bot.py
   ```
4. To keep it running, edit and install `gsi-bot.service` (see comments inside).

## Uploads

- **Pixeldrain:** set `PIXELDRAIN_API_KEY`. Files above `PIXELDRAIN_MAX_GB` are skipped; limits depend on your plan.
- **SourceForge:** set `SF_USER`, `SF_PROJECT`, `SF_SSH_KEY` (and optionally `SF_PATH`). Add the public key to your SourceForge account. Needs `rsync` and `ssh`; `--mkpath` needs rsync 3.2.3+.

Telegram bots can't send files over 50 MB, so the bot posts links instead.

## Notes

- Only user IDs in `ALLOWED_USERS` can use the bot.
- One build runs at a time.
- Delete old folders in `out/` after uploading to save disk space.
- Not tested against every MysticGSI version; if the CLI changes, edit `build_cmd()`.
