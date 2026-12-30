// src/lib/stores/profiles.ts
import { writable, derived, get } from 'svelte/store';
import type { Readable } from 'svelte/store';

// Add type assertions for imports from JavaScript files
// @ts-ignore
import { isAuthenticated, principal } from './auth';
import { homeQuarter } from '$lib/homeQuarter';

// Type for backend response
interface BackendResponse {
    success: boolean;
    data?: {
        userGet?: {
            principal: string;
            profiles: string[];
            departments?: string[];
        };
    };
}

// Define a type for profile state
interface ProfileState {
    profiles: string[];
    departments: string[];
    loading: boolean;
    error: string | null;
}

// Create a more comprehensive store for profiles with loading and error states
const profileState = writable<ProfileState>({
    profiles: [],
    departments: [],
    loading: false,
    error: null
});

// Derived store for just the profiles array for backward compatibility
export const userProfiles = derived(
    profileState,
    $state => $state.profiles
);

// Department membership on the active quarter (not permission profiles).
export const userDepartments = derived(
    profileState,
    $state => $state.departments
);

// Derived store for the loading state
export const profilesLoading = derived(
    profileState,
    $state => $state.loading
);

// Derived store for the error state
export const profilesError = derived(
    profileState,
    $state => $state.error
);

// Helper function to check if user has a specific profile
export function hasProfile(profile: string): boolean {
    const state = get(profileState);
    
    // If we're still loading profiles, we can't determine if the user has the profile
    if (state.loading) {
        console.log("Profiles still loading, can't determine if user has profile:", profile);
        return false;
    }
    

    return Array.isArray(state.profiles) && state.profiles.includes(profile);
}

// Helper function to check if user has admin profile
export function isAdmin(): boolean {
    return hasProfile('admin');
}

// Helper function to check if user has member profile
export function isMember(): boolean {
    return hasProfile('member');
}

export function hasJoined(): boolean {
    const state = get(profileState);
    // Don't return false while still loading - defer the decision
    if (state.loading && get(isAuthenticated)) {
        return true; // Optimistically assume the user has joined while loading if they're authenticated
    }
    return hasProfile('member') || hasProfile('admin');
}

// Reset profile state back to initial values
export function resetProfileState(): void {
    profileState.set({
        profiles: [],
        departments: [],
        loading: false,
        error: null
    });
}

export function applyUserGetRecord(userGet: {
    profiles?: string[];
    departments?: string[];
} | null | undefined): void {
    if (!userGet) return;
    profileState.update(state => ({
        ...state,
        profiles: Array.isArray(userGet.profiles) ? userGet.profiles : state.profiles,
        departments: Array.isArray(userGet.departments) ? [...userGet.departments] : [],
        loading: false,
        error: null
    }));
}

export function setProfilesForTesting(profiles: string[], departments: string[] = []): void {
    profileState.update(state => ({
        ...state,
        profiles,
        departments,
        loading: false,
        error: null
    }));
}

let inFlight: { who: unknown; done: Promise<void> } | null = null;

/**
 * Centralized function to load user profiles. Several parts of the app ask for them when a session arrives; they share
 * one question to the visitor's quarter. It never searches for the quarter: see `recognizeVisitor`.
 */
export function loadUserProfiles(): Promise<void> {
    // Skip if not authenticated
    if (!get(isAuthenticated)) {
        return Promise.resolve();
    }
    const who = get(principal as Readable<unknown>);
    if (inFlight && inFlight.who === who) return inFlight.done;
    const done = findUserProfiles().finally(() => {
        if (inFlight?.done === done) inFlight = null;
    });
    inFlight = { who, done };
    return done;
}

async function findUserProfiles(): Promise<void> {
    const who = get(principal as Readable<unknown>);

    // Set loading state
    profileState.update(state => ({
        ...state,
        loading: true,
        error: null
    }));
    
    try {
        const { recognizeVisitor } = await import('$lib/utils/federatedMembership');
        const membership = await recognizeVisitor();
        // Signed out, or in as someone else, meanwhile: their own question fills the store.
        if (get(principal as Readable<unknown>) !== who) return;

        const departments = membership?.response?.data?.userGet?.departments;
        profileState.update(state => ({
            ...state,
            profiles: membership?.profiles ?? [],
            departments: Array.isArray(departments) ? departments : [],
            loading: false
        }));
    } catch (e: unknown) {
        const errorMessage = e instanceof Error ? e.message : 'Unknown error loading profiles';
        console.error("Error loading user profiles:", e);
        profileState.update(state => ({
            ...state,
            loading: false,
            error: errorMessage
        }));
        homeQuarter.set({ status: 'needed' });
    }
}
