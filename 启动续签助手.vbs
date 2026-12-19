Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = dir

extraArg = ""
If WScript.Arguments.Count > 0 Then
    extraArg = " """ & WScript.Arguments(0) & """"
End If

exePath = dir & "\dist\iOS极速签发助手\iOS极速签发助手.exe"
If fso.FileExists(exePath) Then
    shell.Run """" & exePath & """" & extraArg, 0, False
    WScript.Quit 0
End If

venvPy = dir & "\.venv\Scripts\pythonw.exe"
condaPy = fso.BuildPath(shell.ExpandEnvironmentStrings("%ProgramData%"), "miniconda3\pythonw.exe")
If fso.FileExists(venvPy) Then
    pythonwPath = venvPy
ElseIf fso.FileExists(condaPy) Then
    pythonwPath = condaPy
Else
    pythonwPath = "pythonw"
End If

shell.Run """" & pythonwPath & """ """ & dir & "\app.py""" & extraArg, 0, False
