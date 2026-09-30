"""Acquire the shared workspace lock before either terminal or web starts a turn."""
import json
import sys
import time
import db


def main():
    event = json.load(sys.stdin)
    # Resolve by thread identity, never by arbitrary prompt contents.
    task = db.one("SELECT t.*,c.state,c.runtime_state FROM tasks t JOIN conversations c ON c.task_id=t.id WHERE t.thread_codex=?",
                  (event["session_id"],))
    if not task:
        print(json.dumps({"decision": "block", "reason": "AI Manager conversation was not registered"}))
        return
    deadline = time.monotonic() + 570
    while time.monotonic() < deadline:
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT * FROM conversations WHERE task_id=?", (task["id"],)).fetchone()
            if current["state"] not in {"open", "interrupted"}:
                break
            if current["runtime_state"] not in {"finalizing", "finalize_failed"} and db.acquire_workspace(conn, task["id"], task["execution_cwd"] or task["cwd"], event.get("turn_id")):
                return
        time.sleep(.5)
    print(json.dumps({"decision": "block", "reason": "Workspace is busy or conversation is closing. Submit again when available."}))


if __name__ == "__main__":
    main()
