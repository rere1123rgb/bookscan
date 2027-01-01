"""업데이트 확인·받기·설치 시작.

릴리스에는 bookscan-app.zip(exe·문서·_internal/base_library.zip), bookscan-runtime.zip(나머지 _internal),
version.json(판 번호·두 묶음의 주소·크기·SHA-256·runtime id)을 올린다. 설치된 runtime.id 가 같으면 큰 묶음은 받지 않는다.
설치는 프로그램이 끝난 뒤 도우미 스크립트가 하고, 새 판이 켜지자마자 비정상 종료하면 원래 판으로 되돌린다.

판 번호(BUILD)와 확인 주소(UPDATE_URL)는 build_release.ps1 이 빌드 직전에 만드는 build_info.py 에서 온다.
그 파일이 없으면(소스 실행·개발용 빌드) 확인하지 않는다 — 코드에 기본 주소를 두지 않는다.
"""
import hashlib
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.request
import uuid

try:
    from build_info import BUILD, UPDATE_URL   # 빌드할 때만 생긴다
except ImportError:
    BUILD, UPDATE_URL = 0, ''

NOTES = ('버그를 수정했습니다', '비정상 동작을 수정했습니다', '새로운 기능을 추가했습니다')
EXE_NAME = 'bookscan.exe'
USER_AGENT = 'bookscan-updater'
LOCK_MAX_AGE = 600          # 이보다 오래된 install.lock 은 남은 찌꺼기로 본다(초). 도우미는 단계마다 갱신한다
START_WAIT = 10             # 도우미가 시작 표시를 남기길 기다리는 시간(초)


def build_label(build=BUILD):
    """202612021530 → '2026.12.02'."""
    s = str(build)
    return f'{s[:4]}.{s[4:6]}.{s[6:8]}' if len(s) >= 8 else ''


class Package:
    def __init__(self, url, size, sha256):
        self.url, self.size, self.sha256 = url, size, sha256

    @staticmethod
    def parse(j):
        if not isinstance(j, dict):
            return None
        url, size, sha = j.get('url'), j.get('size'), j.get('sha256')
        if not isinstance(url, str) or not url.lower().startswith(('https://', 'http://')) \
                or not isinstance(size, int) or size <= 0:
            return None
        if not isinstance(sha, str) or len(sha) != 64:
            return None
        return Package(url, size, sha.lower())


class Manifest:
    def __init__(self, version, date, note, app, runtime, runtime_id, runtime_files):
        self.version, self.date, self.note = version, date, note
        self.app, self.runtime = app, runtime
        self.runtime_id, self.runtime_files = runtime_id, runtime_files

    @staticmethod
    def parse(text):
        try:
            j = json.loads(text)
        except (ValueError, TypeError):
            return None
        if not isinstance(j, dict):
            return None
        try:
            version = int(j.get('version'))
        except (TypeError, ValueError):
            return None
        app, rt = Package.parse(j.get('app')), Package.parse(j.get('runtime'))
        rj = j.get('runtime') if isinstance(j.get('runtime'), dict) else {}
        rid, files = rj.get('id'), rj.get('files')
        if version <= 0 or app is None or rt is None or not isinstance(rid, str) or len(rid) != 64 \
                or not isinstance(files, int) or files <= 0:
            return None
        note = j.get('note')
        return Manifest(version, str(j.get('date') or ''), note if note in NOTES else NOTES[0],
                        app, rt, rid.lower(), files)

    def is_newer_than(self, build):
        return build > 0 and self.version > build


class UpdateError(Exception):
    pass


class Cancelled(Exception):
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def runtime_id_of(internal_dir):
    """_internal 의 runtime id: base_library.zip 을 뺀 파일들의 '상대경로|크기|sha256' 줄을 정렬해 이은 글의 sha256.
    (base_library.zip 은 빌드마다 안의 시각 정보만 달라져 app 묶음에 넣는다) — build_release.ps1 과 같은 규칙."""
    lines = []
    for dp, _, files in os.walk(internal_dir):
        for f in files:
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, internal_dir).replace('\\', '/')
            if rel == 'base_library.zip':
                continue
            lines.append(f'{rel}|{os.path.getsize(p)}|{sha256_file(p)}')
    return hashlib.sha256('\n'.join(sorted(lines)).encode('utf-8')).hexdigest(), len(lines)


class Updater:
    def __init__(self, url=UPDATE_URL, build=BUILD, work_dir=None, install_dir=None, exe_name=EXE_NAME):
        self.url, self.build, self.exe_name = url, build, exe_name
        self.work_dir = work_dir
        self.install_dir = install_dir
        self.last_error = ''        # 마지막 확인이 실패한 이유(화면에 보임)
        self.token = ''             # 설치 시도마다 새로: 늦게 뜬 지난 시도의 도우미가 이번 표시를 보지 않게

    @staticmethod
    def default_work_dir():
        base = os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), 'AppData', 'Local')
        return os.path.join(base, 'bookscan', 'update')

    @classmethod
    def for_this_app(cls):
        # 소스 실행이면 sys.executable 은 python.exe 다: 빌드 뒤 남은 build_info.py 가 있어도 그 폴더를 덮어쓰면 안 된다
        frozen = getattr(sys, 'frozen', False)
        return cls(url=UPDATE_URL if frozen else '', work_dir=cls.default_work_dir(),
                   install_dir=os.path.dirname(os.path.abspath(sys.executable)))

    @property
    def enabled(self):
        return bool(self.url) and self.build > 0

    # ---- 기록 ----
    def note(self, line):
        try:
            os.makedirs(self.work_dir, exist_ok=True)
            with open(os.path.join(self.work_dir, 'update.log'), 'a', encoding='utf-8') as fh:
                fh.write(time.strftime('%Y-%m-%d %H:%M:%S ') + line + '\n')
        except OSError:
            pass

    # ---- 확인 ----
    @staticmethod
    def _ssl_context():
        """Windows 인증서 저장소 + certifi 묶음. 파이썬 접속은 Windows 가 최상위 인증서를 필요할 때 받아 오게 하지 못해
        새로 설치했거나 오래 안 쓴 PC 에서 저장소만으로는 GitHub 인증서 확인이 실패할 수 있다."""
        ctx = ssl.create_default_context()
        try:
            import certifi
            ctx.load_verify_locations(cafile=certifi.where())
        except Exception:
            pass
        return ctx

    @staticmethod
    def _is_cert_error(e):
        return isinstance(e, ssl.SSLCertVerificationError) or \
            isinstance(getattr(e, 'reason', None), ssl.SSLCertVerificationError)

    def _prime_windows_certs(self, url):
        """Windows 자체 접속(curl.exe, schannel)으로 한 번 접속해 Windows 가 빠진 최상위 인증서를 받아 오게 한다."""
        curl = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'curl.exe')
        if not os.path.exists(curl):
            return
        try:
            subprocess.run([curl, '-s', '-I', '-L', '-m', '15', '-A', USER_AGENT, url], capture_output=True,
                           timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except Exception:
            pass

    def _open(self, url, timeout=20):
        req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
        try:
            return urllib.request.urlopen(req, timeout=timeout, context=self._ssl_context())
        except Exception as e:
            if not self._is_cert_error(e):
                raise
            self.note(f'인증서 확인 실패, Windows 인증서를 받아 다시 시도: {e}')
            self._prime_windows_certs(url)
            return urllib.request.urlopen(req, timeout=timeout, context=self._ssl_context())

    def check(self):
        """('disabled'|'failed'|'none'|'available', manifest 또는 None). 인터넷이 안 되면 failed(이유는 last_error·기록)."""
        self.last_error = ''
        if not self.enabled:
            return 'disabled', None
        try:
            with self._open(self.url) as r:
                if r.status != 200:
                    raise UpdateError(f'응답 {r.status}')
                text = r.read(1 << 20).decode('utf-8', 'replace')
            m = Manifest.parse(text)
            if m is None:
                raise UpdateError('버전 정보가 올바르지 않습니다')
        except Exception as e:
            self.last_error = ('인증서를 확인하지 못했습니다' if self._is_cert_error(e) else str(getattr(e, 'reason', e)))[:200]
            self.note(f'확인 실패: {type(e).__name__}: {e}')
            return 'failed', None
        status = 'available' if m.is_newer_than(self.build) else 'none'
        self.note(f'확인: {status} (최신 {m.version}, 지금 {self.build})')
        return status, m

    # ---- 받기 ----
    def installed_runtime_id(self):
        try:
            with open(os.path.join(self.install_dir, 'runtime.id'), encoding='ascii') as fh:
                return fh.read().strip().lower()
        except OSError:
            return ''

    def needs_runtime(self, m):
        return self.installed_runtime_id() != m.runtime_id

    def download(self, pkg, kind, progress=None, cancelled=None):
        """pkg 를 받아 크기·SHA-256 을 확인한다. 맞지 않으면 지우고 UpdateError. 이미 받아 둔 같은 파일은 다시 받지 않는다."""
        os.makedirs(self.work_dir, exist_ok=True)
        dest = os.path.join(self.work_dir, f'{kind}-{pkg.sha256[:12]}.zip')
        if os.path.exists(dest) and os.path.getsize(dest) == pkg.size and sha256_file(dest) == pkg.sha256:
            if progress:
                progress(pkg.size)
            return dest
        part = dest + '.part'
        try:
            h, got = hashlib.sha256(), 0
            with self._open(pkg.url, timeout=30) as r, open(part, 'wb') as out:
                if r.status != 200:
                    raise UpdateError(f'다운로드 실패({r.status})')
                while True:
                    if cancelled and cancelled():
                        raise Cancelled()
                    block = r.read(1 << 18)
                    if not block:
                        break
                    got += len(block)
                    if got > pkg.size:
                        raise UpdateError('파일 크기가 맞지 않습니다')
                    h.update(block)
                    out.write(block)
                    if progress:
                        progress(got)
            if got != pkg.size:
                raise UpdateError('파일 크기가 맞지 않습니다')
            if h.hexdigest() != pkg.sha256:
                raise UpdateError('다운로드한 파일이 손상되었습니다')
            os.replace(part, dest)
            return dest
        except BaseException:
            try:
                os.remove(part)
            except OSError:
                pass
            raise

    # ---- 설치 ----
    def install_dir_writable(self):
        for d in (self.install_dir, os.path.join(self.install_dir, '_internal')):
            probe = os.path.join(d, '.bookscan_write_test')
            try:
                with open(probe, 'w') as fh:
                    fh.write('x')
                os.remove(probe)
            except OSError:
                return False
        return True

    def install_lock_active(self):
        lock = os.path.join(self.work_dir, 'install.lock')
        try:
            return time.time() - os.path.getmtime(lock) < LOCK_MAX_AGE
        except OSError:
            return False

    def _flag(self, name):
        return os.path.join(self.work_dir, name)

    def start_install(self, app_zip, runtime_zip, m, wait_pid=None, exe_path=None, env=None):
        """도우미(launch.ps1)를 띄운다. 도우미는 이 프로그램이 닫히길 기다렸다가 덮어쓰고 다시 켠다.
        부른 쪽은 launch_started() 가 참이 되면 곧바로 끝나야 하고, START_WAIT 초 안에 참이 안 되면 cancel_install()."""
        os.makedirs(self.work_dir, exist_ok=True)
        # 지난 시도의 cancel.<token>·install-<token>.json 은 늦게 뜬 그 시도의 도우미가 볼 수 있게 하루 동안 둔다
        now = time.time()
        for name in os.listdir(self.work_dir):
            p = self._flag(name)
            old = name.startswith(('cancel.', 'install-'))
            try:
                if name.startswith('launch.') or name == 'install.result' or (old and now - os.path.getmtime(p) > 86400):
                    os.remove(p)
            except OSError:
                pass
        self.token = uuid.uuid4().hex[:12]
        exe = exe_path or os.path.join(self.install_dir, self.exe_name)
        params = self._flag(f'install-{self.token}.json')
        with open(params, 'w', encoding='utf-8') as fh:
            json.dump({'token': self.token, 'pid': wait_pid or os.getpid(), 'appZip': app_zip,
                       'runtimeZip': runtime_zip or '',
                       'runtimeId': m.runtime_id if runtime_zip else '', 'runtimeFiles': m.runtime_files,
                       'dest': self.install_dir, 'exe': exe, 'exeName': os.path.basename(exe),
                       'log': self._flag('install.log')}, fh, ensure_ascii=False)
        helper, launcher = self._flag('install.ps1'), self._flag('launch.ps1')
        for path, text in ((helper, INSTALL_PS1), (launcher, LAUNCH_PS1)):
            with open(path, 'w', encoding='ascii', newline='\r\n') as fh:
                fh.write(text)
        e = dict(os.environ if env is None else env)
        e['PYINSTALLER_RESET_ENVIRONMENT'] = '1'      # 새로 켤 판이 이 프로그램의 PyInstaller 환경을 물려받지 않게
        # DETACHED_PROCESS 로 띄우면 이 프로그램이 꺼진 뒤 도우미가 돌지 않았다(실측). CREATE_NO_WINDOW 는 돈다.
        subprocess.Popen(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
                          '-File', launcher, helper, params, exe, '0' if self.install_dir_writable() else '1', self.token],
                         creationflags=subprocess.CREATE_NO_WINDOW, env=e, cwd=self.work_dir, close_fds=True)

    def launch_started(self):
        return bool(self.token) and os.path.exists(self._flag(f'launch.{self.token}'))

    def cancel_install(self):
        """도우미가 제때 시작하지 않았다: 늦게라도 시작하면 아무것도 하지 않고 끝나게 한다."""
        try:
            with open(self._flag(f'cancel.{self.token}'), 'w') as fh:
                fh.write('cancel')
        except OSError:
            pass

    def last_result(self):
        try:
            with open(self._flag('install.result'), encoding='ascii') as fh:
                return fh.read().strip()
        except OSError:
            return ''


# ---------------------------------------------------------------------------
# 도우미 스크립트 (PowerShell 5.1 — 글자는 ASCII 만)
# launch.ps1 (일반 권한): install.ps1 을 (필요하면 관리자 권한으로) 실행하고 기다린 뒤 프로그램을 다시 켠다.
# 관리자 권한 쪽에서 다시 켜면 프로그램도 관리자로 떠서 끌어다 놓기가 막힌다 — 다시 켜기는 늘 여기서.
# 새 판이 켜지고 20초 안에 0이 아닌 코드로 끝나면 백업으로 되돌리고 옛 판을 --update-failed 로 켠다.
LAUNCH_PS1 = r'''
param([string]$Helper, [string]$Params, [string]$Exe, [string]$Elevate, [string]$Token)
$work = Split-Path -Parent $Params
if (Test-Path -LiteralPath (Join-Path $work ('cancel.' + $Token))) { return }
Set-Content -LiteralPath (Join-Path $work ('launch.' + $Token)) -Value 'started'
$result = Join-Path $work 'install.result'
$lock = Join-Path $work 'install.lock'
$env:PYINSTALLER_RESET_ENVIRONMENT = '1'
function Run-Helper([string]$Mode) {
  Remove-Item -LiteralPath $result -Force -ErrorAction SilentlyContinue
  # the lock also covers the time the admin prompt is open (a program started meanwhile would block the install)
  Set-Content -LiteralPath $lock -Value (Get-Date -Format o)
  $a = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Helper`" `"$Params`" $Mode"
  $proc = $null
  try {
    if ($Elevate -eq '1') {
      $proc = Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -ArgumentList $a -PassThru -ErrorAction Stop
    } else {
      $proc = Start-Process powershell.exe -WindowStyle Hidden -ArgumentList $a -PassThru -ErrorAction Stop
    }
  } catch {
    Remove-Item -LiteralPath $lock -Force -ErrorAction SilentlyContinue   # admin prompt declined: nothing was started
    return 'none'
  }
  try { $proc.WaitForExit() } catch {
    # cannot wait on it: wait while the helper keeps its lock fresh (it removes the lock when done)
    $end = (Get-Date).AddMinutes(15)
    while ((Get-Date) -lt $end -and (Test-Path -LiteralPath $lock) -and -not (Test-Path -LiteralPath $result)) { Start-Sleep -Seconds 1 }
    Start-Sleep -Seconds 1
  }
  if (-not (Test-Path -LiteralPath $result)) { return 'none' }
  return (Get-Content -LiteralPath $result -Raw).Trim()
}
$r = Run-Helper 'install'
if ($r -ne 'ok') {
  Start-Process -FilePath $Exe -ArgumentList '--update-failed' -WorkingDirectory $work
  return
}
$app = Start-Process -FilePath $Exe -ArgumentList '--updated' -WorkingDirectory $work -PassThru
$h = $app.Handle
if ($app.WaitForExit(20000) -and $app.ExitCode -ne 0) {
  [void](Run-Helper 'restore')
  Start-Process -FilePath $Exe -ArgumentList '--update-failed' -WorkingDirectory $work
}
'''

# install.ps1: 실제로 덮어쓴다.
#   install: 프로그램(본 프로세스와 분석 보조 프로세스 - 같은 exe 경로)이 모두 끝나길 기다리고, zip 을 풀어 확인한 뒤
#            지금 판을 backup 에 두고 덮어쓴다. 실패하면 곧바로 되돌린다.
#   restore: backup 을 되돌린다.
# 결과는 install.result 에 ok / failed / restored. 도는 동안 install.lock 을 둔다(그동안 프로그램을 켜면 안내 후 끝남).
INSTALL_PS1 = r'''
param([string]$Params, [string]$Mode = 'install')
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$p = Get-Content -LiteralPath $Params -Raw -Encoding UTF8 | ConvertFrom-Json
$work = Split-Path -Parent $Params
$result = Join-Path $work 'install.result'
$lock = Join-Path $work 'install.lock'
$backup = Join-Path $work 'backup'
$intl = Join-Path $p.dest '_internal'
$full = [bool]$p.runtimeZip
function Touch-Lock { Set-Content -LiteralPath $lock -Value (Get-Date -Format o) }
function Log($m) { Add-Content -LiteralPath $p.log -Value ((Get-Date -Format s) + ' ' + $m) -Encoding UTF8; Touch-Lock }
function Running {
  $exe = $p.exe.ToLower()
  @(Get-CimInstance Win32_Process -Filter ("Name='" + $p.exeName + "'") -ErrorAction SilentlyContinue |
    Where-Object { $_.ExecutablePath -and $_.ExecutablePath.ToLower() -eq $exe })
}
function Wait-Gone([int]$Seconds) {
  $end = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $end) {
    if ((Running).Count -eq 0) { return $true }
    Touch-Lock
    Start-Sleep -Milliseconds 500
  }
  return ((Running).Count -eq 0)
}
function Robo([string[]]$RoboArgs) {
  Touch-Lock
  & robocopy @RoboArgs /R:2 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) { throw ("robocopy failed " + $LASTEXITCODE + " " + ($RoboArgs -join ' ')) }
}
function Restore {
  if ($full) {
    Robo @((Join-Path $backup '_internal'), $intl, '/MIR')
    Robo @($backup, $p.dest, '/LEV:1')
  } else {
    Robo @($backup, $p.dest, '/E')
  }
  Log 'restored previous version'
}
Set-Content -LiteralPath $lock -Value (Get-Date -Format o)
try {
  if ($Mode -eq 'restore') {
    try {
      Log 'new version failed at start; restoring'
      [void](Wait-Gone 20)
      Restore
      Set-Content -LiteralPath $result -Value 'restored'
    } catch {
      Log ('restore failed: ' + $_)
      Set-Content -LiteralPath $result -Value 'failed'
    }
    return
  }
  $copied = $false
  try {
    Log ('start pid=' + $p.pid + ' dest=' + $p.dest + ' runtime=' + $full)
    $end = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $end -and (Get-Process -Id $p.pid -ErrorAction SilentlyContinue)) { Start-Sleep -Milliseconds 500 }
    if (-not (Wait-Gone 60)) { throw 'program is still running' }
    Start-Sleep -Milliseconds 500
    $stage = Join-Path $work 'stage'
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
    Touch-Lock
    [IO.Compression.ZipFile]::ExtractToDirectory($p.appZip, $stage)
    if ($full) { [IO.Compression.ZipFile]::ExtractToDirectory($p.runtimeZip, $stage) }
    if (-not (Test-Path -LiteralPath (Join-Path $stage $p.exeName))) { throw 'exe missing in package' }
    if ($full) {
      $n = @(Get-ChildItem -LiteralPath (Join-Path $stage '_internal') -Recurse -File).Count
      if ($n -ne ([int]$p.runtimeFiles + 1)) { throw ('runtime file count ' + $n + ' expected ' + ([int]$p.runtimeFiles + 1)) }
    }
    if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
    if ($full) {
      Robo @($p.dest, $backup, '/E')
    } else {
      Robo @($p.dest, $backup, '/LEV:1')
      Robo @($intl, (Join-Path $backup '_internal'), 'base_library.zip')
    }
    $copied = $true
    if ($full) {
      Robo @((Join-Path $stage '_internal'), $intl, '/MIR')
      Robo @($stage, $p.dest, '/LEV:1')
      Set-Content -LiteralPath (Join-Path $p.dest 'runtime.id') -Value $p.runtimeId -Encoding Ascii
    } else {
      Robo @($stage, $p.dest, '/E')
    }
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $p.appZip -Force -ErrorAction SilentlyContinue
    if ($full) { Remove-Item -LiteralPath $p.runtimeZip -Force -ErrorAction SilentlyContinue }
    Log 'done'
    Set-Content -LiteralPath $result -Value 'ok'
  } catch {
    Log ('failed: ' + $_)
    if ($copied) { try { Restore } catch { Log ('restore failed: ' + $_) } }
    Set-Content -LiteralPath $result -Value 'failed'
  }
} finally {
  Remove-Item -LiteralPath $lock -Force -ErrorAction SilentlyContinue
}
'''
