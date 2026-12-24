# StyleForge installer (Windows). Creates launchers in %USERPROFILE%\.local\bin
$Src = Split-Path -Parent $MyInvocation.MyCommand.Path
$Bin = Join-Path $env:USERPROFILE ".local\bin"
New-Item -ItemType Directory -Force $Bin | Out-Null
"@echo off`r`nset PYTHONPATH=$Src;%PYTHONPATH%`r`npython -m styleforge %*" |
  Set-Content (Join-Path $Bin "styleforge.cmd")
"@echo off`r`nset PYTHONPATH=$Src;%PYTHONPATH%`r`npython -c `"from styleforge.gui import main; raise SystemExit(main())`" %*" |
  Set-Content (Join-Path $Bin "styleforge-gui.cmd")
Write-Host "Installed launchers to $Bin (add it to PATH if needed). Next: styleforge setup"
