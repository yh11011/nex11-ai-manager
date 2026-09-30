# AI Manager

VPS and Windows task manager for local Codex and Antigravity CLIs. The browser,
`taskctl`, and machine companions use one persisted task API.

## ChatGPT MCP

Remote MCP endpoint: `https://nex11.me/ai/mcp`. OAuth 2.1 with S256 PKCE and
dynamic client registration uses the existing NEX11 owner account. The 35 tools
cover searches, tasks, conversations, projects, schedules, presets and usage.
Read access requires `ai.read`; mutations additionally require `ai.write` and
reuse the website's workflow validation. See [ChatGPT setup](docs/CHATGPT_MCP.md)
for connection instructions, tool coverage and deployment routing.

## Project and schedule workflows

The web UI has separate entries for complete projects and recurring tasks. A
project starts as an editable draft with only a title and idea; drafts never
enter the execution queue. Publishing chooses a machine, workspace, and two
AI presets for simple and difficult work. The system researches the idea,
uses Codex and Antigravity to develop a plan without editing files, and waits
for direction approval. After approval it breaks the work into ordered steps,
routes each step through its preset, and has Codex review the result. Review
issues trigger up to two automatic fix and review rounds. Any unresolved issue
is shown in the project view for a retry, a new fix direction, or acceptance.

Recurring tasks use five-field Cron expressions and IANA time zones. Each due
run creates a separate ordinary task linked from the schedule history. Missed
times after a service outage are skipped, and a schedule does not overlap its
previous unfinished run. Disable a schedule from the web UI to stop future
runs. Presets referenced by active projects or schedules cannot be deleted.

## VPS installation

```sh
cd /home/ubuntu/nex11/ai-manager
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
python3 -m unittest discover -s tests -v
sudo install -m 644 deploy/ai-manager-web.service /etc/systemd/system/
sudo install -m 644 deploy/ai-manager-scheduler.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ai-manager-web ai-manager-scheduler
```

Add Nginx `/ai/` routing to `127.0.0.1:8170` on the existing `nex11.me`
origin. Only the `yh` auth account with `sub=1` may use the UI or management API.
The web process and scheduler are separate services. VPS jobs run in separate
user-systemd units (`ai-job-<id>.service`), so restarting the web service does
not terminate jobs. A machine reboot stops the current AI process; the
scheduler detects an expired lease and resumes from persisted phase/thread
after checking the actual workspace.

## 持續對話與人工接手

新建的 VPS 一般 Codex 任務預設使用持續對話；以 API 傳入 `interactive: false`
可保留單次任務。既有任務、Windows、Antigravity、雙 AI、完整專案及排程維持原流程。
AI 回覆後等待下一則訊息，由任務詳情的「關閉 tmux／結束對話」結束；
「停止目前回合」只中止該回合，保留對話。

執行中補充先寫入持久佇列，再透過 Codex `turn/steer` 加入活動回合；
閒置時開啟下一回合。網頁顯示已入列、已提交或結果待確認；提交成功不代表模型已讀取。
HTTP 重試使用相同 `client_id` 去重。連線結果不明時先核對歷史，不盲目重送。

每個任務的 Codex server、tmux 終端與 controller 分別使用
`ai-chat-server-<id>`、`ai-chat-terminal-<id>`、`ai-chat-controller-<id>` user-systemd 單元。
Web 與 scheduler 重啟不會停止它們；主機重開或 Codex server 結束後須按「恢復對話」。
任務詳情提供可複製的 `tmux -S … attach -t ai-task-…` SSH 指令，終端與網頁共用同一個對話。
執行中關閉會要求確認，停止該任務的 server 與終端，保留紀錄並取消待送訊息。

不同專案可並行；相同或互相包含的工作目錄透過共用資料庫鎖排隊，符號連結以實際路徑比較。
終端與網頁都使用同一個 `UserPromptSubmit` hook；只在此任務的 server 啟用、信任本功能的 hook，
不改全域 Codex 設定。等待回覆不持有目錄鎖，審查／備份完成後才釋放。
Codex app-server 介面仍為實驗性，執行版本固定為 `0.159.2`；升級前須跑隔離相容性實測。

驗證：`.venv/bin/python -m unittest discover -s tests -v`。
已登入 Codex 的環境可執行 `.venv/bin/python tests/conversation_smoke.py --live`，
此測試使用暫存資料、唯讀工作目錄與既有 CLI 額度，不啟用 GitHub 備份。

## Management CLI

```sh
python3 taskctl.py login
python3 taskctl.py create 'Update docs' 'Update and verify documentation' --cwd /home/ubuntu/project --ai codex
python3 taskctl.py list
python3 taskctl.py events TASK_ID
python3 taskctl.py comment TASK_ID 'Additional requirement'
python3 taskctl.py resume TASK_ID
python3 taskctl.py add-machine windows
```

After `login`, enter the displayed device code in the web console. The CLI
stores its token in the user's configuration directory. `taskctl` does not need
Codex or Antigravity installed on its own machine.

## Windows companion

Install Python 3.10+, Git, GitHub CLI, Codex CLI, and Antigravity CLI, and sign in
to the last three. Copy this directory to Windows and use the one-time machine
token from the web console or `taskctl add-machine`:

```powershell
powershell -ExecutionPolicy Bypass -File deploy\install-windows.ps1 -MachineName windows -Token '<one-time-token>'
```

The installer copies the companion into `%APPDATA%\ai-manager` and adds a
per-user Startup entry. Windows tasks remain queued while the computer is off.
Paths in tasks refer to the selected machine's local filesystem.
The Windows companion has been packaged but requires installation and a live
test on the Windows computer. Its log is `%APPDATA%\ai-manager\agent.log`.

## Shared agent environment

Both CLIs read project `AGENTS.md` and `.agents/skills`. The task log records
their paths and hashes at launch. On this VPS, the user-managed Codex skills
are also linked into Antigravity's global skills directory, and the
`nex11-stock` MCP server is configured on both sides. Provider-bundled skills
can still differ. Install the same project skills and MCP credentials on
Windows before using dual-AI tasks there; the agent records the Windows
environment for comparison.

## Backup and limits

File tasks default to a private GitHub snapshot before and after work; research
tasks can disable it. Snapshots exclude common credentials, hidden directories,
databases, and oversized files. The task log lists excluded paths. An initial
backup failure pauses work; a final upload failure leaves the completed result
in `upload_pending` for retry. Filtering cannot guarantee that arbitrary text
contains no sensitive data, so choose task directories deliberately.

Codex quota uses the local app-server `account/rateLimits/read` result. When the
CLI reports a limit, the task waits until the reported reset time; if the reset
time is unavailable it rechecks after five minutes. An already running turn
cannot survive a VPS reboot or a CLI crash, and external side effects need
inspection before retry.

The web form reads the VPS Codex model catalog through the local app-server
`model/list` method and offers each model's reported reasoning efforts. The
catalog is cached for five minutes. Windows machines may have different Codex
models; select the CLI default or enter a model ID for those machines. If the
catalog is unavailable, the form keeps these fallback choices and explains the
query failure. Task activity comes from the existing CLI JSON stream, not from
app-server turn notifications.

The Settings page manages reusable task presets: provider, model and reasoning
effort, execution machine, review, and backup. Mark one preset as the
quick-publish default. Choose a work project by name for each task, schedule,
or project publication. VPS choices come from the immediate folders in
`AI_MANAGER_PROJECT_ROOT` (default: the parent of this repository) and previously
used directories; symlink aliases are merged into their real paths. Other
machines list previously used directories. A manual path option remains available. Changes to a
preset apply to newly created tasks; existing tasks retain their saved settings.
