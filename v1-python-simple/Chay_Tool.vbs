Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = dir

pyw = "C:\Users\DELL\AppData\Roaming\uv\python\cpython-3.14-windows-x86_64-none\pythonw.exe"
If fso.FileExists(pyw) Then
    shell.Run """" & pyw & """ """ & dir & "\sohoa_tool.py""", 0, False
Else
    shell.Run "python """ & dir & "\sohoa_tool.py""", 0, False
End If
