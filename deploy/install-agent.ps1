param(
    [Parameter(Mandatory = $true)][string]$Hub,
    [Parameter(Mandatory = $true)][string]$Node,
    [string]$ApiKey = "",
    [string]$Options = ""
)

$axon = (Get-Command axon -ErrorAction Stop).Source
if ($ApiKey) {
    [Environment]::SetEnvironmentVariable("AXON_API_KEY", $ApiKey, "User")
}

$command = "& '$axon' agent --hub $Hub --node $Node $Options"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -Command `"$command`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName "AXON agent" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName "AXON agent"
Write-Host "AXON agent installed. It starts when $env:USERNAME logs on."
