param(
  [Parameter(Mandatory=$true)][string]$MachineName,
  [Parameter(Mandatory=$true)][string]$Token,
  [string]$ServerUrl = 'https://nex11.me',
  [string]$WorkspaceRoots = ''
)
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
$target = Join-Path $env:APPDATA 'ai-manager'
New-Item -ItemType Directory -Force -Path $target | Out-Null
$files = @(
  'agent.py', 'antigravity.py', 'git_sync.py', 'cli_paths.py',
  'model_capabilities.py', 'runner.py', 'client.py', 'backup.py',
  'db.py', 'quota.py', 'environment.py', 'taskctl.py'
)
foreach ($f in $files) {
  Copy-Item (Join-Path $source $f) $target -Force
}
$python = (Get-Command python).Source
$setupArgs = @((Join-Path $target 'agent.py'), '--name', $MachineName, '--token', $Token, '--url', $ServerUrl, '--configure-only')
if ($WorkspaceRoots) {
  $setupArgs += @('--roots', $WorkspaceRoots)
}
& $python @setupArgs
if ($LASTEXITCODE -ne 0) { throw 'Agent setup failed' }
Write-Host "Running local tool & workspace health check..."
& $python (Join-Path $target 'agent.py') --check
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { $pythonw = $python }
$startup = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup\ai-manager-agent.cmd'
$line = '"' + $pythonw + '" "' + (Join-Path $target 'agent.py') + '"'
Set-Content -Path $startup -Value $line -Encoding Ascii
Start-Process -FilePath $pythonw -ArgumentList ('"' + (Join-Path $target 'agent.py') + '"')
Write-Host "AI Manager agent installed for $MachineName and starts at Windows login."
