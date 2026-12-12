param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $Args
)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $python) -and $env:ZERO_PYTHON) {
    $python = $env:ZERO_PYTHON
}
if (-not (Test-Path $python)) {
    $shared = Join-Path (Split-Path $root -Parent) "YoungKushVideoStudio\.venv\Scripts\python.exe"
    if (Test-Path $shared) { $python = $shared }
}
if (-not (Test-Path $python)) {
    $python = "python"
}

& $python (Join-Path $root "main.py") @Args
exit $LASTEXITCODE
