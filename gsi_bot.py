import asyncio
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

load_dotenv()

TOKEN = os.environ["BOT_TOKEN"]
ALLOWED = {int(i) for i in os.getenv("ALLOWED_USERS", "").split(",") if i.strip()}
REPO = Path(os.getenv("MYSTICGSI_DIR", "./mysticgsi")).resolve()
COMPRESS = os.getenv("COMPRESS", "1") != "0"

PD_KEY = os.getenv("PIXELDRAIN_API_KEY", "")
PD_MAX_GB = float(os.getenv("PIXELDRAIN_MAX_GB", "5"))

SF_USER = os.getenv("SF_USER", "")
SF_PROJECT = os.getenv("SF_PROJECT", "")
SF_PATH = os.getenv("SF_PATH", "").strip("/")
SF_KEY = os.getenv("SF_SSH_KEY", "")

PY = REPO / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
OUT = REPO / "out"

lock = asyncio.Lock()
job = {"proc": None, "name": "", "start": 0, "stage": ""}


def clean(s):
    return re.sub(r"[^A-Za-z0-9._-]", "_", s)[:48]


def find_files(name):
    p = OUT / name
    if p.is_file():
        return [p]
    if p.is_dir():
        files = [f for f in p.rglob("*") if f.is_file()]
        return sorted(files, key=lambda f: f.stat().st_size, reverse=True)
    return []


async def to_pixeldrain(path):
    size = path.stat().st_size
    if size > PD_MAX_GB * 1024**3:
        raise Exception(f"over {PD_MAX_GB:g} GB limit")
    timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=600)
    async with aiohttp.ClientSession(timeout=timeout, auth=aiohttp.BasicAuth("", PD_KEY)) as s:
        with open(path, "rb") as f:
            async with s.put(
                f"https://pixeldrain.com/api/file/{path.name}",
                data=f,
                headers={"Content-Length": str(size)},
            ) as r:
                data = await r.json(content_type=None)
                if r.status >= 400 or "id" not in data:
                    raise Exception(data.get("message") or r.status)
                return "https://pixeldrain.com/u/" + data["id"]


async def to_sourceforge(path, name):
    folder = "/".join(x for x in (SF_PATH, name) if x)
    ssh = "ssh -o StrictHostKeyChecking=accept-new -o BatchMode=yes"
    if SF_KEY:
        ssh += f" -i {SF_KEY}"
    proc = await asyncio.create_subprocess_exec(
        "rsync", "-e", ssh, "--mkpath", "--partial", str(path),
        f"{SF_USER}@frs.sourceforge.net:/home/frs/project/{SF_PROJECT}/{folder}/",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await proc.communicate()
    if proc.returncode:
        raise Exception(out.decode(errors="replace")[-300:] or f"rsync exit {proc.returncode}")
    return f"https://sourceforge.net/projects/{SF_PROJECT}/files/{folder}/{path.name}/download"


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id in ALLOWED:
        await update.message.reply_text(
            "/build <gsiname> <firmware link> [ostype]\n/status\n/cancel"
        )


async def status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ALLOWED:
        return
    if not lock.locked():
        await update.message.reply_text("nothing running")
        return
    mins = int((time.time() - job["start"]) / 60)
    await update.message.reply_text(f"{job['name']}: {job['stage']} ({mins} min)")


async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ALLOWED:
        return
    p = job["proc"]
    if p and p.returncode is None:
        p.terminate()
        await update.message.reply_text("cancelling")
    else:
        await update.message.reply_text("nothing running")


async def build(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ALLOWED:
        return
    msg = update.message
    if len(ctx.args) < 2:
        await msg.reply_text("usage: /build <gsiname> <firmware link> [ostype]")
        return

    name = clean(ctx.args[0])
    link = ctx.args[1]
    ostype = ctx.args[2] if len(ctx.args) > 2 else None

    if urlparse(link).scheme not in ("http", "https"):
        await msg.reply_text("need a http(s) link")
        return
    if ostype and not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", ostype):
        await msg.reply_text("bad ostype")
        return
    if lock.locked():
        await msg.reply_text("already building something, check /status")
        return

    async with lock:
        job.update(name=name, start=time.time(), stage="building")
        status_msg = await msg.reply_text(f"building {name}...")
        last = 0

        async def say(text):
            nonlocal last
            if time.time() - last < 10:
                return
            last = time.time()
            try:
                await status_msg.edit_text(text[:4000])
            except Exception:
                pass

        cmd = [str(PY), "cli.py", "build", name, link]
        if ostype:
            cmd += ["--type", ostype]
        if COMPRESS:
            cmd.append("--compress")

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, cwd=REPO,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            job["proc"] = proc
            tail = []
            async for raw in proc.stdout:
                line = raw.decode(errors="replace").strip()
                if line:
                    tail = (tail + [line])[-15:]
                    await say(f"building {name}...\n\n{line[-300:]}")
            code = await proc.wait()
            job["proc"] = None

            if code != 0:
                await status_msg.edit_text(f"build failed ({code})\n\n" + "\n".join(tail)[-3500:])
                return

            files = find_files(name)
            if not files:
                await status_msg.edit_text(f"build ok but nothing in {OUT / name}")
                return

            job["stage"] = "uploading"
            lines = ["done:"]
            for f in files[:5]:
                lines.append(f"\n{f.name} ({f.stat().st_size / 1024**3:.2f} GB)")
                await status_msg.edit_text(f"uploading {f.name}...")
                if PD_KEY:
                    try:
                        lines.append("pixeldrain: " + await to_pixeldrain(f))
                    except Exception as e:
                        lines.append(f"pixeldrain failed: {e}")
                if SF_USER and SF_PROJECT:
                    try:
                        lines.append("sourceforge: " + await to_sourceforge(f, name))
                    except Exception as e:
                        lines.append(f"sourceforge failed: {e}")
            if not PD_KEY and not (SF_USER and SF_PROJECT):
                lines.append(f"\nno upload configured, files are in {OUT / name}")
            await status_msg.edit_text("\n".join(lines)[:4000])
        except Exception as e:
            await status_msg.edit_text(f"error: {e}")
        finally:
            job.update(stage="", proc=None)


def main():
    if not ALLOWED:
        raise SystemExit("set ALLOWED_USERS in .env")
    if not PY.exists():
        raise SystemExit(f"{PY} not found, run setup_host.py in the mysticgsi folder first")
    app = Application.builder().token(TOKEN).concurrent_updates(True).build()
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("build", build))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("cancel", cancel))
    app.run_polling()


if __name__ == "__main__":
    main()
