# PolyglotLab 一键安装器（Windows 原生 PowerShell）
# 用法：powershell -ExecutionPolicy Bypass -File tools\install.ps1
# 语义与 tools/install.sh 对齐：优先哈希锁；锁不适用（属正常）自动改为解析安装。
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

function Find-Python {
    foreach ($cand in @("py -3.12", "python")) {
        $parts = $cand.Split(" ")
        if (Get-Command $parts[0] -ErrorAction SilentlyContinue) {
            try {
                $ver = & $parts[0] $parts[1..($parts.Length-1)] -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
                if ($ver -eq "3.12") { return $cand }
            } catch { }
        }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host "未找到 Python 3.12。请安装：winget install Python.Python.3.12（或 https://www.python.org/）"
    exit 2
}
Write-Host "[1/3] 创建 venv（$py）"
& ([scriptblock]::Create("$py -m venv .venv"))
$vpy = ".venv\Scripts\python.exe"

Write-Host "[2/3] 依赖安装"
$locked = $false
try {
    & $vpy -m pip install -q --require-hashes -r requirements.lock.hashes.txt
    if ($LASTEXITCODE -eq 0) {
        $locked = $true
        Write-Host "      哈希锁安装成功（与作者环境同平台同 Python 型号）"
    }
} catch { }
if (-not $locked) {
    Write-Host "      哈希锁不适用于本机（Windows 上与 Linux 构建的锁不同，属正常）。"
    Write-Host "      改为解析安装：为 Windows 重新下载依赖。"
    & $vpy -m pip install -q -e .
    if ($LASTEXITCODE -ne 0) { Write-Host "安装失败，请检查网络/镜像（PIP_INDEX_URL）"; exit 1 }
    Write-Host "      建议：.venv\Scripts\polyglot.exe doctor > my-env-fingerprint.json"
} else {
    & $vpy -m pip install -q -e . --no-deps
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

Write-Host ""
Write-Host "=== 冒烟检查（Linux ELF 后端会如实报 UNAVAILABLE，属设计） ==="
& $vpy -m polyglotlab.cli doctor | Select-Object -First 12

Write-Host ""
Write-Host "=== 放进 AI 客户端的 MCP 配置（路径已填好） ==="
$json = @"
{
  "mcpServers": {
    "polyglotlab": {
      "command": "$PWD\.venv\Scripts\python.exe",
      "args": ["-m", "polyglotlab.mcp_server"]
    }
  }
}
"@
Write-Host $json
Write-Host "完整平台矩阵与客户端接入见 docs/部署与MCP接入指南.md"
