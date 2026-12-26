// Start one of the Python scripts next to this file with whatever Python 3 this machine has.
//
//   node "<docs>/_run/run.js" maintain_docs.py "<docs>" build
//
// Prompts and manuals print commands once for every machine. Some machines only have `python3`
// (most Linux and WSL installs), some only `python` or the `py` launcher (Windows). This picks the
// interpreter, hands over stdin, stdout and stderr untouched, and exits with the script's status.
// Set UNATTENDED_RUN_PYTHON to use one specific interpreter. The scripts can still be run directly.
'use strict';
const fs = require('node:fs'), path = require('node:path'), childProcess = require('node:child_process');

function fail(message) {
  console.error('unattended-run: ' + message);
  process.exit(2);
}

const [name, ...rest] = process.argv.slice(2);
if (!name) fail('usage: node run.js <script.py> [arguments]');
if (name !== path.basename(name) || !name.endsWith('.py')) fail('run.js starts only the .py scripts in its own directory, got ' + name);
const script = path.join(__dirname, name);
if (!fs.existsSync(script)) fail('no such script: ' + script);

const pinned = process.env.UNATTENDED_RUN_PYTHON;
const candidates = pinned ? [[pinned]]
  : process.platform === 'win32' ? [['python'], ['py', '-3'], ['python3']] : [['python3'], ['python']];
const probe = 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 3)';
const interpreter = candidates.find(function (command) {
  const result = childProcess.spawnSync(command[0], command.slice(1).concat(['-c', probe]), {stdio: 'ignore'});
  return result.error === undefined && result.status === 0;
});
if (interpreter === undefined) {
  fail(pinned ? 'UNATTENDED_RUN_PYTHON=' + pinned + ' is not a working Python 3.8+ interpreter'
    : 'no Python 3.8+ interpreter found (tried ' + candidates.map(function (command) { return command.join(' '); }).join(', ') + ')');
}
// No compiled files: __pycache__ inside the project's _run/ would show up as untracked and make the worktree look dirty.
// -B covers this process, the environment variable covers the Python processes the script starts itself.
const environment = Object.assign({}, process.env, {PYTHONDONTWRITEBYTECODE: '1'});
const result = childProcess.spawnSync(interpreter[0], interpreter.slice(1).concat(['-B', script], rest), {stdio: 'inherit', env: environment});
if (result.error !== undefined) fail('could not start ' + interpreter.join(' ') + ': ' + result.error.message);
process.exit(result.status === null ? 1 : result.status);
