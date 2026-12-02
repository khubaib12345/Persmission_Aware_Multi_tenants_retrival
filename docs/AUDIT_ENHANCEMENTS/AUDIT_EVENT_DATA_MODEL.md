# Audit Event Data Model

## audit_events (existing + enhancements)
- Existing fields: tenant_id, actor_user_id, request_id, correlation_id, action, resource_type, resource_id, decision, policy_version, reason, origin, ip_address, user_agent, metadata_json, created_at.
- Added historical snapshot fields:
  - actor_display_name, actor_email, actor_status, actor_department
  - actor_roles (JSONB array), actor_groups (JSONB array), actor_membership_status
  - resource_title, resource_classification, resource_version, resource_chunk_ids (JSONB array)
- Legacy rows have NULL snapshots; UI/API label them unavailable historically.

## Supporting tables reused
- users, tenant_memberships, roles, user_roles, groups, group_memberships
- documents, document_access_policies, document_versions
- authorization_decisions, retrieval_events

## Historical handling
- Snapshots are captured when an event is recorded.
- Historical audit records are not rewritten.
- Current profile may be shown separately and is clearly labeled as current.
