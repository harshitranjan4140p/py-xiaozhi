$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
Remove-ItemProperty -Path $RunKey -Name "Ren" -ErrorAction SilentlyContinue
Write-Host "Ren autostart was removed. Local memory and identities were kept."
