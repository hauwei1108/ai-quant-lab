[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('preflight', 'deploy-infrastructure', 'restore-data', 'complete-recovery', 'status', 'deploy', 'validate-shioaji', 'rollback', 'start', 'stop', 'logs', 'run-tool', 'run-host-tool', 'observe-diagnostic-paper', 'submit-diagnostic-paper', 'diagnostic-paper-status', 'sync-data', 'download')]
    [string]$Action = 'status',

    [ValidateSet('development', 'operational')]
    [string]$Environment,

    [string]$ImageDigest,
    [string]$AlertEmail,
    [string]$SnapshotId,
    [string]$RequestPath,
    [string]$CycleId,
    [switch]$ApproveDataRestore,
    [switch]$ApproveReconciliation,
    [string]$Tool,
    [string[]]$ToolArguments,
    [ValidateRange(1, 9999)]
    [int]$Lines = 200,
    [string]$RemotePath,
    [string]$LocalPath,
    [string]$Profile = 'ai-quant-lab',
    [string]$Region = 'ap-east-2',
    [string]$StackName = 'ai-quant-lab'
)

$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:AWS_CLI_FILE_ENCODING = 'UTF-8'
$utf8 = New-Object System.Text.UTF8Encoding $false
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8
$script:Aws = (Get-Command aws -ErrorAction SilentlyContinue).Source
if (-not $script:Aws) {
    $fallback = 'C:\Program Files\Amazon\AWSCLIV2\aws.exe'
    if (Test-Path -LiteralPath $fallback) {
        $script:Aws = $fallback
    }
}
if (-not $script:Aws) {
    throw 'AWS CLI v2 was not found.'
}

function Invoke-Aws {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
    $result = & $script:Aws @Arguments --profile $Profile --region $Region
    if ($LASTEXITCODE -ne 0) {
        throw "AWS CLI $($Arguments[0]) command failed in $Region."
    }
    return $result
}

function Invoke-AwsInRegion {
    param(
        [Parameter(Mandatory = $true)][string]$TargetRegion,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments
    )
    $result = & $script:Aws @Arguments --profile $Profile --region $TargetRegion
    if ($LASTEXITCODE -ne 0) {
        throw "AWS CLI $($Arguments[0]) command failed in $TargetRegion."
    }
    return $result
}

function Get-StackOutputs {
    $document = Invoke-Aws cloudformation describe-stacks --stack-name $StackName --output json | ConvertFrom-Json
    $outputs = @{}
    foreach ($item in $document.Stacks[0].Outputs) {
        $outputs[$item.OutputKey] = $item.OutputValue
    }
    return $outputs
}

function Invoke-HostCommand {
    param([Parameter(Mandatory = $true)][string]$Command)
    $outputs = Get-StackOutputs
    # Windows PowerShell 5.1 strips embedded JSON quotes before invoking aws.exe.
    # SSM's shorthand form keeps this validated command as one argument.
    $parameters = "commands=$Command"
    $commandId = Invoke-Aws ssm send-command `
        --instance-ids $outputs.InstanceId `
        --document-name AWS-RunShellScript `
        --comment 'AI Quant Lab cloud control' `
        --parameters $parameters `
        --query 'Command.CommandId' `
        --output text
    $previousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $script:Aws ssm wait command-executed `
            --command-id $commandId `
            --instance-id $outputs.InstanceId `
            --profile $Profile `
            --region $Region 2>$null
        $waitExitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousErrorActionPreference
    }
    $invocation = Invoke-Aws ssm get-command-invocation --command-id $commandId --instance-id $outputs.InstanceId --output json | ConvertFrom-Json
    if ($invocation.StandardOutputContent) {
        Write-Output $invocation.StandardOutputContent.TrimEnd()
    }
    if ($invocation.StandardErrorContent) {
        [Console]::Error.WriteLine($invocation.StandardErrorContent.TrimEnd())
    }
    if ($invocation.Status -ne 'Success') {
        throw "Remote command ended with status $($invocation.Status)."
    }
    if ($waitExitCode -ne 0) {
        throw 'SSM waiter failed even though the remote command reports success.'
    }
}

function Require-Environment {
    if (-not $Environment) {
        throw '-Environment development|operational is required for this action.'
    }
}

function Require-ExactImageDigest {
    if ($ImageDigest -notmatch '^[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$') {
        throw '-ImageDigest must be an exact ECR URI@sha256 digest.'
    }
}

switch ($Action) {
    'preflight' {
        Invoke-Aws sts get-caller-identity --output json
        if ($Region -ne 'ap-east-2') {
            throw 'This deployment decision is fixed to ap-east-2.'
        }
    }
    'deploy-infrastructure' {
        if ($AlertEmail -notmatch '^[^@\s]+@[^@\s]+\.[^@\s]+$') {
            throw '-AlertEmail must be supplied for SNS and budget notifications.'
        }
        $template = Join-Path $PSScriptRoot '..\deploy\aws\template.yaml'
        Invoke-Aws cloudformation deploy `
            --template-file $template `
            --stack-name $StackName `
            --capabilities CAPABILITY_NAMED_IAM `
            --parameter-overrides "AlertEmail=$AlertEmail" `
            --no-fail-on-empty-changeset
        $budgetTemplate = Join-Path $PSScriptRoot '..\deploy\aws\budget-template.yaml'
        Invoke-AwsInRegion -TargetRegion 'us-east-1' cloudformation deploy `
            --template-file $budgetTemplate `
            --stack-name "$StackName-budget" `
            --parameter-overrides "AlertEmail=$AlertEmail" `
            --no-fail-on-empty-changeset
        Get-StackOutputs | ConvertTo-Json
    }
    'restore-data' {
        Require-ExactImageDigest
        if (-not $ApproveDataRestore) {
            throw '-ApproveDataRestore is required because this replaces the active Data EBS.'
        }
        if ($SnapshotId -notmatch '^snap-[0-9a-f]+$') {
            throw '-SnapshotId must be an exact EBS snapshot ID.'
        }
        $stack = Invoke-Aws cloudformation describe-stacks --stack-name $StackName --output json | ConvertFrom-Json
        $alertParameter = $stack.Stacks[0].Parameters | Where-Object ParameterKey -eq 'AlertEmail'
        if (-not $alertParameter.ParameterValue) {
            throw 'The existing Stack has no alert email parameter.'
        }
        $oldOutputs = Get-StackOutputs
$prepare = @'
set -euo pipefail
sudo install -d -m 0700 /var/lib/aiql-host
sudo install -m 0600 /dev/null /var/lib/aiql-host/RECOVERY_REQUIRES_RECONCILIATION
sudo systemctl stop aiql-watchdog.timer
sudo systemctl stop aiql-watchdog.service >/dev/null 2>&1 || true
sudo flock -x /var/lib/aiql-host/control.lock bash -c '
  set -euo pipefail
  docker stop -t 30 aiql-operational aiql-development >/dev/null 2>&1 || true
  if mountpoint -q /srv/aiql; then
    device=$(findmnt -n -o SOURCE /srv/aiql)
    uuid=$(blkid -s UUID -o value "$device")
    umount /srv/aiql
    sed -i "\|UUID=$uuid /srv/aiql |d" /etc/fstab
  fi
'
'@
        $prepareEncoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($prepare))
        Invoke-HostCommand "printf %s $prepareEncoded | base64 -d | bash" | Out-Null
        $template = Join-Path $PSScriptRoot '..\deploy\aws\template.yaml'
        Invoke-Aws cloudformation deploy `
            --template-file $template `
            --stack-name $StackName `
            --capabilities CAPABILITY_NAMED_IAM `
            --parameter-overrides "AlertEmail=$($alertParameter.ParameterValue)" "DataSnapshotId=$SnapshotId" `
            --no-fail-on-empty-changeset
        $newOutputs = Get-StackOutputs
        $deadline = (Get-Date).AddMinutes(5)
        do {
            $ping = Invoke-Aws ssm describe-instance-information `
                --filters "Key=InstanceIds,Values=$($newOutputs.InstanceId)" `
                --query 'InstanceInformationList[0].PingStatus' `
                --output text
            if ($ping -eq 'Online') { break }
            Start-Sleep -Seconds 10
        } while ((Get-Date) -lt $deadline)
        if ($ping -ne 'Online') {
            throw 'The host did not return to SSM after the Data EBS replacement.'
        }
        $serial = $newOutputs.DataVolumeId.Replace('-', '')
        $validate = @'
set -euo pipefail
serial="__SERIAL__"
image="__IMAGE__"
device=$(lsblk -dpno NAME,SERIAL | awk -v serial="$serial" '$2 == serial {print $1; exit}')
test -n "$device"
sudo blkid "$device" >/dev/null
uuid=$(sudo blkid -s UUID -o value "$device")
sudo install -d -m 0755 /srv/aiql
grep -q "UUID=$uuid " /etc/fstab || printf 'UUID=%s /srv/aiql xfs defaults,nofail 0 2\n' "$uuid" | sudo tee -a /etc/fstab >/dev/null
mountpoint -q /srv/aiql || sudo mount /srv/aiql
test -s /srv/aiql/operational/runtime/runtime.sqlite3
sudo docker pull "$image" >/dev/null
sudo docker run --rm --user 10001:10001 --security-opt no-new-privileges:true --cap-drop ALL \
  --mount type=bind,source=/srv/aiql/operational/runtime,target=/var/lib/aiql \
  --entrypoint quant-cloud-runtime "$image" check --environment operational --db /var/lib/aiql/runtime.sqlite3 >/dev/null
sudo docker stop -t 30 aiql-operational aiql-development >/dev/null 2>&1 || true
printf 'data_restored=yes transaction_authority=false reconciliation_required=yes\n'
'@
        $validate = $validate.Replace('__SERIAL__', $serial).Replace('__IMAGE__', $ImageDigest)
        $validateEncoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($validate))
        Invoke-HostCommand "printf %s $validateEncoded | base64 -d | bash"
        Invoke-Aws ec2 create-tags --resources $oldOutputs.DataVolumeId --tags 'Key=Lifecycle,Value=ReplacedBySnapshotRestore' | Out-Null
    }
    'complete-recovery' {
        if (-not $ApproveReconciliation) {
            throw '-ApproveReconciliation confirms Broker Status/Reconcile completed successfully.'
        }
        Invoke-HostCommand 'sudo /usr/local/bin/aiql-host complete-recovery'
    }
    'status' {
        Invoke-HostCommand 'sudo /usr/local/bin/aiql-host status'
    }
    'deploy' {
        Require-Environment
        Require-ExactImageDigest
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host deploy $Environment $ImageDigest"
    }
    'validate-shioaji' {
        Require-ExactImageDigest
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host validate-shioaji $ImageDigest"
    }
    'rollback' {
        Require-Environment
        if ($Environment -eq 'operational') {
            Require-ExactImageDigest
            Invoke-HostCommand "sudo /usr/local/bin/aiql-host rollback operational $ImageDigest"
        } else {
            Invoke-HostCommand 'sudo /usr/local/bin/aiql-host rollback development'
        }
    }
    'start' {
        Require-Environment
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host start $Environment"
    }
    'stop' {
        Require-Environment
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host stop $Environment"
    }
    'logs' {
        Require-Environment
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host logs $Environment $Lines"
    }
    'run-tool' {
        if ($Environment -and $Environment -ne 'development') {
            throw 'Remote Tool execution is development-only.'
        }
        if ($Tool -notin @('market', 'strategy', 'backtest', 'portfolio', 'risk', 'broker', 'report', 'memory', 'ops')) {
            throw '-Tool must name a registered deterministic Tool.'
        }
        if (-not $ToolArguments -or $ToolArguments.Count -gt 64) {
            throw '-ToolArguments must contain 1 to 64 arguments.'
        }
        $request = @{ schema_version = 1; tool = $Tool; arguments = @($ToolArguments) } | ConvertTo-Json -Compress
        $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($request)).TrimEnd('=').Replace('+', '-').Replace('/', '_')
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host run-tool $encoded"
    }
    'run-host-tool' {
        if ($Tool -notin @('broker', 'market')) {
            throw '-Tool must be broker or market for the host-native gateway.'
        }
        if (-not $ToolArguments -or $ToolArguments.Count -gt 64) {
            throw '-ToolArguments must contain 1 to 64 arguments.'
        }
        $request = @{ schema_version = 1; tool = $Tool; arguments = @($ToolArguments) } | ConvertTo-Json -Compress
        $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($request)).TrimEnd('=').Replace('+', '-').Replace('/', '_')
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host run-host-tool $encoded"
    }
    'submit-diagnostic-paper' {
        if ([string]::IsNullOrWhiteSpace($RequestPath)) {
            throw '-RequestPath is required.'
        }
        $resolved = Resolve-Path -LiteralPath $RequestPath -ErrorAction Stop
        $raw = [IO.File]::ReadAllBytes($resolved.Path)
        if ($raw.Length -eq 0 -or $raw.Length -gt 16384) {
            throw 'Diagnostic Paper request must contain 1 to 16384 bytes.'
        }
        $encoded = [Convert]::ToBase64String($raw).TrimEnd('=').Replace('+', '-').Replace('/', '_')
        Invoke-HostCommand "sudo /usr/local/bin/aiql-diagnostic-paper submit $encoded"
    }
    'observe-diagnostic-paper' {
        if ($CycleId -notmatch '^diagnostic-[0-9]{8}$') {
            throw '-CycleId must use diagnostic-YYYYMMDD.'
        }
        Invoke-HostCommand "sudo /usr/local/bin/aiql-diagnostic-paper observe $CycleId"
    }
    'diagnostic-paper-status' {
        if ($CycleId -notmatch '^diagnostic-[0-9]{8}$') {
            throw '-CycleId must use diagnostic-YYYYMMDD.'
        }
        Invoke-HostCommand "sudo /usr/local/bin/aiql-diagnostic-paper status $CycleId"
    }
    'sync-data' {
        $outputs = Get-StackOutputs
        $source = Join-Path $PSScriptRoot '..\workspace\data'
        Invoke-Aws s3 sync $source "s3://$($outputs.ArtifactBucketName)/development/data/" --delete --only-show-errors
        Invoke-HostCommand 'sudo /usr/local/bin/aiql-host sync-data'
    }
    'download' {
        if ([string]::IsNullOrWhiteSpace($RemotePath) -or $RemotePath.Contains('..') -or $RemotePath -notmatch '^[A-Za-z0-9._/-]+$') {
            throw '-RemotePath must be a safe path relative to workspace/exports.'
        }
        if ([string]::IsNullOrWhiteSpace($LocalPath)) {
            throw '-LocalPath is required.'
        }
        $outputs = Get-StackOutputs
        $objectKey = "$(New-Guid)/$(Split-Path -Leaf $RemotePath)"
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host upload-artifact $RemotePath $objectKey"
        Invoke-Aws s3 cp "s3://$($outputs.ArtifactBucketName)/transfers/$objectKey" $LocalPath --only-show-errors
        Invoke-Aws s3 rm "s3://$($outputs.ArtifactBucketName)/transfers/$objectKey" --only-show-errors | Out-Null
        Write-Output (Resolve-Path -LiteralPath $LocalPath)
    }
}
