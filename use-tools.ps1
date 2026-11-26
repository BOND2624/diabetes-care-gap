# Dot-source in each new PowerShell window:  . .\use-tools.ps1
# Puts Node 22 and the backend's Python 3.12 venv on PATH, and keeps temp files and
# caches on D: (the C: drive is full, which makes installs and test runs fail).
$tools = 'D:\diabetes_care_gap_tools'
$env:TEMP = "$tools\tmp"
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = "$tools\pip-cache"
$env:npm_config_cache = "$tools\npm-cache"
$env:PATH = "$PSScriptRoot\backend\.venv\Scripts;$tools\node22;" + $env:PATH
Write-Host "python: $(python --version)   node: $(node --version)"
