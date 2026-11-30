# scripts/run-backend.ps1
<#
.SYNOPSIS
    在 Windows 上可靠启动后端（规避两个必踩的坑）

.DESCRIPTION
    直接用 `uvicorn main:app` 在本机（Windows）会连续踩两个坑：

    1) psycopg 异步驱动拒绝 ProactorEventLoop
       报错: "Psycopg cannot use the 'ProactorEventLoop' to run in async mode"
       解决: 启动前切换为 WindowsSelectorEventLoopPolicy

    2) 控制台编码为 GBK 时，database.py 里的 emoji 日志打印会抛
       UnicodeEncodeError，导致 Application startup failed
       解决: 设置 PYTHONIOENCODING=utf-8 / PYTHONUTF8=1

.PARAMETER Port
    监听端口，默认 8888

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run-backend.ps1
#>
param(
    [int]$Port = 8888
)

$ErrorActionPreference = 'Stop'

$backend = Join-Path (Split-Path $PSScriptRoot -Parent) 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'

if (-not (Test-Path $python)) {
    Write-Host "找不到虚拟环境解释器: $python" -ForegroundColor Red
    Write-Host '请先在 backend 目录创建 .venv 并安装依赖：pip install -r requirements.txt' -ForegroundColor Yellow
    exit 1
}

$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'

Write-Host "启动后端 http://127.0.0.1:$Port" -ForegroundColor Cyan
Write-Host '提示：本脚本未开启 --reload，改完代码请 Ctrl+C 后重新运行' -ForegroundColor DarkGray

Set-Location $backend
& $python -c "import asyncio; asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy()); import uvicorn; uvicorn.run('main:app', host='127.0.0.1', port=$Port, log_level='info')"
