$python = Join-Path (Split-Path -Parent $PSScriptRoot) '.windows-tools/venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    $python = 'python'
}

& $python (Join-Path $PSScriptRoot 'convert.py') @args
exit $LASTEXITCODE
