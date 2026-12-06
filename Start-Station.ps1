[CmdletBinding()]
param([switch]$CheckOnly)

$ErrorActionPreference = 'Stop'
$tokenFile = Join-Path $env:LOCALAPPDATA 'WildlifeIntrusion\telegram-token.enc'
$start = New-Object System.Diagnostics.ProcessStartInfo
$start.FileName = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$start.WorkingDirectory = $PSScriptRoot
$start.UseShellExecute = $false
$start.Arguments = '-m src.backend --regional-telegram --regional-test-only --state-dir outputs/lab-console --model outputs/runs/wildlife62-export/model.json --policy models/threat-policy-telegram.json'
if ($CheckOnly) {
    # Validate the child environment without contacting Telegram or opening the store.
    $start.Arguments = '-c "import os,re,sys; sys.exit(0 if re.fullmatch(r''[0-9]+:[A-Za-z0-9_-]+'', os.environ[''TELEGRAM_BOT_TOKEN'']) else 1)"'
}

$secret = $null
$buffer = [IntPtr]::Zero
try {
    try {
        $secret = ConvertTo-SecureString -String ((Get-Content -LiteralPath $tokenFile -Raw).Trim())
    } catch {
        throw 'Cannot load the encrypted Telegram token. Use the Windows account that saved it.'
    }
    $buffer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    $start.EnvironmentVariables['TELEGRAM_BOT_TOKEN'] = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($buffer)
    $child = [Diagnostics.Process]::Start($start)
} finally {
    $start.EnvironmentVariables.Remove('TELEGRAM_BOT_TOKEN')
    if ($buffer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($buffer) }
    if ($secret) { $secret.Dispose() }
}
try {
    $child.WaitForExit()
    if ($child.ExitCode -ne 0) { throw "Station process exited with code $($child.ExitCode)." }
} finally {
    $child.Dispose()
}
