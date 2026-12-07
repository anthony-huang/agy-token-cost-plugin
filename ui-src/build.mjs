import * as esbuild from 'esbuild';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');

const jsResult = await esbuild.build({
  entryPoints: [path.join(__dirname, 'src', 'app.ts')],
  bundle: true,
  minify: true,
  format: 'iife',
  write: false,
  target: ['chrome120', 'safari17'],
});

const jsCode = jsResult.outputFiles[0].text;
const cssCode = fs.readFileSync(path.join(__dirname, 'src', 'styles.css'), 'utf8');

const html = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <title>Token Cost</title>
  <style>${cssCode}</style>
</head>
<body>
  <div id="root"></div>
  <script>${jsCode}</script>
</body>
</html>
`;

const outDir = path.join(root, 'ui');
fs.mkdirSync(outDir, { recursive: true });
fs.writeFileSync(path.join(outDir, 'app.html'), html, 'utf8');
console.log(`Built ${path.join(outDir, 'app.html')} (${Buffer.byteLength(html)} bytes)`);
