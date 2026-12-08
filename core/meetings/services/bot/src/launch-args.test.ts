/**
 * L1 — the join browser's Chromium flags (joinLaunchArgs in capture-bridge.ts).
 *
 * A bot that restored a signed-in profile must launch WITHOUT --incognito: an incognito window
 * reads none of the persistent profile's cookies, so the bot reaches Meet signed out and lands
 * on the guest chooser. Guest bots keep the join lane's flag set unchanged.
 * No browser. Run: npx tsx src/launch-args.test.ts
 */
import { getJoinBrowserArgs } from '@munshi/join';
import { joinLaunchArgs } from './capture-bridge.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const guest = joinLaunchArgs(false);
const signedIn = joinLaunchArgs(true);

check('the join lane still carries --incognito (guest bots stay incognito)', getJoinBrowserArgs().includes('--incognito'));
check('guest launch keeps --incognito', guest.includes('--incognito'), guest.join(' '));
check('signed-in launch drops --incognito', !signedIn.includes('--incognito'), signedIn.join(' '));
check(
  'signed-in launch keeps every other flag, in order',
  JSON.stringify(signedIn) === JSON.stringify(guest.filter((a) => a !== '--incognito')),
  signedIn.join(' '),
);
check('signed-in launch keeps the cookie store readable (--password-store=basic)', signedIn.includes('--password-store=basic'));

if (failed) {
  console.log(`\n${failed} check(s) failed`);
  process.exit(1);
}
console.log('\nlaunch-args: all checks passed');
