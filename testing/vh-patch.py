vh-patch
{"task": "smoke test", "ops": [
  {"op": "write", "path": "hello.py", "content": "print('hi')\n"},
  {"op": "str_replace", "path": "hello.py", "old": "hi", "new": "hello"},
  {"op": "read", "path": "hello.py"},
  {"op": "run", "cmd": "python hello.py"}
]}