---
decision_schema_version: 1
decision_id: automatic-safe-infrastructure-change-20260816
created_at: 2026-08-16T10:58:10+08:00
owner: AI Hedge Fund Manager
status: approved_for_implementation_pending_operational_release
impact_scan_status: completed
unresolved_items: 0
decision_type: automatic_infrastructure_change_control
decision_source: conversation_grill
exact_human_answers:
  trigger: A_main_push_automatic
  infrastructure_scope: B_general_cloudformation
  sensitive_boundary: A_manual_approval
  delete_or_replace_boundary: A_manual_approval
  current_main_alignment: A_deploy
authority_effect: automatic_safe_infrastructure_change_only
trigger: main_template_push
sensitive_changes: manual_approval_required
delete_or_replace: manual_approval_required
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Automatic Safe Infrastructure Change

- Status: ACCEPTED
- Decision date: 2026-08-16 Asia/Taipei
- Human choice: automatically deploy ordinary, non-destructive infrastructure changes from `main`.

## Problem

Repeated AWS browser login and a second approval click make ordinary infrastructure maintenance unnecessarily slow. The project needs a durable GitHub OIDC path that can deploy safe changes without long-lived AWS keys, while keeping authority, secrets, trading behavior, and destructive changes outside unattended execution.

## Decision

1. A push to `main` that changes `deploy/aws/template.yaml` uploads an encrypted, versioned copy from that exact commit and asks an AWS-owned preview Broker to create the property-level CloudFormation preview.
2. The classifier permits only supported ordinary AWS resource types, `Add` actions, and in-place `Modify` actions with complete property details. Unknown types fail closed.
3. `Remove`, replacement, IAM, KMS, Secrets Manager, SSM host-command resources, resource policies, security groups, EC2 runtime image／user-data／instance-role changes, and similar access properties require a separate human-approved privileged path. They are never sent to the automatic apply job.
4. The Preview Broker writes the digest, exact template SHA, classification and AWS timestamp to a protected encrypted AWS preview record that GitHub cannot create. Modified resources must be `IN_SYNC`. Immediately before execution, a separately deployed AWS-owned apply Broker loads that record and the exact S3 object version, verifies its SHA-256, collects every paginated change, recreates and reclassifies the change set, and requires the canonical change digest to match the AWS preview made no more than two hours earlier.
5. GitHub roles have only encrypted template upload plus invocation of their exact preview or apply Lambda. They have no CloudFormation execution, ordinary AWS service, `iam:PassRole`, Broker mutation, or control-stack update permission. Only the protected apply Broker role has the positive ordinary-service allowlist and rollback permissions, and those ordinary calls must come through CloudFormation.
6. Apply runs asynchronously under a deterministic operation identity. The Apply Broker atomically claims encrypted durable state before creating a change set, persists `cleanup_pending` before deleting the exact temporary template, and cannot execute until that deletion is durably complete. It resumes `accepted`／`ready_to_execute`／`execution_requested`／`execution_unknown` after retry and uses the same client token; a separate read-only Status Broker follows the same operation.
7. Terminal asynchronous failures go to an encrypted DLQ. A dedicated failure consumer first records exhausted retries in the same durable operation and then directly publishes to the exact existing project SNS alert topic. A CloudWatch queue alarm separately reports a stuck consumer backlog. Every terminal exhausted path is reported publicly as `async_retries_exhausted`, with its original condition retained as `prior_state`. A GitHub connection timeout or exhausted retry therefore cannot turn an executing update into an unidentified, silent, ambiguous, or falsely successful result.
8. A manual workflow dispatch is preview-only. Sensitive or destructive changes publish their preview and make the run fail visibly with `manual_approval_required`; approval and execution use the separately governed AWS management path.
9. GitHub uses OIDC temporary credentials. Long-lived AWS Access Keys remain forbidden.

## Failure and rollback

- No changes is a successful no-op.
- Unknown details, unsupported resources, drift, changed classification, stale preview, digest mismatch, delete, replacement, or sensitive access means no execution.
- CloudFormation stack update failure uses its normal automatic rollback; status is read back only through the exact apply Broker operation.
- Preview deletes its exact temporary template after inspection. Apply first persists `cleanup_pending`, deletes its exact temporary template, persists completion, and only then may execute; an interruption or cleanup failure is retried under the same operation identity before any execution. Exhausted retries are durably marked and alarmed, and can never be hidden behind a successful deployment result. Preview change sets are deleted; executed change sets, protected preview records and short-lived durable operation state remain in AWS history until the main Artifact Bucket lifecycle expires them.
- Immutable Broker code is built only by the deterministic repository builder and stored in a separate versioned, retained bucket with no lifecycle expiration. Bootstrap creates that bucket before active functions reference the exact package version.
- This channel grants no Strategy, Paper, Risk, Broker, Execution, or Live authority.
