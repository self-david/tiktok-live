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
  ; No se borra el motor viejo: los archivos nuevos se copian encima y, si la
  ; copia falla a mitad, el que estaba funcionando sigue completo en disco.
  ; Una copia anterior incompleta se repara igual, porque se pisan sus archivos.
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
