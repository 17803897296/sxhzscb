' 双选会助手 8102 服务 - 开机静默启动
' 2026-12-09：改为拉起 fair_service.py 守护进程（单实例 + 崩溃自动重启 + 日志到文件）。
' 之前直接用 pythonw 起 fair_server，出过「端口在听、响应为空」（sys.std* 为 None）
' 和「重启后多一个失败实例」两个问题，守护进程把这两件都兜住了。
Option Explicit
Dim WshShell, oExec, line, listening, py, script, workdir

Set WshShell = CreateObject("WScript.Shell")

' 先探测 8102 是否已有服务在监听（守护自己也会探，这里只是少起一个进程）
listening = False
Set oExec = WshShell.Exec("cmd /c netstat -ano | findstr /R /C:""TCP.*:8102 .*LISTENING""")
Do While Not oExec.StdOut.AtEndOfStream
    line = oExec.StdOut.ReadLine()
    If InStr(line, ":8102") > 0 And InStr(line, "LISTENING") > 0 Then
        listening = True
    End If
Loop

If Not listening Then
    ' 用 python.exe 而不是 pythonw.exe：子进程输出会重定向到 _server_console.log，
    ' 窗口用 Run(...,0,...) 隐藏，既没有控制台闪现，也不再受 pythonw 的 std 为空影响。
    py = "C:\Users\Lenovo\.workbuddy\binaries\python\versions\3.13.12\python.exe"
    script = "C:\Users\Lenovo\WorkBuddy\2026-11-16-00-10-08\careersafari-fair\ent_tools\fair_service.py"
    workdir = "C:\Users\Lenovo\WorkBuddy\2026-11-16-00-10-08\careersafari-fair\ent_tools"
    WshShell.CurrentDirectory = workdir
    WshShell.Run """" & py & """ -X utf8 """ & script & """", 0, False
End If
