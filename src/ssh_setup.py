"""Explicit SSH host trust without disabling host verification."""
import base64
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urlsplit
from .git_backend import GitError


def inspect_host(url,git_executable="git"):
    if url.startswith("ssh://"):
        parsed = urlsplit(url)
        host,port = parsed.hostname,parsed.port or 22
    elif "@" in url and ":" in url and not url.startswith("https://"):
        host,port = url.split("@",1)[1].split(":",1)[0],22
    else:
        return None
    name = host if port == 22 else f"[{host}]:{port}"
    git_path = shutil.which(git_executable)
    def executable(name):
        found = shutil.which(name)
        if found:
            return found
        if git_path:
            candidate = Path(git_path).parent.parent/"usr/bin"/(name+".exe")
            if candidate.exists():
                return str(candidate)
        raise GitError("ssh_tools","SSH tools are missing; install Git with SSH support")
    def run(args):
        try:
            return subprocess.run(args,capture_output=True,timeout=20,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except subprocess.TimeoutExpired as error:
            raise GitError("timeout","SSH host verification timed out") from error
    known = Path.home()/".ssh/known_hosts"
    existing = run([executable("ssh-keygen"),"-F",name,"-f",str(known)]).stdout.decode() if known.exists() else ""
    if any(line.startswith('@revoked ') for line in existing.splitlines()):
        raise GitError("trust", "SSH host key is revoked; verify it before connecting")
    # OpenSSH checks the saved key during the actual connection. A separate
    # keyscan adds no trust and can fail with older Windows SSH versions.
    if any(line and not line.startswith("#") and len(line.split()) >= 3
           and not line.startswith("@revoked") for line in existing.splitlines()):
        return None
    scan = run([executable("ssh-keyscan"),"-T","10","-p",str(port),host])
    keys = [line for line in scan.stdout.decode().splitlines() if line and not line.startswith("#") and len(line.split()) == 3]
    if not keys:
        raise GitError("ssh_tools", "SSH host scan failed", scan.stderr.decode(errors="replace"))
    fingerprints = []
    for line in keys:
        fields = line.split()
        digest = base64.b64encode(hashlib.sha256(base64.b64decode(fields[2])).digest()).decode().rstrip("=")
        fingerprints.append(fields[1]+" SHA256:"+digest)
    return {"host":name,"keys":keys,"fingerprints":fingerprints,"known_hosts":str(known)}


def trust_host(details):
    path = Path(details["known_hosts"])
    path.parent.mkdir(parents=True,exist_ok=True)
    # Append only the keys displayed to the user. Existing keys are retained.
    with path.open("a",encoding="utf-8",newline="\n") as stream:
        stream.write("\n" + "\n".join(details["keys"]) + "\n")
