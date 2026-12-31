"""Keep the LAN invite code outside releases and outside the Git checkout."""
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

ALPHABET = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'
GROUP = f'[{ALPHABET}]{{4}}'
FORMAT = re.compile(f'{GROUP}-{GROUP}-{GROUP}')

# The logon-free boot task and the interactive launcher use the same local
# account. Pair machine-scope DPAPI with an account/SYSTEM-only file ACL.
# Only anonymous pipes carry the code. No secret is in the command line.
_PROTECT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$scope = [Security.Cryptography.DataProtectionScope]::LocalMachine
$inputBytes = [IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($inputBytes)
if ($env:WORKBENCH_KEY_STAGE) {
    $acl = [Security.AccessControl.FileSecurity]::new()
    $acl.SetAccessRuleProtection($true, $false)
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $system = [Security.Principal.SecurityIdentifier]::new('S-1-5-18')
    foreach ($sid in @($user, $system)) {
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid,'FullControl','Allow'))
    }
    [IO.File]::SetAccessControl($env:WORKBENCH_KEY_STAGE, $acl)
    $result = [Security.Cryptography.ProtectedData]::Protect($inputBytes.ToArray(),$null,$scope)
} else {
    $result = [Security.Cryptography.ProtectedData]::Unprotect($inputBytes.ToArray(),$null,$scope)
}
[Console]::OpenStandardOutput().Write($result,0,$result.Length)
"""


def _dpapi(value, stage=None):
    if os.name != 'nt':
        raise OSError('LAN access requires Windows data protection')
    shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    env = os.environ.copy()
    env['WORKBENCH_KEY_STAGE'] = str(stage) if stage else ''
    try:
        result = subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-Command', _PROTECT],
                                input=value, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=10, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise OSError('LAN code storage timed out') from None
    if result.returncode or not result.stdout:
        raise OSError('LAN code protection failed')
    return result.stdout


def normalize_code(code):
    if not isinstance(code, str) or not code.isascii() or len(code) > 64:
        return ''
    return code.strip().replace('-', '').replace(' ', '').upper()


def new_code():
    return '-'.join(''.join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(3))


class LanCodeStore:
    def __init__(self, state):
        self.path = Path(state) / 'lan-access' / 'code.key'

    def load(self):
        # An existing directory with an unreadable or missing key is not a
        # fresh installation. Never replace a failed read with a new code.
        try:
            self.path.parent.stat()
        except FileNotFoundError:
            return None
        value = _dpapi(self.path.read_bytes()).decode('ascii')
        if not FORMAT.fullmatch(value):
            raise ValueError('Invalid saved LAN code')
        return value

    def save(self, code):
        if not FORMAT.fullmatch(code):
            raise ValueError('Invalid LAN code')
        self.path.parent.mkdir(mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, suffix='.key', delete=False) as f:
            stage = Path(f.name)
        try:
            raw = code.encode('ascii')
            encrypted = _dpapi(raw, stage)
            with stage.open('wb') as f:
                f.write(encrypted)
                f.flush()
                os.fsync(f.fileno())
            if not secrets.compare_digest(_dpapi(stage.read_bytes()), raw):
                raise OSError('LAN code verification failed')
            os.replace(stage, self.path)
        finally:
            stage.unlink(missing_ok=True)
