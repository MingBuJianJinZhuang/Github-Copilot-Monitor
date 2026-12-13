$CopilotRoot = Split-Path -Parent $PSScriptRoot
$CopilotUrl = "http://127.0.0.1:8000/"
$CopilotPython = Join-Path $CopilotRoot ".venv\Scripts\python.exe"
$CopilotLogDir = Join-Path $CopilotRoot "logs"
$CopilotWorker = Join-Path $PSScriptRoot "copilot_monitor_service.py"
$CopilotMarker = Join-Path $CopilotLogDir "copilot-api-owner.json"
$CopilotVbs = Join-Path $PSScriptRoot "open_copilot_monitor.vbs"

$hash = [Security.Cryptography.SHA256]::Create()
try {
    $rootBytes = [Text.Encoding]::UTF8.GetBytes($CopilotRoot.ToLowerInvariant())
    $CopilotTrayId = "Local\CopilotMonitor." + [BitConverter]::ToString($hash.ComputeHash($rootBytes)).Replace("-", "")
} finally {
    $hash.Dispose()
}

function Test-CopilotApi {
    try {
        $response = Invoke-RestMethod -Uri ($CopilotUrl + "api/health") -TimeoutSec 1 -UseBasicParsing
        return ($response.status -eq "ok" -and $response.service -eq "copilot-monitor")
    } catch { return $false }
}

function Start-CopilotWorker {
    if (-not (Test-Path -LiteralPath $CopilotPython -PathType Leaf)) {
        throw "未找到项目虚拟环境中的 Python。"
    }
    New-Item -ItemType Directory -Force -Path $CopilotLogDir | Out-Null
    $launchId = [Guid]::NewGuid().ToString("N")
    $startArgs = @{
        FilePath = $CopilotPython
        ArgumentList = ('"{0}" {1}' -f $CopilotWorker, $launchId)
        WorkingDirectory = $CopilotRoot
        WindowStyle = "Hidden"
        RedirectStandardOutput = Join-Path $CopilotLogDir "fastapi.stdout.log"
        RedirectStandardError = Join-Path $CopilotLogDir "fastapi.stderr.log"
    }
    Start-Process @startArgs | Out-Null
}

function Get-OwnedCopilotWorker {
    $worker = $null
    $owned = $false
    try {
        $marker = Get-Content -Raw -LiteralPath $CopilotMarker | ConvertFrom-Json
        if ($marker.created -notmatch "^[0-9]{18}$" -or
            $marker.pid -notmatch "^[1-9][0-9]{0,9}$") { return }
        $worker = Get-Process -Id ([int]$marker.pid) -ErrorAction Stop
        # Keep the process handle so PID reuse cannot change the stop target.
        $null = $worker.Handle
        if ($worker.ProcessName -ieq "python" -and
            $worker.StartTime.ToFileTimeUtc() -eq [long]$marker.created) {
            $owned = $true
            return $worker
        }
    } catch { return }
    finally { if ($worker -and -not $owned) { $worker.Dispose() } }
}

function Stop-OwnedCopilotWorker {
    $worker = Get-OwnedCopilotWorker
    if (-not $worker) { return $false }
    try {
        $worker.Kill()
        if (-not $worker.WaitForExit(4000)) { throw "服务未能及时停止。" }
        return $true
    } finally {
        $worker.Dispose()
    }
}

function Open-CopilotWindow {
    $edge = @(${env:ProgramFiles(x86)}, $env:ProgramFiles) |
        Where-Object { $_ } |
        ForEach-Object { Join-Path $_ "Microsoft\Edge\Application\msedge.exe" } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if ($edge) { Start-Process -FilePath $edge -ArgumentList "--app=$CopilotUrl" }
    else { Start-Process $CopilotUrl }
}

function Set-CopilotStartup {
    param([ValidateSet("Enable", "Disable", "Status")][string]$Action)
    $directory = [Environment]::GetFolderPath([Environment+SpecialFolder]::Startup)
    if (-not $directory) { throw "找不到当前用户的启动文件夹。" }
    $path = Join-Path $directory "Copilot Monitor Background.lnk"
    $target = Join-Path $env:SystemRoot "System32\wscript.exe"
    $arguments = '"{0}" --background' -f $CopilotVbs
    $shell = New-Object -ComObject WScript.Shell
    $exists = Test-Path -LiteralPath $path
    if ($exists) {
        $item = Get-Item -LiteralPath $path -Force
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "启动项名称已被占用。"
        }
    }
    $link = $shell.CreateShortcut($path)
    $matches = $exists -and $link.TargetPath -ieq $target -and $link.Arguments -ieq $arguments
    if ($Action -eq "Status") { return $matches }
    if ($exists -and -not $matches) { throw "同名启动项不属于此项目。" }
    if ($Action -eq "Disable") {
        if ($matches) { Remove-Item -LiteralPath $path }
        return $false
    }
    if (-not $matches) {
        $link.TargetPath = $target
        $link.Arguments = $arguments
        $link.WorkingDirectory = $CopilotRoot
        $link.Description = "Start Copilot Monitor in the background after Windows sign-in"
        $link.Save()
    }
    return $true
}
