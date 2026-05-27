# U-box 网站 — 仅使用本地 Ollama 驱动文献问答 LLM
# 用法：在资源管理器中右键「使用 PowerShell 运行」，或在该目录执行：
#   powershell -ExecutionPolicy Bypass -File .\start_with_ollama.ps1

Set-Location $PSScriptRoot

$env:UBOX_LLM_ENABLED = "1"
$env:UBOX_LLM_BACKEND = "ollama"
$env:UBOX_OLLAMA_URL = "http://127.0.0.1:11434"

# 默认与 literature_llm.py 一致；若本机未下载可改为 qwen2.5:7b 等（先 ollama pull）
# $env:UBOX_OLLAMA_MODEL = "qwen2.5:latest"

# 生成较慢时可取消注释（秒）
# $env:UBOX_LLM_TIMEOUT = "300"

$m = if ($env:UBOX_OLLAMA_MODEL) { $env:UBOX_OLLAMA_MODEL } else { "qwen2.5:latest (默认)" }
Write-Host "UBOX_LLM_ENABLED=$env:UBOX_LLM_ENABLED  BACKEND=$env:UBOX_LLM_BACKEND  MODEL=$m" -ForegroundColor Cyan
Write-Host "工作目录: $PSScriptRoot" -ForegroundColor Gray

python app.py
