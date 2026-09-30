# AI Manager

VPS and Windows task manager for local Codex and Antigravity CLIs. The browser,
`taskctl`, and machine companions use one persisted task API.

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
