param([switch]$Background)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "copilot_monitor_runtime.ps1")

$openSignal = [Threading.EventWaitHandle]::new($false, "AutoReset", "$CopilotTrayId.Open")
$mutex = [Threading.Mutex]::new($false, $CopilotTrayId)
$owner = $false
try { $owner = $mutex.WaitOne(0) }
catch [Threading.AbandonedMutexException] { $owner = $true }
if (-not $owner) {
    if (-not $Background) { $null = $openSignal.Set() }
    $openSignal.Dispose()
    $mutex.Dispose()
    return
}

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$menu = [Windows.Forms.ContextMenuStrip]::new()
$status = $menu.Items.Add("服务状态：正在检查")
$status.Enabled = $false
$open = $menu.Items.Add("打开 Copilot Monitor")
$startup = $menu.Items.Add("登录 Windows 时启动")
$stop = $menu.Items.Add("停止本机服务")
$quit = $menu.Items.Add("退出托盘并停止本机服务")

$icon = [Windows.Forms.NotifyIcon]::new()
$icon.Icon = [Drawing.SystemIcons]::Information
$icon.ContextMenuStrip = $menu
$icon.Text = "Copilot Monitor"
$icon.Visible = $true
$timer = [Windows.Forms.Timer]::new()
$timer.Interval = 2000
$script:nextCheck = [DateTime]::MinValue
$script:deadline = $null
$script:openPending = $false

function Show-CopilotStatus([string]$message) {
    $status.Text = "服务状态：" + $message
    $icon.Text = "Copilot Monitor · " + $message
}

function Show-CopilotWarning([string]$message) {
    $icon.ShowBalloonTip(5000, "Copilot Monitor", $message, [Windows.Forms.ToolTipIcon]::Warning)
}

function Update-CopilotTray([bool]$healthy = (Test-CopilotApi)) {
    $script:nextCheck = [DateTime]::UtcNow.AddSeconds(30)
    if ($healthy) {
        $script:deadline = $null
        Show-CopilotStatus "在线"
        if ($script:openPending) {
            $script:openPending = $false
            try { Open-CopilotWindow }
            catch { Show-CopilotWarning "无法打开应用窗口，请稍后重试。" }
        }
    } elseif ($script:deadline -and [DateTime]::UtcNow -lt $script:deadline) {
        Show-CopilotStatus "正在启动"
    } elseif ($script:deadline) {
        Show-CopilotStatus "启动失败"
        if ($script:openPending) { Show-CopilotWarning "服务未能启动，请查看 logs\fastapi.stderr.log。" }
        $script:openPending = $false
        $script:deadline = $null
    } elseif ($status.Text -notin @("服务状态：启动失败", "服务状态：端口占用")) {
        Show-CopilotStatus "离线"
    }
}

function Request-Copilot([bool]$openWindow) {
    if ($openWindow) { $script:openPending = $true }
    try {
        if (Test-CopilotApi) {
            Update-CopilotTray $true
            return
        }
        if ($script:deadline) { return }
        $worker = Get-OwnedCopilotWorker
        if ($worker) {
            $worker.Dispose()
        } elseif (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
            $script:openPending = $false
            Show-CopilotStatus "端口占用"
            if ($openWindow) { Show-CopilotWarning "端口 8000 已被其他服务占用。" }
            return
        } else {
            Start-CopilotWorker
        }
        $script:deadline = [DateTime]::UtcNow.AddSeconds(40)
        Show-CopilotStatus "正在启动"
    } catch {
        $script:openPending = $false
        $script:deadline = $null
        Show-CopilotStatus "启动失败"
        if ($openWindow) { Show-CopilotWarning "无法启动服务，请检查虚拟环境和日志。" }
    }
}

function Request-CopilotStop {
    $script:openPending = $false
    try {
        if (Stop-OwnedCopilotWorker) {
            $script:deadline = $null
            Show-CopilotStatus "离线"
            return $true
        }
        if ($script:deadline) {
            Show-CopilotWarning "服务正在启动，请稍后再试。"
            return $false
        }
        if (Test-CopilotApi) { Show-CopilotWarning "当前服务由外部启动，托盘不会停止它。" }
        return $true
    } catch {
        Show-CopilotWarning "停止服务失败，请稍后再试。"
        return $false
    }
}

$open.Add_Click({ Request-Copilot $true })
$icon.Add_DoubleClick({ Request-Copilot $true })
$stop.Add_Click({ $null = Request-CopilotStop })
$quit.Add_Click({ if (Request-CopilotStop) { [Windows.Forms.Application]::ExitThread() } })
$startup.Add_Click({
    try {
        $action = if (Set-CopilotStartup "Status") { "Disable" } else { "Enable" }
        $startup.Checked = Set-CopilotStartup $action
    } catch { Show-CopilotWarning "无法修改登录启动项，现有启动项已保留。" }
})
$menu.Add_Opening({
    Update-CopilotTray
    try { $startup.Checked = Set-CopilotStartup "Status" }
    catch { $startup.Checked = $false }
})
$timer.Add_Tick({
    if ($openSignal.WaitOne(0)) { Request-Copilot $true }
    elseif ($script:deadline -or [DateTime]::UtcNow -ge $script:nextCheck) { Update-CopilotTray }
})

try {
    Request-Copilot (-not $Background)
    $timer.Start()
    [Windows.Forms.Application]::Run()
} finally {
    $timer.Dispose()
    $icon.Visible = $false
    $icon.Dispose()
    $menu.Dispose()
    $openSignal.Dispose()
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
