; JARVIS installer hooks (Tauri NSIS). The JARVIS core (jarvis-core.exe, shipped in $INSTDIR\jarvis-core) runs as
; its own process beside the app: stop it before its files are replaced or removed. The app itself is closed by the
; installer's own running-app check. Memory, settings and the key live in %LOCALAPPDATA%\JarvisPilot: untouched.

!macro NSIS_HOOK_PREINSTALL
  nsExec::Exec 'taskkill /F /T /IM jarvis-core.exe'
  Sleep 800
  RMDir /r "$INSTDIR\jarvis-core"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  nsExec::Exec 'taskkill /F /T /IM jarvis-core.exe'
  Sleep 800
!macroend
