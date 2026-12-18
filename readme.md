# V-Hands

Local apply agent for the [Stackwright](https://venice.ai) coding Mind.
Gives an AI chat real hands on your project folder: it reads files, sends
patches, and you review every diff before it touches disk.

## Install (Windows)

1. **[Download V-Hands.exe](../../releases/latest)** — no Python needed.
2. Run it. SmartScreen will warn once (unsigned build): **More info → Run anyway**.
3. Browse to your project, hit **Connect**, copy the handshake into chat.

## Before you start

Use git. V-Hands snapshots every file it changes into `.vh-backups/`,
but git is the real undo.

## What it can touch

Confined to the folder you pick — no absolute paths, no `..`. Commands
are allowlisted (`pytest`, `npm`, `git`, `ruff`…). Nothing applies
without a diff you approve.

## From source

`pip install pyinstaller && python build.py`, or just `python vhands.py`.
Python 3.9+ with tkinter.

MIT licensed. Builds are produced by [GitHub Actions](.github/workflows/build.yml).
