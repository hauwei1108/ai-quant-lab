---
decision_schema_version: 1
decision_id: bounded-github-oidc-infrastructure-change-20260816
created_at: 2026-08-16T10:18:00+08:00
owner: AI Hedge Fund Manager
status: approved_for_implementation_pending_operational_release
impact_scan_status: completed
unresolved_items: 0
decision_type: bounded_infrastructure_change_control
decision_source: conversation_grill
exact_human_answer: A
authority_effect: association_change_control_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Bounded GitHub OIDC Infrastructure Change

- Status: ACCEPTED
- Decision date: 2026-08-16 Asia/Taipei
- Human choice: preview first; execute only after approval

## Problem

Local `aws login` uses temporary credentials and eventually requires another browser login. AI Quant Lab needs a durable, auditable AWS path that does not store a long-lived Access Key and does not grant unattended account administration.

## Decision

Create a separate CloudFormation control stack and a manual GitHub Actions workflow:

1. `infrastructure-plan` must first prove that the three allowed live SSM associations are all `IN_SYNC`. It may then upload the exact `main` template, preserve current parameters, and create or delete a preview change set without specifying or passing a service role. It cannot execute one or attach a role to the main stack.
2. The plan must contain only in-place `Modify` changes for `HostControlAssociation`, `ShioajiValidationAssociation`, or `AgentPaperHostAssociation`. Any other resource, action, or replacement fails closed.
3. The preview publishes a seven-day GitHub artifact containing property-level Before／After details and its SHA-256 for human review.
4. `infrastructure-release` is a separate GitHub Environment. Its job starts only after the preview job and human approval, proves those same three associations are still `IN_SYNC`, creates a fresh service-role change set from the same commit and current parameters, and requires its full property-level change digest to equal the approved preview before execution.
5. CloudFormation assumes a service role that can only describe, list, and update the three existing SSM association IDs. It cannot create or delete an association, send SSM commands, or call EC2, IAM, S3, Secrets Manager, Broker, Risk, Paper, or Live operations.
6. GitHub uses OIDC temporary credentials. Long-lived AWS Access Keys remain forbidden.

The first control-stack creation and GitHub Environment configuration are a one-time bootstrap using the currently approved AWS management session. The association-only service role is retained because AWS does not allow removing an attached CloudFormation service role from an existing stack.

## Failure and rollback

- Preview failure, unexpected resources, replacement, drift, missing variables, stale approval, or identity mismatch means no execution.
- Preview-only and failed runs delete their bounded change set and temporary S3 template when possible.
- Disable future use by removing the GitHub Environment variables or OIDC trust from the plan/apply roles. Preserve the association-only CloudFormation service role after it has been attached to the main stack.
- This channel grants no Strategy, Paper, Risk, Broker, Execution, or Live authority.
