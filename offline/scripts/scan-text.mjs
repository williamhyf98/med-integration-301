import fs from 'node:fs';
import path from 'node:path';

const [pattern, ...roots] = process.argv.slice(2);
if (!pattern || roots.length === 0) process.exit(2);
const regex = new RegExp(pattern);
let matched = false;

function scan(entry) {
  let stat;
  try { stat = fs.statSync(entry); } catch { return; }
  if (stat.isDirectory()) {
    for (const child of fs.readdirSync(entry)) scan(path.join(entry, child));
    return;
  }
  if (!stat.isFile() || stat.size > 20 * 1024 * 1024) return;
  let text;
  try { text = fs.readFileSync(entry, 'utf8'); } catch { return; }
  if (regex.test(text)) {
    console.error(`match: ${entry}`);
    matched = true;
  }
}

for (const root of roots) scan(root);
process.exit(matched ? 0 : 1);
