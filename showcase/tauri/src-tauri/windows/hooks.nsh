; JARVIS installer hooks (Tauri NSIS). The JARVIS core (jarvis-core.exe, shipped in $INSTDIR\jarvis-core) runs as
; its own process beside the app: stop it before its files are replaced or removed. The app (roamies.exe) goes first:
; while it runs it restarts its helpers and the core, and a core started while its folder is being removed fails with
; "Failed to execute script 'pyi_rth_multiprocessing' ... No module named '_socket'" (Ben's update, Dec 14, 2026).
; The installer's own running-app check comes after these hooks, too late for that. Then the helpers (they can outlive
; the app and keep their files locked) and the core, by exact name. Memory, settings and the key live in
; %LOCALAPPDATA%\JarvisPilot: untouched.
;
; Never taskkill /T here: the update is started by jarvis-core, so this installer can be one of its child processes,
; and /T stopped the installer itself before it copied anything (every in-app update from Dec 3 to Dec 10, 2026).

!macro JARVIS_STOP_ALL
  nsExec::Exec 'taskkill /F /IM roamies.exe'
  Sleep 300
  nsExec::Exec 'taskkill /F /IM jarvis-core.exe'
  nsExec::Exec 'taskkill /F /IM roamies-node.exe'
  nsExec::Exec 'taskkill /F /IM roamies-voice.exe'
  nsExec::Exec 'taskkill /F /IM roamies-hands.exe'
  nsExec::Exec 'taskkill /F /IM roamies-overlay.exe'
  Sleep 800
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro JARVIS_STOP_ALL
  RMDir /r "$INSTDIR\jarvis-core"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro JARVIS_STOP_ALL
!macroend
