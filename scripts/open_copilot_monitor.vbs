Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptPath = fso.BuildPath(fso.GetParentFolderName(WScript.ScriptFullName), "start_copilot_monitor.ps1")
command = "powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & scriptPath & """"
If WScript.Arguments.Count > 0 Then
    If WScript.Arguments(0) = "--background" Then command = command & " -Background"
End If
shell.Run command, 0, False
