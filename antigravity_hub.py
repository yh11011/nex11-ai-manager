"""Antigravity Hub native conversation execution adapter for AI Manager.

Talks to the local Antigravity Sidecar (`hub_bridge.py`) over its owner-only
Unix domain socket so AI Manager plan steps appear directly inside Antigravity
App's native project conversation list while still streaming progress and
final outputs back to AI Manager for multi-step handoff.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import antigravity
import hub_bridge

CONVERSATION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
DEFAULT_POLL_INTERVAL = 1.5
DEFAULT_IDLE_GRACE = 2.5
DEFAULT_START_TIMEOUT = 45.0
DEFAULT_BG_STALE_TIMEOUT = float(os.environ.get("AI_MANAGER_HUB_BG_IDLE_TIMEOUT", "1800"))
MAX_TRANSIENT_POLL_ERRORS = 12


def validate_conversation_id(conversation_id: str | None) -> str:
    clean = (conversation_id or "").strip()
    if not clean or not CONVERSATION_ID_RE.fullmatch(clean):
        raise ValueError("Invalid Antigravity Hub conversation_id")
    return clean


def hub_mode() -> str:
    raw = (os.environ.get("AI_MANAGER_HUB_BRIDGE") or "auto").strip().lower()
    if raw in {"auto", "only", "off"}:
        return raw
    return "auto"


def strict_plan_sandbox() -> bool:
    return (os.environ.get("AI_MANAGER_HUB_STRICT_SANDBOX") or "").strip().lower() in {"1", "true", "yes"}


def is_available(socket_path: Path | None = None) -> bool:
    try:
        info = hub_bridge.request_bridge("GET", "/health", socket_path=socket_path, timeout=3.0)
        return bool(info.get("ok"))
    except Exception:
        return False


def has_conversation(conversation_id: str, socket_path: Path | None = None) -> bool:
    """Return True if Hub owns conversation_id, False only on explicit 404 not_found."""
    try:
        clean_cid = validate_conversation_id(conversation_id)
    except ValueError:
        return False
    try:
        hub_bridge.request_bridge(
            "GET",
            f"/conversations/{clean_cid}/status?since_step=-1",
            socket_path=socket_path,
            timeout=5.0,
        )
        return True
    except hub_bridge.BridgeHTTPError as exc:
        if exc.status == 404:
            return False
        raise


def _format_step_title(plan: dict[str, Any] | None, step: dict[str, Any] | None, task_id: str) -> str:
    if plan and step:
        return f"[{plan['title']}] {step['seq']}. {step['title']}"[:160]
    if plan:
        return str(plan["title"])[:160]
    return f"AI Manager Task {task_id}"


def _build_hub_prompt(prompt: str, cwd: str, progress_instruction: str, *, plan_only: bool = False) -> str:
    parsed_slash = antigravity.split_leading_slash_command(prompt)
    if parsed_slash and parsed_slash[0] in antigravity.CONTROL_ONLY_SLASH_COMMANDS:
        return prompt.strip()
    prefix_parts: list[str] = []
    if plan_only:
        prefix_parts.append("【嚴格唯讀規劃模式】本步驟為唯讀分析與規劃，禁止修改檔案、提交程式碼或執行具寫入副作用的指令。")
    if cwd and cwd not in prompt:
        prefix_parts.append(f"執行工作目錄：`{cwd}`（請在此目錄下進行檢查、修改與驗證）。")
    body = antigravity.prepend_context_preserving_slash(prompt, prefix_parts)
    if progress_instruction and progress_instruction.strip():
        return f"{body}\n\n{progress_instruction.strip()}"
    return body


def _resolve_model(settings: dict[str, Any]) -> str | None:
    model = (settings.get("agy_model") or "").strip()
    return model or None


def run(
    task_id: str,
    prompt: str,
    cwd: str,
    thread_id: str | None,
    settings: dict[str, Any],
    *,
    plan: dict[str, Any] | None = None,
    step: dict[str, Any] | None = None,
    backend=None,
    socket_path: Path | None = None,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    idle_grace: float = DEFAULT_IDLE_GRACE,
    start_timeout: float = DEFAULT_START_TIMEOUT,
    bg_stale_timeout: float = DEFAULT_BG_STALE_TIMEOUT,
) -> tuple[str, str]:
    from runner import PROGRESS_INSTRUCTION, TaskProgress

    be = backend or antigravity.LocalACPBackend(task_id)
    model = _resolve_model(settings)
    plan_only = bool(settings.get("plan_only"))
    # Always resolve against the actual execution cwd (honors worktrees & VPS assigned_cwd).
    effective_cwd = cwd
    hub_project_mode = (plan.get("hub_project_mode") if plan else None) or "outside_of_project"
    if effective_cwd and hub_bridge._is_isolated_worktree(Path(effective_cwd)):
        hub_project_mode = "outside_of_project"
    title = _format_step_title(plan, step, task_id)
    full_prompt = _build_hub_prompt(prompt, effective_cwd, PROGRESS_INSTRUCTION, plan_only=plan_only)

    tags = ["ai-manager"]
    if plan and plan.get("id"):
        tags.append(f"plan:{plan['id']}")
    if step and step.get("id"):
        tags.append(f"step:{step['id']}")

    reporter = TaskProgress(lambda msg: be.event("progress", msg))
    seen_tools: set[tuple[int, str, str]] = set()
    output_segments: list[str] = []
    last_reported_output = ""
    last_heartbeat = 0.0
    conversation_id: str | None = None

    def _mark_canceled_in_hub() -> None:
        if not conversation_id:
            return
        try:
            hub_bridge.request_bridge(
                "POST",
                f"/conversations/{conversation_id}/title",
                {"title": f"[已取消] {title}"[:160]},
                socket_path=socket_path,
                timeout=5.0,
            )
        except Exception:
            pass
        be.event(
            "hub_cancel_notice",
            "計畫已取消；已停止 AI Manager 追蹤與後續交接（若 Antigravity App 內該對話仍在生成尾聲，請在 App 內視需要按停止）",
        )

    def _check_alive() -> None:
        nonlocal last_heartbeat
        if be.is_canceled():
            _mark_canceled_in_hub()
            raise RuntimeError("Antigravity stopped; inspect the session before resuming")
        now_mono = time.monotonic()
        if now_mono - last_heartbeat > 10.0:
            if not be.heartbeat():
                raise RuntimeError("Antigravity lease lost")
            last_heartbeat = now_mono

    _check_alive()

    if thread_id:
        conversation_id = thread_id
        pre = hub_bridge.request_bridge(
            "GET",
            f"/conversations/{conversation_id}/status?since_step=-1",
            socket_path=socket_path,
            timeout=15.0,
        )
        turn_baseline = int(pre.get("last_step_index", -1))
        hub_bridge.request_bridge(
            "POST",
            f"/conversations/{conversation_id}/message",
            {"text": full_prompt, "model": model},
            socket_path=socket_path,
            timeout=35.0,
        )
        initial_run_state = ""
        be.runtime(thread_id=conversation_id)
        be.event(
            "hub_conversation",
            json.dumps({
                "conversation_id": conversation_id,
                "resumed": True,
                "model": model,
                "plan_only": plan_only,
            }, ensure_ascii=False),
        )
    else:
        started = hub_bridge.request_bridge(
            "POST",
            "/conversations/start",
            {
                "cwd": effective_cwd,
                "prompt": full_prompt,
                "title": title,
                "model": model,
                "tags": tags,
                "hub_project_mode": hub_project_mode,
                "project_name_hint": plan.get("title") if plan else None,
            },
            socket_path=socket_path,
            timeout=35.0,
        )
        conversation_id = started["conversation_id"]
        turn_baseline = -1
        initial_run_state = started.get("run_state") or ""
        be.runtime(thread_id=conversation_id)
        be.event(
            "hub_conversation",
            json.dumps({
                "conversation_id": conversation_id,
                "project_id": started.get("project_id"),
                "project_name": started.get("project_name"),
                "project_resolution": started.get("project_resolution"),
                "model": model,
                "plan_only": plan_only,
            }, ensure_ascii=False),
        )

    def _fetch_status_with_retry(baseline_step: int) -> dict[str, Any]:
        errors = 0
        while True:
            _check_alive()
            try:
                return hub_bridge.request_bridge(
                    "GET",
                    f"/conversations/{conversation_id}/status?since_step={baseline_step}",
                    socket_path=socket_path,
                    timeout=15.0,
                )
            except hub_bridge.BridgeHTTPError as exc:
                if exc.status in (400, 404):
                    raise
                errors += 1
                if errors >= MAX_TRANSIENT_POLL_ERRORS:
                    raise
            except (ConnectionError, TimeoutError, OSError):
                errors += 1
                if errors >= MAX_TRANSIENT_POLL_ERRORS:
                    raise
            time.sleep(min(poll_interval * max(errors, 1), 3.0))

    def _wait_turn(baseline_step: int, init_state: str) -> tuple[str, int, dict[str, Any]]:
        nonlocal last_reported_output
        saw_running = init_state == "RUN_STATE_RUNNING"
        saw_cancelling = False
        turn_started_at = time.monotonic()
        idle_since: float | None = None
        latest_step = baseline_step
        turn_output = ""
        summary_fallback = ""
        last_pending_sig = ""
        last_sub_fingerprint = ""
        last_activity_mono = time.monotonic()
        last_seen_mtime = 0.0
        latest_token_usage: dict[str, Any] = {}

        while True:
            status = _fetch_status_with_retry(baseline_step)
            run_state = status.get("run_state") or ""
            prev_step = latest_step
            latest_step = max(latest_step, int(status.get("last_step_index", baseline_step)))
            turn_output = (status.get("output") or "").strip()
            summary_fallback = (status.get("summary") or "").strip()
            assistant_count = int(status.get("assistant_count") or 0)
            planner_step_count = int(status.get("planner_step_count") or 0)
            active_bg = status.get("active_background_tasks") or []
            active_sub = status.get("active_subagents") or []
            has_pending_async = bool(status.get("has_pending_async_work") or active_bg or active_sub)
            act_mtime = float(status.get("latest_activity_mtime") or 0.0)
            sub_fp = "|".join(f"{s.get('conversation_id')}:{s.get('run_state')}:{s.get('update_time')}" for s in active_sub)
            if isinstance(status.get("token_usage"), dict):
                latest_token_usage = status["token_usage"]

            if latest_step > prev_step or (act_mtime > 0 and act_mtime > last_seen_mtime) or (sub_fp and sub_fp != last_sub_fingerprint):
                last_seen_mtime = max(last_seen_mtime, act_mtime)
                if sub_fp:
                    last_sub_fingerprint = sub_fp
                last_activity_mono = time.monotonic()

            for tool in status.get("tool_events") or []:
                key = (int(tool.get("step_index") or 0), str(tool.get("id") or ""), str(tool.get("name") or ""))
                if key not in seen_tools:
                    seen_tools.add(key)
                    be.event("acp_tool_call", json.dumps({"title": key[2], "status": "completed"}, ensure_ascii=False))

            combined = "\n\n".join([*output_segments, *([turn_output] if turn_output else [])])
            if combined and combined != last_reported_output:
                last_reported_output = combined
                be.runtime(output=combined)
                reporter.report(turn_output)

            if run_state == "RUN_STATE_RUNNING":
                saw_running = True
                idle_since = None
                last_pending_sig = ""
                last_activity_mono = time.monotonic()
            elif run_state == "RUN_STATE_CANCELLING":
                saw_running = True
                saw_cancelling = True
                idle_since = None
                last_activity_mono = time.monotonic()
            elif run_state == "RUN_STATE_IDLE":
                # Progress requires actual planner activity (not merely USER_INPUT).
                has_planner_progress = assistant_count > 0 or planner_step_count > 0
                if has_pending_async and (has_planner_progress or saw_running):
                    idle_since = None
                    pending_labels = [
                        (f"{b.get('task_id', '').rsplit('/', 1)[-1]}:{(b.get('description') or '')[:60]}".rstrip(":"))
                        for b in active_bg
                    ] + [
                        f"subagent:{(s.get('title') or s.get('conversation_id', '')[:8])[:40]}"
                        for s in active_sub
                    ]
                    sig = " | ".join(pending_labels)
                    if sig and sig != last_pending_sig:
                        last_pending_sig = sig
                        be.event("progress", f"等待背景任務／子代理完成（{sig}）")
                    if bg_stale_timeout > 0 and (time.monotonic() - last_activity_mono) >= bg_stale_timeout:
                        be.event(
                            "hub_bg_timeout",
                            f"背景任務／子代理逾 {int(bg_stale_timeout)} 秒無日誌或對話進度，結束等待並回報目前輸出（{sig}）",
                        )
                        final_text = turn_output or (summary_fallback if baseline_step < 0 else "")
                        if final_text:
                            reporter.report(final_text)
                        return final_text, latest_step, latest_token_usage
                elif has_planner_progress or saw_running:
                    if idle_since is None:
                        idle_since = time.monotonic()
                    if time.monotonic() - idle_since >= idle_grace:
                        final_status = _fetch_status_with_retry(baseline_step)
                        final_state = final_status.get("run_state") or ""
                        final_pending = bool(
                            final_status.get("has_pending_async_work")
                            or final_status.get("active_background_tasks")
                            or final_status.get("active_subagents")
                        )
                        if final_state in {"RUN_STATE_RUNNING", "RUN_STATE_CANCELLING"} or final_pending:
                            saw_running = True
                            if final_state == "RUN_STATE_CANCELLING":
                                saw_cancelling = True
                            idle_since = None
                        elif final_state != "RUN_STATE_IDLE":
                            raise RuntimeError(f"Antigravity Hub conversation entered unexpected state: {final_state or 'unknown'}")
                        else:
                            latest_step = max(latest_step, int(final_status.get("last_step_index", latest_step)))
                            if isinstance(final_status.get("token_usage"), dict):
                                latest_token_usage = final_status["token_usage"]
                            final_output_text = (final_status.get("output") or "").strip() or turn_output
                            if saw_cancelling and not final_output_text:
                                raise RuntimeError("Antigravity Hub conversation was canceled before producing output")
                            final_text = final_output_text or (summary_fallback if baseline_step < 0 else "")
                            if final_text:
                                reporter.report(final_text)
                            return final_text, latest_step, latest_token_usage
                elif time.monotonic() - turn_started_at > start_timeout:
                    raise RuntimeError("Antigravity Hub conversation did not start executing in time")
            elif run_state == "":
                if time.monotonic() - turn_started_at > start_timeout:
                    raise RuntimeError("Antigravity Hub conversation reported no runState in time")
            else:
                raise RuntimeError(f"Antigravity Hub conversation entered unexpected state: {run_state}")

            time.sleep(poll_interval)

    try:
        current_baseline = turn_baseline
        current_init = initial_run_state
        cumulative_tokens = {"input_tokens": 0, "cache_read_tokens": 0, "output_tokens": 0, "planner_turns": 0, "tool_calls": 0}
        while True:
            turn_text, latest_step, turn_tokens = _wait_turn(current_baseline, current_init)
            for k in ("input_tokens", "cache_read_tokens", "output_tokens", "planner_turns", "tool_calls"):
                cumulative_tokens[k] += int(turn_tokens.get(k) or 0)
            tot_in = cumulative_tokens["input_tokens"] + cumulative_tokens["cache_read_tokens"]
            cumulative_tokens["cache_hit_ratio"] = round(cumulative_tokens["cache_read_tokens"] / tot_in, 4) if tot_in else 0.0
            if turn_text:
                output_segments.append(turn_text)
            final_output = "\n\n".join(output_segments).strip()
            be.runtime(output=final_output)
            try:
                import db
                if cumulative_tokens["planner_turns"] > 0:
                    db.update_plan_step_metrics(task_id, token_usage=cumulative_tokens)
            except Exception:
                pass
            be.settle_inputs("resolved")

            pending = be.take_inputs()
            if not pending:
                return final_output, conversation_id

            followup = "\n\n".join(row["text"] for row in pending if row.get("text"))
            if not followup.strip():
                be.settle_inputs("resolved")
                return final_output, conversation_id
            parsed_followup_slash = antigravity.split_leading_slash_command(followup.strip())
            if parsed_followup_slash:
                be.settle_inputs("uncertain")
                raise RuntimeError(
                    f"Antigravity Hub 對話不支援展開前導斜槓指令 /{parsed_followup_slash[0]}；請改開新 ACP 步驟執行"
                )
            hub_bridge.request_bridge(
                "POST",
                f"/conversations/{conversation_id}/message",
                {"text": followup, "model": model},
                socket_path=socket_path,
                timeout=35.0,
            )
            be.settle_inputs("submitted")
            current_baseline = latest_step
            current_init = ""
    except Exception:
        be.settle_inputs("uncertain")
        raise


def list_conversations(
    *,
    limit: int = 20,
    project_id: str | None = None,
    include_archived: bool = False,
    socket_path: Path | None = None,
) -> dict[str, Any]:
    import urllib.parse
    qs = urllib.parse.urlencode({
        "limit": min(max(int(limit or 20), 1), 100),
        "include_archived": "true" if include_archived else "false",
        **({"project_id": project_id} if project_id else {}),
    })
    return hub_bridge.request_bridge("GET", f"/conversations?{qs}", socket_path=socket_path, timeout=15.0)


def get_conversation_detail(
    conversation_id: str,
    *,
    socket_path: Path | None = None,
) -> dict[str, Any]:
    import antigravity_artifacts
    clean_cid = validate_conversation_id(conversation_id)
    status = hub_bridge.request_bridge(
        "GET",
        f"/conversations/{clean_cid}/status?since_step=-1",
        socket_path=socket_path,
        timeout=15.0,
    )
    status["artifacts"] = antigravity_artifacts.list_session_artifacts(clean_cid)
    return status


def send_conversation_message(
    conversation_id: str,
    text: str,
    *,
    model: str | None = None,
    socket_path: Path | None = None,
) -> dict[str, Any]:
    clean_cid = validate_conversation_id(conversation_id)
    clean = (text or "").strip()
    if not clean:
        raise ValueError("Message text is required")
    parsed_slash = antigravity.split_leading_slash_command(clean)
    if parsed_slash:
        raise ValueError(
            f"Antigravity Hub 原生對話不支援展開前導斜槓指令 /{parsed_slash[0]}；請改用 create_plan 建立 ACP 步驟執行"
        )
    return hub_bridge.request_bridge(
        "POST",
        f"/conversations/{clean_cid}/message",
        {"text": clean, "model": model},
        socket_path=socket_path,
        timeout=35.0,
    )
