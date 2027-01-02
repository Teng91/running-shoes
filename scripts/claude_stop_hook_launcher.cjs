#!/usr/bin/env node

const fs = require('node:fs');
const path = require('node:path');
const { spawn, spawnSync } = require('node:child_process');

const root = path.resolve(__dirname, '..');
const FORWARDED_SIGNALS = ['SIGTERM', 'SIGINT', 'SIGHUP'];
const SIGNAL_EXIT_CODES = { SIGHUP: 129, SIGINT: 130, SIGTERM: 143 };
// Must exceed claude_stop_hook.py's CHILD_TERMINATE_GRACE_SECONDS plus ps/reaping overhead
// so the Python hook can escalate SIGKILL to start_new_session child trees before we SIGKILL it.
const TERMINATE_GRACE_MS = 6000;

function pythonCandidates(platform = process.platform) {
  return platform === 'win32'
    ? [path.join(root, 'venv', 'Scripts', 'python.exe'), 'python']
    : [path.join(root, 'venv', 'bin', 'python'), 'python3', 'python'];
}

// A bare command name must actually run from PATH; otherwise fall back to the next candidate.
function commandRuns(command) {
  const probe = spawnSync(command, ['--version'], { stdio: 'ignore' });
  return !probe.error && probe.status === 0;
}

function findPython(candidates = pythonCandidates(), { exists = fs.existsSync, runs = commandRuns } = {}) {
  return candidates.find(candidate => (candidate.includes(path.sep) ? exists(candidate) : runs(candidate)));
}

function terminateChild(
  child,
  signal = 'SIGTERM',
  { platform = process.platform, runSync = spawnSync, kill = process.kill, group = false } = {},
) {
  if (!child || !child.pid) return;
  if (platform === 'win32') {
    const result = runSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
    if (result && !result.error && result.status === 0) return;
    try {
      child.kill();
    } catch {}
    return;
  }
  const target = group ? -child.pid : child.pid;
  try {
    kill(target, signal);
  } catch {
    if (group) {
      try {
        kill(child.pid, signal);
      } catch {}
    }
  }
}

function runHook(
  python,
  hookScript = path.join(root, 'scripts', 'claude_stop_hook.py'),
  { platform = process.platform, graceMs = TERMINATE_GRACE_MS } = {},
) {
  return new Promise(resolve => {
    const child = spawn(python, [hookScript], {
      cwd: root,
      stdio: 'inherit',
      detached: platform !== 'win32',
    });

    let receivedSignal = null;
    let graceTimer = null;
    let settled = false;

    const finish = code => {
      if (settled) return;
      settled = true;
      if (graceTimer) clearTimeout(graceTimer);
      for (const [sig, listener] of listeners) process.removeListener(sig, listener);
      resolve(code);
    };

    const onSignal = signal => {
      if (receivedSignal) return;
      receivedSignal = signal;
      // Signal the Python child first so its termination handler can reap detached descendants
      // (such as Playwright browsers); escalate to the process group if it does not exit in time.
      terminateChild(child, signal, { platform, group: false });
      if (platform !== 'win32') {
        graceTimer = setTimeout(() => {
          terminateChild(child, 'SIGKILL', { platform, group: true });
        }, graceMs);
        graceTimer.unref();
      }
    };

    const listeners = FORWARDED_SIGNALS.map(signal => {
      const listener = () => onSignal(signal);
      process.on(signal, listener);
      return [signal, listener];
    });

    child.on('error', error => {
      process.stderr.write(`Claude Stop hook failed to start: ${error.message}\n`);
      finish(2);
    });

    child.on('close', (code, childSignal) => {
      if (receivedSignal) {
        if (platform !== 'win32') {
          terminateChild(child, receivedSignal, { platform, group: true });
        }
        finish(SIGNAL_EXIT_CODES[receivedSignal] ?? 143);
        return;
      }
      if (code !== null) {
        finish(code);
        return;
      }
      finish(SIGNAL_EXIT_CODES[childSignal] ?? 2);
    });
  });
}

function main() {
  const python = findPython();
  if (!python) {
    process.stderr.write('Claude Stop hook could not find Python. Run the repository setup task first.\n');
    process.exit(2);
  }
  runHook(python).then(code => process.exit(code));
}

if (require.main === module) main();

module.exports = { TERMINATE_GRACE_MS, commandRuns, findPython, pythonCandidates, runHook, terminateChild };
