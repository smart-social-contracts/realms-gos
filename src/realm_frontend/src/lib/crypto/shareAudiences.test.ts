import { describe, expect, it } from 'vitest';
import { audienceStates, holdersOf, shareRecipients, type ShareAudience } from './shareAudiences';

const OWNER = 'owner';
const finance: ShareAudience = { id: 'dept:finance', principals: [OWNER, 'alice', 'bob'] };
const justice: ShareAudience = { id: 'dept:justice', principals: ['alice', 'carol', 'dave'] };

describe('audienceStates', () => {
	it('counts a department as shared only when all its members hold the key', () => {
		// Alice sits in both departments: holding the key through finance does not make justice shared.
		const states = audienceStates([finance, justice], ['alice', 'bob'], OWNER);
		expect(states).toEqual({ 'dept:finance': 'shared', 'dept:justice': 'partial' });
	});

	it('leaves the owner out, and says none when no one holds it', () => {
		expect(audienceStates([finance], [OWNER], OWNER)).toEqual({ 'dept:finance': 'none' });
		expect(audienceStates([{ id: 'dept:solo', principals: [OWNER] }], [], OWNER)).toEqual({
			'dept:solo': 'none'
		});
	});

	it('says how many of a department hold it', () => {
		expect(holdersOf(justice, ['alice'], OWNER)).toEqual({ holding: 1, of: 3 });
	});
});

describe('shareRecipients', () => {
	const audiences = [finance, justice];
	const holders = ['alice', 'bob'];
	const states = audienceStates(audiences, holders, OWNER);
	const initial = { 'dept:finance': true, 'dept:justice': false };

	it('adds no one the member did not choose', () => {
		// The page selects only fully shared departments, so saving as loaded wraps for exactly the holders.
		expect(shareRecipients(audiences, states, initial, holders, OWNER).sort()).toEqual(['alice', 'bob']);
	});

	it('gives the key to every member of a department the member turns on', () => {
		const chosen = { ...initial, 'dept:justice': true };
		expect(shareRecipients(audiences, states, chosen, holders, OWNER).sort()).toEqual([
			'alice',
			'bob',
			'carol',
			'dave'
		]);
	});

	it('keeps the holders of a partly shared department the member leaves off', () => {
		const off = { 'dept:finance': false, 'dept:justice': false };
		// Bob is only in finance, turned off; Alice also holds the key through justice, which stays as it is.
		expect(shareRecipients(audiences, states, off, holders, OWNER)).toEqual(['alice']);
	});

	it('stops sharing with a partly shared department: its holders lose the key', () => {
		const off = { 'dept:finance': false, 'dept:justice': false };
		const stopped = { 'dept:justice': true };
		expect(shareRecipients(audiences, states, off, holders, OWNER, stopped)).toEqual([]);
	});

	it('a holder of a stopped department keeps the key through a department that stays on', () => {
		// Alice sits in finance, still shared, and in justice, which the member stopped sharing with.
		const stopped = { 'dept:justice': true };
		expect(shareRecipients(audiences, states, initial, holders, OWNER, stopped).sort()).toEqual(['alice', 'bob']);
		// Another partly shared department left as it is keeps its holders too.
		const board: ShareAudience = { id: 'dept:board', principals: ['alice', 'erin'] };
		const three = [finance, justice, board];
		const off = { 'dept:finance': false, 'dept:justice': false, 'dept:board': false };
		expect(shareRecipients(three, audienceStates(three, holders, OWNER), off, holders, OWNER, stopped)).toEqual([
			'alice'
		]);
	});

	it('turning a stopped department on shares with all its members', () => {
		const on = { ...initial, 'dept:justice': true };
		const stopped = { 'dept:justice': true };
		expect(shareRecipients(audiences, states, on, holders, OWNER, stopped).sort()).toEqual([
			'alice',
			'bob',
			'carol',
			'dave'
		]);
	});

	it('drops a holder who is in none of the departments listed, and never lists the owner', () => {
		const result = shareRecipients([finance], audienceStates([finance], ['bob', 'eve'], OWNER), { 'dept:finance': true }, ['bob', 'eve', OWNER], OWNER);
		expect(result.sort()).toEqual(['alice', 'bob']);
	});
});
