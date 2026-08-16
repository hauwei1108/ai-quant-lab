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

1. A push to `main` that changes `deploy/aws/template.yaml` automatically creates a property-level CloudFormation preview from that exact commit.
2. The classifier permits only supported ordinary AWS resource types, `Add` actions, and in-place `Modify` actions with complete property details. Unknown types fail closed.
3. `Remove`, replacement, IAM, KMS, Secrets Manager, SSM host-command resources, resource policies, security groups, EC2 runtime image／user-data／instance-role changes, and similar access properties require a separate human-approved privileged path. They are never sent to the automatic apply job.
4. Modified resources must be `IN_SYNC`. Immediately before execution, the apply job recreates the change set from the same commit, reclassifies it, and requires the canonical change digest and modified-resource list to match the preview.
5. The automatic apply role uses a positive ordinary-service allowlist and explicit denies for IAM, KMS, Secrets Manager, SSM, and non-IAM resource-policy mutation. It has no `iam:PassRole`, cannot attach a CloudFormation service role, and cannot update its own control stack.
6. A manual workflow dispatch is preview-only. Sensitive or destructive changes publish their preview and make the run fail visibly with `manual_approval_required`; approval and execution use the separately governed AWS management path.
7. GitHub uses OIDC temporary credentials. Long-lived AWS Access Keys remain forbidden.

## Failure and rollback

- No changes is a successful no-op.
- Unknown details, unsupported resources, drift, changed classification, stale preview, digest mismatch, delete, replacement, or sensitive access means no execution.
- CloudFormation stack update failure uses its normal automatic rollback and the workflow reports recent stack events.
- Temporary S3 templates and change sets are cleaned after every run when possible.
- This channel grants no Strategy, Paper, Risk, Broker, Execution, or Live authority.
