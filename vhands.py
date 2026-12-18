#!/usr/bin/env python3
"""V-Hands - local apply agent for the Stackwright Mind.

Run:                     python vhands.py
Plus a read-only /state: python vhands.py --serve 8765

Safety model: every path is confined to the workspace root, every
overwrite is snapshotted first, every patch is shown as a diff before
anything touches disk, and `run` is restricted to an allowlist.
"""

import argparse
import difflib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext

VH_VERSION = "1.0"
BACKUP_DIR = ".vh-backups"
RUN_TIMEOUT = 180
ALLOWED = {
    "pytest", "python", "python3", "pip", "node", "npx", "npm",
    "ruff", "black", "eslint", "tsc", "git", "make", "dir", "cmd",
}

state = {"root": None, "outgoing": ""}


# ---------------------------------------------------------------- paths

def resolve(root: Path, rel: str) -> Path:
    """Map a patch-relative path onto disk, refusing anything outside root."""
    if not rel or not rel.strip():
        raise ValueError("empty path")
    rel = rel.strip().replace("\\", "/")
    if rel.startswith("/") or (len(rel) > 1 and rel[1] == ":"):
        raise ValueError(f"absolute path not allowed: {rel}")
    full = (root / rel).resolve()
    if full != root and root not in full.parents:
        raise ValueError(f"escapes workspace: {rel}")
    return full


def snapshot(root: Path, full: Path) -> None:
    """Copy an existing file into a timestamped backup tree before it changes."""
    if not full.exists() or not full.is_file():
        return
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = root / BACKUP_DIR / stamp / full.relative_to(root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(full, dest)


def atomic_write(full: Path, text: str) -> None:
    full.parent.mkdir(parents=True, exist_ok=True)
    tmp = full.with_name(full.name + ".vh-tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    os.replace(tmp, full)


# ---------------------------------------------------------------- planning

def plan(root: Path, ops: list):
    """Validate every op and compute its result without touching disk.

    Returns (steps, errors). Each step carries old/new text so the diff
    preview and the commit pass work from one source of truth.
    """
    pending = {}
    steps, errors = [], []

    def current(full: Path) -> str:
        if full in pending:
            return pending[full]
        return full.read_text(encoding="utf-8") if full.exists() else ""

    for i, op in enumerate(ops):
        kind = op.get("op")
        try:
            if kind == "read":
                full = resolve(root, op["path"])
                steps.append({"op": kind, "full": full, "text": current(full)})

            elif kind == "mkdir":
                steps.append({"op": kind, "full": resolve(root, op["path"])})

            elif kind == "write":
                full = resolve(root, op["path"])
                steps.append({"op": kind, "full": full,
                              "old": current(full), "new": op["content"]})
                pending[full] = op["content"]

            elif kind == "str_replace":
                full = resolve(root, op["path"])
                old_text, anchor, new = current(full), op["old"], op["new"]
                hits = old_text.count(anchor)
                if hits == 0:
                    raise ValueError("anchor not found")
                if hits > 1:
                    raise ValueError(f"anchor matches {hits}x - needs more context")
                updated = old_text.replace(anchor, new, 1)
                steps.append({"op": kind, "full": full,
                              "old": old_text, "new": updated})
                pending[full] = updated

            elif kind == "delete":
                full = resolve(root, op["path"])
                steps.append({"op": kind, "full": full, "old": current(full)})
                pending.pop(full, None)

            elif kind == "run":
                cmd = op["cmd"].strip()
                if cmd.split()[0] not in ALLOWED:
                    raise ValueError(f"{cmd.split()[0]} not in allowlist")
                steps.append({"op": kind, "cmd": cmd})

            else:
                raise ValueError(f"unknown op {kind!r}")
        except Exception as exc:  # noqa: BLE001 - reported, not swallowed
            errors.append(f"op {i} ({kind}): {exc}")

    return steps, errors


def diff_for(step) -> str:
    rel = step["full"].name
    return "".join(difflib.unified_diff(
        step.get("old", "").splitlines(keepends=True),
        step.get("new", "").splitlines(keepends=True),
        fromfile=f"a/{rel}", tofile=f"b/{rel}",
    ))


# ---------------------------------------------------------------- applying

def commit(root: Path, steps: list) -> dict:
    results = []

    for step in steps:
        kind, full = step["op"], step.get("full")
        entry = {"op": kind, "path": full.relative_to(root).as_posix() if full else None}

        try:
            if kind == "read":
                entry.update(status="read", content=step["text"])

            elif kind == "mkdir":
                full.mkdir(parents=True, exist_ok=True)
                entry["status"] = "created"

            elif kind == "write":
                snapshot(root, full)
                atomic_write(full, step["new"])
                entry.update(status="written", diff=diff_for(step))

            elif kind == "str_replace":
                snapshot(root, full)
                atomic_write(full, step["new"])
                entry.update(status="patched", diff=diff_for(step))

            elif kind == "delete":
                snapshot(root, full)
                if full.exists():
                    full.unlink()
                entry["status"] = "deleted"

            elif kind == "run":
                proc = subprocess.run(
                    step["cmd"], shell=True, cwd=root, capture_output=True,
                    text=True, timeout=RUN_TIMEOUT,
                )
                entry.update(status="ran", cmd=step["cmd"], exit=proc.returncode,
                             stdout=proc.stdout[-8000:], stderr=proc.stderr[-8000:])

        except subprocess.TimeoutExpired:
            entry.update(status="timeout", cmd=step["cmd"])
        except Exception as exc:  # noqa: BLE001
            entry.update(status="failed", error=str(exc))

        results.append(entry)

    ok = all(r["status"] not in {"failed", "timeout"} for r in results)
    return {"ok": ok, "workspace": str(root), "results": results}


# ---------------------------------------------------------------- gui

class App:
    def __init__(self, win: tk.Tk):
        self.win = win
        win.title("V-Hands")
        win.geometry("1100x680")

        bar = tk.Frame(win, padx=8, pady=8)
        bar.pack(fill="x")
        tk.Label(bar, text="Workspace").pack(side="left")
        self.entry = tk.Entry(bar)
        self.entry.pack(side="left", fill="x", expand=True, padx=6)
        tk.Button(bar, text="Browse", command=self.browse).pack(side="left")
        tk.Button(bar, text="Connect", command=self.connect).pack(side="left", padx=6)
        tk.Button(bar, text="Copy handshake", command=self.hello).pack(side="left")

        panes = tk.Frame(win)
        panes.pack(fill="both", expand=True, padx=8)
        tk.Label(panes, text="Paste vh-patch here").grid(row=0, column=0, sticky="w")
        tk.Label(panes, text="Outgoing - copy to chat").grid(row=0, column=1, sticky="w")
        self.inbox = scrolledtext.ScrolledText(panes, wrap="none", height=22)
        self.inbox.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        self.outbox = scrolledtext.ScrolledText(panes, wrap="none", height=22)
        self.outbox.grid(row=1, column=1, sticky="nsew")
        panes.columnconfigure(0, weight=1)
        panes.columnconfigure(1, weight=1)
        panes.rowconfigure(1, weight=1)

        actions = tk.Frame(win, pady=6)
        actions.pack(fill="x")
        tk.Button(actions, text="Preview & Apply", command=self.preview).pack(side="left", padx=8)
        tk.Button(actions, text="Copy outgoing", command=self.copy_out).pack(side="left")

        self.log = scrolledtext.ScrolledText(win, height=7, state="disabled")
        self.log.pack(fill="x", padx=8, pady=(0, 8))

    # -- helpers

    def say(self, msg: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", msg + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def root(self):
        ws = self.entry.get().strip()
        if not ws:
            messagebox.showwarning("V-Hands", "Set a workspace first.")
            return None
        p = Path(ws).expanduser().resolve()
        if not p.is_dir():
            messagebox.showerror("V-Hands", f"Not a directory:\n{p}")
            return None
        return p

    def browse(self) -> None:
        path = filedialog.askdirectory(title="Set workspace")
        if path:
            self.entry.delete(0, "end")
            self.entry.insert(0, path)

    def connect(self) -> None:
        root = self.root()
        if not root:
            return
        state["root"] = root
        self.say(f"workspace = {root}")
        self.hello()

    def hello(self) -> None:
        root = state["root"] or self.root()
        if not root:
            return
        block = {"workspace": str(root), "vh": VH_VERSION,
                 "caps": ["read", "write", "delete", "run"]}
        self.emit("vh-hello", block)

    def emit(self, tag: str, payload: dict) -> None:
        text = f"```{tag}\n{json.dumps(payload, indent=2)}\n```"
        state["outgoing"] = text
        self.outbox.delete("1.0", "end")
        self.outbox.insert("1.0", text)
        self.copy_out()

    def copy_out(self) -> None:
        self.win.clipboard_clear()
        self.win.clipboard_append(self.outbox.get("1.0", "end").strip())
        self.say("copied to clipboard")

    def parse(self) -> dict | None:
        raw = self.inbox.get("1.0", "end").strip()
        if "```" in raw:
            raw = raw.split("```")[1]
            raw = raw.split("\n", 1)[1] if "\n" in raw else raw
            raw = raw.rsplit("```", 1)[0]
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            messagebox.showerror("V-Hands", f"Bad JSON: {exc}")
            return None

    # -- apply

    def preview(self) -> None:
        root = state["root"] or self.root()
        if not root:
            return
        payload = self.parse()
        if not payload:
            return

        steps, errors = plan(root, payload.get("ops", []))
        if errors:
            self.say("validation failed:\n  " + "\n  ".join(errors))
            if not messagebox.askyesno("V-Hands", "Some ops failed validation. Apply the rest?"):
                return

        body = "\n".join(diff_for(s) for s in steps if s["op"] in {"write", "str_replace"})
        listing = "\n".join(
            f"{s['op']:12} {s['full'].relative_to(root).as_posix() if s.get('full') else s.get('cmd')}"
            for s in steps
        )
        self.confirm(payload, steps, listing, body or "(no textual changes)")

    def confirm(self, payload, steps, listing, body) -> None:
        root = state["root"]
        top = tk.Toplevel(self.win)
        top.title(payload.get("task", "Patch"))
        tk.Label(top, text=listing, justify="left", font=("Courier", 9)).pack(anchor="w", padx=8)
        box = scrolledtext.ScrolledText(top, wrap="none", height=24)
        box.pack(fill="both", expand=True, padx=8, pady=6)
        box.insert("1.0", body)
        box.configure(state="disabled")

        def apply() -> None:
            top.destroy()
            result = commit(root, steps)
            self.emit("vh-result", result)
            self.say(f"applied: ok={result['ok']}")

        row = tk.Frame(top, pady=6)
        row.pack(fill="x")
        tk.Button(row, text="Apply", command=apply).pack(side="left", padx=8)
        tk.Button(row, text="Cancel", command=top.destroy).pack(side="left")


# ---------------------------------------------------------------- state endpoint

def serve(port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/state":
                self.send_response(404)
                self.end_headers()
                return
            body = json.dumps(state, default=str).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    threading.Thread(
        target=HTTPServer(("127.0.0.1", port), Handler).serve_forever,
        daemon=True,
    ).start()
    print(f"state endpoint on http://127.0.0.1:{port}/state")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", type=int, default=None, metavar="PORT")
    args = ap.parse_args()

    if args.serve:
        serve(args.serve)

    win = tk.Tk()
    App(win)
    win.mainloop()