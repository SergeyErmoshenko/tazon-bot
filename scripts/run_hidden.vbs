' Runs a PowerShell script with no window at all (wscript is a GUI-subsystem app,
' it creates no console). Used by the watchdog task: it fires every 5 minutes,
' and a flashing console window would be noticeable.
' Usage: run_hidden.vbs <path-to.ps1> [script arguments separated by spaces]
Set sh = CreateObject("WScript.Shell")
script = WScript.Arguments(0)
extra = ""
If WScript.Arguments.Count > 1 Then extra = " " + WScript.Arguments(1)
sh.Run "powershell -NoProfile -ExecutionPolicy Bypass -File """ + script + """" + extra, 0, False
