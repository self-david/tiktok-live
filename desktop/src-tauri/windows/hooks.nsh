!macro NSIS_HOOK_POSTINSTALL
  ; Las versiones viejas dejaban tiktok-sidecar.exe suelto en la raíz y podían
  ; seguir ejecutándolo, lo que impide borrarlo. Se cierra y se elimina.
  nsExec::Exec '"$SYSDIR\taskkill.exe" /F /IM tiktok-sidecar.exe'
  Pop $0
  Delete "$INSTDIR\tiktok-sidecar.exe"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  RMDir /r "$INSTDIR\tiktok-sidecar"
!macroend
