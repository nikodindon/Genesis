#requires -Version 5.1
[CmdletBinding()]
param(
    [ValidatePattern('^[a-z_][a-z0-9_-]{0,31}$')][string]$User = 'genesis',
    [ValidateRange(1,65535)][int]$SshPort = 2222,
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}$')][string]$Profile = 'default',
    [switch]$Consent
)

$ErrorActionPreference = 'Stop'
$ssh = (Get-Command ssh.exe -CommandType Application).Source
$base = "-T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 -p $SshPort"
$destination = "$User@127.0.0.1"

function Start-GuestSsh([string]$Arguments) {
    $start = New-Object System.Diagnostics.ProcessStartInfo
    $start.FileName = $ssh
    $start.Arguments = "$base $Arguments"
    $start.UseShellExecute = $false
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    # Do not echo arbitrary remote stderr in the assistant. Drain it asynchronously.
    $start.RedirectStandardError = $true
    $process = [Diagnostics.Process]::Start($start)
    $process.BeginErrorReadLine()
    return $process
}

function Read-GuestLine($Process, [int]$Seconds) {
    $read = $Process.StandardOutput.ReadLineAsync()
    $clock = [Diagnostics.Stopwatch]::StartNew()
    while (-not $read.IsCompleted) {
        if ($clock.Elapsed.TotalSeconds -ge $Seconds) { throw 'SSH or OAuth timed out.' }
        Start-Sleep -Milliseconds 100
    }
    return $read.GetAwaiter().GetResult()
}

function Close-GuestSsh($Process) {
    if ($null -eq $Process) { return }
    try { $Process.StandardInput.Close() } catch { }
    try {
        if (-not $Process.WaitForExit(1500)) { $Process.Kill() }
    } catch { }
    $Process.Dispose()
}

$attempt = $null
$tunnel = $null
$message = 'SSH unavailable. Verify the VM, known host key and SSH key/agent using ssh manually.'
try {
    $extra = if ($Consent) { ' --consent' } else { '' }
    $attempt = Start-GuestSsh "$destination ~/.local/bin/genesis-contact --profile $Profile login --ssh-json$extra"
    $wait = 15
    for ($step = 0; $step -lt 3; $step++) {
        $line = Read-GuestLine $attempt $wait
        if ([string]::IsNullOrEmpty($line)) { throw 'No response.' }
        $message = 'The guest sent an invalid OAuth response. Update Genesis or use the manual guide.'
        if ($line.Length -gt 8192) { throw 'Oversized response.' }
        $record = ConvertFrom-Json -InputObject $line
        $line = $null
        if ($record.version -ne 1) { throw 'Unknown protocol.' }
        if ($record.event -eq 'result') {
            switch ($record.status) {
                'signed_in' { Write-Host 'Genesis is signed in. Launch Genesis in the VM.'; return }
                'already_signed_in' { Write-Host 'Genesis already has ChatGPT plan consent.'; return }
                'consent_required' { $message = 'Plan consent is required. Retry with -Consent.' }
                default { $message = 'Guest authorization failed or expired. Retry or use the manual guide.' }
            }
            throw 'Authorization did not finish.'
        }
        if ($record.event -ne 'authorize') { throw 'Unexpected record.' }
        [int]$port = $record.port
        if ($port -lt 1 -or $port -gt 65535 -or $record.expires_in -ne 180) { throw 'Invalid port.' }
        [Uri]$url = $record.url
        if (-not $url.IsAbsoluteUri -or $url.Scheme -cne 'https' -or
            $url.Host -cne 'auth.openai.com' -or $url.Port -ne 443 -or $url.UserInfo -or
            $url.Fragment -or $url.AbsolutePath -cne '/api/accounts/authorize') { throw 'Invalid URL.' }
        $redirect = @($url.Query.TrimStart('?').Split('&') | Where-Object { $_ -clike 'redirect_uri=*' })
        if ($redirect.Count -ne 1 -or [Uri]::UnescapeDataString($redirect[0].Substring(13)) -cne
            "http://127.0.0.1:${port}/auth/callback") { throw 'Invalid redirect.' }
        $record = $null

        Close-GuestSsh $tunnel
        $tunnel = $null
        $message = 'Could not open the SSH tunnel on the exact callback port. Check for a port conflict.'
        $tunnel = Start-GuestSsh "-o ExitOnForwardFailure=yes -L 127.0.0.1:${port}:127.0.0.1:${port} $destination echo genesis-tunnel-ready; cat"
        if ((Read-GuestLine $tunnel 15) -cne 'genesis-tunnel-ready' -or $tunnel.HasExited) { throw 'Tunnel failed.' }
        $message = 'Could not open the official authorization page in the Windows browser.'
        $browser = New-Object System.Diagnostics.ProcessStartInfo
        $browser.UseShellExecute = $true
        $browser.FileName = $url.AbsoluteUri
        $null = [Diagnostics.Process]::Start($browser)
        $browser = $url = $null
        Write-Host "Tunnel ready on 127.0.0.1:$port. Continue in your browser (Ctrl+C to cancel)."
        $message = 'Authorization did not complete. Retry with a fresh attempt.'
        $wait = 220
    }
    throw 'Unexpected retry count.'
} catch {
    Write-Error -ErrorAction Continue $message
    exit 1
} finally {
    Close-GuestSsh $attempt
    Close-GuestSsh $tunnel
}
