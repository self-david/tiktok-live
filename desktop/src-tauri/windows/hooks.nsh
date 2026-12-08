!macro NSIS_HOOK_PREINSTALL
  ; El motor de la versión anterior deja cargado _internal\VCRUNTIME140.dll y
  ; Windows no permite sobrescribirlo: el instalador aborta con "Error abriendo
  ; el archivo". Se cierra la app y su motor y se borra la copia vieja antes de
  ; escribir, para que la actualización no dependa de que el usuario los cierre.
  nsExec::Exec '"$SYSDIR\taskkill.exe" /F /IM tiktok-sidecar.exe'
  Pop $0
  nsExec::Exec '"$SYSDIR\taskkill.exe" /F /IM TikTokLiveDesktop.exe'
  Pop $0
  Sleep 1200
  RMDir /r "$INSTDIR\tiktok-sidecar"
  RMDir /r "$INSTDIR\resources\tiktok-sidecar"
!macroend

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
