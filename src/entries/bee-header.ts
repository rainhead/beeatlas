// Vite Rollup entry for Eleventy-rendered pages — see
// _layouts/default.njk. Side-effect import triggers
// @customElement('bee-header') registration via Lit decorator.
import '../index.css';
import '../bee-header.ts';
import { eraseLegacySignInRecords } from '../legacy-sign-in.ts';

// Devices that ran an older build still hold the records sign-in left behind.
eraseLegacySignInRecords();
