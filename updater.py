"""자동 업데이트 (GitHub Releases) — 2026-11-26

GitHub 저장소의 '최신 릴리스'(releases/latest)를 확인해서 지금 버전(VER)보다 새 버전이면 화면에 알림.
「업데이트」를 누르면 릴리스에 올린 PromiliaTracker.exe 를 받아 SHA-256 을 확인한 뒤 바꿔 끼우고 다시 실행함.

- 확인 주소: https://api.github.com/repos/<REPO>/releases/latest (로그인 · 토큰 없음 · 공개 저장소)
- 버전: 릴리스 태그 이름(v1.0.1 · 1.0.1 모두 됨)을 숫자로 비교
- 파일: 릴리스 첨부 파일 중 이름이 PromiliaTracker.exe 인 것
- 검사: GitHub 가 첨부 파일마다 알려 주는 digest(sha256:…) — 없으면 같은 릴리스의 PromiliaTracker.exe.sha256 파일
  둘 다 없거나 값이 다르면 바꾸지 않음
- 바꿔 끼우기: 실행 중인 exe 는 덮어쓸 수 없지만 이름은 바꿀 수 있음 → 지금 exe 를 .old 로 바꾸고 받은 파일을 원래 이름으로 → 새 exe 실행(--updated) → 이 창은 닫힘
  다음 실행 때 .old 를 지움
- 소스(python tracker.py)로 실행 중이면 알림만 함 (git pull 로 업데이트)
"""
import hashlib, json, os, re, ssl, subprocess, sys, threading, time, urllib.request

ASSET = 'PromiliaTracker.exe'
FROZEN = getattr(sys, 'frozen', False)


def vtuple(v):
    n = [int(x) for x in re.findall(r'\d+', str(v))[:4]]
    return tuple(n + [0] * (4 - len(n)))


class Updater:
    def __init__(self, St, repo, ver, app, api='https://api.github.com'):
        self.St, self.repo, self.ver, self.app, self.api = St, repo.strip().strip('/'), ver, app, api.rstrip('/')
        # state: '' 확인 전 · check 확인 중 · none 최신 · avail 새 버전 있음 · down 받는 중 · apply 바꾸는 중 · error
        St.upd = {'state': '', 'ver': '', 'notes': '', 'pct': 0, 'msg': '', 'url': '', 'sha': '', 'page': ''}
        self.busy = False

    # ---------- 공통 ----------
    def _get(self, url, timeout=15):
        req = urllib.request.Request(url, headers={'User-Agent': f'PromiliaTracker/{self.ver}', 'Accept': 'application/vnd.github+json'})
        return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())

    def _set(self, **kw):
        self.St.upd.update(kw)

    def cleanup(self):
        """지난 업데이트에서 남은 .old · 받다 만 .new 지우기 (방금 끝난 예전 exe 가 아직 잠겨 있을 수 있어 잠깐 다시 시도)"""
        if not FROZEN:
            return
        exe = sys.executable

        def run():
            for _ in range(30):
                left = False
                for p in (exe + '.old', exe + '.new'):
                    if os.path.exists(p):
                        try:
                            os.remove(p)
                        except OSError:
                            left = True
                if not left:
                    return
                time.sleep(1)
        threading.Thread(target=run, daemon=True).start()

    # ---------- 확인 ----------
    def check(self, quiet=False):
        if self.busy or not self.repo or '/' not in self.repo:
            if not quiet and not self.repo:
                self._set(state='error', msg='업데이트 저장소가 정해지지 않았어요')
            return
        self.busy = True
        threading.Thread(target=self._check, args=(quiet,), daemon=True).start()

    def _check(self, quiet):
        try:
            self._set(state='check', msg='업데이트 확인 중…')
            with self._get(f'{self.api}/repos/{self.repo}/releases/latest') as r:
                rel = json.load(r)
            tag = rel.get('tag_name') or ''
            if vtuple(tag) <= vtuple(self.ver):
                self._set(state='none', ver=tag.lstrip('vV'), msg=f'최신 버전이에요 (v{self.ver})')
                return
            asset = next((a for a in rel.get('assets', []) if a.get('name') == ASSET), None)
            sha = ''
            if asset and str(asset.get('digest') or '').startswith('sha256:'):
                sha = asset['digest'].split(':', 1)[1].lower()
            elif asset:
                side = next((a for a in rel.get('assets', []) if a.get('name') == ASSET + '.sha256'), None)
                if side:
                    with self._get(side['browser_download_url']) as r:
                        m = re.search(r'\b[0-9a-fA-F]{64}\b', r.read(4096).decode('utf-8', 'ignore'))
                    sha = m.group(0).lower() if m else ''
            notes = re.sub(r'\r\n?', '\n', rel.get('body') or '').strip()
            self._set(state='avail', ver=tag.lstrip('vV'), notes=notes[:400], url=asset['browser_download_url'] if asset else '', sha=sha,
                      page=rel.get('html_url') or f'https://github.com/{self.repo}/releases/latest',
                      msg=f'새 버전 v{tag.lstrip("vV")} 이 나왔어요' + ('' if asset and sha else ' (자동 설치 파일이 없어 릴리스 페이지에서 받아 주세요)'))
        except Exception as e:
            if quiet:
                self._set(state='', msg='')
            else:
                self._set(state='error', msg=f'업데이트를 확인하지 못했어요 ({type(e).__name__})')
        finally:
            self.busy = False

    def can_install(self):
        u = self.St.upd
        return FROZEN and u['state'] == 'avail' and u['url'] and u['sha']

    # ---------- 받기 · 바꿔 끼우기 ----------
    def install(self, on_restart):
        if self.busy or not self.can_install():
            return
        self.busy = True
        threading.Thread(target=self._install, args=(on_restart,), daemon=True).start()

    def _install(self, on_restart):
        exe = sys.executable; new = exe + '.new'; old = exe + '.old'; U = self.St.upd
        try:
            self._set(state='down', pct=0, msg='새 버전을 받는 중…')
            h = hashlib.sha256()
            with self._get(U['url'], timeout=30) as r, open(new, 'wb') as f:
                total = int(r.headers.get('Content-Length') or 0); got = 0
                while True:
                    b = r.read(1 << 16)
                    if not b:
                        break
                    f.write(b); h.update(b); got += len(b)
                    if total:
                        self._set(pct=int(got * 100 / total))
            if h.hexdigest() != U['sha']:
                os.remove(new)
                raise RuntimeError('받은 파일의 SHA-256 이 릴리스와 달라요')
            with open(new, 'rb') as f:
                if f.read(2) != b'MZ':
                    os.remove(new)
                    raise RuntimeError('실행 파일이 아니에요')
            self._set(state='apply', pct=100, msg='새 버전으로 바꾸는 중…')
            if os.path.exists(old):
                os.remove(old)
            os.replace(exe, old)                 # 실행 중인 exe 는 이름만 바꿀 수 있음
            try:
                os.replace(new, exe)
            except Exception:
                os.replace(old, exe)             # 실패하면 되돌림
                raise
            on_restart(exe)
        except Exception as e:
            self._set(state='error', msg=f'업데이트하지 못했어요: {e}')
            try:
                if os.path.exists(new):
                    os.remove(new)
            except OSError:
                pass
        finally:
            self.busy = False


def relaunch(exe, release_mutex):
    """새 exe 실행 — 지금 트래커가 쥔 '하나만 실행' 표시를 먼저 놓고, 새 쪽은 --updated 로 잠깐 기다렸다 시작"""
    release_mutex()
    subprocess.Popen([exe, '--updated'], cwd=os.path.dirname(exe), close_fds=True,
                     creationflags=getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0))
