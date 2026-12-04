# DeskMind Windows PowerShell 启动脚本（兼容 PowerShell 5.1+）
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$SrcDir = Join-Path $ProjectRoot "src"

if (Test-Path $VenvPython) {
    $PythonExe = $VenvPython
} else {
    Write-Warning "未找到虚拟环境 .venv，将尝试使用系统 python。建议先执行: uv venv --python 3.12 .venv; uv pip install --python .venv\Scripts\python.exe -e '.[dev]'"
    $PythonExe = "python"
}

if ($env:PYTHONPATH) {
    $env:PYTHONPATH = "$SrcDir;$env:PYTHONPATH"
} else {
    $env:PYTHONPATH = $SrcDir
}

Push-Location $ProjectRoot
try {
    & $PythonExe -m deskmind.main @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
