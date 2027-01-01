import { spawnSync } from 'node:child_process';
import { existsSync, lstatSync, mkdtempSync, renameSync, rmSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

// Native app serves a local SPA. Only its explicitly configured API origin is remote.
export function nativeApiOrigin(value) {
  if (typeof value !== 'string' || value.trim() !== value || !value) {
    throw new Error('VITE_API_URL must be an explicit HTTPS server origin');
  }
  let parsed;
  try { parsed = new URL(value); } catch { throw new Error('VITE_API_URL must be a valid HTTPS server origin'); }
  const host = parsed.hostname.toLowerCase().replace(/\.$/, '');
  if (parsed.protocol !== 'https:' || parsed.username || parsed.password || parsed.search || parsed.hash || parsed.pathname !== '/' || !host ||
      host === 'localhost' || host.endsWith('.localhost') || host.startsWith('127.') || host === '[::1]' || host === '0.0.0.0') {
    throw new Error('VITE_API_URL must contain only the reachable HTTPS API origin, not localhost, credentials, a path or query');
  }
  return parsed.origin;
}

export function buildNativeWeb({ mobileDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'), env = process.env } = {}) {
  const apiOrigin = nativeApiOrigin(env.VITE_API_URL);
  const frontend = path.resolve(mobileDir, '../frontend');
  const output = path.join(mobileDir, 'www');
  if (existsSync(output) && (!lstatSync(output).isDirectory() || lstatSync(output).isSymbolicLink())) {
    throw new Error('mobile/www must be a regular generated directory');
  }
  // Separate output preserves an existing browser preview/dist, even if the native build fails.
  const stage = mkdtempSync(path.join(mobileDir, '.bundle-'));
  const next = path.join(stage, 'www');
  const previous = path.join(stage, 'previous');
  let movedOld = false;
  let preserveStage = false;
  try {
    const args = ['--prefix', frontend, 'run', 'build', '--', '--outDir', next, '--emptyOutDir'];
    let proc;
    if (env.npm_execpath) {
      proc = spawnSync(process.execPath, [env.npm_execpath, ...args], { stdio: 'inherit', env: { ...env, VITE_NATIVE_APP: '1', VITE_API_URL: apiOrigin } });
    } else if (process.platform !== 'win32') {
      proc = spawnSync('npm', args, { stdio: 'inherit', env: { ...env, VITE_NATIVE_APP: '1', VITE_API_URL: apiOrigin } });
    } else {
      throw new Error('Run npm run build:web on Windows');
    }
    if (proc.error || proc.status !== 0) throw new Error('Frontend build failed; existing native bundle preserved');
    if (!existsSync(path.join(next, 'index.html')) || !statSync(path.join(next, 'index.html')).isFile()) throw new Error('Frontend did not generate index.html');
    if (existsSync(output)) { renameSync(output, previous); movedOld = true; }
    try { renameSync(next, output); }
    catch (error) {
      if (movedOld) {
        try { renameSync(previous, output); movedOld = false; }
        catch { preserveStage = true; throw new Error('Native bundle replacement failed; previous bundle retained at ' + previous); }
      }
      throw error;
    }
    console.log('Bundled InstaMaps web assets for the native application.');
  } finally {
    // Only the fresh private stage is removed; on publication failure the previous
    // bundle was restored. No browser build directory or native project is deleted.
    if (!preserveStage) rmSync(stage, { recursive: true, force: true });
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { buildNativeWeb(); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
