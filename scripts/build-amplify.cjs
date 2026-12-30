const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const raw = process.env.PHARMACY_BACKEND_URL;
if (!raw) throw new Error('Set PHARMACY_BACKEND_URL to the HTTPS staging backend origin');
const backend = new URL(raw);
if (backend.protocol !== 'https:' || backend.username || backend.password || backend.pathname !== '/' || backend.search || backend.hash) {
  throw new Error('PHARMACY_BACKEND_URL must be an HTTPS origin without credentials, path, query or fragment');
}
let html = fs.readFileSync(path.join(root, 'static/index.html'), 'utf8');
for (const route of ['/admin', '/assistant']) {
  const source = 'href="' + route + '"';
  if (!html.includes(source)) throw new Error('Missing expected landing page link: ' + route);
  html = html.replaceAll(source, 'href="' + backend.origin + route + '"');
}
const out = path.join(root, 'dist');
fs.mkdirSync(out, {recursive: true});
fs.writeFileSync(path.join(out, 'index.html'), html);
console.log('Built Amplify landing page in dist/');
