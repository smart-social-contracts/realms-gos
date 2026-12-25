# The GGG operations in Realms GOS

GGG 0.3.1 (the `ggg` submodule) defines the operations, the methods of [`ggg.did`](../../ggg/ggg.did), and their
power-of-attorney tiers and groups in [`delegation.json`](../../ggg/delegation.json). It leaves the permissions to
each GOS. This page gives the permission each operation needs in Realms GOS and its flags.

`tests/ggg/test_spec.py` holds this page, `ggg.did`, `delegation.json` and the registry to one another, both ways:

- every method of `ggg.did` has a row here and is registered;
- `read` is a `query` method;
- `governed` replies `Governed`;
- `delegable` is the `direct` tier and `confirm` is the `confirm` tier;
- `signing` is an update in the `sign` group.

The operations Realms GOS adds are in [spec.md](spec.md#5-operations-realms-gos-adds).

The Permission column takes one of four forms:

- **— (public)**: anyone may call the operation, signed in or not, as themselves. No power of attorney covers a
  public operation, so a delegate calls it in their own name.
- **— (public); `perm` for more**: anyone may call it, and a holder of that permission reads more.
- **—** alone: the operation decides who may call it, as its note says.
- **`perm`**: the permission the caller needs.

Flags:

- `read`: a query.
- `delegable`: runs at once under a grant.
- `confirm`: asks the grantor each time.
- `governed`: may file a proposal instead of acting.
- `signing`: an act of office that no agent or delegate may sign.

### Domain 1: Identity and membership

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `user_get` | `user.view` | read, delegable |  |
| `user_list` | `user.view` | read, delegable |  |
| `invite_list` | `invite.manage` | read, delegable |  |
| `delegation_list` | `self.data_view` | read, delegable |  |
| `attribute_list` | `self.data_view` | read, delegable |  |
| `attribute_pending_list` | `attribute.review` | read, confirm |  |
| `delegable_operations` | `self.data_view` | read, delegable |  |
| `delegation_groups` | `self.data_view` | read, delegable |  |
| `delegation_activity` | `self.data_view` | read, delegable | The grant's delegate reads it with `self.join` alone. |
| `action_get` | `self.join` | read, delegable |  |
| `action_list` | `self.join` | read, delegable |  |
| `read_for` | `self.join` | read |  |
| `me` | `self.data_view` | read, delegable |  |
| `realm_join` | `self.join` | confirm |  |
| `profile_update` | `self.update_public_profile` | delegable |  |
| `private_data_update` | `self.update_private_data` | confirm |  |
| `user_add` | `user.add` | delegable, governed |  |
| `user_import` | `user.add` | delegable, governed |  |
| `user_edit` | `user.edit` | delegable |  |
| `user_set_status` | `user.update_status` | delegable, governed |  |
| `user_remove` | `user.delete` | delegable, governed |  |
| `identity_submit` | `identity.submit` | confirm |  |
| `identity_review` | `identity.review` | confirm, signing |  |
| `attribute_submit` | `attribute.submit` | confirm |  |
| `dependant_register` | `attribute.submit` | confirm | a guardian registers a person with no account of their own |
| `attribute_review` | `attribute.review` | confirm, signing |  |
| `invite_create` | `invite.manage` | delegable | an invite to a seat also takes `org.appoint` and the seat's department's decision: where that department votes, the call is refused and a proposal in it carries the invite, with its code |
| `invite_revoke` | `invite.manage` | delegable |  |
| `profile_create` | `permission.grant` | delegable, governed |  |
| `profile_edit` | `permission.grant` | delegable, governed |  |
| `role_assign` | `role.assign` | delegable, governed |  |
| `role_revoke` | `role.revoke` | delegable, governed |  |
| `delegation_grant` | `self.delegate` | confirm |  |
| `delegation_accept` | `self.delegate` | confirm |  |
| `delegation_revoke` | `self.delegate` | delegable |  |
| `delegation_request` | `self.join` |  |  |
| `delegation_request_decide` | `self.delegate` | delegable |  |
| `delegation_revoke_all` | `self.delegate` |  |  |
| `action_approve` | `self.confirm` |  |  |
| `action_decline` | `self.confirm` |  |  |
| `action_withdraw` | `self.join` |  |  |
| `action_collect` | `self.join` |  |  |
| `call_for` | `self.join` |  |  |

### Domain 2: Departments and organizations

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `department_get` | `realm.data_view` | read, delegable |  |
| `department_list` | `realm.data_view` | read, delegable |  |
| `department_chart` | `realm.data_view` | read, delegable |  |
| `organization_get` | `realm.data_view` | read, delegable |  |
| `organization_list` | `realm.data_view` | read, delegable |  |
| `department_create` | `org.create` | delegable, governed |  |
| `department_edit` | `org.set_policy` | delegable, governed |  |
| `department_delete` | `org.set_policy` | delegable, governed |  |
| `department_set_policy` | `org.set_policy` | delegable, governed |  |
| `position_create` | `org.manage_members` | delegable, governed |  |
| `position_edit` | `org.manage_members` | delegable, governed |  |
| `position_close` | `org.manage_members` | delegable, governed |  |
| `appoint` | `org.appoint` | delegable, governed |  |
| `appoint_acting` | `org.appoint` | delegable, governed |  |
| `appointment_end` | `org.appoint` | delegable, governed |  |
| `department_expel` | `org.expel` | delegable, governed |  |
| `authority_grant` | `org.grant_authority` | delegable, governed |  |
| `authority_revoke` | `org.revoke_authority` | delegable, governed |  |
| `organization_register` | `organization.add` | delegable |  |
| `organization_edit` | `organization.edit` | delegable |  |
| `representative_add` | `organization.edit` | confirm |  |
| `representative_remove` | `organization.edit` | delegable |  |
| `organization_set_status` | `organization.delete` | delegable, governed |  |

### Domain 3: Governance

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `proposal_get` | — (public); `realm.data_view` for more | read, delegable |  |
| `proposal_linked_from` | — (public); `realm.data_view` for more | read, delegable |  |
| `proposal_list` | — (public); `realm.data_view` for more | read, delegable |  |
| `proposal_create` | `proposal.create` | delegable |  |
| `proposal_vote` | `proposal.vote` | delegable |  |
| `proposal_withdraw` | `proposal.create` | delegable |  |
| `proposal_set_tags` | `proposal.create` | delegable |  |
| `proposal_open` | `proposal.manage` | delegable |  |
| `proposal_finalize` | `proposal.manage` | delegable |  |
| `proposal_execute` | `proposal.manage` | delegable |  |
| `proposal_stop` | `proposal.manage` | delegable, governed |  |
| `mandate_create` | `mandate.create` | delegable, governed |  |
| `mandate_revoke` | `mandate.create` | delegable, governed |  |
| `mandate_assign_executor` | `mandate.assign_executor` | delegable, governed |  |
| `contract_create` | `contract.create_under_mandate` | confirm |  |
| `contract_terminate` | `contract.terminate` | confirm, signing |  |
| `contract_amend` | `contract.amend` | confirm, governed |  |
| `contract_get` | `realm.data_view` | read, delegable |  |
| `governance_update` | `governance.update` | delegable, governed |  |

### Domain 4: Finance

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `treasury_view` | `treasury.view` | read, delegable |  |
| `ledger_view` | `treasury.view` | read, delegable |  |
| `report_view` | `treasury.view` | read, delegable |  |
| `loan_list` | `treasury.view` | read, delegable |  |
| `treasury_configure` | `treasury.manage` | delegable, governed |  |
| `token_register` | `treasury.manage` | delegable, governed |  |
| `nft_token_register` | `treasury.manage` | delegable, governed |  |
| `transfer_create` | `transfer.create` | delegable, governed |  |
| `transfer_revert` | `transfer.delete` | delegable, governed |  |
| `transfer_pay` | `transfer.create` | delegable |  |
| `transfer_list` | `treasury.view` | read, delegable |  |
| `invoice_create` | `treasury.manage` | delegable |  |
| `invoice_check` | `self.invoice_refresh` | delegable |  |
| `my_invoices` | `self.data_view` | read, delegable |  |
| `invoice_refresh` | `invoice.refresh` | delegable |  |
| `invoice_item_add` | `treasury.manage` | delegable |  |
| `fund_create` | `org.manage_budget` | delegable, governed |  |
| `period_open` | `org.manage_budget` | delegable, governed |  |
| `period_close` | `org.manage_budget` | delegable, governed |  |
| `budget_draft` | `org.manage_budget` | delegable, governed |  |
| `budget_propose` | `org.manage_budget` | delegable, governed |  |
| `budget_extend` | `org.manage_budget` | delegable |  |
| `budget_amend` | `org.manage_budget` | delegable, governed |  |
| `budget_stage` | `org.manage_budget` | delegable, governed |  |
| `budget_list` | `treasury.view` | read, delegable |  |
| `allocation_rule_draft` | `org.manage_budget` | delegable, governed |  |
| `allocation_rule_propose` | `org.manage_budget` | delegable, governed |  |
| `payroll_run` | `org.manage_budget` | delegable, governed |  |
| `loan_create` | `org.manage_budget` | delegable, governed |  |
| `loan_repay` | `org.manage_budget` | delegable |  |
| `report_issue` | `treasury.manage` | confirm, signing |  |
| `tax_policy_draft` | `tax.manage` | delegable, governed |  |
| `tax_policy_propose` | `tax.manage` | delegable, governed |  |
| `tax_assess` | `tax.assess` | delegable |  |
| `tax_declare` | `tax.declare` | delegable |  |
| `payment_account_add` | `self.data_manage` | confirm |  |
| `payment_account_remove` | `self.data_manage` | confirm |  |
| `token_force_transfer` | `token.force_transfer` | confirm, governed, signing |  |
| `token_freeze` | `token.freeze` | confirm, governed, signing |  |

### Domain 5: Assets

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `land_list` | `realm.data_view` | read, delegable |  |
| `land_map` | `realm.data_view` | read, delegable |  |
| `credential_verify` | — (public) | read |  |
| `land_register` | `nft.mint` | delegable, governed |  |
| `land_zone_set` | `realm.configure` | delegable, governed |  |
| `land_transfer` | `nft.force_transfer` | confirm, governed, signing |  |
| `land_mint_nft` | `nft.mint` | delegable |  |
| `land_assess` | `land.assess` | confirm, signing |  |
| `land_freeze` | `nft.freeze` | confirm, signing |  |
| `land_unfreeze` | `nft.freeze` | confirm, signing |  |
| `zone_define` | `realm.configure` | delegable, governed |  |
| `zone_set` | `self.data_manage` | delegable |  |
| `zone_clear` | `self.data_manage` | delegable |  |
| `credential_issue` | `credential.sign` | confirm, signing |  |
| `credential_revoke` | `credential.sign` | confirm, signing |  |

### Domain 6: Entitlements

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `entitlement_list` | — (public) | read | a kind whose procedure keeps the filer private is listed only to the filer's side and staff |
| `entitlement_verify` | — (public) | read |  |
| `procedure_list` | `realm.data_view` | read, delegable |  |
| `request_get` | `self.data_view` | read, delegable |  |
| `request_list` | `request.decide` | read, delegable |  |
| `filing_messages` | — (public) | read, delegable | the filer's side, or staff of the department the filing is with |
| `entitlement_apply` | `license.apply` | delegable |  |
| `entitlement_accept` | `license.apply` | delegable |  |
| `entitlement_renew` | `license.apply` | delegable |  |
| `entitlement_decide` | `license.issue` | confirm, signing |  |
| `entitlement_suspend` | `license.revoke` | confirm, signing |  |
| `entitlement_revoke` | `license.revoke` | confirm, signing |  |
| `procedure_define` | `procedure.define` | delegable, governed |  |
| `request_file` | `request.file` | delegable |  |
| `request_set_due` | `request.decide` | delegable |  |
| `request_decide` | `request.decide` | delegable |  |
| `filing_route` | — (public) | delegable | the holder of `filing.route`, or staff of the department the filing is with |
| `filing_assign` | — (public) | delegable | staff of the department the filing is with; its head assigns to another |
| `filing_message` | — (public) | delegable | the filer's side, or staff of the department the filing is with |

### Domain 7: Justice

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `dispute_get` | `dispute.view` | read, delegable |  |
| `dispute_list_all` | `dispute.view_all` | read, delegable |  |
| `resolution_query` | `resolution.query` | read, delegable |  |
| `dispute_file` | `dispute.create` | delegable |  |
| `dispute_withdraw` | `dispute.create` | delegable |  |
| `dispute_accept` | `dispute.accept` | confirm, signing |  |
| `dispute_reject` | `dispute.reject` | confirm, signing |  |
| `case_assign` | `dispute.assign` | delegable |  |
| `evidence_submit` | `dispute.create` | delegable |  |
| `evidence_evaluate` | `evidence.evaluate` | confirm, signing |  |
| `verdict_draft` | `resolution.draft` | delegable |  |
| `verdict_issue` | `resolution.issue` | confirm, signing |  |
| `verdict_finalize` | `resolution.finalize` | confirm, signing |  |
| `verdict_link_contract` | `resolution.link_contract` | confirm, signing |  |
| `verdict_modify_terms` | `resolution.modify_terms` | confirm, signing |  |
| `appeal_file` | `dispute.create` | delegable |  |
| `appeal_decide` | `appeal.allow` | confirm, signing |  |
| `penalty_execute` | `fine.apply` | confirm, signing |  |
| `enforcement_record` | `enforcement.record` | delegable |  |
| `enforcement_escalate` | `enforcement.escalate` | delegable |  |
| `enforcement_notify` | `notification.send` | delegable |  |
| `court_create` | `org.create` | delegable, governed |  |
| `judge_appoint` | `org.appoint` | delegable, governed |  |
| `judge_revoke` | `org.appoint` | delegable, governed |  |

### Domain 8: Procurement

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `tender_list` | `realm.data_view` | read, delegable |  |
| `tender_get` | `realm.data_view` | read, delegable |  |
| `tender_create` | `tender.manage` | delegable, governed |  |
| `tender_open` | `tender.manage` | delegable, governed |  |
| `tender_close` | `tender.manage` | delegable, governed |  |
| `tender_cancel` | `tender.manage` | delegable, governed |  |
| `bid_submit` | `bid.submit` | delegable |  |
| `bid_withdraw` | `bid.submit` | delegable |  |
| `bids_reveal` | `tender.manage` | delegable, governed |  |
| `bid_score` | `bid.evaluate` | confirm, signing |  |
| `tender_award` | `tender.manage` | confirm, governed, signing |  |
| `tender_lot_void` | `tender.manage` | delegable, governed |  |
| `tender_notice` | `tender.manage` | delegable |  |

### Domain 9: Quarters and federation

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `quarter_directory` | — (public) | read |  |
| `join_targets` | — (public) | read |  |
| `quarter_sync` | `quarter.sync` |  |  |
| `quarter_report` | `quarter.sync` |  |  |
| `quarter_sweep` | `treasury.manage` | delegable |  |
| `quarter_sweep_report` | `quarter.sync` |  |  |
| `sweep_resolve` | `treasury.manage` | delegable, governed |  |
| `sweep_list` | `treasury.view` | read, delegable |  |
| `quarter_register` | `quarter.register` | delegable, governed |  |
| `quarter_deregister` | `quarter.deregister` | delegable, governed |  |
| `quarter_configure` | `quarter.configure` | delegable, governed |  |
| `quarter_secede` | `quarter.secede` | delegable, governed |  |
| `quarter_join_federation` | `quarter.join_federation` | delegable, governed |  |
| `self_change_quarter` | `self.change_quarter` | confirm |  |
| `federal_vote_propose` | `federal_vote.propose` | confirm | `voters` other than `Quarters` answers `Unavailable` (member realms are not implemented yet) |
| `federal_vote_cancel` | `federal_vote.manage` | delegable, governed |  |
| `federal_vote_finalize` | — (public) |  |  |
| `federal_vote_list` | `realm.data_view` | read, delegable |  |
| `federation_message` | `quarter.sync` |  |  |
| `follower_list` | `realm.data_view` | read, delegable |  |
| `sync_source_add` | `sync_source.manage` | delegable, governed |  |
| `sync_source_remove` | `sync_source.manage` | delegable, governed |  |
| `follower_accept` | `follower.manage` | delegable, governed |  |
| `follower_remove` | `follower.manage` | delegable, governed |  |
| `follower_report` | `link.sync` |  |  |
| `link_notify` | `link.sync` |  |  |
| `membership_add` | `sync_source.manage` | delegable, governed | not implemented yet: answers `Unavailable` |
| `membership_remove` | `sync_source.manage` | delegable, governed | not implemented yet: answers `Unavailable` |
| `member_realm_accept` | `follower.manage` | delegable, governed | not implemented yet: answers `Unavailable` |
| `member_realm_remove` | `follower.manage` | delegable, governed | not implemented yet: answers `Unavailable` |
| `member_realm_report` | `link.sync` |  | not implemented yet: answers `Unavailable` |
| `member_realm_list` | `realm.data_view` | read, delegable | member realms are not implemented yet: always an empty page |

### Domain 10: Codex, notifications and audit

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `codex_status` | — (public); `realm.data_view` for more | read, delegable |  |
| `legislation_releases` | — (public) | read |  |
| `legislation_chapter` | — (public) | read |  |
| `notification_list` | `self.data_view` | read, delegable |  |
| `events` | `realm.monitor` | read, delegable |  |
| `external_list` | `realm.data_view` | read, delegable |  |
| `dispatch_list` | `dispatch.confirm` | read, delegable |  |
| `task_list` | `realm.monitor` | read, delegable |  |
| `codex_install` | `codex.install` | delegable, governed |  |
| `codex_uninstall` | `codex.uninstall` | delegable, governed |  |
| `codex_revert` | `codex.revert` | delegable, governed |  |
| `codex_activate` | `codex.install` | delegable, governed |  |
| `legislation_release_publish` | `legislation.publish` | delegable, governed |  |
| `notification_read` | `self.data_manage` | delegable |  |
| `notification_send` | `notification.send` | delegable |  |
| `external_add` | `external.manage` | delegable, governed |  |
| `external_report` | `external.report` | delegable |  |
| `dispatch_confirm` | `dispatch.confirm` | delegable |  |
| `task_schedule` | `task.schedule` | delegable |  |
| `task_reschedule` | `task.schedule` | delegable |  |
| `task_cancel` | `task.schedule` | delegable |  |

### Domain 11: Realm setup

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `realm_info` | — (public) | read |  |
| `realm_monitor` | `realm.monitor` | read, delegable |  |
| `setup_state` | `realm.configure` | delegable |  |
| `setup_step` | `realm.configure` | delegable |  |
| `setup_launch` | `realm.configure` |  |  |
| `host_install` | `realm.host` |  |  |
| `host_infrastructure` | `realm.host` |  |  |
| `realm_configure` | `realm.configure` | delegable, governed |  |
| `realm_configure_branding` | `realm.configure.branding` | delegable, governed |  |
| `realm_configure_tokens` | `realm.configure.tokens` | delegable, governed |  |
| `realm_configure_trust_policy` | `realm.configure.trust_policy` | delegable, governed |  |
| `realm_register` | `realm.register` | delegable, governed |  |
| `realm_upgrade` | `realm.upgrade` | delegable, governed |  |

### Domain 12: Private content

| Operation | Permission | Flags | Note |
|---|---|---|---|
| `crypto_envelope` | `self.data_manage` | read, delegable | The envelope's holder reads it with `self.join` alone. |
| `crypto_scopes` | `self.data_manage` | read, delegable |  |
| `crypto_access` | `self.data_manage` | read, delegable | at a document's key scope (`dept:<department>:doc:<id>`) it takes `document.manage`, as the document's own operations do |
| `document_list` | `document.manage` | read, delegable |  |
| `document_get` | — (public); `self.data_view` for more | read, delegable |  |
| `crypto_public_key` | `self.data_manage` | delegable |  |
| `crypto_derive_key` | `self.data_manage` | confirm | at most 30 a day for each member and 1,000 a day for all of them together; once they had 500 of them, a member who had 3 that day waits until the next (the reply says so, "try again tomorrow"), and none while the realm holds less than 1 T cycles: each is a vetKD derivation the realm pays for |
| `crypto_grant` | `self.data_manage` | confirm | at a document's key scope (`dept:<department>:doc:<id>`) it takes `document.manage`, as the document's own operations do |
| `crypto_revoke` | `self.data_manage` | confirm | at a document's key scope (`dept:<department>:doc:<id>`) it takes `document.manage`, as the document's own operations do |
| `document_store` | `document.manage` | delegable |  |
| `document_share` | `document.manage` | confirm |  |
| `document_publish` | `document.manage` | confirm |  |
| `document_revoke` | `document.manage` | confirm |  |
| `document_delete` | `document.manage` | confirm |  |
