[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('preflight', 'deploy-infrastructure', 'status', 'deploy', 'rollback', 'start', 'stop', 'logs', 'run-tool', 'sync-data', 'download')]
    [string]$Action = 'status',

    [ValidateSet('development', 'operational')]
    [string]$Environment,

    [string]$ImageDigest,
    [string]$AlertEmail,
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
    Invoke-Aws ssm wait command-executed --command-id $commandId --instance-id $outputs.InstanceId | Out-Null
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
}

function Require-Environment {
    if (-not $Environment) {
        throw '-Environment development|operational is required for this action.'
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
    'status' {
        Invoke-HostCommand 'sudo /usr/local/bin/aiql-host status'
    }
    'deploy' {
        Require-Environment
        if ($ImageDigest -notmatch '^[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$') {
            throw '-ImageDigest must be an exact ECR URI@sha256 digest.'
        }
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host deploy $Environment $ImageDigest"
    }
    'rollback' {
        Require-Environment
        Invoke-HostCommand "sudo /usr/local/bin/aiql-host rollback $Environment"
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
