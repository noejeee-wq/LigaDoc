$ErrorActionPreference = 'Stop'
if (Get-NetTCPConnection -LocalPort 8083 -State Listen -ErrorAction SilentlyContinue) { throw 'Port 8083 is occupied. Close the previous preview before starting.' }
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    $made = $false
    $installed = (py -0p) -join "`n"
    foreach ($v in '3.13', '3.12', '3.11', '3.10') {
        if ($installed -match "[-:]$([regex]::Escape($v))(-64|-32)?\s") { py -$v -m venv .venv; $made = ($LASTEXITCODE -eq 0); break }
    }
    if (-not $made) { throw 'Install Python 3.13 or 3.12 from python.org and retry.' }
    & '.\.venv\Scripts\python.exe' -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
}
$env:METIDA_ENV = 'development'
$env:SITE_URL = 'http://127.0.0.1:8083'
$env:HOST = '127.0.0.1'
$env:PORT = '8083'
$env:DB_PATH = Join-Path $PSScriptRoot 'metida-demo.sqlite3'
$env:SMTP_HOST = ''
$env:AI_SERVICE_PROVIDER = 'ranvik'
$env:AI_SERVICE_MODEL = 'deepseek-v4-pro'
# Учебная оплата: касса на этом же сайте, деньги не списываются
$env:BILLING_PROVIDER = 'test'
& '.\.venv\Scripts\python.exe' manage.py seed-demo
Write-Host 'Open Liga Documents: http://127.0.0.1:8083/'
& '.\.venv\Scripts\python.exe' app.py