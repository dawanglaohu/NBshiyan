"""Drive the shipped recovery CLIs through a real Linux terminal in acceptance."""

import errno
import json
import os
import re
import select
import signal
import sys
import termios
import time


def run(mode, target, reason):
    owner = mode == "owner"
    command = "admin-authorize-recovery.mjs" if owner else "admin-reset-initial-password.mjs"
    args = ["node", f"scripts/{command}", "--id", target]
    args += ["--reason", reason, "--set-password"] if owner else ["--clear-pending-enroll"]
    password = sys.stdin.buffer.readline().rstrip(b"\r\n") if owner else b""
    if os.geteuid() != 0 or (owner and not password):
        raise RuntimeError("Acceptance requires an isolated Linux OS-owner terminal")

    pid, fd = os.forkpty()
    if pid == 0:
        os.execvp(args[0], args)

    output = bytearray()
    prompts = ["新的待生效密码（不回显）：".encode(), "再输一次：".encode()]
    sent = 0
    done = False
    deadline = time.monotonic() + 20
    try:
        while time.monotonic() < deadline:
            if owner and sent < len(prompts) and prompts[sent] in output:
                if not termios.tcgetattr(fd)[3] & termios.ECHO:
                    os.write(fd, password + b"\n")
                    sent += 1
            if not select.select([fd], [], [], 0.05)[0]:
                continue
            try:
                data = os.read(fd, 4096)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                data = b""
            if not data:
                done = True
                break
            output.extend(data)
        if not done:
            raise RuntimeError("The CLI did not finish in its terminal")
    finally:
        os.close(fd)
        if not done:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        _, status = os.waitpid(pid, 0)

    exit_code = os.WEXITSTATUS(status) if os.WIFEXITED(status) else -1
    if owner:
        tokens = re.findall("一次性恢复凭据（只显示这一次）：([A-Za-z0-9_-]{43})".encode(), output)
        if exit_code != 0 or sent != 2 or password in output or len(tokens) != 1:
            raise RuntimeError("TTY password hiding or one-time permit issuance failed")
        return {"permit": tokens[0].decode("ascii"), "hiddenPrompts": sent}
    if exit_code != 3 or "已经绑定 2FA，脚本拒绝修改".encode() not in output or "不回显".encode() in output:
        raise RuntimeError("The initial-password guard did not refuse the bound administrator")
    return {"guardExit": exit_code}


if __name__ == "__main__":
    try:
        print(json.dumps(run(*sys.argv[1:])))
    except Exception:
        # Never relay the raw PTY transcript or its inputs on failure.
        sys.exit("M7-T5 CLI terminal assertion failed")
