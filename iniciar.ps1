$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$pythonPath = if (Test-Path '.venv/Scripts/python.exe') { Join-Path $PSScriptRoot '.venv/Scripts/python.exe' } elseif (Test-Path '.runtime/pyfast/tools/python.exe') { Join-Path $PSScriptRoot '.runtime/pyfast/tools/python.exe' } else { (Get-Command python -ErrorAction Stop).Source }
$npmPath = (Get-Command npm.cmd -ErrorAction Stop).Source
$backendArgs = @('-m','uvicorn','backend.main:app','--host','127.0.0.1','--port','8000')
if (Test-Path '.env') {
    $backendArgs += @('--env-file','.env')
} elseif (-not $env:ADMIN_USER -or -not $env:ADMIN_PASSWORD) {
    throw 'Configura ADMIN_USER y ADMIN_PASSWORD o copia .env.example a .env.'
}
$backend = Start-Process -FilePath $pythonPath -ArgumentList $backendArgs -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru
try {
    Write-Host 'Backend: http://127.0.0.1:8000/docs | Frontend: http://127.0.0.1:5173'
    Set-Location (Join-Path $PSScriptRoot 'frontend')
    & $npmPath run dev
} finally {
    if (-not $backend.HasExited) { Stop-Process -Id $backend.Id }
}
