!macro NSIS_HOOK_POSTINSTALL
  ; Las versiones viejas dejaban tiktok-sidecar.exe suelto en la raíz.
  ; La nueva versión usa la carpeta tiktok-sidecar/.
  Delete "$INSTDIR\tiktok-sidecar.exe"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  RMDir /r "$INSTDIR\tiktok-sidecar"
!macroend
