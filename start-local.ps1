$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:DJANGO_SETTINGS_MODULE = 'treatyproj.fresh'
$env:DJANGO_DEBUG = '1'
$aiDir = Join-Path $PSScriptRoot '..\treaty-ai'
$env:VAPID_PRIVATE_KEY = Join-Path $PSScriptRoot '.vapid.pem'
$env:VAPID_CONTACT = 'mailto:local@example.test'
if (-not (Test-Path '.local-key')) {
    py -3.12 -c "import secrets; print(secrets.token_urlsafe(64))" | Set-Content -Encoding ascii '.local-key'
}
$env:DJANGO_SECRET_KEY = Get-Content '.local-key'
if (Test-Path '.venv\Scripts\python.exe') {
    $runtime = '.\.venv\Scripts\python.exe'
    $prefix = @()
} else {
    $env:PYTHONPATH = (Join-Path $PSScriptRoot '..\.treaty-test') + ';' + (Join-Path $PSScriptRoot '..\.treaty-push') + ';' + (Join-Path $PSScriptRoot '..\.treaty-five')
    $runtime = 'py'
    $prefix = @('-3.12')
}
if (-not (Test-Path $env:VAPID_PRIVATE_KEY)) {
    & $runtime @prefix -c "from py_vapid import Vapid; import os; k=Vapid(); k.generate_keys(); k.save_key(os.environ['VAPID_PRIVATE_KEY'])"
}
& $runtime @prefix manage.py migrate --noinput
if ($LASTEXITCODE) { exit $LASTEXITCODE }
try {
    if ((Test-Path "$aiDir\llama-server.exe") -and (Test-Path "$aiDir\qwen.ready") -and (Test-Path "$aiDir\qwen.gguf")) {
        $listener = Get-NetTCPConnection -LocalPort 18088 -State Listen -ErrorAction SilentlyContinue
        if (!$listener) {
            $ai = Start-Process "$aiDir\llama-server.exe" -WorkingDirectory $aiDir -WindowStyle Hidden -PassThru -ArgumentList '-m qwen.gguf --host 127.0.0.1 --port 18088 -c 4096 -np 1 -ngl auto -a treaty-local --no-webui'
            $env:TREATY_LOCAL_AI = '1'
        } elseif ((Get-Process -Id $listener.OwningProcess).Path -eq (Resolve-Path "$aiDir\llama-server.exe").Path) {
            $env:TREATY_LOCAL_AI = '1'
        } else {
            $env:TREATY_LOCAL_AI = '0'
            Write-Warning 'Port 18088 is occupied. Qwen3 is disabled.'
        }
    }
    $jobs = Start-Process $runtime -ArgumentList ($prefix + @('manage.py','treaty_jobs','--loop')) -WindowStyle Hidden -PassThru
    & $runtime @prefix manage.py runserver 127.0.0.1:8000 --noreload
} finally {
    if ($jobs -and !$jobs.HasExited) { taskkill /T /F /PID $jobs.Id | Out-Null }
    if ($ai -and !$ai.HasExited) { Stop-Process -Id $ai.Id }
}
