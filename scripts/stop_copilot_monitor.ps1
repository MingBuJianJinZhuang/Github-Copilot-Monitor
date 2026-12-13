$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "copilot_monitor_runtime.ps1")
if (Stop-OwnedCopilotWorker) {
    Write-Output "已停止由 Copilot Monitor 托盘启动的本机服务。"
} else {
    Write-Output "没有可由此脚本停止的服务。如刚启动，请等托盘显示在线再试。"
}
