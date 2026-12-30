# Who may call what: marketplace_backend

Every method of the marketplace canister (`src/marketplace_backend/marketplace_backend.did`), against every kind of caller.
The expected answer comes from what the method is for; `test_access_table.py` calls each method through `main.py` as each
caller and compares. A method of the `.did` without a row, or a row without a method, fails that test.

Every method that writes refuses the anonymous principal, unless its row says why it is open.

Callers, as the test sets them up:

- **anonymous**: the anonymous principal, `2vxsx-fae`.
- **stranger**: a signed-in principal the marketplace knows nothing of.
- **developer**: a licensed developer who owns no listing.
- **owner**: a licensed developer who owns the listing `item` of each kind.
- **reviewer**: a principal on the reviewer list.
- **admin**: a principal on the admin list.
- **billing**: the billing service principal.
- **controller**: a controller of the canister.

Cells: `allowed`, or `refused` (a refusal, and nothing stored changed). A read of the caller's own rows is `allowed`
whatever it finds.

| method | anonymous | stranger | developer | owner | reviewer | admin | billing | controller | notes |
|---|---|---|---|---|---|---|---|---|---|
| status | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public; the billing relay, purchase, like and licence counts and the build's dependencies for an admin only |
| get_marketplace_config | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public; the billing relay for an admin only |
| get_file_registry_canister_id_q | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| set_file_registry_canister_id | refused | refused | refused | refused | refused | refused | refused | allowed | controller only |
| get_casals_frontend_canister_id_q | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| set_casals_frontend_canister_id | refused | refused | refused | refused | refused | refused | refused | allowed | controller only |
| list_reviewers | refused | refused | refused | refused | refused | allowed | refused | allowed | admins; get_my_roles tells anyone what they are |
| add_reviewer | refused | refused | refused | refused | refused | refused | refused | allowed | a controller appoints reviewers; an admin, who can hand a listing over, does not |
| remove_reviewer | refused | refused | refused | refused | refused | allowed | refused | allowed | a controller appoints reviewers; an admin may remove one |
| list_admins | refused | refused | refused | refused | refused | allowed | refused | allowed | admins; get_my_roles tells anyone what they are |
| add_admin | refused | refused | refused | refused | refused | refused | refused | allowed | controller only |
| remove_admin | refused | refused | refused | refused | refused | refused | refused | allowed | controller only |
| get_my_roles | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | the caller's own roles |
| admin_list_listings | refused | refused | refused | refused | refused | allowed | refused | allowed | admins see every listing, delisted ones too |
| admin_list_listings_page | refused | refused | refused | refused | refused | allowed | refused | allowed | every listing, a page at a time |
| admin_set_listing_active | refused | refused | refused | refused | refused | allowed | refused | allowed | an admin's takedown |
| admin_delete_listing | refused | refused | refused | refused | refused | allowed | refused | allowed | an admin deletes a listing for good; its id is not used again |
| admin_list_users | refused | refused | refused | refused | refused | allowed | refused | allowed | admins see every user |
| admin_list_users_page | refused | refused | refused | refused | refused | allowed | refused | allowed | every user, a page at a time |
| admin_set_user_suspended | refused | refused | refused | refused | refused | allowed | refused | allowed | admins suspend publishers |
| review_listing | refused | refused | refused | refused | allowed | refused | refused | allowed | a rejection; an approval names its digest (review_package); an admin is no reviewer |
| review_package | refused | refused | refused | refused | allowed | refused | refused | allowed | reviewers decide, never on their own listing; it calls the registry; an admin is no reviewer |
| review_packages | refused | refused | refused | refused | allowed | refused | refused | allowed | review_package of a list, for a call of Casals' conductor |
| check_upload | refused | refused | refused | allowed | refused | refused | refused | allowed | may the caller upload these files: the owner, or a controller |
| prepare_upload | refused | refused | refused | allowed | refused | refused | refused | allowed | the owner gets the registry grant for its own version |
| admin_approve_namespace | refused | refused | refused | refused | refused | refused | refused | allowed | controller only: first-party packages with no listing |
| get_billing_service_principal_q | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public; the billing relay for an admin only |
| set_billing_service_principal | refused | refused | refused | refused | refused | refused | refused | allowed | controller only |
| get_license_pricing_q | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| set_license_pricing | refused | refused | refused | refused | refused | refused | refused | allowed | controller only |
| set_terms | refused | refused | refused | refused | refused | refused | refused | allowed | controller only: the Terms of Use of realmsgos.org |
| set_privacy | refused | refused | refused | refused | refused | refused | refused | allowed | controller only: its Privacy Policy |
| set_developer_terms | refused | refused | refused | refused | refused | refused | refused | allowed | controller only: what people accept before they ask for a license or publish |
| set_join_screen | refused | refused | refused | refused | refused | refused | refused | allowed | controller only: what people accept before they join a realm without a join screen of its own |
| get_legal_text | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| create_extension | refused | refused | allowed | allowed | refused | refused | refused | allowed | a licensed developer, signed in and not suspended (`publishing_refusal`), or a controller |
| update_extension | refused | refused | refused | allowed | refused | refused | refused | allowed | the owner, or a controller |
| delist_extension | refused | refused | refused | allowed | refused | allowed | refused | allowed | the owner, or an admin |
| get_extension_details | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| list_marketplace_extensions | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| search_extensions | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| list_marketplace_extensions_page | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| search_extensions_page | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| get_my_extensions | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | the caller's own listings |
| create_codex | refused | refused | allowed | allowed | refused | refused | refused | allowed | as create_extension |
| update_codex | refused | refused | refused | allowed | refused | refused | refused | allowed | as update_extension |
| delist_codex | refused | refused | refused | allowed | refused | allowed | refused | allowed | as delist_extension |
| get_codex_details | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| list_marketplace_codices | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| search_codices | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| list_marketplace_codices_page | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| search_codices_page | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| get_my_codices | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | the caller's own listings |
| create_assistant | refused | refused | allowed | allowed | refused | refused | refused | allowed | as create_extension |
| update_assistant | refused | refused | refused | allowed | refused | refused | refused | allowed | as update_extension |
| delist_assistant | refused | refused | refused | allowed | refused | allowed | refused | allowed | as delist_extension |
| get_assistant_details | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| list_marketplace_assistants | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| search_assistants | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| list_marketplace_assistants_page | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| search_assistants_page | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| get_my_assistants | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | the caller's own listings |
| get_purchases_enabled | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| set_purchases_enabled | refused | refused | refused | refused | refused | allowed | refused | allowed | admins |
| buy_extension | refused | allowed | allowed | allowed | allowed | allowed | allowed | allowed | any signed-in caller |
| buy_codex | refused | allowed | allowed | allowed | allowed | allowed | allowed | allowed | as buy_extension |
| buy_assistant | refused | allowed | allowed | allowed | allowed | allowed | allowed | allowed | as buy_extension |
| has_purchased_extension | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| has_purchased_codex | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| has_purchased_assistant | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| get_my_purchases | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | the caller's own purchases |
| like_item | refused | allowed | allowed | allowed | allowed | allowed | allowed | allowed | any signed-in caller |
| unlike_item | refused | allowed | allowed | allowed | allowed | allowed | allowed | allowed | as like_item |
| has_liked | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| my_likes | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | the caller's own likes |
| recount_listing_likes | refused | refused | refused | refused | refused | refused | refused | allowed | controller only: a repair |
| top_extensions_by_downloads | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| top_extensions_by_likes | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| top_codices_by_downloads | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| top_codices_by_likes | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| top_assistants_by_downloads | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| top_assistants_by_likes | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| check_license | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public: whether a principal holds a licence and until when; its payment and note for the principal and admins only |
| get_license_status | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | the caller's own licence |
| record_license_payment | refused | refused | refused | refused | refused | refused | allowed | allowed | the billing service, or a controller |
| grant_manual_license | refused | refused | refused | refused | refused | allowed | refused | allowed | admins |
| admin_grant_publisher | refused | refused | refused | refused | refused | allowed | refused | allowed | admins: a licence; with `reviewer`, the right to review, which only a controller grants |
| admin_add_reviewer | refused | refused | refused | refused | refused | refused | refused | allowed | a controller appoints a reviewer, for a sheet row; no licence comes with it |
| admin_set_developer_name | refused | refused | refused | refused | refused | allowed | refused | allowed | admins |
| transfer_listing | refused | refused | refused | allowed | refused | allowed | refused | allowed | the owner offers, an admin hands over at once |
| accept_listing_transfer | refused | refused | allowed | refused | refused | refused | refused | refused | whoever the listing is offered to, with a licence |
| cancel_listing_transfer | refused | refused | allowed | allowed | refused | allowed | refused | allowed | the owner withdraws, the recipient declines, an admin withdraws |
| get_my_transfer_offers | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | the caller's own offers |
| admin_status | refused | refused | refused | refused | refused | allowed | refused | allowed | admins (the conductor's sheet checks are a controller's) |
| revoke_license | refused | refused | refused | refused | refused | allowed | refused | allowed | admins |
| request_audit | refused | refused | refused | allowed | refused | refused | refused | refused | the licensed owner |
| set_verification_status | refused | refused | refused | refused | allowed | refused | refused | allowed | reviewers |
| list_pending_audits | refused | refused | refused | refused | allowed | refused | refused | allowed | the reviewer queue |
| list_pending_audits_page | refused | refused | refused | refused | allowed | refused | refused | allowed | the reviewer queue, a page at a time |
| greet | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public |
| listing_indexes_ready | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public: whether the verified views read their indexes yet |
| resume_reindex | refused | refused | refused | refused | refused | refused | refused | allowed | goes on with a reindex whose step trapped |
| http_request | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | public: the version page |
| http_request_update | allowed | allowed | allowed | allowed | allowed | allowed | allowed | allowed | open on purpose: an HTTP request the gateway upgrades, paid by the canister like every update |
