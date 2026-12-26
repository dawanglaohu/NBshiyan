#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local dispatch console bridge launcher and deterministic kernel RPC adapter.

User commands:
  node "<docs>/_run/run.js" bridge.py "<docs>" open [--trust-here] [--no-browser]
  node "<docs>/_run/run.js" bridge.py "<docs>" register-protocol [--scheme unattended]
  node "<docs>/_run/run.js" bridge.py "<docs>" unregister-protocol [--scheme unattended]
  node "<docs>/_run/run.js" bridge.py "<docs>" trust
  node "<docs>/_run/run.js" bridge.py "<docs>" untrust
  node "<docs>/_run/run.js" bridge.py "<docs>" serve [--port 0] [--open]
  node "<docs>/_run/run.js" bridge.py "<docs>" doctor
  node "<docs>/_run/run.js" bridge.py "<docs>" models

The Rust binaries (`unattended-bridge` and `unattended-open`) are built on demand into the
OS user cache directory (never into `<docs>/_run/` or any skill installation root), keeping
both project worktrees and all skill installation roots free of compiled artifacts.
"""
import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from handoff_contract import VERSION, read_json, write_json
from workflow_data import (
    WorkflowError,
    resolve_roots,
    uncommitted_paths,
)
from workflow_state import (
    _inputs,
    bind_and_publish_pr,
    binding_path,
    capture_heads,
    diagnose_repository_remote,
    prepare_task,
    query_branch_prs,
    read_code_reviews,
    read_runtime,
    record_code_review,
    refresh_runtime,
    verify_execution_binding,
)


def _cache_base():
    override = os.environ.get('UNATTENDED_BRIDGE_CACHE_DIR', '').strip()
    if override:
        return Path(override).resolve()
    home = Path.home()
    if sys.platform == 'win32':
        local_app = os.environ.get('LOCALAPPDATA', '').strip()
        base = Path(local_app) if local_app else (home / 'AppData/Local')
        return base / 'unattended-run'
    if sys.platform == 'darwin':
        return home / 'Library/Caches/unattended-run'
    xdg = os.environ.get('XDG_CACHE_HOME', '').strip()
    return (Path(xdg) if xdg else (home / '.cache')) / 'unattended-run'


def _locate_rust_source():
    env_src = os.environ.get('UNATTENDED_BRIDGE_SRC', '').strip()
    if env_src:
        cand = Path(env_src).resolve()
        if (cand / 'Cargo.toml').is_file():
            return cand
    adjacent = HERE.parent / 'native/bridge'
    if (adjacent / 'Cargo.toml').is_file():
        return adjacent
    repo_adj = HERE.parents[1] / 'unattended-run/native/bridge'
    if (repo_adj / 'Cargo.toml').is_file():
        return repo_adj
    home = Path.home()
    roots = []
    skill_env = os.environ.get('CLAUDE_SKILL_DIR', '').strip()
    if skill_env:
        roots.append(Path(skill_env) / 'native/bridge')
    for rel in (
        '.claude/skills/unattended-run/native/bridge',
        '.agents/skills/unattended-run/native/bridge',
        '.codex/skills/unattended-run/native/bridge',
        '.config/opencode/skills/unattended-run/native/bridge',
        '.pi/agent/skills/unattended-run/native/bridge',
        '.grok/skills/unattended-run/native/bridge',
        '.dsh/skills/unattended-run/native/bridge',
        '.ds-bot/skills/unattended-run/native/bridge',
        '.gemini/skills/unattended-run/native/bridge',
        '.gemini/antigravity/skills/unattended-run/native/bridge',
    ):
        roots.append(home / rel)
    for cand in roots:
        if (cand / 'Cargo.toml').is_file():
            return cand
    raise WorkflowError(
        'BRIDGE_SOURCE_MISSING',
        'native/bridge/Cargo.toml',
        'Rust bridge source directory',
        HERE,
        'reinstall unattended-run skill package or set UNATTENDED_BRIDGE_SRC',
    )


def _source_fingerprint(src_dir):
    h = hashlib.sha256()
    for path in sorted(src_dir.rglob('*')):
        if path.is_file() and 'target' not in path.parts:
            rel = path.relative_to(src_dir).as_posix()
            h.update(rel.encode('utf-8') + b'\0')
            h.update(path.read_bytes().replace(b'\r\n', b'\n') + b'\0')
    return h.hexdigest()[:12]


def _find_cargo():
    found = shutil.which('cargo')
    if found:
        return found
    exe = 'cargo.exe' if sys.platform == 'win32' else 'cargo'
    cand = Path.home() / '.cargo/bin' / exe
    if cand.is_file():
        return str(cand)
    return None


def _binary_names():
    if sys.platform == 'win32':
        return ('unattended-bridge.exe', 'unattended-open.exe')
    return ('unattended-bridge', 'unattended-open')


def _install_cached_file(src_path, dest_path):
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest_path.with_name(dest_path.name + '.%d.tmp' % os.getpid())
    shutil.copy2(src_path, tmp_dest)
    if sys.platform != 'win32':
        os.chmod(tmp_dest, 0o755)
    try:
        os.replace(tmp_dest, dest_path)
    except OSError:
        if sys.platform == 'win32' and dest_path.exists():
            # Windows cannot overwrite a running executable directly; rename aside first.
            aside = dest_path.with_name(dest_path.name + '.old.%d' % os.getpid())
            try:
                os.replace(dest_path, aside)
                os.replace(tmp_dest, dest_path)
            except Exception:
                try:
                    tmp_dest.unlink()
                except OSError:
                    pass
                raise
            for old in dest_path.parent.glob(dest_path.name + '.old.*'):
                if old != aside:
                    try:
                        old.unlink()
                    except OSError:
                        pass
        else:
            try:
                tmp_dest.unlink()
            except OSError:
                pass
            raise


def _ensure_native_binaries():
    src_dir = _locate_rust_source()
    fp = _source_fingerprint(src_dir)
    cache_root = _cache_base()
    bridge_name, open_name = _binary_names()
    bin_dir = cache_root / 'bin' / ('%s-%s' % (VERSION, fp))
    cached_bridge = bin_dir / bridge_name
    cached_open = bin_dir / open_name
    if cached_bridge.is_file() and cached_open.is_file():
        return cached_bridge, cached_open

    cargo = _find_cargo()
    if not cargo:
        raise WorkflowError(
            'CARGO_MISSING',
            'cargo',
            'Rust cargo toolchain to compile unattended-bridge',
            src_dir / 'Cargo.toml',
            'install rustup (https://rustup.rs) or set UNATTENDED_BRIDGE_BIN',
        )
    target_dir = cache_root / 'cargo-target'
    target_dir.mkdir(parents=True, exist_ok=True)
    base_cmd = [cargo, 'build', '--release', '--locked', '--manifest-path', str(src_dir / 'Cargo.toml'), '--target-dir', str(target_dir)]
    sys.stderr.write('[unattended-bridge] 首次构建原生执行底座 (%s-%s)...\n' % (VERSION, fp))
    proc = subprocess.run(base_cmd + ['--offline'], capture_output=True, text=True, encoding='utf-8', errors='replace')
    if proc.returncode != 0:
        proc = subprocess.run(base_cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if proc.returncode != 0:
        raise WorkflowError(
            'BRIDGE_BUILD_FAILED',
            'unattended-bridge',
            'cargo build --release --locked exit 0',
            src_dir / 'Cargo.toml',
            proc.stderr.strip()[-600:] or proc.stdout.strip()[-600:],
        )
    built_bridge = target_dir / 'release' / bridge_name
    built_open = target_dir / 'release' / open_name
    if not built_bridge.is_file():
        raise WorkflowError('BRIDGE_ARTIFACT_MISSING', str(built_bridge), bridge_name, target_dir, 'inspect cargo output')
    if not built_open.is_file():
        raise WorkflowError('BRIDGE_ARTIFACT_MISSING', str(built_open), open_name, target_dir, 'inspect cargo output')
    _install_cached_file(built_bridge, cached_bridge)
    _install_cached_file(built_open, cached_open)
    return cached_bridge, cached_open


def ensure_bridge_binary():
    explicit = os.environ.get('UNATTENDED_BRIDGE_BIN', '').strip()
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p
        raise WorkflowError(
            'BRIDGE_BINARY_MISSING',
            explicit,
            'existing executable at UNATTENDED_BRIDGE_BIN',
            explicit,
            'unset UNATTENDED_BRIDGE_BIN or point it to compiled unattended-bridge',
        )
    cached_bridge, _ = _ensure_native_binaries()
    return cached_bridge


def ensure_open_launcher():
    explicit = os.environ.get('UNATTENDED_OPEN_BIN', '').strip()
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p
        raise WorkflowError(
            'OPEN_BINARY_MISSING',
            explicit,
            'existing executable at UNATTENDED_OPEN_BIN',
            explicit,
            'unset UNATTENDED_OPEN_BIN or point it to compiled unattended-open',
        )
    bridge_override = os.environ.get('UNATTENDED_BRIDGE_BIN', '').strip()
    if bridge_override:
        _, open_name = _binary_names()
        sibling = Path(bridge_override).with_name(open_name)
        if sibling.is_file():
            return sibling
    _, cached_open = _ensure_native_binaries()
    return cached_open


def _strip_verbatim_prefix(raw):
    if raw.startswith('\\\\?\\UNC\\'):
        return '\\\\' + raw[8:]
    if raw.startswith('\\\\?\\'):
        return raw[4:]
    return raw


def _canonical_docs_key(docs):
    raw = _strip_verbatim_prefix(os.path.realpath(str(Path(docs))))
    if sys.platform == 'win32':
        raw = os.path.normcase(raw)
    return raw


def docs_id(docs):
    return hashlib.sha256(_canonical_docs_key(docs).encode('utf-8')).hexdigest()[:16]


def _trust_file():
    return _cache_base() / 'trusted-docs.json'


def _atomic_write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.%d.tmp' % os.getpid())
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def _trust_list():
    tf = _trust_file()
    if not tf.is_file():
        return []
    try:
        data = json.loads(tf.read_text(encoding='utf-8'))
    except Exception:
        return []
    if not isinstance(data, dict) or data.get('schemaVersion') != 1:
        return []
    items = data.get('docs')
    if not isinstance(items, list):
        return []
    return [row for row in items if isinstance(row, dict) and isinstance(row.get('path'), str)]


def _normalize_stored_key(path_str):
    clean = _strip_verbatim_prefix(str(path_str))
    if sys.platform == 'win32':
        return clean.replace('/', '\\').lower()
    return clean


def _trust_add(docs, via='cli'):
    key = _canonical_docs_key(docs)
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    items = _trust_list()
    updated = []
    found = False
    for row in items:
        if _normalize_stored_key(row['path']) == key:
            if not found:
                updated.append({'path': key, 'addedAt': now, 'via': via})
                found = True
        else:
            updated.append(row)
    if not found:
        updated.append({'path': key, 'addedAt': now, 'via': via})
    tf = _trust_file()
    _atomic_write_json(tf, {'schemaVersion': 1, 'docs': updated})
    return {'trusted': True, 'path': key, 'via': via, 'file': str(tf)}


def _trust_remove(docs):
    key = _canonical_docs_key(docs)
    items = _trust_list()
    kept = [row for row in items if _normalize_stored_key(row['path']) != key]
    removed = len(kept) != len(items)
    tf = _trust_file()
    if removed or tf.is_file():
        _atomic_write_json(tf, {'schemaVersion': 1, 'docs': kept})
    return {'trusted': False, 'removed': removed, 'path': key, 'file': str(tf)}


def _validate_docs_markers(docs):
    docs = Path(docs)
    if not docs.is_dir():
        return '文档目录不存在：' + str(docs)
    required = (
        docs / 'index.html',
        docs / '_run/run.js',
        docs / '_run/bridge.py',
        docs / '_run/tool-version.json',
    )
    for req in required:
        if not req.is_file():
            return '缺少合法文档目录标记文件：' + str(req)
    try:
        tv = json.loads((docs / '_run/tool-version.json').read_text(encoding='utf-8-sig'))
    except Exception as exc:
        return 'tool-version.json 无法解析：' + str(exc)
    if not isinstance(tv, dict) or not isinstance(tv.get('version'), str) or not tv['version'].strip():
        return 'tool-version.json 缺少有效的 version 字段'
    files_obj = tv.get('files')
    if not isinstance(files_obj, dict) or 'bridge.py' not in files_obj or 'run.js' not in files_obj:
        return 'tool-version.json 缺少 unattended-run 运行时签名字段'
    return None


def _pid_alive(pid):
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    if sys.platform == 'win32':
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _probe_health(host, port, expected_docs_id, timeout=1.5):
    if host not in ('127.0.0.1', 'localhost'):
        return None
    try:
        port_int = int(port)
    except Exception:
        return None
    if port_int <= 0 or port_int > 65535:
        return None
    conn = None
    try:
        conn = http.client.HTTPConnection('127.0.0.1', port_int, timeout=timeout)
        conn.request('GET', '/api/health', headers={'Host': '127.0.0.1:%d' % port_int, 'Connection': 'close'})
        resp = conn.getresponse()
        body = resp.read(4096)
        if resp.status != 200:
            return None
        data = json.loads(body.decode('utf-8'))
        if (
            isinstance(data, dict)
            and data.get('app') == 'unattended-bridge'
            and data.get('docsId') == expected_docs_id
        ):
            return data
    except Exception:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return None


def _try_reuse_instance(ready_file, expected_docs_id):
    if not ready_file.is_file():
        return None
    try:
        info = json.loads(ready_file.read_text(encoding='utf-8'))
    except Exception:
        return None
    if not isinstance(info, dict):
        return None
    port = info.get('port')
    host = info.get('host', '127.0.0.1')
    health = _probe_health(host, port, expected_docs_id)
    if not health:
        return None
    url = info.get('url') or ('http://127.0.0.1:%d/#%%E4%%BA%%A4%%E6%%8E%%A5%%E5%%8F%%B0' % int(port))
    return {
        'status': 'reused',
        'reused': True,
        'host': '127.0.0.1',
        'port': int(port),
        'pid': info.get('pid'),
        'url': url,
        'docsId': expected_docs_id,
        'version': health.get('version'),
    }


def _kill_process_quiet(proc):
    try:
        if sys.platform == 'win32':
            subprocess.run(
                ['taskkill', '/T', '/F', '/PID', str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=0x08000000,
                timeout=5,
            )
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _read_log_tail(log_file, max_chars=800):
    try:
        if log_file.is_file():
            text = log_file.read_text(encoding='utf-8', errors='replace')
            return text[-max_chars:].strip()
    except Exception:
        pass
    return ''


def _emit_json(payload):
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace', newline='\n')
        except Exception:
            pass
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def _maybe_open_browser(url, no_browser=False):
    if no_browser or os.environ.get('UNATTENDED_NO_BROWSER', '').strip() == '1':
        return False
    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False


def _acquire_open_lock(lock_file, ready_file, expected_docs_id, timeout_sec=30.0):
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_sec
    my_pid = os.getpid()
    while True:
        try:
            fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                payload = json.dumps({'pid': my_pid, 'startedAt': time.time()}).encode('utf-8')
                os.write(fd, payload)
            finally:
                os.close(fd)
            return ('acquired', None)
        except FileExistsError:
            reused = _try_reuse_instance(ready_file, expected_docs_id)
            if reused is not None:
                return ('reused', reused)
            stale = False
            try:
                raw = lock_file.read_text(encoding='utf-8')
                meta = json.loads(raw)
                holder_pid = meta.get('pid')
                started_at = float(meta.get('startedAt', 0))
                if (time.time() - started_at) > 60.0 or (holder_pid and not _pid_alive(holder_pid)):
                    stale = True
            except Exception:
                try:
                    if (time.time() - lock_file.stat().st_mtime) > 60.0:
                        stale = True
                except OSError:
                    stale = False
            if stale:
                try:
                    lock_file.unlink()
                except OSError:
                    pass
                continue
            if time.monotonic() >= deadline:
                return ('timeout', None)
            time.sleep(0.15)


def _release_open_lock(lock_file):
    try:
        if lock_file.is_file():
            meta = json.loads(lock_file.read_text(encoding='utf-8'))
            if meta.get('pid') == os.getpid():
                lock_file.unlink()
    except Exception:
        try:
            lock_file.unlink()
        except OSError:
            pass


def _cmd_open(docs, trust_here=False, no_browser=False):
    err = _validate_docs_markers(docs)
    if err:
        sys.stderr.write('INVALID_DOCS_DIR: %s\n' % err)
        return 2
    if trust_here:
        _trust_add(docs, via='open')

    expected_id = docs_id(docs)
    local_dir = docs / '_run/local'
    ready_file = local_dir / 'bridge.json'
    lock_file = local_dir / 'bridge.lock'
    log_file = local_dir / 'bridge.log'

    reused = _try_reuse_instance(ready_file, expected_id)
    if reused is not None:
        reused['browserOpened'] = _maybe_open_browser(reused['url'], no_browser=no_browser)
        _emit_json(reused)
        return 0

    state, payload = _acquire_open_lock(lock_file, ready_file, expected_id, timeout_sec=30.0)
    if state == 'reused':
        payload['browserOpened'] = _maybe_open_browser(payload['url'], no_browser=no_browser)
        _emit_json(payload)
        return 0
    if state != 'acquired':
        sys.stderr.write('BRIDGE_LOCK_TIMEOUT: 等待其他实例启动超时（30s）\n')
        return 1

    try:
        reused2 = _try_reuse_instance(ready_file, expected_id)
        if reused2 is not None:
            reused2['browserOpened'] = _maybe_open_browser(reused2['url'], no_browser=no_browser)
            _emit_json(reused2)
            return 0

        if ready_file.is_file():
            try:
                ready_file.unlink()
            except OSError:
                pass

        try:
            bin_path = ensure_bridge_binary()
        except WorkflowError as exc:
            diag = exc.diagnostic or {}
            sys.stderr.write('%s: %s (%s)\n' % (diag.get('code', 'WORKFLOW_ERROR'), diag.get('missing', exc), diag.get('retry', '')))
            return 2

        run_js = HERE / 'run.js'
        cmd = [
            str(bin_path),
            'serve',
            '--docs', str(docs),
            '--bridge-py', str(Path(__file__).resolve()),
            '--run-js', str(run_js),
            '--port', '0',
            '--ready-file', str(ready_file),
        ]
        local_dir.mkdir(parents=True, exist_ok=True)
        popen_kw = {
            'cwd': str(docs),
            'stdin': subprocess.DEVNULL,
            'close_fds': True,
        }
        if sys.platform == 'win32':
            # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP (never DETACHED_PROCESS!)
            popen_kw['creationflags'] = 0x08000000 | 0x00000200
        else:
            popen_kw['start_new_session'] = True

        with log_file.open('ab') as log_fp:
            popen_kw['stdout'] = log_fp
            popen_kw['stderr'] = log_fp
            proc = subprocess.Popen(cmd, **popen_kw)

        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            rc = proc.poll()
            if rc is not None:
                tail = _read_log_tail(log_file)
                sys.stderr.write('BRIDGE_START_FAILED: serve 进程提前退出 (code=%s)%s\n' % (rc, (': ' + tail) if tail else ''))
                return 1
            if ready_file.is_file():
                try:
                    info = json.loads(ready_file.read_text(encoding='utf-8'))
                except Exception:
                    info = None
                if isinstance(info, dict) and info.get('pid') == proc.pid and info.get('port'):
                    health = _probe_health(info.get('host', '127.0.0.1'), info['port'], expected_id)
                    if health:
                        url = info.get('url') or ('http://127.0.0.1:%d/#%%E4%%BA%%A4%%E6%%8E%%A5%%E5%%8F%%B0' % int(info['port']))
                        out = {
                            'status': 'started',
                            'reused': False,
                            'host': '127.0.0.1',
                            'port': int(info['port']),
                            'pid': proc.pid,
                            'url': url,
                            'docsId': expected_id,
                            'version': health.get('version'),
                            'logFile': str(log_file),
                            'browserOpened': _maybe_open_browser(url, no_browser=no_browser),
                        }
                        _emit_json(out)
                        return 0
            time.sleep(0.1)

        _kill_process_quiet(proc)
        tail = _read_log_tail(log_file)
        sys.stderr.write('BRIDGE_START_TIMEOUT: 等待 serve 就绪超时（30s）%s\n' % ((': ' + tail) if tail else ''))
        return 1
    finally:
        _release_open_lock(lock_file)


SCHEME_RE = re.compile(r'^[a-z][a-z0-9+.-]{1,31}$')


def _validate_scheme(scheme):
    if not isinstance(scheme, str) or not SCHEME_RE.match(scheme):
        raise ValueError('无效的 URL 协议名（仅允许小写字母开头、长度 2–32 的 [a-z0-9+.-]）：' + str(scheme))
    return scheme


def _macos_protocol_assets(scheme, stable_bin):
    esc_bin = str(stable_bin).replace('\\', '\\\\').replace('"', '\\"')
    applescript = (
        'on open location this_URL\n'
        '  do shell script "\\"%s\\" " & quoted form of this_URL & " >/dev/null 2>&1 &"\n'
        'end open location\n' % esc_bin
    )
    app_name = 'UnattendedRun.app' if scheme == 'unattended' else ('UnattendedRun-%s.app' % scheme)
    bundle_id = 'local.unattended-run.protocol.' + re.sub(r'[^a-z0-9-]', '-', scheme)
    return {'applescript': applescript, 'appName': app_name, 'bundleId': bundle_id}


def _linux_desktop_entry(scheme, stable_bin):
    esc_bin = str(stable_bin).replace('\\', '\\\\').replace('"', '\\"')
    return (
        '[Desktop Entry]\n'
        'Type=Application\n'
        'Name=Unattended Run Console (%s)\n'
        'Exec="%s" %%u\n'
        'Terminal=false\n'
        'NoDisplay=true\n'
        'MimeType=x-scheme-handler/%s;\n'
        % (scheme, esc_bin, scheme)
    )


def _xdg_applications_dir():
    xdg = os.environ.get('XDG_DATA_HOME', '').strip()
    base = Path(xdg) if xdg else (Path.home() / '.local/share')
    return base / 'applications'


def _delete_reg_tree(winreg_mod, root_key, subkey_path):
    try:
        key = winreg_mod.OpenKey(root_key, subkey_path, 0, winreg_mod.KEY_ALL_ACCESS)
    except FileNotFoundError:
        return False
    try:
        while True:
            try:
                child = winreg_mod.EnumKey(key, 0)
            except OSError:
                break
            _delete_reg_tree(winreg_mod, root_key, subkey_path + '\\' + child)
    finally:
        winreg_mod.CloseKey(key)
    winreg_mod.DeleteKey(root_key, subkey_path)
    return True


def _cmd_register_protocol(docs, scheme='unattended'):
    try:
        scheme = _validate_scheme(scheme)
    except ValueError as exc:
        sys.stderr.write('INVALID_SCHEME: %s\n' % exc)
        return 2
    err = _validate_docs_markers(docs)
    if err:
        sys.stderr.write('INVALID_DOCS_DIR: %s\n' % err)
        return 2

    try:
        open_bin = ensure_open_launcher()
    except WorkflowError as exc:
        diag = exc.diagnostic or {}
        sys.stderr.write('%s: %s (%s)\n' % (diag.get('code', 'WORKFLOW_ERROR'), diag.get('missing', exc), diag.get('retry', '')))
        return 2

    stable_bin = _cache_base() / 'bin' / open_bin.name
    _install_cached_file(open_bin, stable_bin)
    reg_info = {}

    if sys.platform == 'win32':
        import winreg
        base_key = 'Software\\Classes\\' + scheme
        cmd_val = '"%s" "%%1"' % str(stable_bin)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key) as k:
            winreg.SetValueEx(k, '', 0, winreg.REG_SZ, 'URL:Unattended Run Console Protocol')
            winreg.SetValueEx(k, 'URL Protocol', 0, winreg.REG_SZ, '')
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key + '\\DefaultIcon') as k:
            winreg.SetValueEx(k, '', 0, winreg.REG_SZ, '"%s",0' % str(stable_bin))
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key + '\\shell\\open\\command') as k:
            winreg.SetValueEx(k, '', 0, winreg.REG_SZ, cmd_val)
        reg_info = {'platform': 'windows', 'registryKey': 'HKCU\\' + base_key, 'command': cmd_val}
    elif sys.platform == 'darwin':
        assets = _macos_protocol_assets(scheme, stable_bin)
        app_dir = Path.home() / 'Applications' / assets['appName']
        app_dir.parent.mkdir(parents=True, exist_ok=True)
        if app_dir.exists():
            shutil.rmtree(app_dir)
        tmp_scpt = _cache_base() / ('register-%s.applescript' % scheme)
        tmp_scpt.parent.mkdir(parents=True, exist_ok=True)
        tmp_scpt.write_text(assets['applescript'], encoding='utf-8')
        try:
            subprocess.run(['osacompile', '-o', str(app_dir), str(tmp_scpt)], check=True)
        finally:
            try:
                tmp_scpt.unlink()
            except OSError:
                pass
        plist = app_dir / 'Contents/Info.plist'
        subprocess.run(['plutil', '-replace', 'CFBundleIdentifier', '-string', assets['bundleId'], str(plist)], check=True)
        url_types = json.dumps([{'CFBundleURLName': 'Unattended Run Console', 'CFBundleURLSchemes': [scheme]}])
        subprocess.run(['plutil', '-replace', 'CFBundleURLTypes', '-json', url_types, str(plist)], check=True)
        lsreg = '/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister'
        if os.path.isfile(lsreg):
            subprocess.run([lsreg, '-f', str(app_dir)], check=False)
        reg_info = {'platform': 'macos', 'appPath': str(app_dir), 'bundleId': assets['bundleId']}
    else:
        apps_dir = _xdg_applications_dir()
        apps_dir.mkdir(parents=True, exist_ok=True)
        desktop_file = apps_dir / ('%s.desktop' % scheme)
        desktop_file.write_text(_linux_desktop_entry(scheme, stable_bin), encoding='utf-8')
        xdg_mime_ok = False
        if shutil.which('xdg-mime'):
            r = subprocess.run(['xdg-mime', 'default', desktop_file.name, 'x-scheme-handler/' + scheme], capture_output=True)
            xdg_mime_ok = r.returncode == 0
        if shutil.which('update-desktop-database'):
            subprocess.run(['update-desktop-database', str(apps_dir)], capture_output=True)
        reg_info = {'platform': 'linux', 'desktopFile': str(desktop_file), 'xdgMimeOk': xdg_mime_ok}

    trust_res = _trust_add(docs, via='register')
    out = {
        'status': 'registered',
        'scheme': scheme,
        'launcher': str(stable_bin),
        'registration': reg_info,
        'trusted': trust_res,
        'note': '首次从浏览器点击离线页「⚡ 启动在线交接台」时，浏览器会弹出外部协议确认框；点击允许后即可一键唤醒在线交接台。',
    }
    _emit_json(out)
    return 0


def _cmd_unregister_protocol(scheme='unattended'):
    try:
        scheme = _validate_scheme(scheme)
    except ValueError as exc:
        sys.stderr.write('INVALID_SCHEME: %s\n' % exc)
        return 2
    removed = False
    detail = {}
    if sys.platform == 'win32':
        import winreg
        base_key = 'Software\\Classes\\' + scheme
        removed = _delete_reg_tree(winreg, winreg.HKEY_CURRENT_USER, base_key)
        detail = {'platform': 'windows', 'registryKey': 'HKCU\\' + base_key}
    elif sys.platform == 'darwin':
        app_name = 'UnattendedRun.app' if scheme == 'unattended' else ('UnattendedRun-%s.app' % scheme)
        app_dir = Path.home() / 'Applications' / app_name
        if app_dir.exists():
            shutil.rmtree(app_dir)
            removed = True
        detail = {'platform': 'macos', 'appPath': str(app_dir)}
    else:
        apps_dir = _xdg_applications_dir()
        desktop_file = apps_dir / ('%s.desktop' % scheme)
        if desktop_file.is_file():
            desktop_file.unlink()
            removed = True
        if shutil.which('update-desktop-database'):
            subprocess.run(['update-desktop-database', str(apps_dir)], capture_output=True)
        detail = {'platform': 'linux', 'desktopFile': str(desktop_file)}
    out = {'status': 'unregistered', 'scheme': scheme, 'removed': removed, 'registration': detail}
    _emit_json(out)
    return 0


# ---------- Kernel RPC helpers (called by Rust `KernelClient`) ----------

def _manual_intents_path(docs):
    return Path(docs).resolve() / '_run/local/manual-intents.json'


def _read_manual_intents(docs):
    raw = read_json(_manual_intents_path(docs), {})
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if v in ('doing', 'review')}


def _write_manual_intents(docs, updates=None, reset=False):
    path = _manual_intents_path(docs)
    cur = {} if reset else _read_manual_intents(docs)
    if isinstance(updates, dict):
        for k, v in updates.items():
            if v in ('doing', 'review'):
                cur[str(k)] = str(v)
            else:
                cur.pop(str(k), None)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    os.replace(tmp, path)
    return cur


def _resolve_in_flight_worktree_contract(main_docs, wt_docs, task_id, main_contract_hash=None):
    """If an unmerged task branch completed an authorized in-worktree contract revision (`begin/sync/verify`),
    return its verified contract bundle ONLY when:
      1) `wt_docs` exists and is distinct from `main_docs`;
      2) `wt_docs/_run/task-bindings/<task_id>.json` records a non-empty `contractHash` different from `main_contract_hash`;
      3) `wt_docs/_run/task-reviews.json` has an entry for `task_id` with `verdict == "pass"` AND `contractHash == wt_b_hash`
         (never matching historical pass entries from older contracts);
      4) `maintain_docs.state(wt_docs)` confirms `contracts[task_id]['hash'] == wt_b_hash`.
    """
    main_p = Path(main_docs).resolve()
    wt_p = Path(wt_docs).resolve()
    if not wt_p.is_dir() or wt_p == main_p:
        return None
    wt_b_file = wt_p / '_run/task-bindings' / (task_id + '.json')
    if not wt_b_file.is_file():
        return None
    wt_b = read_json(wt_b_file, {}) or {}
    wt_b_hash = str(wt_b.get('contractHash') or '').strip()
    if not wt_b_hash or (main_contract_hash and wt_b_hash == main_contract_hash):
        return None
    wt_reviews = read_json(wt_p / '_run/task-reviews.json', {}) or {}
    rev_entry = wt_reviews.get(task_id) if isinstance(wt_reviews, dict) else None
    if not isinstance(rev_entry, dict):
        return None
    if rev_entry.get('verdict') != 'pass' or rev_entry.get('contractHash') != wt_b_hash:
        return None
    import handoff_contract as hc
    import maintain_docs
    try:
        wt_data, wt_checked = maintain_docs.state(wt_p)
        wt_ready = hc.readiness(wt_p, wt_checked)
    except Exception:
        return None
    wt_contract = ((wt_checked.get('contracts') or {}).get(task_id)) or None
    if not isinstance(wt_contract, dict) or wt_contract.get('hash') != wt_b_hash:
        return None
    cited_contract = json.loads(json.dumps(wt_contract))
    for reference in (cited_contract.get('context') or {}).get('sectionRefs') or []:
        if isinstance(reference, dict):
            reference.pop('content', None)
    task_row = next((t for t in (wt_data.get('tasks') or []) if t.get('id') == task_id), None)
    return {
        'hash': wt_b_hash,
        'contract': cited_contract,
        'effectivePaths': (wt_checked.get('effectivePaths') or {}).get(task_id),
        'readiness': (wt_ready or {}).get(task_id),
        'taskRow': task_row,
    }


def _parse_docs_data_js(data_js):
    raw = data_js.read_text(encoding='utf-8')
    prefix = 'window.DOCS = '
    idx = raw.find(prefix)
    if idx < 0:
        raise ValueError('docs-data.js 格式非法')
    body = raw[idx + len(prefix):].strip()
    if body.endswith(';'):
        body = body[:-1]
    return json.loads(body)


def _fast_forward_main_checkout(project_root, docs, base_branch, required_commit=None):
    """Explicitly fast-forward `project_root` from `origin <base_branch>`, verify `required_commit` is an ancestor
    of `HEAD`, and rebuild gitignored projections (`docs-data.js`, `_run/dispatch.json`) while keeping `git status` clean."""
    import build_docs
    from workflow_data import refresh_unchanged
    project_root = Path(project_root).resolve()
    docs = Path(docs).resolve()
    refresh_unchanged(project_root)
    pull_env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='never')
    pull_err = ''
    diverged = False
    try:
        p1 = subprocess.run(
            ['git', '-C', str(project_root), '-c', 'http.lowSpeedLimit=100', '-c', 'http.lowSpeedTime=5', 'pull', '--ff-only', 'origin', base_branch],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', errors='replace', env=pull_env, timeout=20,
        )
        if p1.returncode != 0:
            pull_err = (p1.stderr or p1.stdout or '').strip()
            f_proc = subprocess.run(
                ['git', '-C', str(project_root), '-c', 'http.lowSpeedLimit=100', '-c', 'http.lowSpeedTime=5', 'fetch', '--no-tags', 'origin', base_branch],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', errors='replace', env=pull_env, timeout=20,
            )
            if f_proc.returncode == 0:
                m_proc = subprocess.run(
                    ['git', '-C', str(project_root), 'merge', '--ff-only', 'FETCH_HEAD'],
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', errors='replace', env=pull_env, timeout=15,
                )
                if m_proc.returncode == 0:
                    pull_err = ''
                else:
                    # origin is reachable, yet HEAD cannot fast-forward to it: the checkout diverged or is blocked by local changes.
                    pull_err = (m_proc.stderr or m_proc.stdout or pull_err).strip()
                    diverged = True
    except Exception as exc:
        pull_err = str(exc)
    if diverged:
        return False, pull_err or 'MAIN_FAST_FORWARD_FAILED'

    if required_commit and re.fullmatch(r'[0-9a-f]{40,64}', str(required_commit)):
        anc = subprocess.run(
            ['git', '-C', str(project_root), 'merge-base', '--is-ancestor', str(required_commit), 'HEAD'],
            capture_output=True, timeout=15,
        )
        if anc.returncode != 0:
            return False, pull_err

    try:
        build_docs.rebuild_ignored_projections(docs)
    except Exception:
        pass
    return True, ''


def _merge_worktree_code_reviews_into_main(main_docs, wt_docs, task_id=None):
    """Atomically merge verified `code-reviews.json` records from `wt_docs` back into `main_docs` (deduplicated by `recordId` and identity key)
    before a merged task worktree is cleaned up, so review history never disappears with the worktree."""
    from workflow_data import SCHEMA_VERSION, atomic_publish, derived_id, encode
    main_p = Path(main_docs).resolve()
    wt_p = Path(wt_docs).resolve()
    if not wt_p.is_dir() or wt_p == main_p or not (wt_p / '_run/code-reviews.json').is_file():
        return 0
    try:
        wt_recs = read_code_reviews(wt_p, stored=True).get('records') or []
        main_recs = read_code_reviews(main_p, stored=True).get('records') or []
    except Exception:
        return 0
    seen_ids = {r.get('recordId') for r in main_recs if isinstance(r, dict)}
    seen_keys = {
        tuple(r.get(k) for k in ('taskId', 'contractHash', 'head', 'round'))
        for r in main_recs if isinstance(r, dict)
    }
    added = []
    for r in wt_recs:
        if not isinstance(r, dict):
            continue
        if task_id and r.get('taskId') != task_id:
            continue
        rid = r.get('recordId')
        k = tuple(r.get(fld) for fld in ('taskId', 'contractHash', 'head', 'round'))
        if rid in seen_ids or k in seen_keys:
            continue
        seen_ids.add(rid)
        seen_keys.add(k)
        added.append(r)
    if not added:
        return 0
    merged_obj = {'schemaVersion': SCHEMA_VERSION, 'records': main_recs + added}
    tx = derived_id('merge-crev-', task_id or 'all', str(len(merged_obj['records'])), added[-1].get('recordId') or '')
    atomic_publish(main_p, tx, {main_p / '_run/code-reviews.json': encode(merged_obj)})
    return len(added)


def _load_docs_payload(docs):
    import build_docs
    import maintain_docs
    docs = Path(docs).resolve()
    data_js = docs / 'docs-data.js'
    if not data_js.is_file():
        maintain_docs.build(docs)
    payload = _parse_docs_data_js(data_js)
    try:
        live_sv = maintain_docs.source_version(docs)
        disk_sl_exists = (docs / '_run/style-ledger.json').is_file()
        disk_br_dir = docs / '_run/batch-records'
        disk_br_count = len(list(disk_br_dir.glob('*.json'))) if disk_br_dir.is_dir() else 0
        payload_br_count = len(payload.get('batchRecords') or {})
        if (
            (live_sv and payload.get('sourceVersion') != live_sv)
            or (disk_sl_exists and not payload.get('styleLedger'))
            or (disk_br_count != payload_br_count)
        ):
            if build_docs.rebuild_ignored_projections(docs) == 0 and data_js.is_file():
                payload = _parse_docs_data_js(data_js)
    except Exception:
        pass
    task_ids = [t['id'] for t in (payload.get('data', {}).get('tasks') or [])]
    if not (docs / '_run/runtime-state.json').is_file():
        try:
            refresh_runtime(docs, 'bridge-init-%d' % int(time.time()))
        except Exception:
            pass
    runtime = read_runtime(docs, task_ids)
    manual_intents = _read_manual_intents(docs)

    # Project live worktree heads, code-review records, and task note snapshots without rebuilding docs-data.js
    roots = resolve_roots(docs)
    if isinstance(payload.get('pres'), dict) and isinstance(payload['pres'].get('handoff'), dict):
        payload['pres']['handoff']['projectRoot'] = roots['projectRoot'].replace(chr(92), '/')
        payload['pres']['handoff']['docsPath'] = docs.as_posix()
    try:
        docs_rel = docs.relative_to(Path(roots['projectRoot'])).as_posix()
    except ValueError:
        docs_rel = payload.get('docsRelative') or '.'
    import build_docs
    ctx_files = dict(payload.get('contextFiles') or {})
    main_reviews = (read_code_reviews(docs).get('records') or []) if docs.is_dir() else []
    latest_runs_map = (_load_console_sched_inputs(docs).get('latestRuns') or {}) if docs.is_dir() else {}

    for task in payload.get('data', {}).get('tasks') or []:
        tid = task['id']
        cur = (runtime.get('tasks') or {}).get(tid) or {}
        binding = cur.get('binding') or {}
        if cur.get('githubState') == 'MERGED':
            t_docs = docs
            manual_intents.pop(tid, None)
        elif binding.get('worktree'):
            t_docs = Path(binding['worktree']) / ('' if docs_rel == '.' else docs_rel)
        else:
            continue
        if t_docs.is_dir():
            snaps = build_docs.read_code_refs(t_docs, [dict(task)])
            if tid in snaps:
                ctx_files['图谱/任务/' + tid + '.md'] = snaps[tid]
            if cur.get('githubState') != 'MERGED':
                wt_b_file = t_docs / '_run/task-bindings' / (tid + '.json')
                if wt_b_file.is_file():
                    wt_b = read_json(wt_b_file, {}) or {}
                    if wt_b.get('prState') == 'created' and isinstance(wt_b.get('pr'), int) and wt_b['pr'] > 0:
                        binding['prState'] = 'created'
                        binding['pr'] = wt_b['pr']
                        cur['pr'] = wt_b['pr']
                main_c_hash = (((payload.get('handoff') or {}).get('contracts') or {}).get(tid) or {}).get('hash')
                short_c_hash = main_c_hash if (main_c_hash and binding.get('contractHash') == main_c_hash) else None
                wt_rev_contract = _resolve_in_flight_worktree_contract(docs, t_docs, tid, short_c_hash)
                if wt_rev_contract:
                    binding['contractHash'] = wt_rev_contract['hash']
                    cur['contractHash'] = wt_rev_contract['hash']
                    ho_obj = payload.setdefault('handoff', {})
                    ho_obj.setdefault('contracts', {})[tid] = wt_rev_contract['contract']
                    if wt_rev_contract['effectivePaths'] is not None:
                        ho_obj.setdefault('effectivePaths', {})[tid] = wt_rev_contract['effectivePaths']
                    if wt_rev_contract['readiness'] is not None:
                        ho_obj.setdefault('readiness', {})[tid] = wt_rev_contract['readiness']
                    t_row = wt_rev_contract.get('taskRow')
                    if isinstance(t_row, dict):
                        for fld in ('title', 'input', 'output', 'accept', 'deps', 'edges', 'est', 'module'):
                            if fld in t_row:
                                task[fld] = t_row[fld]
                wt_heads = (read_json(t_docs / '_run/task-heads.json', {}) or {}).get('tasks') or {}
                h_rec = wt_heads.get(tid) or {}
                if isinstance(h_rec.get('head'), str) and len(h_rec['head']) >= 40:
                    binding['head'] = h_rec['head']
                    binding.pop('proofState', None)
                    cur['head'] = h_rec['head']
                    diag_code = (cur.get('diagnostic') or {}).get('code') if isinstance(cur.get('diagnostic'), dict) else None
                    if cur.get('githubState') == 'unknown' and diag_code in ('LOCAL_HEAD_MISSING', 'LOCAL_HEAD_STALE'):
                        cur['githubState'] = 'PR_OPEN' if binding.get('pr') else 'uncreated'
                        cur['diagnostic'] = None
                if tid not in manual_intents:
                    lr_info = latest_runs_map.get(tid) or {}
                    if binding.get('pr') or lr_info.get('role') == 'review' or cur.get('status') == 'review':
                        manual_intents[tid] = 'review'
                        cur['status'] = 'review'
                    else:
                        manual_intents[tid] = 'doing'
                        cur['status'] = 'doing'
                wt_revs = read_code_reviews(t_docs).get('records') or []
                seen_ids = set()
                merged_revs = []
                for r in wt_revs + main_reviews:
                    rid = r.get('recordId')
                    if r.get('taskId') == tid and rid not in seen_ids:
                        seen_ids.add(rid)
                        merged_revs.append(r)
                c_hash = binding.get('contractHash')
                cur_head = binding.get('head')
                cur['hasPriorRework'] = any(r.get('verdict') == 'rework' for r in merged_revs)
                exact_revs = [r for r in merged_revs if r.get('contractHash') == c_hash and r.get('head') == cur_head]
                rework_revs = [r for r in merged_revs if r.get('contractHash') == c_hash and r.get('verdict') == 'rework']
                latest_exact = max(exact_revs, key=lambda r: r.get('round', 0)) if exact_revs else None
                latest_rework = max(rework_revs, key=lambda r: r.get('round', 0)) if rework_revs else None
                active_rev = latest_exact or latest_rework
                if not active_rev and merged_revs and merged_revs[-1].get('verdict') == 'rework':
                    active_rev = merged_revs[-1]
                if active_rev:
                    cur['reviewRound'] = active_rev.get('round', 0) if active_rev.get('contractHash') == c_hash else 0
                    cur['reviewRecordId'] = active_rev.get('recordId')
                    cur['reviewTargetHead'] = active_rev.get('head')
                    cur['reviewVerdict'] = latest_exact.get('verdict') if latest_exact else None
                    is_rework = active_rev.get('verdict') == 'rework'
                    cur['reworkItems'] = list(active_rev.get('reworkItems') or []) if is_rework else []
                    cur['reviewEvidence'] = list(active_rev.get('evidence') or [])[:8] if is_rework else []
                    cur['reworkPrompt'] = resolve_task_rework_prompt(docs, t_docs, tid, active_rev) if is_rework else ''
                    if cur['reviewVerdict'] == 'doc-issue':
                        evidence = active_rev['evidence']
                        issues = [line for line in evidence if 'doc-issue' in line.lower()]
                        details = active_rev.get('reworkItems') or active_rev.get('findings') or active_rev.get('summary') or issues or evidence
                        cur['reviewEvidence'] = [str(item) for item in details] if isinstance(details, list) else [str(details)]

    payload['runtime'] = runtime
    payload['progress'] = {k: v['status'] for k, v in (runtime.get('tasks') or {}).items()}
    payload['contextFiles'] = ctx_files
    maint = {'pendingTasks': [], 'needsReview': sorted(read_json(docs / '_run/revalidation.json', {}))}
    marker_file = docs / '_run/maintenance.js'
    if marker_file.is_file():
        mraw = marker_file.read_text(encoding='utf-8')
        mp = 'window.MAINTENANCE = '
        mi = mraw.find(mp)
        if mi >= 0:
            mb = mraw[mi + len(mp):].strip().rstrip(';')
            maint = json.loads(mb)
    return payload, maint, roots, manual_intents


def _eval_prompt_engine(payload, maint, js_snippet, manual_intents=None, extra=None):
    engine_path = HERE / 'prompt_engine.js'
    task_count = len(((payload or {}).get('data') or {}).get('tasks') or [])
    vm_init_ms = max(25000, task_count * 250)
    vm_exec_ms = max(30000, task_count * 350)
    proc_timeout_s = max(60, int((vm_init_ms + vm_exec_ms) / 1000) + 15)
    slim_payload = dict(payload or {})
    slim_payload['groups'] = []
    slim_payload['index'] = {}
    wrapper = (
        "const fs=require('node:fs'),vm=require('node:vm');\n"
        "const inp=JSON.parse(fs.readFileSync(0,'utf8'));\n"
        "const pgJson=JSON.stringify(inp.intents||{});\n"
        "const extra=inp.extra||{};\n"
        "const laneVal=extra.windowCount?String(extra.windowCount):null;\n"
        "const modeVal=extra.scheduleMode?String(extra.scheduleMode):null;\n"
        "const ctx={D:inp.payload,DT:inp.payload.data,PR:inp.payload.pres,EXTRA:extra,window:{MAINTENANCE:inp.maint},"
        "localStorage:{getItem:(k)=>{const s=String(k||'');if(s.endsWith('/progress')||s.endsWith('_progress'))return pgJson;"
        "if(s.endsWith('/lanes'))return laneVal;if(s.endsWith('/sched-mode'))return modeVal;return null;},setItem:()=>{}},esc:String};\n"
        "vm.createContext(ctx,{codeGeneration:{strings:false,wasm:false}});\n"
        "vm.runInContext(fs.readFileSync(%s,'utf8'),ctx,{timeout:%d});\n"
        "const out=vm.runInContext(%s,ctx,{timeout:%d});\n"
        "process.stdout.write(JSON.stringify(out));\n"
    ) % (json.dumps(str(engine_path)), vm_init_ms, json.dumps(js_snippet), vm_exec_ms)
    res = subprocess.run(
        ['node', '-e', wrapper],
        input=json.dumps({'payload': slim_payload, 'maint': maint, 'intents': manual_intents or {}, 'extra': extra or {}}, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding='utf-8',
        timeout=proc_timeout_s,
    )
    if res.returncode != 0:
        raise RuntimeError('prompt_engine evaluation failed: ' + (res.stderr.strip() or res.stdout.strip()))
    return json.loads(res.stdout)


def _load_console_sched_inputs(docs):
    local_dir = Path(docs).resolve() / '_run/local'
    cfg = read_json(local_dir / 'console-config.json', {}) or {}
    raw_mc = cfg.get('maxConcurrency', 2)
    try:
        win_n = max(1, min(6, int(raw_mc)))
    except Exception:
        win_n = 2
    mode = cfg.get('scheduleMode')
    if mode not in ('checkpoint_first', 'rolling'):
        mode = 'checkpoint_first'
    latest_runs = {}
    runs_dir = local_dir / 'runs'
    if runs_dir.is_dir():
        for entry in runs_dir.iterdir():
            meta_p = entry / 'meta.json'
            if not meta_p.is_file():
                continue
            rec = read_json(meta_p, None)
            if not isinstance(rec, dict):
                continue
            tid = rec.get('taskId')
            if not isinstance(tid, str) or not tid:
                continue
            phase = str(rec.get('phase') or '')
            fin_raw = rec.get('finishedAt')
            is_act = 1 if (phase in ('preparing', 'running', 'verifying') or fin_raw is None) else 0
            fin_val = (1 << 62) if fin_raw is None else int(fin_raw or 0)
            key = (int(rec.get('startedAt') or 0), is_act, fin_val, str(rec.get('runId') or ''))
            prev = latest_runs.get(tid)
            if prev is None or key > prev['_sortKey']:
                oracle = rec.get('oracle') if isinstance(rec.get('oracle'), dict) else {}
                latest_runs[tid] = {
                    '_sortKey': key,
                    'runId': rec.get('runId'),
                    'phase': rec.get('phase'),
                    'role': rec.get('role'),
                    'summaryLine': rec.get('summaryLine') or '',
                    'reviewVerdict': oracle.get('reviewVerdict'),
                }
    for v in latest_runs.values():
        v.pop('_sortKey', None)
    return {'windowCount': win_n, 'scheduleMode': mode, 'latestRuns': latest_runs}


def _parse_batch_task_id(task_id):
    s = str(task_id or '').strip()
    if s.startswith('batch:'):
        s = s[6:].strip()
    if re.fullmatch(r'\d+', s):
        return int(s)
    m = re.fullmatch(r'batch-(\d+)(?:-round-\d+)?', s)
    if m:
        return max(0, int(m.group(1)) - 1)
    raise WorkflowError('BATCH_INDEX_INVALID', str(task_id), '0-based batch index or batch:<index>', str(task_id), 'pass --task batch:<0-based-index>')


def _compute_wrapup_statuses(payload, sched):
    runtime_tasks = (payload.get('runtime') or {}).get('tasks') or {}
    runtime_ok = (payload.get('runtime') or {}).get('status') == 'current'
    all_tasks = (payload.get('data') or {}).get('tasks') or []
    batch_records = payload.get('batchRecords') or {}
    checkpoints = (sched or {}).get('checkpoints') or []

    def is_task_landed(tid):
        rt = runtime_tasks.get(tid) or {}
        return rt.get('status') == 'done' and rt.get('githubState') == 'MERGED'

    cp_by_id = {cp.get('id'): cp.get('batchIndex') for cp in checkpoints if cp.get('id') is not None}
    task_to_batch = {}
    members_by_batch = {}
    for cp in checkpoints:
        k = int(cp.get('batchIndex') or 0)
        m_ids = []
        for w in (cp.get('waves') or []):
            m_ids.extend(w.get('taskIds') or [])
        m_ids.extend(cp.get('landedIds') or [])
        dedup = []
        for tid in m_ids:
            t_obj = next((x for x in all_tasks if x.get('id') == tid), None)
            if t_obj and not t_obj.get('repair') and tid not in dedup:
                dedup.append(tid)
                task_to_batch[tid] = k
        members_by_batch[k] = sorted(dedup)

    records_by_batch = {int(cp.get('batchIndex') or 0): [] for cp in checkpoints}
    for rid, rec in batch_records.items():
        rec_copy = dict(rec, recordId=rid)
        cp_name = rec.get('checkpoint')
        home = None
        if cp_name in cp_by_id:
            home = int(cp_by_id[cp_name])
        else:
            r_tasks = rec.get('tasks') or []
            if r_tasks and r_tasks[0] in task_to_batch:
                cand = task_to_batch[r_tasks[0]]
                if all(task_to_batch.get(x) == cand for x in r_tasks):
                    home = cand
        if home is not None and home in records_by_batch:
            records_by_batch[home].append(rec_copy)

    out = []
    for cp in checkpoints:
        k = int(cp.get('batchIndex') or 0)
        cp_id = cp.get('id') or ('CP-%d' % (k + 1))
        members = members_by_batch.get(k) or []
        not_landed = [tid for tid in members if not is_task_landed(tid)]
        recs = sorted(records_by_batch.get(k) or [], key=lambda r: int(r.get('round') or 0))
        latest = recs[-1] if recs else None
        next_round = (int(latest.get('round') or 0) + 1) if latest else 1
        expected_rid = 'batch-%d-round-%d' % (k + 1, next_round)
        repairs_for_batch = [
            t for t in all_tasks
            if t.get('repair') and int(t.get('sourceBatch') or 0) == (k + 1)
        ]
        pending_repairs = [t['id'] for t in repairs_for_batch if not is_task_landed(t['id'])]
        s1_pending = [t['id'] for t in repairs_for_batch if str(t.get('severity') or '').upper() == 'S1' and not is_task_landed(t['id'])]
        covered = set((latest or {}).get('tasks') or [])
        uncovered = [tid for tid in members if tid not in covered] if latest else list(members)

        if not members or not_landed or not runtime_ok:
            w_state = 'unlanded'
        elif latest and latest.get('verdict') == 'open' and pending_repairs:
            w_state = 'repairs_pending'
        elif latest and latest.get('verdict') in ('clean', 'fixed') and not uncovered and not pending_repairs:
            w_state = 'wrapped_up'
        else:
            w_state = 'ready'

        out.append({
            'batchIndex': k,
            'batchNumber': k + 1,
            'checkpointId': cp_id,
            'state': w_state,
            'memberTasks': members,
            'notLanded': not_landed,
            'pendingRepairs': pending_repairs,
            's1PendingRepairs': s1_pending,
            'uncoveredTasks': uncovered,
            'latestRecordId': latest.get('recordId') if latest else None,
            'latestVerdict': latest.get('verdict') if latest else None,
            'latestTests': latest.get('tests') if latest else None,
            'completedRounds': len(recs),
            'nextRound': next_round,
            'expectedRecordId': expected_rid,
        })
    return out


def _kernel_snapshot(docs):
    docs_path = Path(docs).resolve()
    roots = resolve_roots(docs_path)
    project_root = Path(roots['projectRoot']).resolve()
    payload, maint, _, manual_intents = _load_docs_payload(docs_path)
    extra = _load_console_sched_inputs(docs_path)
    js = r"""(function(){
      var S = computeSchedule({
        windowCount: EXTRA.windowCount || 2,
        mode: EXTRA.scheduleMode || 'checkpoint_first',
        latestRuns: EXTRA.latestRuns || {}
      });
      var tasks = (DT.tasks||[]).map(function(t){
        return S.tasksById[t.id];
      }).filter(Boolean);
      return {
        version: S.version,
        mode: S.mode,
        windowCount: S.windowCount,
        activeBatchIndex: S.activeBatchIndex,
        totalTasksInBatch: S.totalTasksInBatch,
        totalUnlandedTasks: S.metrics.totalTasks - S.metrics.landed,
        metrics: S.metrics,
        mergeBlockers: S.mergeBlockers,
        blockedGroups: S.blockedGroups,
        checkpoints: S.checkpoints,
        tasks: tasks,
        candidates: S.candidates,
        readyParallelIds: S.readyParallelIds
      };
    })()"""
    sched = _eval_prompt_engine(payload, maint, js, manual_intents, extra=extra)
    wrapup_list = _compute_wrapup_statuses(payload, sched)
    repo_diag = diagnose_repository_remote(project_root)
    return {
        'runtime': payload['runtime'],
        'progress': payload['progress'],
        'manualIntents': manual_intents,
        'contextFiles': payload.get('contextFiles') or {},
        'batchRecords': payload.get('batchRecords') or {},
        'tasks': (payload.get('data') or {}).get('tasks') or [],
        'handoff': {
            'readiness': ((payload.get('handoff') or {}).get('readiness') or {}),
            'effectivePaths': ((payload.get('handoff') or {}).get('effectivePaths') or {}),
        },
        'styleLedger': payload.get('styleLedger'),
        'scheduling': sched,
        'wrapup': wrapup_list,
        'repoDiagnostic': repo_diag,
    }


def _wrapup_registry_path(docs):
    return Path(docs).resolve() / '_run/local/wrapup-worktrees.json'


def _mirror_control_state_to_worktree(main_docs, wt_docs):
    main_run = Path(main_docs).resolve() / '_run'
    wt_run = Path(wt_docs).resolve() / '_run'
    wt_run.mkdir(parents=True, exist_ok=True)
    for rel_file in ('task-heads.json', 'task-intents.json', 'runtime-state.json', 'runtime-refresh.json', 'task-local.json', 'code-reviews.json', 'project-config.json'):
        src = main_run / rel_file
        if src.is_file():
            dst = wt_run / rel_file
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    facts_src = main_run / 'github-facts'
    if facts_src.is_dir():
        facts_dst = wt_run / 'github-facts'
        facts_dst.mkdir(parents=True, exist_ok=True)
        for item in facts_src.glob('*.json'):
            shutil.copy2(item, facts_dst / item.name)


def _prepare_batch_wrapup(docs, batch_idx, auto_mode=False, create_worktree=True, with_snapshot=True):
    import install_project
    docs = Path(docs).resolve()
    roots = resolve_roots(docs)
    project_root = Path(roots['projectRoot']).resolve()
    try:
        docs_rel = docs.relative_to(project_root).as_posix()
    except ValueError:
        docs_rel = '.'

    pres = read_json(docs / '_run/presentation.json', {}) or {}
    ho = pres.get('handoff') or {}
    base_branch = ho.get('mainBranch') or 'main'
    repo_name = ho.get('repo') or project_root.name

    dirty_main = [str(p) for p in uncommitted_paths(project_root)]
    if dirty_main:
        return {
            'status': 'blocked',
            'prompt': '',
            'diagnostics': [{'code': 'MAIN_CHECKOUT_DIRTY', 'missing': dirty_main[:12], 'source': str(project_root)}],
        }
    cur_branch_proc = subprocess.run(
        ['git', '-C', str(project_root), 'branch', '--show-current'],
        capture_output=True, text=True, encoding='utf-8', timeout=30,
    )
    cur_branch = cur_branch_proc.stdout.strip() if cur_branch_proc.returncode == 0 else ''
    if cur_branch != base_branch:
        return {
            'status': 'blocked',
            'prompt': '',
            'diagnostics': [{'code': 'MAIN_WORKTREE_MISMATCH', 'missing': {'expected': base_branch, 'actual': cur_branch}, 'source': str(project_root)}],
        }

    ff_ok, ff_err = _fast_forward_main_checkout(project_root, docs, base_branch, required_commit=None)
    if not ff_ok:
        return {
            'status': 'blocked',
            'prompt': '',
            'diagnostics': [{'code': 'MAIN_FAST_FORWARD_FAILED', 'missing': (ff_err or '')[:240], 'source': str(project_root)}],
        }

    snap = _kernel_snapshot(docs)
    wrapup_items = snap.get('wrapup') or []
    w_info = next((w for w in wrapup_items if w.get('batchIndex') is not None and int(w['batchIndex']) == batch_idx), None)
    if not w_info:
        return {
            'status': 'blocked',
            'prompt': '',
            'diagnostics': [{'code': 'BATCH_UNKNOWN', 'missing': batch_idx, 'source': 'checkpoints'}],
        }
    if w_info['state'] == 'unlanded':
        return {
            'status': 'blocked',
            'prompt': '',
            'diagnostics': [{'code': 'BATCH_TASKS_UNLANDED', 'missing': w_info['notLanded'], 'source': '_run/runtime-state.json'}],
        }
    if w_info['state'] == 'repairs_pending':
        return {
            'status': 'blocked',
            'prompt': '',
            'diagnostics': [{'code': 'BATCH_REPAIRS_UNLANDED', 'missing': w_info['pendingRepairs'], 'source': '_run/batch-records'}],
        }

    rt_tasks = ((snap.get('runtime') or {}).get('tasks') or {})
    member_ids = list(w_info['memberTasks'])
    behind = []
    for tid in member_ids:
        mc = (rt_tasks.get(tid) or {}).get('mergeCommit')
        if isinstance(mc, str) and re.fullmatch(r'[0-9a-f]{40,64}', mc):
            anc = subprocess.run(
                ['git', '-C', str(project_root), 'merge-base', '--is-ancestor', mc, 'HEAD'],
                capture_output=True, text=True, encoding='utf-8', timeout=15,
            )
            if anc.returncode != 0:
                behind.append(tid)
    if behind:
        return {
            'status': 'blocked',
            'prompt': '',
            'diagnostics': [{'code': 'MAIN_CHECKOUT_BEHIND_MERGED', 'missing': behind, 'source': str(project_root)}],
        }

    heads_map = (read_json(docs / '_run/task-heads.json', {}) or {}).get('tasks') or {}
    main_head = _git_rev(project_root, 'HEAD') or ''
    need_capture = [
        tid for tid in member_ids
        if not isinstance(heads_map.get(tid), dict)
        or heads_map[tid].get('checkoutRole') != 'main'
        or heads_map[tid].get('head') != main_head
    ]
    if need_capture:
        tx_cap = 'bridge-wrapcap-b%d-%d' % (batch_idx + 1, int(time.time()))
        capture_heads(docs, need_capture, tx_cap)
        tx_ref = 'bridge-wrapref-b%d-%d' % (batch_idx + 1, int(time.time()))
        refresh_runtime(docs, tx_ref)

    payload, maint, _, manual_intents = _load_docs_payload(docs)
    compiled = _eval_prompt_engine(
        payload,
        maint,
        '(function(){ var b = compileBatch(%d); return {status: b.status, prompt: b.text, diagnostics: b.diagnostics}; })()' % batch_idx,
        manual_intents,
    )
    if compiled.get('status') != 'ready':
        return {
            'status': 'blocked',
            'prompt': '',
            'diagnostics': compiled.get('diagnostics') or [{'code': 'BATCH_COMPILE_BLOCKED', 'missing': batch_idx}],
        }

    record_id = w_info['expectedRecordId']
    next_round = w_info['nextRound']
    cp_id = w_info['checkpointId']
    if not create_worktree:
        out = {
            'status': 'ready',
            'batchIndex': batch_idx,
            'checkpointId': cp_id,
            'recordId': record_id,
            'round': next_round,
            'diagnostics': [],
        }
        if with_snapshot:
            out['snapshot'] = _kernel_snapshot(docs)
        return out

    reg_path = _wrapup_registry_path(docs)
    reg = read_json(reg_path, {}) or {}
    prev_meta = ((reg.get('records') or {}).get(record_id) or {}) if isinstance(reg.get('records'), dict) else {}
    tainted_from_auto = False

    wt_path = (project_root.parent / ('%s-wrapup-%s' % (repo_name, record_id))).resolve()
    branch_name = 'wrapup/' + record_id
    if wt_path.exists():
        cur_wt_branch = subprocess.run(
            ['git', '-C', str(wt_path), 'branch', '--show-current'],
            capture_output=True, text=True, encoding='utf-8', timeout=15,
        ).stdout.strip()
        if cur_wt_branch != branch_name:
            raise WorkflowError('WORKTREE_TARGET_OCCUPIED', record_id, str(wt_path), wt_path, 'remove or reconcile existing wrapup worktree directory')
        wt_docs_existing = wt_path if docs_rel == '.' else (wt_path / docs_rel)
        if auto_mode and not uncommitted_paths(wt_path):
            subprocess.run(['git', '-C', str(wt_path), 'reset', '--hard', main_head], capture_output=True, timeout=30)
            shutil.rmtree(wt_docs_existing / '_run/transactions', ignore_errors=True)
        elif not auto_mode and (prev_meta.get('autoMode') or prev_meta.get('taintedFromAuto')):
            wt_head_now = _git_rev(wt_path, 'HEAD') or ''
            prev_base = prev_meta.get('baseHead') or main_head
            has_tainted_commit = False
            if wt_head_now and wt_head_now != prev_base:
                d_err, h_err, b_oob = _inspect_wrapup_tree_changes(
                    wt_path, wt_docs_existing, docs_rel, record_id, prev_base, wt_head_now
                )
                if d_err or h_err or b_oob:
                    has_tainted_commit = True
            if uncommitted_paths(wt_path):
                tainted_from_auto = True
            elif has_tainted_commit:
                # P0-3: Discard rejected out-of-bounds commits left by a prior failed auto-wrapup so a manual
                # re-run starts cleanly from `main_head` and can NEVER silently launder the tainted branch!
                subprocess.run(['git', '-C', str(wt_path), 'reset', '--hard', main_head], capture_output=True, timeout=30)
                shutil.rmtree(wt_docs_existing / '_run/transactions', ignore_errors=True)
    else:
        br_exists = subprocess.run(
            ['git', '-C', str(project_root), 'show-ref', '--verify', '--quiet', 'refs/heads/' + branch_name],
            capture_output=True, timeout=15,
        ).returncode == 0
        if br_exists:
            subprocess.run(['git', '-C', str(project_root), 'branch', '-D', branch_name], capture_output=True, timeout=15)
        add_proc = subprocess.run(
            ['git', '-C', str(project_root), 'worktree', 'add', '-b', branch_name, str(wt_path), main_head],
            capture_output=True, text=True, encoding='utf-8', timeout=60,
        )
        if add_proc.returncode != 0:
            raise WorkflowError('WRAPUP_WORKTREE_FAILED', record_id, add_proc.stderr.strip(), wt_path, 'inspect git worktree state on main checkout')

    from workflow_state import ensure_windows_worktree_user_acl
    ensure_windows_worktree_user_acl(wt_path, project_root)
    wt_docs = wt_path if docs_rel == '.' else (wt_path / docs_rel)
    install_project.install(wt_docs, wt_path, worktree_only=True)
    _mirror_control_state_to_worktree(docs, wt_docs)
    subprocess.run(['git', '-C', str(wt_path), 'update-index', '--refresh'], capture_output=True, timeout=15)
    base_head = prev_meta.get('baseHead') or main_head if tainted_from_auto else main_head

    reg.setdefault('records', {})[record_id] = {
        'recordId': record_id,
        'batchIndex': batch_idx,
        'checkpointId': cp_id,
        'round': next_round,
        'memberTasks': member_ids,
        'worktree': str(wt_path),
        'docsRoot': str(wt_docs),
        'docsRel': docs_rel,
        'branch': branch_name,
        'baseHead': base_head,
        'autoMode': bool(auto_mode),
        'taintedFromAuto': bool(tainted_from_auto),
        'createdAt': int(time.time()),
    }
    reg.setdefault('latestByBatch', {})[str(batch_idx)] = record_id
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(reg_path, reg)

    prompt_txt = compiled['prompt']
    orig_proj_posix = project_root.as_posix()
    orig_docs_posix = docs.as_posix()
    prompt_txt = prompt_txt.replace('工作根：' + orig_proj_posix, '工作根：' + wt_path.as_posix(), 1)
    prompt_txt = prompt_txt.replace('DOCS="' + orig_docs_posix + '"', 'DOCS="' + wt_docs.as_posix() + '"', 1)

    if auto_mode:
        prompt_txt += (
            '\n\n## 自动收口硬边界（只验不修）\n'
            '- 本会话在独立收口工作树 `%s`（分支 `%s`）中自动运行，**严禁修改任何业务源码、测试文件或 01–24 正式源章节**。\n'
            '- 发现的任何缺陷、接缝不匹配或测试失败，一律不得直接改业务代码，必须写入 `_run/batches/%s.md` 的 `task` 围栏生成结构化返工任务，并将 `verdict` 设为 `open`。\n'
            '- 写完 `_run/batches/%s.md` 后，执行 `node "$DOCS/_run/run.js" build_docs.py "$DOCS" --batches` 导入 `_run/batch-records/%s.json` 并刷新投影，随后仅将收口记录与投影改动提交到本收口分支（保持工作树干净；禁止切换主检出分支）。\n'
            '- 系统将在会话结束后对本分支执行路径白名单与记录契约硬核验，越界改动将直接触发 `WRAPUP_OUT_OF_BOUNDS` 拒绝通过。\n'
            % (wt_path.as_posix(), branch_name, record_id, record_id, record_id)
        )
    else:
        prompt_txt += (
            '\n\n## 独立收口工作树说明\n'
            '- 本会话已在独立收口工作树 `%s`（分支 `%s`）启动，主检出保持在 `%s` 基线分支不变。\n'
            '- 完成 `_run/batches/%s.md` 与 `node "$DOCS/_run/run.js" build_docs.py "$DOCS" --batches` 后，请在本收口工作树提交全部入库改动并保持工作树干净。\n'
            % (wt_path.as_posix(), branch_name, base_branch, record_id)
        )

    out = {
        'status': 'ready',
        'mode': '批次收口',
        'prompt': prompt_txt,
        'diagnostics': [],
        'executionRoot': str(wt_path),
        'docsRoot': str(wt_docs),
        'projectRoot': str(project_root),
        'title': '%s 批次收口 (%s)' % (cp_id, record_id),
        'recordId': record_id,
        'round': next_round,
        'baselineHead': base_head,
        'dispatchHead': base_head,
        'reviewBaselineRound': next_round - 1,
    }
    if with_snapshot:
        out['snapshot'] = _kernel_snapshot(docs)
    return out


def _kernel_prepare_and_compile(docs, task_id, role, parent_pr=None, auto_mode=False, with_snapshot=True):
    docs = Path(docs).resolve()
    if role == 'batch':
        b_idx = _parse_batch_task_id(task_id)
        return _prepare_batch_wrapup(docs, b_idx, auto_mode=bool(auto_mode), create_worktree=True, with_snapshot=with_snapshot)
    roots = resolve_roots(docs)
    project_root = Path(roots['projectRoot']).resolve()
    try:
        docs_rel = docs.relative_to(project_root).as_posix()
    except ValueError:
        docs_rel = '.'

    cur_rt = read_runtime(docs, [task_id])
    cur_task = (cur_rt.get('tasks') or {}).get(task_id) or {}
    binding = cur_task.get('binding') or {}

    # A code review needs a pull request on GitHub and its published head; without them the review would be spent on a
    # task that cannot be merged. Contract pre-review (no worktree) and landed audits are not code reviews.
    if role == 'review' and binding.get('worktree') and cur_task.get('githubState') != 'MERGED':
        review_wt = Path(binding['worktree']).resolve()
        review_wt_docs = review_wt if docs_rel == '.' else (review_wt / docs_rel)
        if review_wt_docs.is_dir():
            try:
                wt_entry = (_inputs(review_wt_docs)[0].get('tasks') or {}).get(task_id) or {}
            except WorkflowError:
                wt_entry = {}   # a worktree without readable bindings is reported by the checks that follow, not here
            if wt_entry and (wt_entry.get('prState') != 'created' or not wt_entry.get('remoteHead')):
                code = _pr_publication_gaps(review_wt_docs, task_id, False)[0] if wt_entry.get('prState') != 'created' else 'REMOTE_HEAD_UNVERIFIED'
                return {'status': 'blocked', 'prompt': '', 'diagnostics': [{
                    'code': code.split('(')[0], 'missing': code,
                    'detail': 'a code review needs the bound pull request and its published head',
                    'retry': 'bind-pr --task %s --create (commit the binding, push, capture-head) in the task worktree' % task_id}]}

    # Automatically prepare worktree (+ auto-detect single open parent PR on stack) when not yet prepared
    if role == 'impl' and not binding.get('worktree') and cur_task.get('githubState') != 'MERGED':
        if not parent_pr:
            pre_snap = _kernel_snapshot(docs)
            for item in (pre_snap.get('scheduling', {}).get('tasks') or []):
                if item.get('id') == task_id and item.get('stackParentPr'):
                    parent_pr = int(item['stackParentPr'])
                    break
        tx_id = 'bridge-prep-%s-%d' % (re.sub(r'[^A-Za-z0-9_-]', '_', task_id), int(time.time()))
        plan = {'parent': {'pr': int(parent_pr)}} if parent_pr else {}
        prepare_task(docs, task_id, tx_id, plan)
    elif binding.get('worktree') and not binding.get('head'):
        wt_path = Path(binding['worktree']).resolve()
        if wt_path.is_dir():
            wt_docs = wt_path if docs_rel == '.' else (wt_path / docs_rel)
            cap_tx = 'bridge-cap-%s-%d' % (re.sub(r'[^A-Za-z0-9_-]', '_', task_id), int(time.time()))
            capture_heads(wt_docs, [task_id], cap_tx, bootstrap=True)

    payload, maint, _, manual_intents = _load_docs_payload(docs)
    # Note: If role == 'review' and the taskalready has a bound worktree (not MERGED) while stOf is still 'todo',
    # ensure review compiles in code-review mode rather than pre-implementation contract review.
    eval_intents = dict(manual_intents)
    rt_after = ((payload.get('runtime') or {}).get('tasks') or {}).get(task_id) or {}
    if role == 'review' and (rt_after.get('binding') or {}).get('worktree') and rt_after.get('githubState') != 'MERGED':
        if eval_intents.get(task_id) not in ('doing', 'review'):
            eval_intents[task_id] = 'doing'

    js = r"""(function(){
      var tid = %s, r = %s;
      if (r === 'batch') {
        var b = compileBatch(Number(tid));
        return {status: b.status, prompt: b.text, diagnostics: b.diagnostics, executionRoot: HO.projectRoot, docsRoot: HDOCS, title: 'Batch ' + (Number(tid)+1)};
      }
      var t = taskById(tid);
      if (!t) return {status: 'blocked', prompt: '', diagnostics: [{code: 'TASK_MISSING', missing: tid}]};
      if (r === 'impl' && stOf(tid) === 'todo' && implLocked(tid)) {
        return {status: 'blocked', prompt: '', diagnostics: admission(tid).reasons};
      }
      var effRole = (r === 'impl' && !isLanded(tid) && stOf(tid) !== 'todo') ? 'resume' : r;
      var c = selectContext(t, effRole);
      var compiled = compileTask(t, r);
      var sp = stackParent(tid);
      var pwt = sp ? ((runtimeTask(sp).binding||{}).worktree || null) : null;
      return {
        status: compiled.status,
        mode: compiled.mode,
        prompt: compiled.text,
        diagnostics: compiled.diagnostics,
        executionRoot: c.executionRoot || HO.projectRoot,
        docsRoot: c.docsRoot || HDOCS,
        projectRoot: HO.projectRoot,
        title: t.title || tid,
        parentWorktree: pwt,
        pr: (c.runtime.binding || {}).pr || null
      };
    })()""" % (json.dumps(task_id), json.dumps(role))
    compiled_info = _eval_prompt_engine(payload, maint, js, eval_intents, extra={'hosted': True})
    _, _, wt_docs_after, b_after, _, expected_hash_after = _task_docs(docs, task_id)
    review_docs = wt_docs_after if wt_docs_after.is_dir() else docs
    c_hash_cur = expected_hash_after or (rt_after.get('binding') or {}).get('contractHash') or b_after.get('contractHash')
    compiled_info['dispatchContractHash'] = c_hash_cur
    all_revs = _task_review_records(docs, review_docs, task_id)
    rev_rounds = [
        int(r.get('round') or 0)
        for r in all_revs
        if (not c_hash_cur or r.get('contractHash') == c_hash_cur)
    ]
    compiled_info['reviewBaselineRound'] = max(rev_rounds) if rev_rounds else 0
    head_records = (read_json(review_docs / '_run/task-heads.json', {}) or {}).get('tasks') or {}
    head_entry = head_records.get(task_id) or {}
    captured_head = head_entry.get('head') or (rt_after.get('binding') or {}).get('head') or None
    compiled_info['dispatchHead'] = captured_head
    if role == 'resume' and rt_after.get('reviewVerdict') != 'pass' and (rt_after.get('reworkItems') or rt_after.get('reworkPrompt')):
        # P0-3: Anchor `baselineHead` strictly to the reviewed commit (`reviewTargetHead`) that produced the active rework,
        # NOT `captured_head`! If a prior resume already committed & captured a fix `H2 != H1` before hitting timeout/dirty,
        # re-running `resume` must compare `HEAD (H2)` against `H1` instead of deadlocking on `NO_NEW_COMMITS_SINCE_REVIEW`.
        compiled_info['baselineHead'] = rt_after.get('reviewTargetHead') or captured_head
    elif role == 'bug':
        compiled_info['baselineHead'] = captured_head
    else:
        compiled_info['baselineHead'] = None

    if compiled_info.get('status') == 'ready' and rt_after.get('githubState') != 'MERGED':
        if role in ('impl', 'resume') and manual_intents.get(task_id) != 'review':
            _write_manual_intents(docs, {task_id: 'doing'})
        elif role == 'review':
            _write_manual_intents(docs, {task_id: 'review'})
    if with_snapshot:
        compiled_info['snapshot'] = _kernel_snapshot(docs)
    return compiled_info


def _extract_protected_block(note_text, name):
    m = re.search(r'<!--\s*%s:begin\s*-->(.*?)<!--\s*%s:end\s*-->' % (re.escape(name), re.escape(name)), note_text, flags=re.S)
    return m.group(1).strip() if m else ''


def _git_rev(tree, *args):
    revs = args if args else ('HEAD',)
    proc = subprocess.run(['git', '-C', str(tree), 'rev-parse', *revs], capture_output=True, text=True, encoding='utf-8', errors='replace')
    return proc.stdout.strip() if proc.returncode == 0 else None


def _resolve_base_head(wt_docs, docs, project_root, task_id, b_entry):
    for root in (wt_docs, docs):
        prep_dir = root / '_run/preparations'
        if prep_dir.is_dir():
            for p in sorted(prep_dir.glob('*.json')):
                rec = read_json(p, {}) or {}
                if rec.get('taskId') == task_id and rec.get('baseHead'):
                    return rec['baseHead']
    base_branch = b_entry.get('baseBranch') or 'main'
    return _git_rev(project_root, base_branch)


def _task_docs(docs, task_id):
    docs = Path(docs).resolve()
    roots = resolve_roots(docs)
    project_root = Path(roots['projectRoot']).resolve()
    try:
        docs_rel = docs.relative_to(project_root).as_posix()
    except ValueError:
        docs_rel = '.'
    rt = read_runtime(docs, [task_id])
    cur = (rt.get('tasks') or {}).get(task_id) or {}
    binding = cur.get('binding') or {}
    wt = Path(binding['worktree']).resolve() if binding.get('worktree') else project_root
    wt_docs = wt if docs_rel == '.' else (wt / docs_rel)
    import maintain_docs
    _, analysis = maintain_docs.state(docs)
    expected_hash = ((analysis.get('contracts') or {}).get(task_id) or {}).get('hash')
    if cur.get('githubState') != 'MERGED' and wt_docs.is_dir():
        wt_rev_contract = _resolve_in_flight_worktree_contract(docs, wt_docs, task_id, expected_hash)
        if wt_rev_contract:
            expected_hash = wt_rev_contract['hash']
    return project_root, wt, wt_docs, binding, cur, expected_hash


def _task_review_records(docs, wt_docs, task_id):
    seen_ids = set()
    merged = []
    for d in (wt_docs, Path(docs).resolve()):
        if d and d.is_dir():
            for r in (read_code_reviews(d).get('records') or []):
                rid = r.get('recordId')
                if r.get('taskId') == task_id and rid not in seen_ids:
                    seen_ids.add(rid)
                    merged.append(r)
    return merged


def _record_review_with_refresh(target_docs, record, tx_id):
    try:
        record_code_review(target_docs, record, tx_id)
    except WorkflowError as exc:
        if (exc.diagnostic or {}).get('code') != 'CODE_REVIEW_RUNTIME_UNVERIFIED':
            raise
        refresh_runtime(target_docs, 'bridge-reply-rt-%d' % int(time.time()))
        record_code_review(target_docs, record, tx_id)


def _write_digest_mirrors(target_docs, main_docs, record_id, digest_md):
    import review_reply
    path = review_reply.write_digest(target_docs, record_id, digest_md)
    if main_docs.is_dir() and main_docs.resolve() != target_docs.resolve():
        review_reply.write_digest(main_docs, record_id, digest_md)
    return path


def _write_rework_prompt_mirrors(target_docs, main_docs, record_id, prompt_text):
    import review_reply
    txt = str(prompt_text or '').strip()
    if not txt:
        return None
    path = review_reply.write_rework_prompt(target_docs, record_id, txt)
    if main_docs.is_dir() and main_docs.resolve() != target_docs.resolve():
        review_reply.write_rework_prompt(main_docs, record_id, txt)
    return path


def resolve_task_rework_prompt(main_docs, wt_docs, task_id, active_rev):
    """Resolve verbatim reviewer `reworkPrompt` for an active `rework` review record,
    falling back transparently to historical `runs/*/final-reply.txt` when upgrading existing runs."""
    import review_reply
    if not isinstance(active_rev, dict) or active_rev.get('verdict') != 'rework':
        return ''
    inline = str(active_rev.get('reworkPrompt') or '').strip()
    if inline:
        return inline
    rid = str(active_rev.get('recordId') or '').strip()
    if not rid:
        return ''
    main_p = Path(main_docs).resolve()
    wt_p = Path(wt_docs).resolve() if wt_docs else main_p
    for d in (wt_p, main_p):
        if d.is_dir():
            stored = review_reply.read_rework_prompt(d, rid)
            if stored:
                return stored

    # Backward-compatible recovery from historical completed/attention review runs (`final-reply.txt`)
    candidates = []
    seen_runs = set()
    for d in (main_p, wt_p):
        runs_dir = d / '_run/local/runs'
        if not runs_dir.is_dir():
            continue
        for entry in runs_dir.iterdir():
            meta_f = entry / 'meta.json'
            if not meta_f.is_file():
                continue
            meta = read_json(meta_f, {}) or {}
            run_id = str(meta.get('runId') or entry.name)
            if run_id in seen_runs:
                continue
            if meta.get('taskId') != task_id or meta.get('role') != 'review':
                continue
            seen_runs.add(run_id)
            reply_p = Path(meta['replyFile']) if meta.get('replyFile') else (entry / 'final-reply.txt')
            if not reply_p.is_file():
                reply_p = entry / 'final-reply.txt'
            if not reply_p.is_file():
                continue
            digest_f = str(meta.get('reviewDigestFile') or '')
            exact_digest = digest_f.replace(chr(92), '/').endswith('/' + rid + '.md')
            meta_base_r = meta.get('reviewBaselineRound')
            meta_d_chash = str(meta.get('dispatchContractHash') or '').strip()
            rev_round = int(active_rev.get('round') or 0)
            rev_chash = str(active_rev.get('contractHash') or '').strip()
            round_bound_match = (
                meta_base_r is not None
                and (int(meta_base_r) + 1) == rev_round
                and (not meta_d_chash or not rev_chash or meta_d_chash == rev_chash)
            )
            candidates.append((1 if exact_digest else 0, 1 if round_bound_match else 0, int(meta.get('startedAt') or 0), run_id, reply_p))

    candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]), reverse=True)
    rid_pat = re.compile(re.escape(task_id) + r'-review-round-\d+(?:-[0-9a-f]{6,16})?')
    for exact_digest, round_bound_match, _ts, _run_id, reply_p in candidates:
        try:
            raw = reply_p.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        mentioned_rids = set(rid_pat.findall(raw))
        # P0-4: Never blindly grab `idx == 0` from an older review round when a newer round was recorded via CLI/takeover!
        if exact_digest or (rid in mentioned_rids) or (round_bound_match and not mentioned_rids):
            parsed = review_reply.parse_reply(raw)
            rp = str(parsed.get('rework_prompt') or '').strip()
            if rp:
                target_d = wt_p if wt_p.is_dir() else main_p
                try:
                    _write_rework_prompt_mirrors(target_d, main_p, rid, rp)
                except Exception:
                    pass
                return rp
    return ''


def _pr_gap_code(exc):
    diag = exc.diagnostic or {}
    code = diag.get('code') or 'PR_UNCREATED'
    detail = diag.get('missing')
    if code == 'PR_UNBOUND' and isinstance(detail, dict) and detail.get('pr'):
        return 'PR_UNBOUND(#%s)' % detail['pr']
    return code


def _pr_publication_gaps(target_docs, task_id, auto_bind):
    """Why a finished task cannot be reviewed on GitHub yet: [] when its pull request is bound and its head is published.

    With `auto_bind` the bridge closes the gap itself (publish the branch, bind or create the pull request, commit the
    binding, capture the head) and reports only what it could not do. Otherwise the gap is named from what GitHub has:
    PR_UNBOUND(#N) for an open pull request the binding does not know, PR_UNCREATED for none, PR_AMBIGUOUS for several,
    REMOTE_HEAD_UNVERIFIED for a bound pull request whose published head is not the captured one."""
    bindings, _ = _inputs(target_docs)
    entry = (bindings.get('tasks') or {}).get(task_id) or {}
    bound = entry.get('prState') == 'created'
    if bound and entry.get('remoteHead') and entry['remoteHead'] == entry.get('head'):
        return []
    if auto_bind:
        try:
            bind_and_publish_pr(target_docs, task_id, create=True)
        except WorkflowError as exc:
            return [_pr_gap_code(exc)]
        return []
    if bound:
        return ['REMOTE_HEAD_UNVERIFIED']
    try:
        found = query_branch_prs(entry, entry.get('branch'), None if entry.get('parent') else entry.get('baseBranch'))
    except (WorkflowError, KeyError, TypeError, ValueError):
        found = []
    if len(found) > 1:
        return ['PR_AMBIGUOUS']
    return ['PR_UNBOUND(#%s)' % found[0].get('number')] if found else ['PR_UNCREATED']


def _kernel_verify_completion(docs, task_id, role, min_round=None, baseline_head=None, dispatch_contract_hash=None, auto_bind_pr=False):
    docs = Path(docs).resolve()
    project_root, wt, wt_docs, binding, cur, expected_hash = _task_docs(docs, task_id)
    target_docs = wt_docs if wt_docs.is_dir() else docs

    if role in ('impl', 'resume'):
        missing = []
        if not wt.is_dir():
            return {'verified': False, 'status': 'worktree_missing', 'missing': ['WORKTREE_MISSING']}
        dirty = [str(p) for p in uncommitted_paths(wt)]

        wt_bindings, _ = _inputs(target_docs)
        b_entry = (wt_bindings.get('tasks') or {}).get(task_id) or binding
        head = _git_rev(wt, 'HEAD')
        base_head = _resolve_base_head(wt_docs, docs, project_root, task_id, b_entry)
        no_new_commits = not head or bool(base_head and head == base_head)
        # prepare-task leaves the task's own binding file uncommitted in a fresh worktree; it travels with the first commit.
        # A session that made no commit has only NO_NEW_COMMITS to report, not a dirty tree or an uncaptured head.
        try:
            own_binding = binding_path(wt_docs, task_id).relative_to(wt).as_posix()
        except ValueError:
            own_binding = None
        only_own_binding = bool(own_binding) and [p.replace(chr(92), '/') for p in dirty] == [own_binding]
        if dirty and not (no_new_commits and only_own_binding):
            missing.append('WORKTREE_DIRTY(%d)' % len(dirty))
        if no_new_commits:
            missing.append('NO_NEW_COMMITS')
        if role == 'resume' and baseline_head and head and head == baseline_head:
            missing.append('NO_NEW_COMMITS_SINCE_REVIEW')
        head_records = (read_json(target_docs / '_run/task-heads.json', {}) or {}).get('tasks') or {}
        head_rec = head_records.get(task_id) or {}
        if (head_rec.get('head') != head or head_rec.get('purpose') == 'bootstrap') and not (no_new_commits and only_own_binding):
            missing.append('HEAD_NOT_CAPTURED')
        if expected_hash and b_entry.get('contractHash') != expected_hash:
            missing.append('CONTRACT_HASH_MISMATCH')

        note_path = wt_docs / '图谱/任务' / (task_id + '.md')
        if note_path.is_file():
            ntxt = note_path.read_text(encoding='utf-8', errors='replace')
            for blk in ('code', 'notes', 'verification'):
                val = _extract_protected_block(ntxt, blk)
                if not val or val in ('_待回填_', '待回填', '_Pending_', 'Pending') or val in _VAULT_DEFAULT_PLACEHOLDERS:
                    missing.append('NOTE_%s_EMPTY' % blk.upper())

        uncaptured_note = None
        if 'HEAD_NOT_CAPTURED' in missing:
            uncaptured_note = '已采集的 head 是 %s，当前 HEAD 是 %s；对最终 HEAD 再执行 capture-head' % ((head_rec.get('head') or '无')[:12], (head or '无')[:12])
        if auto_bind_pr and missing == ['HEAD_NOT_CAPTURED']:
            # The work is committed and the note is backfilled; only the capture of the final head is missing (a commit made
            # after the last capture-head, such as the verification record). Publish the branch if GitHub lacks it, wait for
            # the pull request to report that head, and capture it; a pull request that is not bound yet is bound on the way.
            try:
                bind_and_publish_pr(target_docs, task_id, create=True)
            except WorkflowError as exc:
                missing[:] = [_pr_gap_code(exc)]
            else:
                missing.clear()
                uncaptured_note = None
        if not missing:
            missing.extend(_pr_publication_gaps(target_docs, task_id, auto_bind_pr))
        if not missing:
            try:
                verify_execution_binding(target_docs, task_id, 'submit', None)
            except WorkflowError as exc:
                err_code = (exc.diagnostic or {}).get('code', 'WORKFLOW_ERROR')
                sub_missing = (exc.diagnostic or {}).get('missing')
                sub_code = sub_missing.get('code') if isinstance(sub_missing, dict) else None
                # Allow pure local/offline test fixtures that lack live GitHub query connectivity,
                # while surfacing actionable sub-codes like `GITHUB_BINDING_MISMATCH` directly!
                effective_err = sub_code if (err_code == 'RUNTIME_EXECUTION_BLOCKED' and sub_code) else err_code
                if effective_err not in ('GITHUB_UNAVAILABLE', 'GH_COMMAND_FAILED', 'GITHUB_QUERY_FAILED'):
                    missing.append(effective_err)

        return {
            'verified': len(missing) == 0,
            'status': 'impl_verified' if not missing else 'incomplete_handoff',
            'missing': missing,
            'detail': '实施证据完整（干净工作树 + HEAD 已绑定契约 + 任务笔记已回填）' if not missing else (uncaptured_note if 'HEAD_NOT_CAPTURED' in missing else None),
        }

    if role == 'review':
        is_merged = (cur.get('githubState') == 'MERGED' and cur.get('status') == 'done')
        needs_reval = task_id in set(read_json(docs / '_run/revalidation.json', {}) or {})
        has_worktree = bool(binding.get('worktree')) and wt != project_root and wt.is_dir()
        # 1) Pre-implementation contract review (`契约预审`): task is `todo` without bound worktree
        if not is_merged and not has_worktree and cur.get('status', 'todo') == 'todo':
            tr_map = read_json(docs / '_run/task-reviews.json', {}) or {}
            tr_entry = tr_map.get(task_id) if isinstance(tr_map, dict) else None
            tr_verdict = tr_entry.get('verdict') if isinstance(tr_entry, dict) else None
            if isinstance(tr_entry, dict) and tr_verdict in ('pass', 'revise', 'pending') and (
                not expected_hash or tr_entry.get('contractHash') == expected_hash
            ):
                mapped_v = 'doc-issue' if tr_verdict == 'revise' else tr_verdict
                return {
                    'verified': True,
                    'status': 'contract_review_recorded',
                    'reviewVerdict': mapped_v,
                    'missing': [],
                    'detail': '已记录契约预审结论: %s' % tr_verdict,
                }
            return {
                'verified': False,
                'status': 'contract_review_missing',
                'missing': ['TASK_CONTRACT_REVIEW_MISSING'],
            }
        # 2) Post-merge read-only landed audit (`已落地审计`): prompt explicitly forbids mutating repo/records
        if is_merged and not needs_reval:
            dirty_main = [str(p) for p in uncommitted_paths(project_root)]
            if dirty_main:
                return {'verified': False, 'status': 'worktree_dirty', 'missing': ['WORKTREE_DIRTY(%d)' % len(dirty_main)]}
            return {
                'verified': True,
                'status': 'landed_audit_completed',
                'reviewVerdict': 'audit',
                'missing': [],
                'detail': '已落地只读审计会话执行完毕',
            }
        wt_bindings, _ = _inputs(target_docs)
        b_entry = (wt_bindings.get('tasks') or {}).get(task_id) or binding
        target_head = b_entry.get('head') or cur.get('reviewHead')
        records = _task_review_records(docs, wt_docs, task_id)
        d_chash = (dispatch_contract_hash or '').strip()
        contract_evolved = bool(d_chash and expected_hash and d_chash != expected_hash)
        if contract_evolved:
            min_r = 0
        else:
            min_r = int(min_round) if min_round is not None else None
        matched = [
            r for r in records
            if r.get('taskId') == task_id
            and (not expected_hash or r.get('contractHash') == expected_hash)
            and (not target_head or r.get('head') == target_head)
            and (min_r is None or int(r.get('round') or 0) > min_r)
        ]
        if not matched:
            return {
                'verified': False,
                'status': 'review_missing',
                'missing': ['CODE_REVIEW_RECORD_MISSING'],
            }
        latest = sorted(matched, key=lambda r: r.get('round', 0))[-1]
        verdict = latest.get('verdict')
        return {
            'verified': True,
            'status': 'review_recorded',
            'reviewVerdict': verdict,
            'missing': [],
            'detail': '已记录第 %s 轮代码审查结论: %s' % (latest.get('round', 1), verdict),
        }

    if role == 'batch':
        b_idx = _parse_batch_task_id(task_id)
        return _verify_batch_wrapup_completion(docs, b_idx, baseline_head=baseline_head)

    # `bug`
    is_merged_bug = (cur.get('githubState') == 'MERGED' and cur.get('status') == 'done')
    check_tree = project_root if is_merged_bug else wt
    dirty = [str(p) for p in uncommitted_paths(check_tree)] if check_tree.is_dir() else []
    if dirty:
        return {'verified': False, 'status': 'worktree_dirty', 'missing': ['WORKTREE_DIRTY(%d)' % len(dirty)]}
    if not is_merged_bug and wt.is_dir():
        cur_h = _git_rev(wt, 'HEAD')
        if baseline_head and cur_h and cur_h != baseline_head:
            head_records = (read_json(target_docs / '_run/task-heads.json', {}) or {}).get('tasks') or {}
            head_rec = head_records.get(task_id) or {}
            if head_rec.get('head') != cur_h or head_rec.get('purpose') == 'bootstrap':
                return {'verified': False, 'status': 'incomplete_handoff', 'missing': ['HEAD_NOT_CAPTURED']}
    return {'verified': True, 'status': role + '_completed', 'missing': [], 'detail': role + ' 会话执行完毕'}


def _protected_block_signature(note_text, name):
    m = re.search(r'<!--\s*%s:begin\s*-->(.*?)<!--\s*%s:end\s*-->' % (re.escape(name), re.escape(name)), note_text, flags=re.S)
    return (True, m.group(1).strip()) if m else (False, None)


def _git_blob_bytes(tree, rev, rel_path):
    proc = subprocess.run(
        ['git', '-C', str(tree), 'show', '%s:%s' % (rev, rel_path)],
        capture_output=True, timeout=15,
    )
    return proc.stdout if proc.returncode == 0 else None


def _authoritative_runtime_sources():
    import install_project
    source = HERE
    vault = source / 'build_vault.py' if source.name == '_run' else source.parents[1] / 'obsidian-vault/scripts/build_vault.py'
    sources = {name: source / name for name in install_project.RUNTIME}
    sources.update({
        'build_vault.py': vault,
        'scan_repo.py': vault.with_name('scan_repo.py'),
        install_project.MANUAL: install_project.manual_source(source),
        install_project.POINTER: install_project.pointer_source(source),
    })
    ref_root = source / 'references' if source.name == '_run' else source.parent / 'references'
    sources['references/presentation.md'] = ref_root / 'presentation.md'
    tests_dir = source / 'tests' if source.name == '_run' else source.parent / 'tests'
    for name in install_project.TESTS:
        sources['tests/' + name] = tests_dir / name
    vault_test = source / 'tests/test_vault_integrity.py' if source.name == '_run' else vault.parent.parent / 'tests/test_vault_integrity.py'
    sources['tests/test_vault_integrity.py'] = vault_test
    if tests_dir.is_dir():
        for path in sorted(tests_dir.glob('test_*.py')):
            sources['tests/' + path.name] = path
    out = {}
    for rel_name, src_path in sources.items():
        if src_path.is_file():
            out[rel_name] = src_path.read_bytes().replace(b'\r\n', b'\n')
    return out


def _expected_open_console_bytes():
    import build_docs
    cmd_bytes = (
        '@echo off\r\n'
        'setlocal\r\n'
        'cd /d "%~dp0"\r\n'
        'where node >nul 2>nul\r\n'
        'if errorlevel 1 (\r\n'
        '  echo [unattended-run] Node.js not found in PATH. Please install Node.js first.\r\n'
        '  pause\r\n'
        '  exit /b 1\r\n'
        ')\r\n'
        'node "_run' + chr(92) + 'run.js" bridge.py . open --trust-here\r\n'
        'if errorlevel 1 pause\r\n'
    ).encode('ascii')
    posix_bytes = (
        '#!/bin/sh\n'
        'cd "$(dirname "$0")" || exit 1\n'
        'exec node "_run/run.js" bridge.py . open --trust-here\n'
    ).encode('ascii')
    return {
        'open-console.cmd': cmd_bytes,
        'open-console.command': posix_bytes,
        'open-console.sh': posix_bytes,
        'index.html': build_docs.HTML.encode('utf-8'),
    }


def _load_authoritative_build_vault():
    import importlib.util
    bv_path = HERE / 'build_vault.py'
    if not bv_path.is_file():
        bv_path = HERE.parents[1] / 'obsidian-vault/scripts/build_vault.py'
    if not bv_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location('_ur_auth_build_vault', str(bv_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _replace_single_marker_block(old_txt, begin_marker, end_marker, block, header):
    begin_c = old_txt.count(begin_marker)
    end_c = old_txt.count(end_marker)
    if begin_c != end_c or begin_c > 1:
        return None
    if begin_c == 1:
        if old_txt.index(begin_marker) > old_txt.index(end_marker):
            return None
        return re.sub(
            re.escape(begin_marker) + r'.*?' + re.escape(end_marker),
            lambda _: block,
            old_txt,
            flags=re.S,
        )
    if old_txt:
        return old_txt.rstrip() + '\n\n' + block + '\n'
    return header + '\n\n' + block + '\n'


def _verify_entry_markdown_untampered(wt_path, wt_docs, base_head, rel_name):
    import install_project
    disk_file = wt_path / rel_name
    if not disk_file.is_file():
        return False
    cur_lf = disk_file.read_bytes().replace(b'\r\n', b'\n')
    old_raw = _git_blob_bytes(wt_path, base_head, rel_name)
    if old_raw is not None and cur_lf == old_raw.replace(b'\r\n', b'\n'):
        return True
    try:
        tpl = install_project.pointer_source(HERE).read_text(encoding='utf-8-sig')
        handoff_block = (
            install_project.HANDOFF_BEGIN
            + '\n'
            + install_project.render_manual(tpl, wt_path, wt_docs)
            + install_project.HANDOFF_END
        )
        project_title = (read_json(wt_docs / '_run/presentation.json', {}) or {}).get('project') or wt_docs.name
        old_txt = old_raw.decode('utf-8-sig').replace('\r\n', '\n') if old_raw is not None else ''

        candidates = set()
        t_handoff = _replace_single_marker_block(
            old_txt, install_project.HANDOFF_BEGIN, install_project.HANDOFF_END, handoff_block, '# ' + project_title
        )
        if t_handoff is not None:
            candidates.add(t_handoff.replace('\r\n', '\n').encode('utf-8'))

        bv = _load_authoritative_build_vault()
        if bv is not None:
            by_num, _, _ = bv.collect(str(wt_docs))
            modules, tasks, edges = bv.extract(by_num)
            tasks = bv.include_repair_tasks(wt_docs, HERE, modules, tasks, edges)
            vault_cfg_p = wt_docs / '_run/vault-config.json'
            saved_mode = (read_json(vault_cfg_p, {}) or {}).get('mode') if vault_cfg_p.is_file() else None
            v_mode = saved_mode or ('greenfield' if tasks else 'brownfield')
            v_project = wt_docs.name.replace('-开发文档', '')
            doc_rel = os.path.relpath(wt_docs, wt_path).replace(chr(92), '/')
            vault_block = bv.agents_block(v_project, doc_rel, modules, tasks, edges, v_mode)

            t_vault = _replace_single_marker_block(
                old_txt, bv.VAULT_BEGIN, bv.VAULT_END, vault_block, '# ' + v_project
            )
            if t_vault is not None:
                candidates.add(t_vault.replace('\r\n', '\n').encode('utf-8'))
                t_both = _replace_single_marker_block(
                    t_vault, install_project.HANDOFF_BEGIN, install_project.HANDOFF_END, handoff_block, '# ' + project_title
                )
                if t_both is not None:
                    candidates.add(t_both.replace('\r\n', '\n').encode('utf-8'))
            if t_handoff is not None:
                t_both_rev = _replace_single_marker_block(
                    t_handoff, bv.VAULT_BEGIN, bv.VAULT_END, vault_block, '# ' + v_project
                )
                if t_both_rev is not None:
                    candidates.add(t_both_rev.replace('\r\n', '\n').encode('utf-8'))

        return cur_lf in candidates
    except Exception:
        return False


_WRAPUP_ALLOWED_PROJECTIONS = frozenset((
    'docs-data.js',
    '_MOC.md',
    '_run/build-state.json',
    '_run/review.json',
    '_run/maintenance.js',
    '_run/build-manifest.json',
    '_run/dispatch.json',
    '_run/progress.js',
    '_run/vault-manifest.json',
    '_run/vault-config.json',
    '_run/runtime-state.json',
    '_run/runtime-refresh.json',
))

_VAULT_DEFAULT_PLACEHOLDERS = frozenset((
    '',
    '_（实施后回填。一行一处，格式：`路径:行号` — 说明）_',
    '_（**落地前必须回填**。一行一处，格式：`路径:行号` — 说明）_',
    '_（**存量项目必填**：这个模块的代码在哪。一行一处，格式：`路径:行号` — 说明）_',
    '_（本模块的设计取舍、踩过的坑。没有就留空。）_',
    '_（这个模块为什么长成现在这样、哪里不能碰、踩过什么坑。存量项目里这段最值钱。）_',
    '_（**落地前必须回填**：怎么实现的、为什么这么选、踩了什么坑）_',
    '_（这条边界实测怎么验的、验过没有）_',
    '_（交审前回填：实际命令、结果、版本与证据位置）_',
))


def _inspect_wrapup_tree_changes(wt_path, wt_docs, docs_rel, record_id, base_head, head):
    """Inspect all commits/changes between `base_head` and `head` in a wrap-up worktree.

    Returns `(diff_errors, hard_tamper_violations, business_out_of_bounds)`:
    - `diff_errors`: `git merge-base --is-ancestor` or `git diff --no-renames` non-zero exit (e.g. exit 128 orphan history).
    - `hard_tamper_violations`: modification/deletion of executable runtime scripts, tests, launchers, `AGENTS.md`/`CLAUDE.md`,
      `.obsidian/` executables/plugins, or protected blocks of ANY existing `图谱/` note (rejected in ALL modes).
    - `business_out_of_bounds`: modification/rename/deletion of business source files, 01-24 formal sections, or unrelated records.
    """
    anc_proc = subprocess.run(
        ['git', '-C', str(wt_path), 'merge-base', '--is-ancestor', base_head, head],
        capture_output=True, timeout=15,
    )
    diff_proc = subprocess.run(
        ['git', '-C', str(wt_path), '-c', 'core.quotePath=false', 'diff', '--no-renames', '-z', '--name-only', base_head, head],
        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30,
    )
    if anc_proc.returncode != 0 or diff_proc.returncode != 0:
        return (['WRAPUP_DIFF_FAILED(anc=%d,diff=%d)' % (anc_proc.returncode, diff_proc.returncode)], [], [])

    changed_files = [ln.strip().replace(chr(92), '/') for ln in diff_proc.stdout.split('\0') if ln.strip()]
    if not changed_files:
        return ([], [], [])

    auth_tools = None
    launchers = None
    hard_tamper = []
    business_oob = []
    prefix = '' if docs_rel in ('.', '') else (docs_rel.strip('/') + '/')

    for f in changed_files:
        p = f.strip().lstrip('/')
        if p in ('AGENTS.md', 'CLAUDE.md'):
            if not _verify_entry_markdown_untampered(wt_path, wt_docs, base_head, p):
                hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
            continue

        if not p.startswith(prefix):
            business_oob.append(p)
            continue

        sub = p[len(prefix):]
        disk_f = wt_path / p

        if sub in ('_run/batches/%s.md' % record_id, '_run/batch-records/%s.json' % record_id):
            if not disk_f.is_file():
                business_oob.append(p)
            continue

        if sub in ('open-console.cmd', 'open-console.command', 'open-console.sh', 'index.html'):
            if not disk_f.is_file():
                hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
                continue
            if launchers is None:
                launchers = _expected_open_console_bytes()
            cur_b = disk_f.read_bytes()
            exp_b = launchers[sub]
            old_b = _git_blob_bytes(wt_path, base_head, p)
            matches_exp = (cur_b.replace(b'\r\n', b'\n') == exp_b.replace(b'\r\n', b'\n'))
            matches_old = (old_b is not None and cur_b.replace(b'\r\n', b'\n') == old_b.replace(b'\r\n', b'\n'))
            if not (matches_exp or matches_old):
                hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
            continue

        if sub in ('.gitignore', '_run/.gitignore', '_run/tool-version.json', '_run/tool-manifest.json'):
            if not disk_f.is_file():
                hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
                continue
            cur_lf = disk_f.read_bytes().replace(b'\r\n', b'\n')
            old_b = _git_blob_bytes(wt_path, base_head, p)
            if old_b is not None and cur_lf == old_b.replace(b'\r\n', b'\n'):
                continue
            if sub in ('.gitignore', '_run/.gitignore'):
                from workflow_data import LOCAL_CONTROL
                allowed_add = {'docs-data.js'} if sub == '.gitignore' else set(LOCAL_CONTROL)
                old_lines = [ln for ln in (old_b.decode('utf-8-sig', errors='replace').splitlines() if old_b else []) if ln.strip()]
                new_lines = [ln for ln in cur_lf.decode('utf-8-sig', errors='replace').splitlines() if ln.strip()]
                if new_lines[:len(old_lines)] == old_lines and all(ln in allowed_add for ln in new_lines[len(old_lines):]):
                    continue
                hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
                continue
            if sub == '_run/tool-version.json':
                if auth_tools is None:
                    auth_tools = _authoritative_runtime_sources()
                try:
                    tv = json.loads(cur_lf.decode('utf-8-sig'))
                    expected_hashes = {k: hashlib.sha256(v).hexdigest() for k, v in auth_tools.items()}
                    if tv.get('files') == expected_hashes:
                        continue
                except Exception:
                    pass
            hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
            continue

        if sub.startswith('_run/'):
            run_rel = sub[len('_run/'):]
            is_tool_zone = (
                '/' not in run_rel and run_rel.endswith(('.py', '.js', '.sh', '.cmd', '.bat', '.ps1', '.exe', '.dll', '.so', '.dylib'))
            ) or run_rel in (
                'handoff-manual.md', 'handoff-pointer.md', 'skill_requirements.json',
            ) or run_rel.startswith(('tests/', 'references/', 'tool-backups/'))
            if is_tool_zone:
                if not disk_f.is_file() or run_rel.startswith('tool-backups/'):
                    hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
                    continue
                if auth_tools is None:
                    auth_tools = _authoritative_runtime_sources()
                exp_tool = auth_tools.get(run_rel)
                cur_lf = disk_f.read_bytes().replace(b'\r\n', b'\n')
                if exp_tool is None or cur_lf != exp_tool:
                    hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
                continue

        if sub.startswith('.obsidian/'):
            obs_rel = sub[len('.obsidian/'):]
            if '/' in obs_rel or not obs_rel.endswith('.json') or not disk_f.is_file():
                hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
                continue
            try:
                json.loads(disk_f.read_text(encoding='utf-8-sig'))
            except Exception:
                hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
            continue

        if sub.startswith('图谱/'):
            if not sub.endswith('.md') or not disk_f.is_file():
                hard_tamper.append('WRAPUP_OUT_OF_BOUNDS(%s)' % p)
                continue
            old_b = _git_blob_bytes(wt_path, base_head, p)
            new_txt = disk_f.read_text(encoding='utf-8', errors='replace')
            if old_b is not None:
                old_txt = old_b.decode('utf-8', errors='replace')
                for blk in ('code', 'notes', 'verification'):
                    if _protected_block_signature(old_txt, blk) != _protected_block_signature(new_txt, blk):
                        hard_tamper.append('WRAPUP_TASK_NOTE_PROTECTED_BLOCK_MODIFIED(%s#%s)' % (p, blk))
                        break
            else:
                for blk in ('code', 'notes', 'verification'):
                    has_blk, blk_val = _protected_block_signature(new_txt, blk)
                    if has_blk and (blk_val or '').strip() not in _VAULT_DEFAULT_PLACEHOLDERS:
                        hard_tamper.append('WRAPUP_TASK_NOTE_PROTECTED_BLOCK_MODIFIED(%s#%s)' % (p, blk))
                        break
            continue

        if sub in _WRAPUP_ALLOWED_PROJECTIONS:
            if not disk_f.is_file():
                business_oob.append(p)
            continue

        business_oob.append(p)

    return ([], hard_tamper, business_oob)


def _verify_batch_wrapup_completion(docs, batch_idx, baseline_head=None):
    import build_docs
    docs = Path(docs).resolve()
    reg = read_json(_wrapup_registry_path(docs), {}) or {}
    latest_rid = (reg.get('latestByBatch') or {}).get(str(batch_idx))
    meta = ((reg.get('records') or {}).get(latest_rid) or {}) if latest_rid else {}
    if not meta:
        return {
            'verified': False,
            'status': 'wrapup_unregistered',
            'missing': ['WRAPUP_WORKTREE_UNREGISTERED'],
            'readOnlyVerified': False,
        }
    wt_path = Path(meta['worktree']).resolve()
    wt_docs = Path(meta['docsRoot']).resolve()
    record_id = meta['recordId']
    expected_round = int(meta['round'])
    expected_cp = meta['checkpointId']
    member_tasks = list(meta.get('memberTasks') or [])
    base_head = baseline_head or meta.get('baseHead') or ''
    docs_rel = meta.get('docsRel') or '.'
    enforce_read_only = bool(meta.get('autoMode') or meta.get('taintedFromAuto'))

    if not wt_path.is_dir():
        return {'verified': False, 'status': 'worktree_missing', 'missing': ['WORKTREE_MISSING'], 'readOnlyVerified': False}

    missing = []
    dirty = [str(p) for p in uncommitted_paths(wt_path)]
    if dirty:
        missing.append('WORKTREE_DIRTY(%d)' % len(dirty))

    head = _git_rev(wt_path, 'HEAD')
    if not head or (base_head and head == base_head):
        missing.append('NO_NEW_COMMITS')
    if not base_head:
        missing.append('WRAPUP_BASE_HEAD_MISSING')

    md_path = wt_docs / '_run/batches' / (record_id + '.md')
    json_path = wt_docs / '_run/batch-records' / (record_id + '.json')
    if not md_path.is_file():
        missing.append('WRAPUP_RECORD_MISSING(%s.md)' % record_id)
    if not json_path.is_file():
        missing.append('WRAPUP_RECORD_NOT_IMPORTED(%s.json)' % record_id)

    read_only_verified = False
    business_oob = []
    if head and base_head and head != base_head:
        diff_errs, hard_tamper, business_oob = _inspect_wrapup_tree_changes(
            wt_path, wt_docs, docs_rel, record_id, base_head, head
        )
        if diff_errs:
            missing.extend(diff_errs)
        if hard_tamper:
            missing.extend(hard_tamper[:6])
        if business_oob and enforce_read_only:
            missing.append('WRAPUP_OUT_OF_BOUNDS(%s)' % ','.join(business_oob[:6]))
        read_only_verified = (not diff_errs and not hard_tamper and not business_oob and not dirty)

    rec_obj = None
    if md_path.is_file() and json_path.is_file():
        try:
            all_recs = build_docs.read_batch_records(wt_docs)
            rec_obj = all_recs.get(record_id)
            if not rec_obj:
                missing.append('WRAPUP_RECORD_MISSING(%s)' % record_id)
            else:
                if (
                    rec_obj.get('id') != record_id
                    or int(rec_obj.get('round') or 0) != expected_round
                    or int(rec_obj.get('batch') or 0) != (batch_idx + 1)
                    or (rec_obj.get('checkpoint') and rec_obj.get('checkpoint') != expected_cp)
                ):
                    missing.append('WRAPUP_IDENTITY_MISMATCH')
                rec_tasks = set(rec_obj.get('tasks') or [])
                uncovered = [t for t in member_tasks if t not in rec_tasks]
                if uncovered:
                    missing.append('WRAPUP_TASKS_UNCOVERED(%s)' % ','.join(uncovered))
        except ValueError as exc:
            err_token = str(exc).split()[0] if str(exc).strip() else 'BATCH_SCHEMA_INVALID'
            missing.append(err_token)

    if missing or not rec_obj:
        return {
            'verified': False,
            'status': 'wrapup_incomplete',
            'missing': missing or ['WRAPUP_RECORD_MISSING'],
            'readOnlyVerified': False,
            'wrapupRecordId': record_id,
            'wrapupWorktree': str(wt_path),
            'wrapupBranch': meta.get('branch'),
        }

    repairs = rec_obj.get('repairTasks') or []
    if repairs:
        # A repair task whose contract has a BLOCK cannot be dispatched once the record lands on the base branch, so the
        # wrap-up is not accepted until the record says something the contract check passes (the import already checked it).
        try:
            blocked = build_docs.repair_contract_blockers(wt_docs, all_recs, {r.get('id') for r in repairs if r.get('id')})
        except Exception:
            blocked = {}
        if blocked:
            return {
                'verified': False,
                'status': 'wrapup_incomplete',
                'missing': ['REPAIR_CONTRACT_BLOCKED(%s)' % ','.join(
                    '%s:%s' % (tid, '/'.join(i[1:].split(']', 1)[0] for i in items)) for tid, items in sorted(blocked.items()))],
                'detail': '；'.join('%s %s' % (tid, '；'.join(items)) for tid, items in sorted(blocked.items())),
                'readOnlyVerified': False,
                'wrapupRecordId': record_id,
                'wrapupWorktree': str(wt_path),
                'wrapupBranch': meta.get('branch'),
            }
    s1_cnt = sum(1 for r in repairs if str(r.get('severity') or '').upper() == 'S1')
    v_str = str(rec_obj.get('verdict') or '')
    t_str = str(rec_obj.get('tests') or '')
    oob_note = ('（含非白名单手动改动: %s，禁止自动合并）' % ','.join(business_oob[:4])) if business_oob else ''
    return {
        'verified': True,
        'status': 'wrapup_verified',
        'readOnlyVerified': bool(read_only_verified),
        'wrapupVerdict': v_str,
        'wrapupTests': t_str,
        'wrapupRecordId': record_id,
        'repairCount': len(repairs),
        's1RepairCount': s1_cnt,
        'wrapupWorktree': str(wt_path),
        'wrapupBranch': meta.get('branch'),
        'missing': [],
        'detail': '批次收口 %s 已核验: verdict=%s, tests=%s, 返工=%d (S1=%d)%s' % (record_id, v_str, t_str, len(repairs), s1_cnt, oob_note),
    }


def _kernel_merge_wrapup(docs, batch_idx, record_id=None, auto_cleanup=False):
    import maintain_docs
    docs = Path(docs).resolve()
    roots = resolve_roots(docs)
    project_root = Path(roots['projectRoot']).resolve()
    ver = _verify_batch_wrapup_completion(docs, batch_idx)
    if not ver.get('verified'):
        return {
            'merged': False,
            'code': 'WRAPUP_NOT_VERIFIED',
            'missing': ver.get('missing') or [],
            'reason': '收口记录尚未通过硬证据与白名单核验: ' + '、'.join(ver.get('missing') or []),
        }
    verified_rid = ver.get('wrapupRecordId')
    if record_id and str(record_id).strip() and str(record_id).strip() != verified_rid:
        return {
            'merged': False,
            'code': 'WRAPUP_RECORD_ID_MISMATCH',
            'reason': '请求合并的收口记录 ID (%s) 与当前已核验记录 (%s) 不一致' % (str(record_id).strip(), verified_rid),
        }
    reg = read_json(_wrapup_registry_path(docs), {}) or {}
    rid = verified_rid or (reg.get('latestByBatch') or {}).get(str(batch_idx))
    meta = ((reg.get('records') or {}).get(rid) or {}) if rid else {}
    wt_path = Path(meta['worktree']).resolve()
    branch_name = meta['branch']
    head_oid = _git_rev(wt_path, 'HEAD') or ''
    pres = read_json(docs / '_run/presentation.json', {}) or {}
    base_branch = ((pres.get('handoff') or {}).get('mainBranch')) or 'main'

    from workflow_data import refresh_unchanged
    refresh_unchanged(project_root)
    dirty_main = [str(p) for p in uncommitted_paths(project_root)]
    if dirty_main:
        return {
            'merged': False,
            'code': 'MAIN_CHECKOUT_DIRTY',
            'reason': '主检出存在未提交改动，无法合并收口记录',
        }

    gh_env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='never')
    try:
        subprocess.run(
            ['git', '-C', str(wt_path), '-c', 'http.lowSpeedLimit=100', '-c', 'http.lowSpeedTime=5', 'push', '-u', 'origin', branch_name],
            stdin=subprocess.DEVNULL, capture_output=True, env=gh_env, timeout=30,
        )
    except Exception:
        pass

    pr_num = meta.get('pr')
    pr_state = None
    view_target = str(pr_num) if pr_num else branch_name
    view_proc = subprocess.run(
        ['gh', 'pr', 'view', view_target, '--json', 'number,state'],
        cwd=str(wt_path), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', errors='replace', env=gh_env, timeout=30,
    )
    if view_proc.returncode == 0 and view_proc.stdout.strip():
        try:
            v_obj = json.loads(view_proc.stdout)
            if v_obj.get('number'):
                pr_num = int(v_obj['number'])
            if isinstance(v_obj.get('state'), str):
                pr_state = v_obj['state'].strip().upper()
        except Exception:
            pass
    if not pr_num:
        create_proc = subprocess.run(
            [
                'gh', 'pr', 'create',
                '--base', base_branch,
                '--head', branch_name,
                '--title', 'chore(wrapup): %s' % rid,
                '--body', 'Automated batch wrap-up record `%s` (verdict=%s, tests=%s).' % (rid, ver.get('wrapupVerdict'), ver.get('wrapupTests')),
            ],
            cwd=str(wt_path), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', errors='replace', env=gh_env, timeout=45,
        )
        if create_proc.returncode != 0:
            return {
                'merged': False,
                'code': 'WRAPUP_PR_CREATE_FAILED',
                'reason': create_proc.stderr.strip() or create_proc.stdout.strip() or ('gh pr create exit %d' % create_proc.returncode),
            }
        m_num = re.search(r'(?:/pull/|#|^)(\d+)\s*$', create_proc.stdout.strip())
        if not m_num:
            return {
                'merged': False,
                'code': 'WRAPUP_PR_NUMBER_UNPARSED',
                'reason': '无法从 gh pr create 输出解析 PR 编号: ' + create_proc.stdout.strip(),
            }
        pr_num = int(m_num.group(1))
        pr_state = 'OPEN'
        meta['pr'] = pr_num
        write_json(_wrapup_registry_path(docs), reg)
    elif meta.get('pr') != pr_num:
        meta['pr'] = pr_num
        write_json(_wrapup_registry_path(docs), reg)

    if pr_state != 'MERGED':
        merge_proc = subprocess.run(
            ['gh', 'pr', 'merge', str(pr_num), '--merge', '--match-head-commit', head_oid],
            cwd=str(wt_path), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', errors='replace', env=gh_env, timeout=60,
        )
        if merge_proc.returncode != 0:
            # Double-check whether the PR was already merged remotely before reporting GH_MERGE_FAILED
            recheck_proc = subprocess.run(
                ['gh', 'pr', 'view', str(pr_num), '--json', 'state'],
                cwd=str(wt_path), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', errors='replace', env=gh_env, timeout=20,
            )
            already_merged_remote = False
            if recheck_proc.returncode == 0 and recheck_proc.stdout.strip():
                try:
                    already_merged_remote = (json.loads(recheck_proc.stdout).get('state') or '').upper() == 'MERGED'
                except Exception:
                    already_merged_remote = False
            if not already_merged_remote:
                return {
                    'merged': False,
                    'code': 'GH_MERGE_FAILED',
                    'reason': merge_proc.stderr.strip() or merge_proc.stdout.strip() or ('gh pr merge exit %d' % merge_proc.returncode),
                }
            pr_state = 'MERGED'

    ff_ok, pull_err = _fast_forward_main_checkout(project_root, docs, base_branch, required_commit=head_oid)
    if not ff_ok:
        hint = ('（pull 输出: %s）' % pull_err[:160]) if pull_err else ''
        return {
            'merged': False,
            'alreadyMergedOnRemote': True,
            'pr': pr_num,
            'code': 'MAIN_FAST_FORWARD_FAILED',
            'reason': '收口 PR #%d 已在远端合并，但主检出未能快进同步包含提交 %s%s；请在主检出执行 `git pull --ff-only origin %s`（或对齐本地分叉提交）后重新点击合并收口记录完成同步' % (
                pr_num, head_oid[:12], hint, base_branch
            ),
        }

    # Clean up merged wrapup worktree (never `git worktree prune` on Windows)
    subprocess.run(
        ['git', '-C', str(project_root), 'worktree', 'remove', '--force', str(wt_path)],
        capture_output=True, timeout=30,
    )
    tx_ref = 'bridge-wrapmerge-%d' % int(time.time())
    refresh_runtime(docs, tx_ref)
    import build_docs
    try:
        build_docs.rebuild_ignored_projections(docs)
    except Exception:
        pass
    if auto_cleanup:
        try:
            _cleanup_merged_worktrees(docs, only_record=rid)
        except Exception:
            pass
    return {
        'merged': True,
        'recordId': rid,
        'pr': pr_num,
        'verdict': ver.get('wrapupVerdict'),
        'tests': ver.get('wrapupTests'),
        'repairCount': ver.get('repairCount', 0),
        's1RepairCount': ver.get('s1RepairCount', 0),
        'snapshot': _kernel_snapshot(docs),
    }


def _verdict_ingest_refusal(parsed, block, target_head, wt, cur, exit_code):
    """Why the bridge must not record a reviewer's structured verdict for it, or '' when every guard holds."""
    import handoff_contract as hc
    if not block.get('present'):
        return 'NO_VERDICT_BLOCK'
    if not block.get('ok'):
        return block.get('reason') or 'VERDICT_BLOCK_INVALID'
    if exit_code != 0:
        return 'RUN_NOT_CLEAN_EXIT'
    if cur.get('githubState') == 'MERGED':
        return 'LANDED_AUDIT'
    if not target_head or not target_head.startswith(block['head']):
        return 'HEAD_MISMATCH'
    wt = Path(wt) if wt else None
    if not wt or not wt.is_dir() or _git_rev(wt, 'HEAD') != target_head:
        return 'WORKTREE_HEAD_MISMATCH'
    if uncommitted_paths(wt):
        return 'WORKTREE_DIRTY'
    if [v for v in parsed.get('verdicts') or [] if v != block['verdict']]:
        return 'CONFLICTING_TEXT_VERDICT'
    if not any(hc.evidence_located(e) for e in block['evidence']):
        return 'NO_LOCATED_EVIDENCE'
    if block['verdict'] == 'rework':
        return '' if block['reworkItems'] else 'REWORK_WITHOUT_ITEMS'
    if parsed.get('fences') or parsed.get('rework_prompt'):
        return 'REWORK_CONTENT_WITH_PASS'
    if block['reworkItems']:
        return 'PASS_WITH_REWORK_ITEMS'
    if not block['checks']:
        return 'NO_CHECK_EVIDENCE'
    if any(c['exit'] != 0 for c in block['checks']):
        return 'FAILED_CHECK_WITH_PASS'
    return ''


def _kernel_review_handoff(docs, task_id, run_id, reply_file=None, min_round=None, dispatch_contract_hash=None,
                           allow_ingest=False, exit_code=None):
    import maintain_docs
    import review_reply

    docs = Path(docs).resolve()
    _project_root, _wt, wt_docs, binding, cur, expected_hash = _task_docs(docs, task_id)
    target_docs = wt_docs if wt_docs.is_dir() else docs
    wt_bindings, _ = _inputs(target_docs)
    b_entry = (wt_bindings.get('tasks') or {}).get(task_id) or binding
    target_head = b_entry.get('head') or cur.get('reviewHead')
    c_hash = expected_hash or b_entry.get('contractHash') or ''

    raw_reply = ''
    if reply_file and Path(reply_file).is_file():
        raw_reply = Path(reply_file).read_text(encoding='utf-8', errors='replace')
    parsed = review_reply.parse_reply(raw_reply)

    d_chash = (dispatch_contract_hash or '').strip()
    contract_evolved = bool(d_chash and c_hash and d_chash != c_hash)
    min_r = 0 if contract_evolved else (int(min_round) if min_round is not None else 0)
    records = _task_review_records(docs, wt_docs, task_id)
    matched = [
        r for r in records
        if r.get('taskId') == task_id
        and (not c_hash or r.get('contractHash') == c_hash)
        and (not target_head or r.get('head') == target_head)
        and int(r.get('round') or 0) > min_r
    ]
    if matched:
        latest = max(matched, key=lambda r: int(r.get('round') or 0))
        digest_md = review_reply.compose_digest(latest, parsed, run_id, 'record-review')
        digest_path = _write_digest_mirrors(target_docs, docs, latest['recordId'], digest_md)
        rp_path = None
        rp_text = ''
        if latest.get('verdict') == 'rework' and parsed.get('rework_prompt'):
            rp_text = parsed['rework_prompt']
            rp_path = _write_rework_prompt_mirrors(target_docs, docs, latest['recordId'], rp_text)
        out = {
            'action': 'recorded',
            'recordId': latest['recordId'],
            'verdict': latest['verdict'],
            'digestFile': str(digest_path),
        }
        if rp_path is not None:
            out['reworkPromptFile'] = str(rp_path)
            out['reworkPrompt'] = rp_text
        return out

    block = parsed.get('verdict_block') or {'present': False}
    declined = ''
    if allow_ingest and block.get('present'):
        declined = _verdict_ingest_refusal(parsed, block, target_head, _wt, cur, exit_code)
        if not declined:
            import handoff_contract as hc
            evidence = ['[review-verdict] ' + e for e in block['evidence'] if hc.evidence_located(e)]
            evidence += ['[review-verdict] %s 退出码 %d' % (c['cmd'], c['exit']) for c in block['checks']]
            try:
                ns = argparse.Namespace(task=task_id, verdict=block['verdict'], rework_item=list(block['reworkItems']), evidence=evidence)
                record = maintain_docs.assemble_review(target_docs, ns)
                _record_review_with_refresh(target_docs, record, record['recordId'] + '-verdict')
                digest_md = review_reply.compose_digest(record, parsed, run_id, 'review-verdict')
                digest_path = _write_digest_mirrors(target_docs, docs, record['recordId'], digest_md)
                rp_text = ''
                rp_path = None
                if record.get('verdict') == 'rework':
                    rp_text = str(parsed.get('rework_prompt') or parsed.get('fences') or '').strip()
                    if rp_text:
                        rp_path = _write_rework_prompt_mirrors(target_docs, docs, record['recordId'], rp_text)
                out = {
                    'action': 'ingested',
                    'source': 'review-verdict',
                    'recordId': record['recordId'],
                    'verdict': record['verdict'],
                    'digestFile': str(digest_path),
                    'itemCount': len(record['reworkItems']),
                    'evidenceCount': len(record['evidence']),
                }
                if rp_path is not None:
                    out['reworkPromptFile'] = str(rp_path)
                    out['reworkPrompt'] = rp_text
                return out
            except WorkflowError as exc:
                declined = 'RECORD_REJECTED(%s)' % (exc.diagnostic or {}).get('code', 'WORKFLOW_ERROR')

    draft_reason = parsed.get('reason') or ''
    if allow_ingest and not declined and parsed.get('rework_ok'):
        try:
            ev_list = ['[reply-extract] ' + e for e in parsed['evidence']]
            ns = argparse.Namespace(
                task=task_id,
                verdict='rework',
                rework_item=list(parsed['items']),
                evidence=ev_list,
            )
            record = maintain_docs.assemble_review(target_docs, ns)
            _record_review_with_refresh(target_docs, record, record['recordId'] + '-reply')
            digest_md = review_reply.compose_digest(record, parsed, run_id, 'reply-extract')
            digest_path = _write_digest_mirrors(target_docs, docs, record['recordId'], digest_md)
            rp_text = str(parsed.get('rework_prompt') or '').strip()
            rp_path = _write_rework_prompt_mirrors(target_docs, docs, record['recordId'], rp_text) if rp_text else None
            out = {
                'action': 'ingested',
                'recordId': record['recordId'],
                'verdict': 'rework',
                'digestFile': str(digest_path),
                'itemCount': len(record['reworkItems']),
                'evidenceCount': len(record['evidence']),
            }
            if rp_path is not None:
                out['reworkPromptFile'] = str(rp_path)
                out['reworkPrompt'] = rp_text
            return out
        except WorkflowError as exc:
            draft_reason = (exc.diagnostic or {}).get('code', 'WORKFLOW_ERROR')

    if parsed.get('signal') == 'rework_draft' or draft_reason:
        if parsed.get('signal') in ('rework_extract', 'rework_draft'):
            draft_dir = target_docs / '_run/local/review-drafts'
            draft_dir.mkdir(parents=True, exist_ok=True)
            safe_rid = re.sub(r'[^A-Za-z0-9._-]', '_', str(run_id or 'draft'))
            draft_json = draft_dir / (safe_rid + '.json')
            draft_md = draft_dir / (safe_rid + '.md')
            draft_obj = {
                'taskId': task_id,
                'runId': run_id or safe_rid,
                'contractHash': c_hash,
                'head': target_head or '',
                'items': parsed['items'],
                'evidence': parsed['evidence'],
                'fences': parsed['fences'],
                'reworkPrompt': parsed.get('rework_prompt') or '',
                'tail': parsed['tail'],
                'verdicts': parsed['verdicts'],
                'reason': draft_reason or 'REWORK_DRAFT',
            }
            write_json(draft_json, draft_obj)
            md_txt = review_reply.compose_digest(
                {'recordId': safe_rid, 'taskId': task_id, 'verdict': 'rework'},
                parsed,
                run_id,
                'reply-draft',
            )
            draft_md.write_bytes(md_txt.encode('utf-8'))
            return {'action': 'draft', 'draftFile': str(draft_json), 'reason': draft_obj['reason']}

    if parsed.get('signal') == 'text_verdict':
        return {
            'action': 'text-verdict',
            'verdicts': parsed['verdicts'],
            'textVerdict': '/'.join(str(v) for v in parsed['verdicts']),
        }

    if declined:
        return {'action': 'declined', 'reason': declined}
    return {'action': 'none'}


def _kernel_review_adopt(docs, task_id, draft_path):
    import handoff_contract as hc
    import maintain_docs
    import review_reply

    docs = Path(docs).resolve()
    draft_file = Path(draft_path)
    if not draft_file.is_file():
        raise WorkflowError('REPLY_DRAFT_MISSING', task_id, 'existing draft json', draft_file, 'rerun review or refresh console')
    draft = read_json(draft_file, {}) or {}
    _project_root, _wt, wt_docs, binding, _cur, expected_hash = _task_docs(docs, task_id)
    target_docs = wt_docs if wt_docs.is_dir() else docs
    wt_bindings, _ = _inputs(target_docs)
    b_entry = (wt_bindings.get('tasks') or {}).get(task_id) or binding
    cur_hash = expected_hash or b_entry.get('contractHash') or ''
    cur_head = b_entry.get('head') or ''
    if (draft.get('contractHash') and draft.get('contractHash') != cur_hash) or (
        draft.get('head') and draft.get('head') != cur_head
    ):
        raise WorkflowError('REPLY_DRAFT_STALE', task_id, 'matching contractHash and head', draft_file, 'discard stale draft and re-review current head')

    items = [str(x).strip() for x in (draft.get('items') or []) if str(x).strip()]
    if not items:
        fallback_src = (draft.get('fences') or '') + '\n' + (draft.get('tail') or '')
        for ln in fallback_src.splitlines():
            s = ln.strip()
            if not s or s.startswith('```') or s.startswith('~~~') or s == '---' or s.startswith('…（'):
                continue
            clipped = re.sub(r'\s+', ' ', s)[:300].strip()
            if clipped and clipped not in items:
                items.append(clipped)
                if len(items) >= 8:
                    break
    if not items:
        raise WorkflowError('REPLY_ITEMS_MISSING', task_id, 'at least 1 rework item in draft', draft_file, 'edit or discard draft and record review explicitly')

    temp_ns = argparse.Namespace(task=task_id, verdict='rework', rework_item=items, evidence=['anchor.md:1'])
    record = maintain_docs.assemble_review(target_docs, temp_ns)
    rid = record['recordId']
    ev_list = [
        '[reply-adopted] ' + str(e).strip()
        for e in (draft.get('evidence') or [])
        if hc.evidence_located(str(e))
    ]
    ev_list.append('[reply-adopted] 审查会话末尾正文摘要 _run/local/review-digests/%s.md:1' % rid)
    record['evidence'] = ev_list

    _record_review_with_refresh(target_docs, record, rid + '-adopt')
    parsed_like = {
        'fences': draft.get('fences') or '',
        'tail': draft.get('tail') or '',
        'items': items,
        'evidence': ev_list,
        'verdicts': draft.get('verdicts') or ['rework'],
        'truncated': False,
        'redactions': 0,
    }
    digest_md = review_reply.compose_digest(record, parsed_like, draft.get('runId') or rid, 'reply-adopted')
    digest_path = _write_digest_mirrors(target_docs, docs, rid, digest_md)
    rp_text = str(draft.get('reworkPrompt') or draft.get('fences') or '').strip()
    rp_path = _write_rework_prompt_mirrors(target_docs, docs, rid, rp_text) if rp_text else None

    adopted_file = draft_file.with_suffix('.adopted.json')
    try:
        draft_file.replace(adopted_file)
    except OSError:
        shutil.move(str(draft_file), str(adopted_file))

    out = {
        'action': 'adopted',
        'recordId': rid,
        'verdict': 'rework',
        'digestFile': str(digest_path),
    }
    if rp_path is not None:
        out['reworkPromptFile'] = str(rp_path)
        out['reworkPrompt'] = rp_text
    return out


_CONTROL_NAMES = ('code-reviews.json', 'task-heads.json', 'task-reviews.json', 'revalidation.json', 'runtime-state.json', 'runtime-refresh.json',
                  'task-intents.json', 'task-local.json', 'project-config.json', 'review.json')
_CONTROL_DIRS = ('task-bindings', 'control-inputs', 'review-history', 'local', 'github-facts', 'transactions', 'preparations')


def _worktree_entries(project_root):
    """`git worktree list --porcelain` as dicts of path, head and branch (short name; '' when detached)."""
    proc = subprocess.run(['git', '-C', str(project_root), 'worktree', 'list', '--porcelain'],
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
    entries, cur = [], {}
    for line in proc.stdout.splitlines() + ['']:
        if not line.strip():
            if cur.get('path'):
                entries.append(cur)
            cur = {}
        elif line.startswith('worktree '):
            cur['path'] = line[len('worktree '):].strip()
        elif line.startswith('HEAD '):
            cur['head'] = line[5:].strip()
        elif line.startswith('branch '):
            ref = line[7:].strip()
            cur['branch'] = ref[len('refs/heads/'):] if ref.startswith('refs/heads/') else ref
        elif line.strip() == 'prunable' or line.startswith('prunable '):
            cur['prunable'] = True
    return entries


def _only_control_records(paths, docs_rel):
    """True when every changed path is a control record of the documentation `_run` (already folded into the main checkout)."""
    prefix = '_run/' if docs_rel in ('.', '') else docs_rel.rstrip('/') + '/_run/'
    for item in paths:
        rel = str(item).replace(chr(92), '/')
        if not rel.startswith(prefix):
            return False
        tail = rel[len(prefix):]
        if tail.split('/')[0] not in _CONTROL_DIRS and tail not in _CONTROL_NAMES:
            return False
    return True


def _log_worktree_cleanup(docs, entry):
    path = Path(docs).resolve() / '_run/local/worktree-cleanup.jsonl'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        old = path.read_text(encoding='utf-8').splitlines() if path.is_file() else []
        old.append(json.dumps(dict(entry, at=int(time.time())), ensure_ascii=False))
        path.write_text('\n'.join(old[-300:]) + '\n', encoding='utf-8')
    except OSError:
        pass


def _cleanup_merged_worktrees(docs, only_task=None, only_record=None, busy_tasks=(), busy_paths=()):
    """Removes the linked worktrees (and their local branches) of work that has landed. Every guard must hold; a worktree that
    fails one is skipped and logged, never forced: the main checkout; a branch that is not `task/*` or `wrapup/*`; a run that
    holds the task or the directory; a head that is not an ancestor of the main checkout's HEAD; a task whose pull request is not
    merged (a freshly prepared worktree is an ancestor too); any change that is not an ignored file or a control record already
    folded into the main checkout. Branches are only ever removed with `git branch -d`."""
    docs = Path(docs).resolve()
    project_root = Path(resolve_roots(docs)['projectRoot']).resolve()
    try:
        docs_rel = docs.relative_to(project_root).as_posix()
    except ValueError:
        docs_rel = '.'
    git = lambda *a: subprocess.run(['git', '-C', str(project_root), *a], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
    norm = lambda s: os.path.normcase(os.path.realpath(str(s)))
    main_head = _git_rev(project_root, 'HEAD')
    out = {'cleaned': [], 'skipped': []}
    if not main_head:
        return dict(out, status='blocked', reason='主检出 HEAD 不可读')
    busy_tasks = {str(x) for x in busy_tasks or ()}
    busy_dirs = [norm(x) for x in busy_paths or () if x]
    reg = read_json(_wrapup_registry_path(docs), {}) or {}
    wrap_records = (reg.get('records') or {}) if isinstance(reg.get('records'), dict) else {}
    entries = _worktree_entries(project_root)
    main_path = norm(entries[0]['path']) if entries else norm(project_root)

    def skip(entry, reason):
        item = {'path': entry.get('path'), 'branch': entry.get('branch'), 'reason': reason}
        out['skipped'].append(item)
        _log_worktree_cleanup(docs, dict(item, action='skipped'))

    def branch_merged(branch):
        return git('merge-base', '--is-ancestor', branch, main_head).returncode == 0

    removed_branches = set()
    for entry in entries:
        branch = entry.get('branch') or ''
        kind, _, key = branch.partition('/')
        if kind not in ('task', 'wrapup') or not key:
            continue
        if only_task and not (kind == 'task' and key == only_task):
            continue
        if only_record and not (kind == 'wrapup' and key == only_record):
            continue
        wt = Path(entry['path'])
        if norm(wt) == main_path or norm(wt) == norm(project_root):
            skip(entry, 'IS_MAIN_CHECKOUT')
            continue
        if (kind == 'task' and key in busy_tasks) or any(norm(wt) == d or d.startswith(norm(wt) + os.sep) for d in busy_dirs):
            skip(entry, 'BUSY_RUN')
            continue
        if kind == 'task':
            try:
                cur = (read_runtime(docs, [key]).get('tasks') or {}).get(key) or {}
            except Exception:
                cur = {}
            if cur.get('githubState') != 'MERGED':
                skip(entry, 'TASK_NOT_LANDED')
                continue
        elif not (wrap_records.get(key) or {}).get('pr'):
            skip(entry, 'WRAPUP_NOT_MERGED')
            continue
        if not wt.is_dir() or entry.get('prunable'):
            git('worktree', 'remove', '--force', str(wt))
            if os.name != 'nt':
                git('worktree', 'prune')
            if branch_merged(branch) and git('branch', '-d', branch).returncode == 0:
                removed_branches.add(branch)
                out['cleaned'].append({'path': str(wt), 'branch': branch, 'note': 'stale registration pruned'})
                _log_worktree_cleanup(docs, {'action': 'cleaned', 'path': str(wt), 'branch': branch, 'note': 'stale'})
            continue
        wt_head = entry.get('head') or _git_rev(wt, 'HEAD')
        if not wt_head or git('merge-base', '--is-ancestor', wt_head, main_head).returncode != 0:
            skip(entry, 'NOT_MERGED_INTO_MAIN')
            continue
        dirty = [str(x) for x in uncommitted_paths(wt)]
        if dirty and not _only_control_records(dirty, docs_rel):
            skip(entry, 'UNCOMMITTED_WORK(%s)' % ', '.join(dirty[:3]))
            continue
        wt_docs = wt if docs_rel == '.' else wt / docs_rel
        try:
            _merge_worktree_code_reviews_into_main(docs, wt_docs, task_id=key if kind == 'task' else None)
            if wt_docs.is_dir() and (wt_docs / '_run/code-reviews.json').is_file():
                wanted = {r.get('recordId') for r in read_code_reviews(wt_docs, stored=True).get('records') or []
                          if isinstance(r, dict) and (kind != 'task' or r.get('taskId') == key)}
                have = {r.get('recordId') for r in read_code_reviews(docs, stored=True).get('records') or [] if isinstance(r, dict)}
                if not wanted <= have:
                    skip(entry, 'REVIEW_RECORDS_NOT_FOLDED')
                    continue
        except Exception as exc:
            skip(entry, 'REVIEW_RECORDS_UNREADABLE(%s)' % type(exc).__name__)
            continue
        removed = git('worktree', 'remove', '--force', str(wt))
        if removed.returncode != 0:
            skip(entry, 'REMOVE_FAILED(%s)' % (removed.stderr.strip() or removed.stdout.strip())[:160])
            continue
        if os.name != 'nt':
            git('worktree', 'prune')
        branch_note = 'branch deleted' if git('branch', '-d', branch).returncode == 0 else 'branch kept'
        removed_branches.add(branch)
        out['cleaned'].append({'path': str(wt), 'branch': branch, 'note': branch_note})
        _log_worktree_cleanup(docs, {'action': 'cleaned', 'path': str(wt), 'branch': branch, 'note': branch_note})
    # A branch whose worktree the merge flow already removed.
    if only_task and 'task/' + only_task not in removed_branches and not any(e.get('branch') == 'task/' + only_task for e in entries):
        branch = 'task/' + only_task
        try:
            only_cur = (read_runtime(docs, [only_task]).get('tasks') or {}).get(only_task) or {}
        except Exception:
            only_cur = {}
        if only_cur.get('githubState') == 'MERGED' and git('rev-parse', '--verify', '--quiet', 'refs/heads/' + branch).returncode == 0 and branch_merged(branch):
            if git('branch', '-d', branch).returncode == 0:
                out['cleaned'].append({'path': None, 'branch': branch, 'note': 'branch deleted'})
                _log_worktree_cleanup(docs, {'action': 'cleaned', 'branch': branch, 'note': 'branch only'})
    return dict(out, status='ok')


def _kernel_auto_merge(docs, task_id, auto_cleanup=False):
    docs = Path(docs).resolve()
    roots = resolve_roots(docs)
    project_root = Path(roots['projectRoot']).resolve()
    try:
        docs_rel = docs.relative_to(project_root).as_posix()
    except ValueError:
        docs_rel = '.'
    rt = read_runtime(docs, [task_id])
    cur = (rt.get('tasks') or {}).get(task_id) or {}
    binding = cur.get('binding') or {}
    wt = Path(binding['worktree']).resolve() if binding.get('worktree') else project_root
    wt_docs = wt if docs_rel == '.' else (wt / docs_rel)
    target_docs = wt_docs if wt_docs.is_dir() else docs
    wt_bindings, _ = _inputs(target_docs)
    b_entry = (wt_bindings.get('tasks') or {}).get(task_id) or binding
    rev_check = _kernel_verify_completion(docs, task_id, 'review')
    if not rev_check.get('verified') or rev_check.get('reviewVerdict') != 'pass':
        return {
            'merged': False,
            'code': 'CODE_REVIEW_PASS_REQUIRED',
            'reason': '当前契约与 HEAD 尚无 pass 代码审查记录',
        }
    try:
        pre_tx = 'bridge-premerge-%s-%d' % (re.sub(r'[^A-Za-z0-9_-]', '_', task_id), int(time.time()))
        refresh_runtime(target_docs, pre_tx)
        check = verify_execution_binding(target_docs, task_id, 'merge', None)
    except WorkflowError as exc:
        err_code = (exc.diagnostic or {}).get('code', 'MERGE_BLOCKED')
        return {'merged': False, 'code': err_code, 'reason': str(exc)}

    checked_binding = check.get('binding') or b_entry or binding
    stack_ver = check.get('stackVerification') or {}
    is_official_stack = bool(stack_ver or checked_binding.get('stack') or 'official-stack' in (check.get('verifiedScopes') or ()))
    target = stack_ver.get('mergeTarget') or (
        {'kind': 'pr', 'number': checked_binding['pr']} if checked_binding.get('pr') else {}
    )
    head_oid = checked_binding.get('head') or b_entry.get('head') or cur.get('reviewHead') or ''
    if (is_official_stack or target.get('kind') == 'stack') and target.get('number'):
        cmd = ['gh', 'stack', 'merge', str(target['number'])]
    elif target.get('number'):
        cmd = ['gh', 'pr', 'merge', str(target['number']), '--merge', '--match-head-commit', str(head_oid)]
    else:
        return {'merged': False, 'code': 'NO_MERGE_TARGET', 'reason': '未找到可合并的 PR 或官方栈目标'}
    pres = read_json(docs / '_run/presentation.json', {}) or {}
    base_branch = ((pres.get('handoff') or {}).get('mainBranch')) or 'main'
    from workflow_data import refresh_unchanged
    refresh_unchanged(project_root)
    dirty_main = [str(p) for p in uncommitted_paths(project_root)]
    if dirty_main:
        return {
            'merged': False,
            'code': 'MAIN_CHECKOUT_DIRTY',
            'reason': '主检出存在未提交改动（%s），合并前请保持主检出干净以确保快进同步' % ', '.join(dirty_main[:4]),
        }
    cur_main_br = subprocess.run(
        ['git', '-C', str(project_root), 'branch', '--show-current'],
        capture_output=True, text=True, encoding='utf-8', timeout=15,
    ).stdout.strip()
    if cur_main_br and cur_main_br != base_branch:
        return {
            'merged': False,
            'code': 'MAIN_WORKTREE_MISMATCH',
            'reason': '主检出当前位于分支 %s（期望基线分支 %s）' % (cur_main_br, base_branch),
        }
    _merge_worktree_code_reviews_into_main(docs, wt_docs, task_id=task_id)
    pull_env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='never')
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(wt),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            env=pull_env,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return {
            'merged': False,
            'code': 'GH_MERGE_FAILED',
            'reason': 'gh merge 执行超时 (60s)',
        }
    if proc.returncode != 0:
        err_out = (proc.stderr.strip() or proc.stdout.strip() or ('exit ' + str(proc.returncode)))
        # Double-check whether the PR was already merged on remote (e.g. manual click or previous fast-forward retry)
        already_merged_remote = False
        if target.get('kind') == 'pr' and target.get('number'):
            try:
                re_p = subprocess.run(
                    ['gh', 'pr', 'view', str(target['number']), '--json', 'state'],
                    cwd=str(wt if wt.is_dir() else project_root),
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', errors='replace', env=pull_env, timeout=20,
                )
                if re_p.returncode == 0 and re_p.stdout.strip():
                    already_merged_remote = (json.loads(re_p.stdout).get('state') or '').upper() == 'MERGED'
            except Exception:
                already_merged_remote = False
        if not already_merged_remote:
            return {
                'merged': False,
                'code': 'GH_MERGE_FAILED',
                'reason': err_out,
            }
    # Ensure main checkout's `task-local.json` also knows the PR number recorded inside the worktree
    pr_num_recorded = checked_binding.get('pr') or target.get('number')
    local_ptr_path = docs / '_run/task-local.json'
    if pr_num_recorded and local_ptr_path.is_file():
        local_ptr = read_json(local_ptr_path, {}) or {}
        prep_map = local_ptr.get('prepared')
        if isinstance(prep_map, dict) and isinstance(prep_map.get(task_id), dict):
            if not prep_map[task_id].get('pr'):
                prep_map[task_id]['pr'] = int(pr_num_recorded)
                prep_map[task_id]['prState'] = 'created'
                write_json(local_ptr_path, local_ptr)
    _write_manual_intents(docs, {task_id: None})
    tx = 'bridge-automerge-refresh-%d' % int(time.time())
    rt_after_merge = refresh_runtime(docs, tx)
    merged_task_rt = ((rt_after_merge or {}).get('tasks') or {}).get(task_id) or {}
    req_commit = merged_task_rt.get('mergeCommit') or head_oid
    # Determine the exact commit main checkout MUST contain after fast-forward:
    # - If `origin` is a reachable git remote, fetch `origin <base_branch>` (`FETCH_HEAD`):
    #   main checkout MUST advance to contain `FETCH_HEAD` (and `req_commit` whenever `FETCH_HEAD` contains `req_commit`).
    #   (Pure offline unit tests with a synthetic URL or JSON-only fake `gh` that did not advance `origin/<base_branch>` are handled cleanly.)
    enforced_commit = None
    try:
        f_chk = subprocess.run(
            ['git', '-C', str(project_root), '-c', 'http.lowSpeedLimit=100', '-c', 'http.lowSpeedTime=5', 'fetch', '--no-tags', 'origin', base_branch],
            stdin=subprocess.DEVNULL, capture_output=True, env=pull_env, timeout=20,
        )
        if f_chk.returncode == 0:
            remote_tip = _git_rev(project_root, 'FETCH_HEAD')
            if remote_tip and re.fullmatch(r'[0-9a-f]{40,64}', remote_tip):
                enforced_commit = remote_tip
                if req_commit and re.fullmatch(r'[0-9a-f]{40,64}', str(req_commit)):
                    in_remote = subprocess.run(
                        ['git', '-C', str(project_root), 'merge-base', '--is-ancestor', str(req_commit), remote_tip],
                        capture_output=True, timeout=10,
                    )
                    if in_remote.returncode == 0:
                        enforced_commit = req_commit
    except Exception:
        enforced_commit = None
    ff_ok, pull_err = _fast_forward_main_checkout(
        project_root,
        docs,
        base_branch,
        required_commit=enforced_commit,
    )
    if not ff_ok:
        hint = ('（pull 输出: %s）' % pull_err[:160]) if pull_err else ''
        return {
            'merged': False,
            'alreadyMergedOnRemote': True,
            'code': 'MAIN_FAST_FORWARD_FAILED',
            'reason': 'PR 已在远端合并，但主检出未能快进同步到 %s%s；请在主检出执行 `git pull --ff-only origin %s` 后重试' % (
                str(req_commit)[:12], hint, base_branch
            ),
        }
    if wt != project_root and wt.is_dir():
        try:
            if not uncommitted_paths(wt):
                subprocess.run(
                    ['git', '-C', str(project_root), 'worktree', 'remove', '--force', str(wt)],
                    capture_output=True, timeout=30,
                )
        except Exception:
            pass
    import build_docs
    try:
        build_docs.rebuild_ignored_projections(docs)
    except Exception:
        pass
    cleanup = None
    if auto_cleanup:
        try:
            cleanup = _cleanup_merged_worktrees(docs, only_task=task_id)
        except Exception as exc:
            cleanup = {'status': 'error', 'reason': type(exc).__name__ + ': ' + str(exc)[:160]}
    return {'merged': True, 'target': target, 'snapshot': _kernel_snapshot(docs), 'cleanup': cleanup}


def run_kernel(docs, op, rest):
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument('--task')
    p.add_argument('--role')
    p.add_argument('--parent-pr', type=int)
    p.add_argument('--intents-json')
    p.add_argument('--reset', action='store_true')
    p.add_argument('--stage')
    p.add_argument('--promote', action='store_true')
    p.add_argument('--min-round', type=int)
    p.add_argument('--baseline-head')
    p.add_argument('--dispatch-contract-hash')
    p.add_argument('--run-id')
    p.add_argument('--reply-file')
    p.add_argument('--allow-ingest', action='store_true')
    p.add_argument('--no-snapshot', action='store_true')
    p.add_argument('--auto-cleanup', action='store_true')
    p.add_argument('--only-task')
    p.add_argument('--only-record')
    p.add_argument('--busy-task', action='append')
    p.add_argument('--busy-path', action='append')
    p.add_argument('--exit-code', type=int)
    p.add_argument('--draft')
    p.add_argument('--batch', type=int)
    p.add_argument('--record-id')
    p.add_argument('--auto-mode', action='store_true')
    p.add_argument('--auto-bind-pr', action='store_true')
    p.add_argument('--room-id')
    p.add_argument('--payload-json')
    ns, _ = p.parse_known_args(rest)
    # Redirect human-readable stdout chatter (e.g. install_project inside prepare_task) away from RPC JSON stdout
    chatter = io.StringIO()
    with contextlib.redirect_stdout(chatter):
        if op == 'snapshot':
            out = _kernel_snapshot(docs)
        elif op == 'prepare-and-compile':
            out = _kernel_prepare_and_compile(docs, ns.task, ns.role, ns.parent_pr, auto_mode=bool(ns.auto_mode),
                                              with_snapshot=not ns.no_snapshot)
        elif op == 'wrapup-status':
            snap = _kernel_snapshot(docs)
            w_list = snap.get('wrapup') or []
            if ns.batch is not None:
                out = next((w for w in w_list if w.get('batchIndex') is not None and int(w['batchIndex']) == ns.batch), {'error': 'BATCH_UNKNOWN', 'batchIndex': ns.batch})
            else:
                out = {'wrapup': w_list}
        elif op == 'prepare-wrapup':
            b_idx = int(ns.batch if ns.batch is not None else _parse_batch_task_id(ns.task))
            out = _prepare_batch_wrapup(docs, b_idx, auto_mode=False, create_worktree=False)
        elif op == 'merge-wrapup':
            b_idx = int(ns.batch if ns.batch is not None else _parse_batch_task_id(ns.task))
            out = _kernel_merge_wrapup(docs, b_idx, record_id=ns.record_id, auto_cleanup=ns.auto_cleanup)
        elif op == 'verify-completion':
            out = _kernel_verify_completion(
                docs,
                ns.task,
                ns.role,
                ns.min_round,
                ns.baseline_head,
                dispatch_contract_hash=ns.dispatch_contract_hash,
                auto_bind_pr=bool(ns.auto_bind_pr),
            )
        elif op == 'review-handoff':
            out = _kernel_review_handoff(
                docs,
                ns.task,
                ns.run_id,
                ns.reply_file,
                ns.min_round,
                dispatch_contract_hash=ns.dispatch_contract_hash,
                allow_ingest=ns.allow_ingest,
                exit_code=ns.exit_code,
            )
        elif op == 'review-adopt':
            out = _kernel_review_adopt(docs, ns.task, ns.draft)
        elif op == 'refresh-runtime':
            tx = 'bridge-refresh-%d' % int(time.time())
            refresh_runtime(Path(docs).resolve(), tx)
            out = _kernel_snapshot(docs)
        elif op == 'auto-merge':
            out = _kernel_auto_merge(docs, ns.task, auto_cleanup=ns.auto_cleanup)
        elif op == 'cleanup-worktrees':
            out = _cleanup_merged_worktrees(docs, only_task=ns.only_task, only_record=ns.only_record,
                                            busy_tasks=ns.busy_task or (), busy_paths=ns.busy_path or ())
        elif op == 'set-intent':
            updates = json.loads(ns.intents_json) if ns.intents_json else {}
            _write_manual_intents(docs, updates, reset=bool(ns.reset))
            out = _kernel_snapshot(docs)
        elif op == 'stage-status':
            import stage_collab
            out = stage_collab.stage_status_payload(docs)
        elif op == 'stage-collab':
            import stage_collab
            out = stage_collab.run_stage_collab(docs, ns.stage, promote=bool(ns.promote))
        elif op == 'room-list':
            import stage_collab
            out = stage_collab.list_discussion_rooms(docs, room_id=ns.room_id)
        elif op == 'room-plan':
            import stage_collab
            pl = json.loads(ns.payload_json) if ns.payload_json else {}
            out = stage_collab.plan_discussion_room(
                docs,
                pl.get('stage') or 'S2',
                questions=pl.get('questions'),
                roles=pl.get('roles'),
                rounds=pl.get('rounds'),
                max_chars=pl.get('maxChars', 1200),
                room_id=pl.get('roomId'),
            )
        elif op == 'room-confirm':
            import stage_collab
            pl = json.loads(ns.payload_json) if ns.payload_json else {}
            out = stage_collab.confirm_room_selection(
                docs,
                pl.get('roomId') or '',
                role_selections=pl.get('roles') or {},
                source=pl.get('source') or 'console-ui',
                save_preference=bool(pl.get('savePreference')),
                interactive=False,
            )
        elif op == 'room-prepare':
            import stage_collab
            out = stage_collab.prepare_room_execution_context(docs, ns.room_id or '')
        elif op == 'room-finalize':
            import stage_collab
            out = stage_collab.finalize_discussion_room(docs, ns.room_id or '')
        elif op == 'room-start':
            import stage_collab
            out = stage_collab.run_discussion_room(docs, ns.room_id or '')
        else:
            raise ValueError('unknown kernel op: ' + str(op))
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace', newline='\n')
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + '\n')
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) >= 3 and argv[1] == '--kernel':
        try:
            return run_kernel(argv[0], argv[2], argv[3:])
        except WorkflowError as exc:
            err_code = (exc.diagnostic or {}).get('code', 'WORKFLOW_ERROR')
            sys.stderr.write('%s: %s\n' % (err_code, exc))
            return 2
        except Exception as exc:
            sys.stderr.write('BRIDGE_KERNEL_ERROR: %s\n' % exc)
            return 1

    parser = argparse.ArgumentParser(description='Dispatch console bridge for unattended-run')
    parser.add_argument('docs', help='Documentation root directory')
    sub = parser.add_subparsers(dest='command')

    p_serve = sub.add_parser('serve', help='Start local 127.0.0.1 HTTP/SSE dispatch console bridge')
    p_serve.add_argument('--port', type=int, default=0, help='TCP port on 127.0.0.1 (0 = random free port)')
    p_serve.add_argument('--open', action='store_true', help='Open console URL in default browser')
    p_serve.add_argument('--ready-file', help='Optional path to write listening JSON receipt')

    p_open = sub.add_parser('open', help='Reuse running bridge or launch background instance and open console')
    p_open.add_argument('--trust-here', action='store_true', help='Add docs directory to trusted allowlist before opening')
    p_open.add_argument('--no-browser', action='store_true', help='Start or reuse bridge without opening browser')

    p_reg = sub.add_parser('register-protocol', help='Register user-level unattended:// URL protocol handler')
    p_reg.add_argument('--scheme', default='unattended', help='URL scheme name (default: unattended)')

    p_unreg = sub.add_parser('unregister-protocol', help='Remove user-level URL protocol registration')
    p_unreg.add_argument('--scheme', default='unattended', help='URL scheme name (default: unattended)')

    sub.add_parser('trust', help='Add docs directory to user-level unattended:// trust allowlist')
    sub.add_parser('untrust', help='Remove docs directory from user-level unattended:// trust allowlist')

    p_doc = sub.add_parser('doctor', help='Detect Orca & local Agent CLIs, auth status and models')
    p_doc.add_argument('--refresh', action='store_true', help='Bypass cache and run live CLI probes')
    p_mod = sub.add_parser('models', help='List dynamically discovered models per CLI')
    p_mod.add_argument('--refresh', action='store_true', help='Bypass cache and run live CLI probes')
    sub.add_parser('build-bin', help='Compile/locate native unattended-bridge binary and print path')
    p_exec = sub.add_parser('exec-plan', help='Execute a StagePlan JSON via native unattended-bridge')
    p_exec.add_argument('--plan', required=True, help='Path to StagePlan JSON')
    p_exec.add_argument('--result', help='Optional output StagePlanResult JSON path')

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help(sys.stderr)
        return 2

    docs = Path(args.docs).resolve()

    if args.command == 'trust':
        if not docs.is_dir():
            sys.stderr.write('DOCS_NOT_DIR: 文档目录不存在：%s\n' % docs)
            return 2
        res = _trust_add(docs, via='cli')
        _emit_json(res)
        return 0

    if args.command == 'untrust':
        res = _trust_remove(docs)
        _emit_json(res)
        return 0

    if args.command == 'unregister-protocol':
        return _cmd_unregister_protocol(scheme=args.scheme)

    if args.command == 'register-protocol':
        return _cmd_register_protocol(docs, scheme=args.scheme)

    if args.command == 'open':
        return _cmd_open(docs, trust_here=bool(args.trust_here), no_browser=bool(args.no_browser))

    try:
        bin_path = ensure_bridge_binary()
    except WorkflowError as exc:
        diag = exc.diagnostic or {}
        sys.stderr.write('%s: %s (%s)\n' % (diag.get('code', 'WORKFLOW_ERROR'), diag.get('missing', exc), diag.get('retry', '')))
        return 2

    if args.command == 'build-bin':
        print(str(bin_path))
        return 0

    if args.command in ('doctor', 'models'):
        cmd = [str(bin_path), args.command, '--docs', str(docs)]
        if getattr(args, 'refresh', False):
            cmd.append('--refresh')
        proc = subprocess.run(cmd)
        return proc.returncode

    if args.command == 'exec-plan':
        cmd = [str(bin_path), 'exec-plan', '--docs', str(docs), '--plan', str(Path(args.plan).resolve())]
        if args.result:
            cmd += ['--result', str(Path(args.result).resolve())]
        proc = subprocess.run(cmd)
        return proc.returncode

    if args.command == 'serve':
        if not (docs / 'index.html').is_file():
            import maintain_docs
            maintain_docs.build(docs)
        try:
            _trust_add(docs, via='serve')
        except Exception:
            pass
        ready_file = Path(args.ready_file).resolve() if args.ready_file else (docs / '_run/local/bridge.json')
        run_js = HERE / 'run.js'
        cmd = [
            str(bin_path),
            'serve',
            '--docs', str(docs),
            '--bridge-py', str(Path(__file__).resolve()),
            '--run-js', str(run_js),
            '--port', str(args.port),
            '--ready-file', str(ready_file),
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=None, text=True, encoding='utf-8', errors='replace')
        try:
            first_line = proc.stdout.readline() if proc.stdout else ''
            if first_line:
                sys.stdout.write(first_line)
                sys.stdout.flush()
                if args.open:
                    try:
                        info = json.loads(first_line)
                        if info.get('url'):
                            _maybe_open_browser(info['url'])
                    except Exception:
                        pass
            if proc.stdout:
                for line in proc.stdout:
                    sys.stdout.write(line)
                    sys.stdout.flush()
            return proc.wait()
        except KeyboardInterrupt:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
            return 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
