#!/usr/bin/env node

const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const root = path.resolve(__dirname, '..');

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

function main() {
  const python = findPython();
  if (!python) {
    process.stderr.write('Claude Stop hook could not find Python. Run the repository setup task first.\n');
    process.exit(2);
  }

  const result = spawnSync(python, [path.join(root, 'scripts', 'claude_stop_hook.py')], {
    cwd: root,
    input: fs.readFileSync(0),
    encoding: 'utf8',
  });

  if (result.stdout) process.stdout.write(result.stdout);
  if (result.stderr) process.stderr.write(result.stderr);
  if (result.error) {
    process.stderr.write(`Claude Stop hook failed to start: ${result.error.message}\n`);
    process.exit(2);
  }
  process.exit(result.status ?? 2);
}

if (require.main === module) main();

module.exports = { commandRuns, findPython, pythonCandidates };
