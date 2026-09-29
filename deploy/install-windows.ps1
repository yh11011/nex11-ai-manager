param(
  [Parameter(Mandatory=$true)][string]$MachineName,
  [Parameter(Mandatory=$true)][string]$Token,
  [string]$ServerUrl = 'https://nex11.me'
)
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
$target = Join-Path $env:APPDATA 'ai-manager'
New-Item -ItemType Directory -Force -Path $target | Out-Null
Copy-Item (Join-Path $source 'agent.py') $target -Force
Copy-Item (Join-Path $source 'runner.py') $target -Force
Copy-Item (Join-Path $source 'client.py') $target -Force
Copy-Item (Join-Path $source 'backup.py') $target -Force
Copy-Item (Join-Path $source 'db.py') $target -Force
Copy-Item (Join-Path $source 'quota.py') $target -Force
Copy-Item (Join-Path $source 'environment.py') $target -Force
Copy-Item (Join-Path $source 'taskctl.py') $target -Force
$python = (Get-Command python).Source
& $python (Join-Path $target 'agent.py') --name $MachineName --token $Token --url $ServerUrl --configure-only
if ($LASTEXITCODE -ne 0) { throw 'Agent setup failed' }
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { $pythonw = $python }
$startup = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup\ai-manager-agent.cmd'
$line = '"' + $pythonw + '" "' + (Join-Path $target 'agent.py') + '"'
Set-Content -Path $startup -Value $line -Encoding Ascii
Start-Process -FilePath $pythonw -ArgumentList ('"' + (Join-Path $target 'agent.py') + '"')
Write-Host "AI Manager agent installed for $MachineName and starts at Windows login."
