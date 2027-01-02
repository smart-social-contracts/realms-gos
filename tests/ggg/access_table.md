# Who may do what in a realm

Every operation of the realm, and what it answers each kind of caller. `tests/ggg/test_access_table.py` makes every
call and checks every cell.

- **allowed**: the call runs. **vote**: it is filed as a proposal, for the department whose policy decides it.
  **refused**: refused for lack of permission, and nothing stored changes. **unavailable**: not in this release.
  **invalid**: the call fails for another reason (a wrong argument, a record the caller has none of, a realm launched).
- **(open)**: what the realm answers in this release where the rule for that caller is not settled. A profile, a
  direct grant and the controller make a governed call directly where its department decides 1 of 1; GGG has that
  department's seats decide. This is a known gap of this release.
- **(not yet)**: what the rule says where the realm still allows the call in this release.
- A governed call is decided by its department's policy, which the codex or the founder sets: a vote where the policy
  asks one. Where the department decides 1 of 1, one of its own seats decides, or a seat of a department above it
  that also decides 1 of 1, the root included, or of a department it granted the authority to use the permission.
  Anyone else holding the permission through a seat files the call as a proposal of the department.
- The columns: the **officer** holds the operation's permission through a seat in the department the call belongs to;
  the **other officer** the same through a seat in another department; the **root officer** through a seat in the
  root department. The **delegate** acts for the officer under a grant of a group the operation is not in. Where an
  operation checks more than its permission, its notes say what, and whom the column stands for. A `[root votes]` row
  makes its operation's call with the root deciding by a vote of all members.

| operation | anonymous | stranger | member | banned member | officer | other officer | root officer | founder in setup | delegate, other group | controller | notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| user_get | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `user.view` |
| user_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `user.view` |
| home_conflicts | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `user.view`; on the capital |
| invite_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `invite.manage` |
| delegation_list | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view` |
| attribute_list | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view` |
| attribute_pending_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `attribute.review` |
| delegable_operations | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view` |
| delegation_groups | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view` |
| delegation_activity | refused | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view`; only the grant's parties, the grant's delegate with `self.join` alone |
| action_get | refused | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.join` |
| action_list | refused | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.join` |
| read_for | refused | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.join` |
| me | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view` |
| realm_join | refused | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.join` |
| profile_update | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | invalid | `self.update_public_profile`; the caller's own record; a controller has none |
| private_data_update | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | invalid | `self.update_private_data`; the caller's own record; a controller has none |
| user_add | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `user.add`; governed: codex or founder decides (a vote where the policy asks one) |
| user_add [root votes] | refused | refused | refused | refused | allowed | vote | vote | allowed (open) | refused | allowed (open) | `user.add`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members, the department 1 of 1 |
| user_import | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `user.add`; governed: codex or founder decides (a vote where the policy asks one) |
| user_edit | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `user.edit` |
| user_set_status | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `user.update_status`; governed: codex or founder decides (a vote where the policy asks one) |
| member_standing | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `user.view`; a membership's status and the reason it was set for |
| user_remove | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `user.delete`; governed: codex or founder decides (a vote where the policy asks one) |
| identity_submit | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `identity.submit` |
| identity_review | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `identity.review` |
| attribute_submit | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `attribute.submit` |
| dependant_register | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `attribute.submit` |
| attribute_review | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `attribute.review` |
| invite_create | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `invite.manage` |
| invite_revoke | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `invite.manage` |
| profile_create | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `permission.grant`; governed: codex or founder decides (a vote where the policy asks one) |
| profile_edit | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `permission.grant`; governed: codex or founder decides (a vote where the policy asks one) |
| profile_get | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `user.view` |
| role_assign | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `role.assign`; governed: codex or founder decides (a vote where the policy asks one) |
| role_revoke | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `role.revoke`; governed: codex or founder decides (a vote where the policy asks one) |
| delegation_grant | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.delegate` |
| delegation_accept | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.delegate` |
| delegation_revoke | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.delegate` |
| delegation_request | refused | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.join` |
| delegation_request_decide | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.delegate` |
| delegation_revoke_all | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.delegate` |
| action_approve | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.confirm` |
| action_decline | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.confirm` |
| action_withdraw | refused | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.join` |
| action_collect | refused | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.join` |
| call_for | refused | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.join` |
| department_get | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| department_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| department_chart | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| organization_get | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| organization_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| department_create | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.create`; governed: codex or founder decides (a vote where the policy asks one) |
| department_edit | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `org.set_policy`; governed: codex or founder decides (a vote where the policy asks one) |
| department_delete | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `org.set_policy`; governed: codex or founder decides (a vote where the policy asks one) |
| department_set_policy | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `org.set_policy`; governed: codex or founder decides (a vote where the policy asks one) |
| position_create | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_members`; governed: codex or founder decides (a vote where the policy asks one) |
| position_edit | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_members`; governed: codex or founder decides (a vote where the policy asks one) |
| position_close | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_members`; governed: codex or founder decides (a vote where the policy asks one) |
| appoint | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.appoint`; governed: codex or founder decides (a vote where the policy asks one) |
| appoint [root votes] | refused | refused | refused | refused | allowed | vote | vote | allowed (open) | refused | allowed (open) | `org.appoint`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members, the department 1 of 1 |
| appoint_acting | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.appoint`; governed: codex or founder decides (a vote where the policy asks one) |
| appointment_end | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.appoint`; governed: codex or founder decides (a vote where the policy asks one) |
| department_expel | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.expel`; governed: codex or founder decides (a vote where the policy asks one) |
| authority_grant | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.grant_authority`; governed: codex or founder decides (a vote where the policy asks one) |
| authority_revoke | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.revoke_authority`; governed: codex or founder decides (a vote where the policy asks one) |
| organization_register | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `organization.add` |
| organization_edit | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `organization.edit`; only the organization's admins; the officer column is its admin |
| representative_add | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `organization.edit`; only the organization's admins; the officer column is its admin |
| representative_remove | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `organization.edit`; only the organization's admins; the officer column is its admin |
| organization_set_status | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `organization.delete`; governed: codex or founder decides (a vote where the policy asks one) |
| proposal_get | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| proposal_linked_from | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| proposal_list | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| proposal_create | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `proposal.create` |
| proposal_vote | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | refused | `proposal.vote`; only the electorate: the active members, or a department's seats on its own proposals |
| proposal_withdraw | refused | refused | allowed | refused | refused | refused | refused | refused | refused | refused | `proposal.create`; only the proposer; the member column is the proposer |
| proposal_set_tags | refused | refused | allowed | refused | refused | refused | refused | refused | refused | refused | `proposal.create`; only the proposer; the member column is the proposer |
| proposal_open | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `proposal.manage` |
| proposal_finalize | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `proposal.manage` |
| proposal_execute | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `proposal.manage` |
| proposal_stop | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `proposal.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| mandate_create | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `mandate.create`; governed: codex or founder decides (a vote where the policy asks one) |
| mandate_revoke | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `mandate.create`; governed: codex or founder decides (a vote where the policy asks one) |
| mandate_assign_executor | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `mandate.assign_executor`; governed: codex or founder decides (a vote where the policy asks one) |
| contract_create | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `contract.create_under_mandate`; under a mandate, only its executor department's staff |
| contract_terminate | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `contract.terminate` |
| contract_amend | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `contract.amend`; governed: codex or founder decides (a vote where the policy asks one) |
| contract_get | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| governance_update | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `governance.update`; governed: codex or founder decides (a vote where the policy asks one) |
| treasury_view | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.view` |
| ledger_view | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.view` |
| report_view | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.view` |
| loan_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.view` |
| treasury_configure | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| token_register | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| token_set_active | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| nft_token_register | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| transfer_create | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `transfer.create`; governed: codex or founder decides (a vote where the policy asks one) |
| transfer_create [root votes] | refused | refused | refused | refused | allowed | vote | vote | allowed (open) | refused | allowed (open) | `transfer.create`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members, the department 1 of 1 |
| transfer_revert | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `transfer.delete`; governed: codex or founder decides (a vote where the policy asks one) |
| transfer_pay | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `transfer.create` |
| transfer_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.view` |
| invoice_create | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.manage` |
| invoice_due_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.view` |
| invoice_surcharge | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.manage`; once per overdue invoice, as an invoice of its own |
| invoice_check | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.invoice_refresh` |
| my_invoices | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view` |
| invoice_refresh | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `invoice.refresh` |
| invoice_item_add | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.manage` |
| fund_create | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| period_open | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| period_close | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| budget_draft | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| budget_draft [root votes] | refused | refused | refused | refused | allowed | vote | vote | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members, the department 1 of 1 |
| budget_propose | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| budget_extend | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `org.manage_budget` |
| budget_amend | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| budget_stage | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| budget_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.view` |
| allocation_rule_draft | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| allocation_rule_propose | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| payroll_run | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| loan_create | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one) |
| loan_repay | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `org.manage_budget` |
| report_issue | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.manage` |
| tax_policy_draft | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `tax.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| tax_policy_propose | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `tax.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| tax_assess | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `tax.assess` |
| tax_declare | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `tax.declare` |
| payment_account_add | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage` |
| payment_account_remove | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage` |
| token_force_transfer | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `token.force_transfer`; governed: codex or founder decides (a vote where the policy asks one) |
| token_freeze | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `token.freeze`; governed: codex or founder decides (a vote where the policy asks one) |
| land_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| land_map | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| credential_verify | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| land_register | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `nft.mint`; governed: codex or founder decides (a vote where the policy asks one) |
| land_zone_set | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one) |
| land_transfer | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `nft.force_transfer`; governed: codex or founder decides (a vote where the policy asks one) |
| land_mint_nft | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `nft.mint` |
| land_assess | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `land.assess` |
| land_freeze | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `nft.freeze` |
| land_unfreeze | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `nft.freeze` |
| zone_define | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one) |
| zone_set | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage` |
| zone_clear | refused | refused | allowed | refused | refused | refused | refused | refused | refused | refused | `self.data_manage`; only the caller's own home cell |
| credential_issue | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `credential.sign`; only a seat of the issuing organization that signs the schema; the officer column holds it |
| credential_revoke | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `credential.sign`; only a seat of the issuing organization that signs the schema; the officer column holds it |
| entitlement_list | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| entitlement_verify | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| procedure_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| request_get | refused | refused | invalid | allowed | allowed | invalid | invalid | invalid | refused | invalid | `self.data_view`; only the filer and the department the request is with; another's request answers not found |
| request_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `request.decide`; lists the requests of the departments the caller holds it for, and those not routed yet |
| request_list [one department] | refused | refused | refused | refused | allowed | refused | allowed | allowed | refused | allowed | `request.decide`; a department the caller does not hold it for is refused |
| filing_messages | refused | refused | allowed | allowed | allowed | refused | refused | refused | refused | refused | public; only the filer and the department the filing is with |
| entitlement_apply | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | invalid | `license.apply`; a caller with a User record |
| entitlement_accept | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `license.apply`; only the holder; the officer column is the holder |
| entitlement_renew | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `license.apply`; only the applicant; the officer column is the applicant |
| entitlement_decide | refused | refused | refused | refused | allowed | refused | allowed | allowed | refused | allowed | `license.issue`; only who holds it for the department the filing is with, and anyone while it is not routed |
| entitlement_suspend | refused | refused | refused | refused | allowed | refused | allowed | allowed | refused | allowed | `license.revoke`; only who holds it for the department the filing is with, and anyone while it is not routed |
| entitlement_revoke | refused | refused | refused | refused | allowed | refused | allowed | allowed | refused | allowed | `license.revoke`; only who holds it for the department the filing is with, and anyone while it is not routed |
| procedure_define | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `procedure.define`; governed: codex or founder decides (a vote where the policy asks one) |
| request_file | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `request.file` |
| request_set_due | refused | refused | refused | refused | allowed | refused | allowed | allowed | refused | allowed | `request.decide`; only who holds it for the department the filing is with, and anyone while it is not routed |
| request_decide | refused | refused | refused | refused | allowed | refused | allowed | allowed | refused | allowed | `request.decide`; only who holds it for the department the filing is with, and anyone while it is not routed |
| filing_route | refused | refused | refused | refused | allowed | refused | refused | allowed | refused | allowed | public; only whoever routes filings, or the department the filing is with |
| filing_assign | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | public; a member of the filing's department takes it; only its head gives it to another |
| filing_message | refused | refused | allowed | refused | allowed | refused | refused | refused | refused | refused | public; only the filer and the department the filing is with |
| dispute_get | refused | refused | allowed | refused | allowed | refused | refused | refused | refused | refused | `dispute.view`; only the parties; the officer column is a party |
| dispute_list_all | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `dispute.view_all` |
| dispute_list_mine | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `dispute.view`; only the disputes dispute_get shows the caller |
| resolution_query | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `resolution.query` |
| dispute_file | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `dispute.create` |
| court_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `dispute.create` |
| dispute_withdraw | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `dispute.create`; only the claimant; the officer column is the claimant |
| dispute_accept | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `dispute.accept` |
| dispute_reject | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `dispute.reject` |
| case_assign | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `dispute.assign` |
| evidence_submit | refused | refused | allowed | refused | allowed | refused | refused | refused | refused | refused | `dispute.create`; only a party to the case |
| evidence_evaluate | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `evidence.evaluate`; only a judge assigned to the case; the officer column is one |
| verdict_draft | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `resolution.draft` |
| verdict_issue | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `resolution.issue`; only a judge assigned to the case; the officer column is one |
| verdict_finalize | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `resolution.finalize` |
| verdict_link_contract | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `resolution.link_contract` |
| verdict_modify_terms | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `resolution.modify_terms`; only a judge assigned to the case; the officer column is one |
| appeal_file | refused | refused | allowed | refused | allowed | refused | refused | refused | refused | refused | `dispute.create`; only a party to the case |
| appeal_decide | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `appeal.allow`; only a judge of the appeal's court; the officer column is one |
| penalty_execute | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `fine.apply` |
| enforcement_record | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `enforcement.record` |
| enforcement_escalate | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `enforcement.escalate` |
| enforcement_notify | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `notification.send` |
| court_create | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.create`; governed: codex or founder decides (a vote where the policy asks one) |
| judge_appoint | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.appoint`; governed: codex or founder decides (a vote where the policy asks one) |
| judge_revoke | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `org.appoint`; governed: codex or founder decides (a vote where the policy asks one) |
| tender_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| tender_get | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| tender_create | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `tender.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| tender_create [root votes] | refused | refused | refused | refused | allowed | vote | vote | allowed (open) | refused | allowed (open) | `tender.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members, the department 1 of 1 |
| tender_open | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `tender.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| tender_close | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `tender.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| tender_cancel | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `tender.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| bid_submit | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `bid.submit` |
| bid_withdraw | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `bid.submit` |
| bids_reveal | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `tender.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| bid_score | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `bid.evaluate` |
| tender_award | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `tender.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| tender_lot_void | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `tender.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| tender_notice | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `tender.manage` |
| quarter_directory | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| join_targets | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| quarter_sync | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `quarter.sync` |
| quarter_report | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `quarter.sync`; only a registered quarter canister |
| quarter_home | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `quarter.sync`; on the capital, only a registered quarter canister |
| quarter_sweep | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.manage` |
| quarter_sweep_report | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `quarter.sync`; only a registered quarter canister |
| sweep_resolve | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| sweep_confirm | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.manage`; on the capital, a sweep a quarter reported that its books do not hold yet |
| sweep_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `treasury.view` |
| quarter_register | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `quarter.register`; governed: codex or founder decides (a vote where the policy asks one) |
| quarter_deregister | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `quarter.deregister`; governed: codex or founder decides (a vote where the policy asks one) |
| quarter_configure | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `quarter.configure`; governed: codex or founder decides (a vote where the policy asks one) |
| quarter_secede | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `quarter.secede`; governed: codex or founder decides (a vote where the policy asks one) |
| quarter_join_federation | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `quarter.join_federation`; governed: codex or founder decides (a vote where the policy asks one) |
| self_change_quarter | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | refused | `self.change_quarter`; only an active member of the quarter |
| move_cancel | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | invalid | `self.change_quarter`; the caller's own move under way; a controller has none |
| federal_vote_propose | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `federal_vote.propose` |
| federal_vote_cancel | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `federal_vote.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| federal_vote_finalize | allowed | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | public |
| federal_vote_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| federation_message | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `quarter.sync`; only a registered canister of the federation, from the realm's own operations |
| follower_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| sync_source_add | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| sync_source_remove | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| follower_accept | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `follower.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| follower_remove | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `follower.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| follower_report | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `link.sync`; only a follower realm this realm accepted |
| link_notify | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `link.sync`; only the capital at the other side of an accepted link |
| membership_add | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one); on a capital, with the other realm answering |
| membership_remove | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one); reserved: no legislation forbids, guards or hooks it |
| member_realm_accept | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `follower.manage`; governed: codex or founder decides (a vote where the policy asks one); on a capital, with the other realm answering |
| member_realm_remove | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `follower.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| member_realm_report | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `link.sync`; only a member realm this realm accepted |
| member_realm_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| membership_vote_cast | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one); it changes nothing by itself |
| membership_vote_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| codex_status | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| install_job | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| package_seal | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view`; asks the file registry |
| codex_update_rules | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| codex_facts | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| legislation_releases | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| legislation_chapter | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| notification_list | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view` |
| events | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.monitor` |
| external_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| dispatch_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `dispatch.confirm` |
| task_list | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.monitor` |
| codex_install | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `codex.install`; governed: codex or founder decides (a vote where the policy asks one) |
| codex_uninstall | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `codex.uninstall`; governed: codex or founder decides (a vote where the policy asks one) |
| codex_revert | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `codex.revert`; governed: codex or founder decides (a vote where the policy asks one) |
| codex_task_schedule | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | public; only the active codex asks, from one of its hooks (core.legislation.CODEX_OWN) |
| codex_task_run | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | public; only the realm's scheduler runs it |
| codex_remember | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | public; only the active codex asks, from one of its hooks (core.legislation.CODEX_OWN) |
| codex_setting_set | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `codex.configure`; governed: the department the codex's parameter names decides (a vote where its policy asks one) |
| codex_activate | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `codex.install`; governed: codex or founder decides (a vote where the policy asks one) |
| legislation_release_publish | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `legislation.publish`; governed: codex or founder decides (a vote where the policy asks one) |
| notification_read | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage` |
| notification_send | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `notification.send` |
| external_add | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `external.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| external_report | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `external.report` |
| dispatch_confirm | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `dispatch.confirm` |
| task_schedule | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `task.schedule` |
| task_reschedule | refused | refused | refused | refused | allowed | refused | refused | refused | refused | allowed | `task.schedule`; only the task's creator; the officer column created it |
| task_cancel | refused | refused | refused | refused | allowed | refused | refused | allowed | refused | allowed | `task.schedule`; only the task's creator; the officer column created it |
| realm_info | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| realm_monitor | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.monitor` |
| setup_state | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.configure` |
| setup_step | refused | refused | refused | refused | invalid | invalid | invalid | allowed | refused | invalid | `realm.configure`; in setup only; a launched realm answers invalid |
| setup_launch | refused | refused | refused | refused | invalid | invalid | invalid | allowed | refused | invalid | `realm.configure`; in setup only; a launched realm answers invalid |
| realm_stage_set | refused | refused | refused | refused | allowed | vote | allowed | invalid | refused | allowed (open) | `realm.set_stage`; governed: the department named decides (a vote where its policy asks one), else the whole realm votes |
| host_install | refused | refused | refused | refused | refused | refused | refused | refused | refused | invalid | `realm.host`; only the realm's host, once |
| host_infrastructure | refused | refused | refused | refused | refused | refused | refused | refused | refused | invalid | `realm.host`; only the realm's host |
| realm_configure | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one) |
| realm_configure_branding | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure.branding`; governed: codex or founder decides (a vote where the policy asks one) |
| realm_configure_tokens | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure.tokens`; governed: codex or founder decides (a vote where the policy asks one) |
| realm_configure_trust_policy | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure.trust_policy`; governed: codex or founder decides (a vote where the policy asks one) |
| realm_register | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.register`; governed: codex or founder decides (a vote where the policy asks one) |
| realm_upgrade | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `realm.upgrade`; governed: codex or founder decides (a vote where the policy asks one) |
| crypto_envelope | refused | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage`; only the caller's own envelope, with `self.join` alone; a banned member only at a `user:` scope of their own |
| crypto_scopes | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage` |
| crypto_access | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage`; at a document's key scope `document.manage` instead, as the document's own operations ask |
| document_list | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `document.manage`; only the staff of the document's department |
| document_get | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view` |
| crypto_public_key | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage` |
| crypto_derive_key | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage` |
| crypto_grant | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage`; at a document's key scope `document.manage` instead, as the document's own operations ask |
| crypto_revoke | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage`; at a document's key scope `document.manage` instead, as the document's own operations ask |
| document_store | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `document.manage`; only the staff of the document's department |
| document_share | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `document.manage`; only the staff of the document's department |
| document_publish | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `document.manage`; only the staff of the document's department |
| document_revoke | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `document.manage`; only the staff of the document's department |
| document_delete | refused | refused | refused | refused | allowed | refused | refused | refused | refused | refused | `document.manage`; only the staff of the document's department |
| task_create | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `task.create` |
| task_edit | refused | refused | refused | refused | allowed | refused | refused | refused | refused | allowed | `task.edit`; only the task's creator; the officer column created it |
| task_delete | refused | refused | refused | refused | allowed | refused | refused | refused | refused | allowed | `task.delete`; only the task's creator; the officer column created it |
| task_run | refused | refused | refused | refused | allowed | refused | refused | refused | refused | allowed | `task.run`; only the task's creator; the officer column created it |
| task_add_schedule | refused | refused | refused | refused | allowed | refused | refused | refused | refused | allowed | `task.schedule`; only the task's creator; the officer column created it |
| task_logs | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `task.view` |
| proposal_run_scheduled | allowed | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | public |
| codex_switch_staged | allowed | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | public |
| ops_list | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| license_list | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| license_verify | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| orchestration_decide | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `orchestration.approve` |
| extension_install | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `extension.install`; governed: codex or founder decides (a vote where the policy asks one) |
| extension_uninstall | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `extension.uninstall`; governed: codex or founder decides (a vote where the policy asks one) |
| extension_call | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | allowed | allowed | `extension.call` |
| extension_set_access | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one) |
| sidebar_configure | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one) |
| extension_list | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| journal_issue | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| signature_proof | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| journal_sign | allowed | allowed | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | public |
| journal_capital_issue | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| shell | refused | refused | refused | refused | refused | refused | refused | refused | refused | allowed | `shell.execute`; in the alpha release only for a person who controls the canister |
| status | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| version | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| quarter_identity_request | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `quarter.sync`; only a registered quarter canister |
| quarter_identity_answer | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `quarter.sync`; only a registered quarter canister |
| user_picture | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `user.view` |
| realm_image | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| token_catalog | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| scale_status | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| realm_numbers | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| host_registry | refused | refused | refused | refused | refused | refused | refused | refused | refused | allowed | `realm.host`; only the realm's host |
| host_join_screen | refused | refused | refused | refused | refused | refused | refused | refused | refused | allowed | `realm.host`; only the realm's host |
| join_screen | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| quarter_add | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `quarter.register`; governed: codex or founder decides (a vote where the policy asks one) |
| quarter_extension_call | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `quarter.configure`; governed: codex or founder decides (a vote where the policy asks one) |
| quarter_invite_redeem | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `quarter.sync`; only a registered quarter canister |
| identity_invite_create | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `identity.review` + `invite.manage` |
| census_record_get | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `identity.review` |
| realm_configure_infrastructure | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure.infrastructure`; governed: codex or founder decides (a vote where the policy asks one) |
| frontend_pin | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.configure.infrastructure` |
| realm_export | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `db.export` |
| codex_install_resume | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `codex.install` |
| it_team_set | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `it_team.set`; governed: codex or founder decides (a vote where the policy asks one) |
| codex_revert_fast | refused | refused | refused | refused | allowed | refused | refused | allowed | refused | allowed | `codex.revert_fast`; governed: codex or founder decides (a vote where the policy asks one); only a seat of the IT team: no profile carries `codex.revert_fast` |
| codex_check_config | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.configure` |
| codex_check_now | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.configure` |
| codex_views | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| codex_releases_found | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | public |
| db_convert_indexes | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `db.convert` |
| invoice_collect | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| invoice_fee_rebook | refused | refused | refused | refused | allowed | vote | allowed | allowed (open) | refused | allowed (open) | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one) |
| tax_policy_view | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| budget_view | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| contract_list | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `realm.data_view` |
| email_status | refused | refused | allowed | allowed | allowed | allowed | allowed | allowed | refused | allowed | `self.data_view` |
| email_set | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | refused | `self.data_manage`; only a member of this realm keeps an address here |
| email_verify | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | invalid | `self.data_manage`; the caller's own address |
| email_enable | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | invalid | `self.data_manage`; the caller's own address |
| email_delete | refused | refused | allowed | refused | allowed | allowed | allowed | allowed | refused | allowed | `self.data_manage` |
| email_configure | refused | refused | refused | refused | allowed | vote | allowed | allowed | refused | allowed (open) | `realm.configure.trust_policy`; governed: codex or founder decides (a vote where the policy asks one) |
| email_test | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | invalid | `realm.configure`; the caller's own address, verified first |
| email_invite_send | refused | refused | refused | refused | allowed | allowed | allowed | allowed | refused | allowed | `invite.manage` |
| email_queue | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `email.deliver` |
| email_done | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `email.deliver` |
| email_sender_key | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused | `email.deliver` |
| organization_set_status [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `organization.delete`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| mandate_create [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `mandate.create`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| mandate_revoke [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `mandate.create`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| mandate_assign_executor [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `mandate.assign_executor`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| governance_update [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `governance.update`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| treasury_configure [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| token_register [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| token_set_active [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| nft_token_register [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| fund_create [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| period_open [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| period_close [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| allocation_rule_draft [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| allocation_rule_propose [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| loan_create [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `org.manage_budget`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| tax_policy_draft [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `tax.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| tax_policy_propose [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `tax.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| token_force_transfer [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `token.force_transfer`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| token_freeze [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `token.freeze`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| land_register [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `nft.mint`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| land_zone_set [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| land_transfer [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `nft.force_transfer`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| zone_define [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| procedure_define [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `procedure.define`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| court_create [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `org.create`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| judge_appoint [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `org.appoint`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| judge_revoke [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `org.appoint`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| quarter_register [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `quarter.register`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| quarter_deregister [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `quarter.deregister`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| quarter_configure [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `quarter.configure`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| quarter_secede [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `quarter.secede`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| quarter_join_federation [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `quarter.join_federation`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| federal_vote_cancel [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `federal_vote.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| sync_source_add [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| sync_source_remove [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| follower_accept [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `follower.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| follower_remove [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `follower.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| membership_add [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one); on a capital, with the other realm answering; the root decides by a vote of all members |
| membership_vote_cast [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one); it changes nothing by itself; the root decides by a vote of all members |
| membership_remove [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `sync_source.manage`; governed: codex or founder decides (a vote where the policy asks one); reserved: no legislation forbids, guards or hooks it; the root decides by a vote of all members |
| member_realm_accept [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `follower.manage`; governed: codex or founder decides (a vote where the policy asks one); on a capital, with the other realm answering; the root decides by a vote of all members |
| member_realm_remove [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `follower.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| codex_install [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `codex.install`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| codex_uninstall [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `codex.uninstall`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| codex_revert [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `codex.revert`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| codex_activate [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `codex.install`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| legislation_release_publish [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `legislation.publish`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| external_add [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `external.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| realm_configure [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| realm_configure_branding [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure.branding`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| realm_configure_tokens [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure.tokens`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| realm_configure_trust_policy [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure.trust_policy`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| realm_register [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.register`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| realm_upgrade [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.upgrade`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| extension_install [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `extension.install`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| extension_uninstall [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `extension.uninstall`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| extension_set_access [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| sidebar_configure [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| quarter_add [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `quarter.register`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| quarter_extension_call [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `quarter.configure`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| realm_configure_infrastructure [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure.infrastructure`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| it_team_set [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `it_team.set`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| invoice_collect [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| invoice_fee_rebook [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `treasury.manage`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
| email_configure [root votes] | refused | refused | refused | refused | vote | vote | vote | allowed | refused | vote | `realm.configure.trust_policy`; governed: codex or founder decides (a vote where the policy asks one); the root decides by a vote of all members |
