param([ValidateSet("Enable", "Disable", "Status")][string]$Action = "Status")
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "copilot_monitor_runtime.ps1")
Set-CopilotStartup $Action
