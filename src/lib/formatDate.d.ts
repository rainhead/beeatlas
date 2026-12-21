// Type declarations for formatDate.js so client-side TS (and this file's own
// test) can import the same timestamp formatter the Eleventy `formatDate`
// filter uses (single source of truth — see formatDate.js).
export function formatDate(iso: string | undefined | null): string;
