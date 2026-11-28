$ErrorActionPreference = "Stop"

Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location ..

Write-Host "Starting no-docker dev mode..."
Write-Host "Backend: SQLite + eager Celery + in-process orchestrator loop"

# Load env vars from .env.nodocker if present, otherwise from .env.nodocker.example
$envFile = ".env.nodocker"
if (-not (Test-Path $envFile)) {
  $envFile = ".env.nodocker.example"
}

Get-Content $envFile | ForEach-Object {
  $line = $_.Trim()
  if (-not $line) { return }
  if ($line.StartsWith("#")) { return }
  $parts = $line.Split("=", 2)
  if ($parts.Length -ne 2) { return }
  $name = $parts[0].Trim()
  $value = $parts[1].Trim()
  if ($value.StartsWith('\"') -and $value.EndsWith('\"') -and $value.Length -ge 2) {
    $value = $value.Substring(1, $value.Length - 2)
  }
  if ($name) {
    [System.Environment]::SetEnvironmentVariable($name, $value, "Process")
  }
}

# Ensure backend venv exists and deps are installed.
# Default to a local folder venv, but allow overriding via BACKEND_VENV_DIR
# (useful when the repo lives under OneDrive and file locking breaks installs).
$venv = $env:BACKEND_VENV_DIR
if (-not $venv) { $venv = ".venv" }

if (-not (Test-Path $venv)) {
  Write-Host "Creating Python venv at $venv ..."
  python -m venv $venv
}

$py = Resolve-Path (Join-Path $venv "Scripts\\python.exe")
$pip = Resolve-Path (Join-Path $venv "Scripts\\pip.exe")

Write-Host "Checking backend dependencies..."
$depsOk = $false
try {
  # Avoid crashing the script if modules are missing; we'll install them below.
  & $py -c "import fastapi,uvicorn,sqlalchemy" *> $null
  if ($LASTEXITCODE -eq 0) { $depsOk = $true }
} catch {
  $depsOk = $false
}

if (-not $depsOk) {
  Write-Host "Installing backend requirements..."
  & $pip install -r "backend\\requirements.txt"
}

# Ensure frontend deps are installed
if (-not (Test-Path "frontend\\web\\node_modules")) {
  Write-Host "Installing frontend dependencies..."
  Push-Location "frontend\\web"
  npm install
  Pop-Location
}

# Start backend in a new PowerShell window
Start-Process powershell -ArgumentList @(
  "-NoExit",
  "-Command",
  "cd '$PWD'; `"$py`" -m uvicorn backend.api.main:app --host 0.0.0.0 --port 8000 --reload"
)

# Start frontend in a new PowerShell window
Start-Process powershell -ArgumentList @(
  "-NoExit",
  "-Command",
  "cd '$PWD\\frontend\\web'; npm run dev -- --port 3000"
)

Write-Host "Launched:"
Write-Host "- API:  http://localhost:8000"
Write-Host "- Web:  http://localhost:3000"
Write-Host "Edit credentials in .env.nodocker (or use .env.nodocker.example as a template)."
