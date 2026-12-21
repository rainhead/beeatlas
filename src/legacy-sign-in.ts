// Sign-in used to keep two small records in localStorage so the header could
// show who you were while offline. Signing in no longer exists, so the records
// are dead weight on devices that ran an older build. This erases them.
//
// The first record holds the last identity the server confirmed (login, role,
// avatar). The second flagged a sign-out that had not yet reached the server.
// Neither ever held a credential.

export const LEGACY_SIGN_IN_KEYS = [
  'beeatlas.auth.lastKnown',
  'beeatlas.auth.pendingSignOut',
] as const;

/** Remove the old sign-in records. Safe to call on every start; never throws. */
export function eraseLegacySignInRecords(): void {
  for (const key of LEGACY_SIGN_IN_KEYS) {
    try {
      localStorage.removeItem(key);
    } catch {
      // Storage is unavailable (private mode); there is nothing to erase.
    }
  }
}
