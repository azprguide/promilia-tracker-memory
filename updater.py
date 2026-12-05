"""새 버전 안내 (GitHub Releases) — 두 트래커 공용 (promilia-tracker2 · promilia-tracker 에 같은 파일)

GitHub 저장소의 릴리스 목록에서 '이 트래커의 채널' 태그 중 가장 높은 버전을 찾아, 지금 버전(VER)보다 높으면 화면에 알림만 함.
업데이트는 사용자가 「다운로드 페이지 열기」로 릴리스 페이지에서 직접 받음 — 트래커가 파일을 받거나 바꿔 끼우지 않음(강제 업데이트 없음).

- 채널(11-27): 두 트래커가 같은 저장소를 써도 서로의 릴리스를 새 버전으로 알리지 않게 태그 앞말로 나눔
    화면 인식 트래커(OCR) = 앞말 없음 (2.1.0 · v2.1.0) · 메모리 트래커 = 'mem-' (mem-1.2.0)
- 확인 주소: https://api.github.com/repos/<REPO>/releases?per_page=30 (로그인 · 토큰 없음 · 공개 저장소) · 임시 저장(draft) · 시험판(prerelease) 은 건너뜀
- 켤 때 한 번 조용히 확인(실패해도 알리지 않음) + 켜 둔 동안 6시간마다 다시 확인(새 릴리스를 올리면 실행 중인 트래커에도 안내가 뜸)
  고급 설정의 「업데이트 확인」으로 직접 확인 · 「켤 때 새 버전 확인」을 끄면 자동 확인을 하지 않음

2.4.2 (12-06 사용자 지시 · 「매번 GitHub 에 들어가 파일을 받는 번거로움 없이 트래커 안에서 끝내게」): 트래커 안에서 업데이트
- 켤 때 새 버전이 있으면 gui.py 가 창을 띄워 릴리스 본문을 그대로 보여 주고 「업데이트」 · 「그대로 사용」을 고르게 함
- 업데이트 = 릴리스의 exe(asset 이름 = 이 트래커의 exe 이름) 와 .sha256 을 받아 해시가 맞을 때만 바꿔 끼움
  실행 중인 exe 는 지울 수 없지만 이름은 바꿀 수 있음 → 지금 exe 를 <이름>.old 로 바꾸고 새 exe 를 원래 이름으로 → 새 exe 를 '--updated-from=<pid>' 로 실행 → 지금 트래커 종료
  새 트래커는 after_update() 로 옛 프로세스가 끝나길 기다린 뒤(포트 · 중복 실행 방지) .old 를 지움 · 실패하면 원래 exe 로 되돌림
- 소스(python)로 실행 중이면 바꿔 끼우지 않고 릴리스 페이지를 엶
"""
import hashlib, json, os, re, ssl, subprocess, sys, threading, time, urllib.request
import tls as _tls

RECHECK_SEC = 6 * 3600


def vtuple(v):
    n = [int(x) for x in re.findall(r'\d+', str(v))[:4]]
    return tuple(n + [0] * (4 - len(n)))


def after_update():
    """새 exe 로 막 바꿔 켜졌을 때(--updated-from=<pid>): 옛 트래커가 끝나길 기다리고(최대 20초) 옛 exe(.old)를 지움 → 업데이트한 버전 문자열(없으면 '')
    트래커 main() 맨 앞에서 부름 (중복 실행 검사 · 포트를 열기 전에)"""
    pid = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--updated-from=')), '')
    exe = sys.executable
    if pid.isdigit():
        try:
            import ctypes
            k = ctypes.windll.kernel32; h = k.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
            if h:
                k.WaitForSingleObject(h, 20000); k.CloseHandle(h)
        except Exception:
            time.sleep(3)
    if getattr(sys, 'frozen', False):
        for _ in range(10):                                  # 옛 프로세스가 막 끝난 직후엔 파일이 잠겨 있을 수 있음
            try:
                if os.path.exists(exe + '.old'):
                    os.remove(exe + '.old')
                break
            except OSError:
                time.sleep(0.5)
        try:
            if os.path.exists(exe + '.new'):
                os.remove(exe + '.new')
        except OSError:
            pass
    return next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--updated-ver=')), '') if pid else ''


class Updater:
    def __init__(self, St, repo, ver, app, prefix='', api='https://api.github.com', auto=None, asset=''):
        self.St, self.repo, self.ver, self.app, self.api = St, repo.strip().strip('/'), ver, app, api.rstrip('/')
        self.prefix = prefix                      # 채널 태그 앞말 ('' = OCR · 'mem-' = 메모리)
        self.auto = auto or (lambda: True)        # 자동 확인을 할지 (설정 'autoupdate')
        self.asset = asset                        # 2.4.2: 릴리스에서 받을 exe 이름 (PromiliaTracker_memory.exe · PromiliaTracker_image.exe)
        # state: '' 확인 전 · check 확인 중 · none 최신 · avail 새 버전 있음 · error
        # 2.4.2: body = 릴리스 본문 전체 · exe/sha = 받을 주소 · size · first = 켤 때 확인에서 처음 찾음(창을 띄울 때) · dl = 받는 중 상태
        St.upd = {'state': '', 'ver': '', 'notes': '', 'msg': '', 'page': '', 'hide': False, 'at': 0.0,
                  'body': '', 'exe': '', 'sha': '', 'size': 0, 'first': False, 'dl': ''}
        self.busy = False; self.first_done = False

    def _set(self, **kw):
        self.St.upd.update(kw)

    def repo_page(self):
        return f'https://github.com/{self.repo}' if self.repo else ''

    def page(self):
        return self.St.upd.get('page') or (f'https://github.com/{self.repo}/releases' if self.repo else '')

    def tag_ver(self, tag):
        """이 채널의 태그면 버전 문자열, 아니면 None"""
        t = str(tag or '').strip()
        if self.prefix:
            if not t.lower().startswith(self.prefix.lower()):
                return None
            t = t[len(self.prefix):]
        elif not re.match(r'^[vV]?\d', t):      # OCR 채널: 숫자(또는 v+숫자)로 시작하는 태그만 — mem-… 등 다른 채널 제외
            return None
        t = t.lstrip('vV')
        return t if re.match(r'^\d+(\.\d+)*', t) else None

    def start_auto(self):
        """켤 때 한 번 + 6시간마다 (켜 둔 동안) — 자동 확인이 꺼져 있으면 건너뜀"""
        def loop():
            first = True
            while not getattr(self.St, 'quit', False):
                if self.auto():
                    self.check(quiet=True)
                for _ in range(int((5 if first else RECHECK_SEC) // 5)):
                    if getattr(self.St, 'quit', False):
                        return
                    time.sleep(5)
                first = False
        threading.Thread(target=loop, daemon=True).start()

    def check(self, quiet=False):
        if self.busy or not self.repo or '/' not in self.repo:
            if not quiet and not self.repo:
                self._set(state='error', msg='업데이트 저장소가 정해지지 않았어요')
            return
        self.busy = True
        threading.Thread(target=self._check, args=(quiet,), daemon=True).start()

    def _check(self, quiet):
        try:
            if not quiet or self.St.upd.get('state') != 'avail':
                self._set(state='check', msg='업데이트 확인 중…')
            req = urllib.request.Request(f'{self.api}/repos/{self.repo}/releases?per_page=30',
                                         headers={'User-Agent': f'PromiliaTracker/{self.ver}', 'Accept': 'application/vnd.github+json'})
            with _tls.urlopen(req, timeout=15) as r:   # 12-02: Windows 인증서 목록 + 최신 목록(certifi) — tls.py
                rels = json.load(r)
            best = None
            for rel in rels if isinstance(rels, list) else []:
                if rel.get('draft') or rel.get('prerelease'):
                    continue
                v = self.tag_ver(rel.get('tag_name'))
                if v and (best is None or vtuple(v) > vtuple(best[0])):
                    best = (v, rel)
            self._set(at=time.time())
            first = quiet and not self.first_done; self.first_done = True   # 켤 때 첫 확인
            if not best or vtuple(best[0]) <= vtuple(self.ver):
                self._set(state='none', ver=best[0] if best else '', msg=f'최신 버전이에요 (v{self.ver})')
                return
            tag, rel = best
            was = self.St.upd.get('state') == 'avail' and self.St.upd.get('ver') == tag
            notes = re.sub(r'\r\n?', '\n', rel.get('body') or '').strip()
            # 본문 첫 줄 중 제목(#) · 빈 줄이 아닌 것 → 안내 카드의 한 줄 요약
            line = next((re.sub(r'^[-*•\s]+', '', l).replace('**', '').strip() for l in notes.split('\n') if l.strip() and not l.lstrip().startswith('#')), '')
            assets = {a.get('name', ''): a for a in rel.get('assets') or []}
            ex = assets.get(self.asset) or {}; sh = assets.get(self.asset + '.sha256') or {}
            dg = str(ex.get('digest') or '')                                      # GitHub 가 asset 마다 계산해 주는 sha256 (있으면 .sha256 이 없어도 확인 가능)
            self._set(state='avail', ver=tag, notes=line[:200], hide=self.St.upd.get('hide') if was else False,
                      page=rel.get('html_url') or f'https://github.com/{self.repo}/releases',
                      msg=f'새 버전 v{tag} 이 나왔어요', body=notes, exe=ex.get('browser_download_url') or '', size=int(ex.get('size') or 0),
                      sha=sh.get('browser_download_url') or (dg if dg.startswith('sha256:') else ''),
                      first=first or (self.St.upd.get('first') and was))
        except Exception as e:
            if quiet:
                if self.St.upd.get('state') == 'check':
                    self._set(state='', msg='')
            else:
                self._set(state='error', msg=f'업데이트를 확인하지 못했어요 ({type(e).__name__})')
        finally:
            self.busy = False

    # ---------- 2.4.2 트래커 안에서 업데이트 ----------
    def can_install(self):
        """exe 로 실행 중이고 릴리스에 이 트래커 exe 와 해시가 있으면 True (아니면 「업데이트」가 릴리스 페이지를 엶)"""
        U = self.St.upd
        return bool(getattr(sys, 'frozen', False) and U.get('exe') and U.get('sha'))

    def install(self, done):
        """새 exe 를 받아 바꿔 끼움 (다른 스레드) — 진행은 St.upd['dl'] · 끝나면 done(ok, 메시지) 를 부름
        ok 면 새 트래커를 이미 실행했으니 부른 쪽은 지금 트래커를 끄면 됨"""
        if self.St.upd.get('dl') == 'run':
            return
        self._set(dl='run', msg='새 버전을 받는 중… 0%')
        threading.Thread(target=self._install, args=(done,), daemon=True).start()

    def _install(self, done):
        U = self.St.upd; exe = sys.executable; new = exe + '.new'; old = exe + '.old'; ua = {'User-Agent': f'PromiliaTracker/{self.ver}'}
        try:
            sha = U['sha']
            if sha.startswith('sha256:'):
                want = sha[7:].lower()
            else:
                want = _tls.get(sha, 30, ua['User-Agent']).decode('ascii', 'replace').split()[0].lower()
            if not re.fullmatch(r'[0-9a-f]{64}', want):
                raise ValueError('해시 파일 형식 오류')
            h = hashlib.sha256(); got = 0; size = U.get('size') or 0
            with _tls.urlopen(urllib.request.Request(U['exe'], headers=ua), 60) as r, open(new, 'wb') as f:
                size = size or int(r.headers.get('Content-Length') or 0)
                while True:
                    b = r.read(256 * 1024)
                    if not b:
                        break
                    f.write(b); h.update(b); got += len(b)
                    if size:
                        self._set(msg=f'새 버전을 받는 중… {min(99, got * 100 // size)}%')
            if h.hexdigest() != want:
                raise ValueError('받은 파일의 해시가 맞지 않아요')
            self._set(msg='새 버전으로 바꾸는 중…')
            if os.path.exists(old):
                try:
                    os.remove(old)
                except OSError:
                    old = exe + f'.{int(time.time())}.old'
            os.replace(exe, old)                                   # 실행 중인 exe 는 이름만 바꿀 수 있음
            try:
                os.replace(new, exe)
            except Exception:
                os.replace(old, exe); raise
            args = [a for a in sys.argv[1:] if not a.startswith('--updated-')] + [f'--updated-from={os.getpid()}', f'--updated-ver={U.get("ver")}']
            try:
                os.startfile(exe, 'open', subprocess.list2cmdline(args), os.path.dirname(exe))   # ShellExecute — 메모리 트래커(관리자 권한 exe)도 그대로 실행
            except Exception:
                os.replace(exe, new); os.replace(old, exe); raise
            self._set(dl='ok', msg=f'v{U.get("ver")} 으로 다시 켜는 중…')
            done(True, '')
        except Exception as e:
            try:
                if os.path.exists(new):
                    os.remove(new)
            except OSError:
                pass
            m = str(e) if isinstance(e, ValueError) else type(e).__name__
            if isinstance(e, PermissionError):
                m = '트래커 폴더에 쓸 수 없어요 (권한)'
            self._set(dl='err', msg=f'업데이트하지 못했어요: {m}')
            done(False, m)
