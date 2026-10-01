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
user-systemd units (`ai-job-<id>-<attempt>.service`), so restarting the web service does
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

所有 VPS 執行共用原子並行上限：`AI_MANAGER_MAX_CONCURRENCY` 預設 **4**，
包含一般任務、網頁對話回合、SSH 終端回合與審查／備份。設定在 scheduler 與 web 的
systemd 環境（模板在 `deploy/`）；調整後重啟兩個入口，既有對話 server 的 hook 環境
須在對話關閉後重新建立才會更新。降低上限不會終止已執行的任務。
另以 `AI_MANAGER_MAX_CONVERSATIONS`（scheduler，預設 **8**）限制持續對話執行單位，
包含閒置與中斷待恢復對話；滿額時須先關閉閒置對話，避免無限制建立 app-server。

一般任務現在也在獨立 tmux 執行：`ai-task-<完整 16 字元 task id>`。
採一任務一 session，而非共用 session 的 window，讓 SSH attach、取消與清理互不影響。
每個 task 使用獨立 socket，路徑帶資料庫 namespace，測試不會接上正式 task。
請複製任務詳情提供的完整 `tmux -S <socket> attach -t ai-task-<id>` 指令；
`tmux ls` 預設 socket 不會列出這些任務，改用 `tmux -S <socket> list-sessions`。
API `/tasks/{id}` 與畫面提供 session、socket、worker/AI PID、pane 狀態、租約、
並行上限與排隊原因。一般任務的 pane 執行 runner 與 CLI，輸出保留 50,000 行，
另存 `AI_MANAGER_DATA/terminals/<id>.log`；可觀察並透過任務取消或 SSH 診斷。
它不是互動式 AI 輸入介面；需繼續輸入對話時使用持續對話任務。
以 Ctrl-b d detach，不會停止任務。失敗、取消、完成保留 dead pane，
由 scheduler 在 `AI_MANAGER_TMUX_RETENTION_SECONDS`（預設 86400 秒）後清除；
log 不自動刪除。重試／resume 重用 session 與隔離目錄，存活 pane 不會重複啟動。
systemd supervisor 的每次 attempt 使用不同 unit，避免 retained tmux 阻礙重試；
tmux 程序仍在原 unit 的 cgroup，SSH 可用於調查。主機重開後依租約復原。

相同 Git checkout（含 sibling／巢狀子目錄）有新任務碰到使用中目錄時，建立
獨立 worktree 與 `ai-task/<id>` 分支，從當時已提交的 HEAD 開始；
來源未提交與 ignored 檔案、虛擬環境不複製。實際工作／審查／GitHub snapshot
使用 `execution_cwd`；原 `cwd` 保留供追蹤。工作前後 GitHub 備份仍是過濾快照，
不能取代工作目錄隔離。隔離任務會收到明確指令：只在任務分支提交，
不自動 push／merge／deploy 或修改來源；成果須審查後 cherry-pick／整合。
worktree 預設置於資料目錄祖父目錄下的 `.ai-worktrees-<資料庫短碼>/<id>`，
可在 scheduler 設定 `AI_MANAGER_WORKTREE_ROOT`，必須位於來源 repo 外。
worktree／分支不自動刪除，避免遺失未提交成果；確認成果已保存後才手動移除。
已開始／已有 AI thread 的任務固定原工作目錄，不在 resume 時搬移；非 Git 目錄
保留衝突鎖排隊，須人工指定不同副本才可並行。隔離不涵蓋外部資料庫、服務及部署，
AI 有主機權限仍須遵守任務的隔離指令。

終端與網頁都使用同一個 `UserPromptSubmit` hook；只在此任務的 server 啟用、信任本功能的 hook，
不改全域 Codex 設定。等待回覆不持有目錄鎖，審查／備份完成後才釋放。
Codex app-server 介面仍為實驗性，執行版本固定為 `0.159.2`；升級前須跑隔離相容性實測。

驗證：`.venv/bin/python -m unittest discover -s tests -v`。
`.venv/bin/python tests/parallel_smoke.py --live` 使用暫存資料與 mock CLI，
實際驗證同 Git cwd 雙 systemd／tmux 並行、PTY attach、第三任務限流、
取消隔離、dead pane 輸出與同 session 重試，不使用 AI／GitHub 額度。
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

## Windows desktop

Download the Windows desktop installer from the web console’s Devices page. Signing in automatically registers the computer; no pairing code or Python installation is required. VPS-first tool inventories, GitHub-pinned desktop steps, and private artifact downloads are described in [docs/DESKTOP.md](docs/DESKTOP.md).
