import type { Principal } from '@icp-sdk/core/principal';
import type { ActorMethod } from '@icp-sdk/core/agent';
import type { IDL } from '@icp-sdk/core/candid';

/**
 * The methods of src/realm_backend/realm_backend.did that the frontends call, written by scripts/generate_declarations.py.
 * Change the .did, not this file.
 */
export interface _SERVICE {
  'read' : ActorMethod<[string, string], string>,
  'run' : ActorMethod<[string, string], string>,
}
export declare const idlFactory: IDL.InterfaceFactory;
export declare const init: (args: { IDL: typeof IDL }) => IDL.Type[];
