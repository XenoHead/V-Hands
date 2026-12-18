# V-Hands Wire Protocol

Version: 1.0

## vh-hello (Mind → V-Hands, via handshake)

```json
{"workspace": "<path>", "vh": "1.0", "caps": ["read", "write", "delete", "run"]}
```

## vh-patch (Mind → V-Hands)

```json
{"task": "<description>", "ops": [
  {"op": "read", "path": "<rel>"},
  {"op": "mkdir", "path": "<rel>"},
  {"op": "write", "path": "<rel>", "content": "<text>"},
  {"op": "str_replace", "path": "<rel>", "old": "<anchor>", "new": "<text>"},
  {"op": "delete", "path": "<rel>"},
  {"op": "run", "cmd": "<command>"}
]}
```

## vh-result (V-Hands → Mind)

```json
{"ok": true, "workspace": "<path>", "results": [{"op": "...", "status": "...", ...}]}
```

## Rules

- All paths are relative to workspace root. Absolute paths and `..` are rejected.
- `run` commands are allowlisted by first token.
- Validation happens before any write; commit is per-op (late failure leaves earlier ops applied; backups recover).
- Bump `vh` on any breaking change. `VH_VERSION` in vhands.py must match.
