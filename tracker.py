"""프로밀리아 모험맵 트래커 (2026-11-26 · 12-09 이름 변경: 맵스 → 모험맵) — 포터블 GUI

게임(AzurPromilia.exe) 메모리를 '읽기만' 해서 캐릭터 좌표를 찾고, 내 PC 안의 웹소켓(ws://127.0.0.1:46822)으로
프로밀리아 가이드 지도(azprguide.xyz/map)에 보냄. 게임에 쓰기 · 코드 주입 · 보안 우회는 하지 않음.
관리자 권한이 필요함(게임이 관리자 권한으로 실행되어, 일반 권한으로는 읽기 권한이 거부됨 — exe 는 실행할 때 관리자 권한을 요청).

좌표 찾기
  0) 실시간(기본): IL2CPP 객체 PlayerEntityManageSystem.m_listenerPos + 지역 번호 WorldSceneLayerManager.m_CurrentCityId
     (클래스 이름 → 클래스 정보 → 필드 이름으로 오프셋 → 객체 · 아래 find_player)
     2.3.3: 클래스 정보는 +0x40 · +0x48 · +0x78 이 자기 자신인 모양으로 바로 찾음(find_classes_fast · 못 찾으면 예전 방식) ·
     플레이어 객체는 이름 칸이 진짜 문자열을 가리키는 것만 · 같은 게임 동안 클래스 기억(_CLS) · 지난 객체 근처부터(_NEAR)
  1) 표식으로 바로(0 이 실패할 때 · 1초쯤 느림): 캐릭터 주변 불러오기 범위를 관리하는 게임 구조체 — 위치(x, y, z) +0x1E0 · 반경 125.0 +0x1EC ·
     125² = 15625.0 +0x228 · (6144, 2048) +0x258 — 세 값이 함께 맞는 곳을 개인 메모리에서 찾음 (보통 몇 초 · 전체를 훑어도 10초 안팎)
  2) 표식이 안 맞으면(게임 패치로 구조가 바뀐 경우): 후보를 모은 뒤 캐릭터가 달리면 같은 경로로 크게 움직인 값 묶음을 고름
  붙은 뒤에는 초당 20번 읽어 보냄 · 값이 사라지면(장면 이동 등) 다시 찾음
설정은 exe 옆 promilia-tracker.json 에 저장(포터블)
"""
import asyncio, base64, hashlib, json, os, struct, sys, time, threading, webbrowser, subprocess
import ctypes, ctypes.wintypes as W
import numpy as np
import diag                     # 진단 로그 (11-27 · 화면 인식 트래커와 같은 모듈 · 동의했을 때만 이 PC 에 기록)

APP = '프로밀리아 모험맵 트래커 - 메모리'   # 12-09 (2.4.6 · 사용자 지시): 「맵스 트래커」 → 「모험맵 트래커」 (exe 파일 이름 · 저장소 · 중복 실행 확인 이름은 그대로 — 업데이트가 이어지게)
VER = '2.4.8'   # 12-13 (2.4.8 · 사용자 지시 「1번 해결방안 문구 수정 · 빌드 번호 추가 · 게임 데이터의 장면 전부 반영」): 메모리 읽기가 막혔을 때 「보안 프로그램 종료」 안내 · 목록을 빼고 이미지 트래커로 안내(받기 버튼 · 원인 확인 중 · 백신을 끄지 말 것) · 익명 통계에 Windows 빌드 번호(26200.7462 꼴) · 장면 번호는 게임 장면 표(world_city 742줄 · 사이트 지도 자료)에 있는 것만 — 표에 없는 값(67978)을 보내던 것과 100000 이상 진짜 장면 16개(허둥지둥 배달의 여정 던전 등)를 버리던 것 고침 (scene_ok) · (2.4.7) 12-09 (2.4.7 · 사용자 지시 「메모리 트래커도 인식 성공 / 실패 익명으로 우리 사이트에 통계 보내게」): 게임 한 번 켤 때마다 처음 연결되면 성공 1번 · 실패는 이유(관리자 권한 없음 · 게임 열기 거부 · 메모리 읽기 막힘 · 좌표 못 찾음 · 10분 넘게 연결 안 됨)마다 1번 — 버전 · 찾은 방식 · 실행 중인 보안 프로그램 제품 이름만 익명으로 사이트(/api/tracker/stats)에 보냄 · 설정에서 끌 수 있음 (ms_report) · (2.4.6) 12-09 (2.4.6 · 사용자 지시 「트래커 오류 시 보안 프로그램을 종료 후 사용하라는 안내 + 지금 작동 중인 보안 프로그램 표시」): 메모리 읽기가 오류 5 로 막힌 채 찾기가 끝나면 표식 · 움직임 단계로 넘어가지 않고 창에 경고 카드(안내 + 실행 중인 보안 프로그램 · Windows 기본 보안 제외) · 지도 안내 줄에도 같은 목록 · 1초마다 가볍게 다시 읽어 풀리면 바로 다시 찾음 · (2.4.5) 12-07 (2.4.5 · 사용자 지시 「보안 프로그램이 연결을 끊을 수 있으니 메모리 · 돌아가는 프로그램 · Windows 보안 환경까지 로그로」): 진단 로그 수집 범위 — 켤 때 한 번 + 메모리 읽기가 처음 막힌(오류 5) 순간: 정해 둔 이름 목록의 보안 프로그램만 · Windows 보안 설정(메모리 무결성 · 가상화 기반 보안 · 취약 드라이버 차단 · 스마트 앱 컨트롤 · UAC · Defender 실시간 보호) · 등록된 백신 이름 · 게임 보호 수준 · 게임 · PC 메모리 · 막힌 뒤 새로 연결해 다시 읽어 본 결과 · 처음 막힌 시각 · 풀린 시각 · 안내가 바뀌어 동의를 다시 물음 · (2.4.4) 12-06 (2.4.4 · 사용자 제보 「전망 지점 · 우미 찍기 등 게임 안 사진 촬영 뒤 모험맵이 멈춤」): 촬영 뒤 listenerPos 가 촬영 자리에 멈춰도 「연결됨」인 채 같은 좌표만 보냈음 → 캐릭터 몸 위치(Unity Transform 월드 위치 · body_pos)를 새로 읽어, listenerPos 가 0.5초 넘게 그대로인데 몸이 2m 넘게 움직이면 몸 위치를 보냄(멈춘 채로 다시 켜도 동작) · 2.3.5 대체 좌표 경로가 지금 게임에서 끊겨 있던 것 교체 · (2.4.3) 12-06 (2.4.3 ·사용자 지시 「좌표 못 찾는 문의 — 로그 수집 범위 넓혀」): 진단 로그에 좌표 찾기 단계별 결과(클래스 · 필드 · 객체 · 표식 · 움직임 후보 수 · 읽기 실패 · 오류 번호) · 게임 설치 위치 · 파일 크기 · 날짜 · 메모리 영역 크기 · 창 안내 바뀜 · 클래스 정보를 못 찾으면 읽기 전용 개인 메모리까지 한 번 더 찾음 · 수집 안내가 바뀌어 동의를 다시 물음 · 사용자 이름이 admin 인 PC 에서 로그 칸 이름이 가려지던 것 고침 · (2.4.2) 12-06 (2.4.2 · 사용자 지시): 트래커 안에서 업데이트 — 켤 때 새 버전이 있으면 창에 GitHub 릴리스 본문을 그대로 보여 주고 「업데이트」(받아서 해시 확인 · 바꿔 끼우고 다시 켬) · 「그대로 사용」 (updater.py · gui.py) · (2.4.1) 12-05 (2.4.1 · 사용자 지시): 관측 기록 카드에 빨간 「관측 기록 삭제하기」(이 PC 의 기록 파일을 비움 — 잘못 읽힌 기록이 사이트에 중복으로 들어가는 것 방지) · 게임을 끄면 트래커도 자동 종료(고급 설정에서 끌 수 있음) · (2.4.0) 12-05 (2.4.0) 두 트래커 함께 배포(사용자 지시): exe 이름 PromiliaTracker_memory.exe · 창 위 제목 「프로밀리아 맵스 트래커 - 메모리」 · 두 트래커 버전 2.4.0 으로 맞춤 · 업데이트 확인 저장소를 azprguide/promilia-tracker-memory 로 옮김 · 12-04 (2.3.8) 관측 기록: 10연 안 순번을 뒤집어 보냄(게임 기록 목록은 10연 안에서도 최근이 위 · gacha_history.on_message · 메시지 v 3) ·지역 이동 · 포탈(로딩 화면) 뒤 내 위치가 늦던 것: 로딩 중(장면 번호 0)엔 좌표를 보내지 않고 「장면을 옮기는 중」으로 기다림(사이트가 장면 번호 없는 좌표로 엉뚱한 지도에 갔다 오던 것) · 장면 번호가 없는 동안 지난번 장면 자리를 0.25초마다 확인해 새 장면 번호를 바로 씀(예전엔 다시 붙는 순간 한 번만 봐서 로딩 중이면 메모리 전체 다시 찾기 13~15초) · 로딩 중엔 전체 다시 찾기를 하지 않고, 확인 훑기는 같은 자리를 한 번 확인한 뒤엔 생략(장면 이동마다 13초씩 메모리를 훑던 것) · 12-03 (2.3.7) 던전(다른 지역 · 지도 없는 곳)에 다녀오면 「연결됨 ↔ 찾는 중」이 끝없이 반복되던 것의 원인 고침: 플레이어 객체가 메모리 영역의 마지막 쪽에 만들어지면 좌표 읽기(쪽 + 16바이트)가 통째로 실패했음 → 그 쪽만 다시 읽음 · 12-03 (2.3.6)「좌표 연결됨 ↔ 좌표를 찾는 중」 무한 반복 고침: 게임이 좌표 값을 주지 않는 화면(일부 던전 · 컷신 · 로딩)에서는 값이 실제로 읽힐 때까지 「연결됨」으로 바꾸지 않고 한 상태로 기다림(다시 찾기 간격 2 → 4 → … 30초) · 12-02 (2.3.5) 두 번째 좌표: 날아다니는 탈것 등에서 listenerPos 가 멈추면(연결됐는데 사이트 지도가 안 움직임) 캐릭터 몸 위치를 대신 보냄 · 장면 이동 뒤 지난번 장면 번호 자리를 먼저 다시 써서 지도가 바로 따라감 · 12-02 (2.3.4) 장면 번호 다시 찾기: 다시 연결될 때 장면 객체가 로딩 중이라 못 찾으면 연결된 뒤 따로 다시 찾음(예전엔 장면 없이 좌표만 보내 사이트 지도가 안 따라감) · 다시 찾기는 플레이어만 찾으면 멈춤(10초 → 1초) · 12-02 (2.3.3) 빨리 붙기: 클래스 정보를 자기 자신을 가리키는 모양으로 바로 찾음(이름 글자 전체 훑기 21초 → 1~2초) · 가짜 플레이어 객체를 거름(30초 기다렸다 다시 찾기 반복 없앰) · 같은 게임 동안 클래스를 기억하고 지난 객체 자리 근처부터 찾음 — 월드에서 처음 연결 28초+ → 약 5초 · 다시 찾기 약 1초 · 12-02: 인증서 목록(certifi)을 함께 씀(tls.py · 장소 이름표 · 업데이트 확인 · 다른 기기 연결) · 11-30: 창의 장소 이름을 사이트 지도 자료의 장면 이름표로 (지도 없는 던전도 이름) · 11-28: 화면 인식 트래커와 버전 번호를 맞춤(1.2.0 → 2.3.0 · 사용자 지시) · 다른 기기 연결(공용 relay.py) · 사이트 글꼴(Noto Serif KR)을 exe 에 넣음
# 새 버전을 확인할 GitHub 저장소 '계정/저장소' (updater.py · 새 버전은 이 저장소의 Releases 에 올림)
# promilia-tracker.json 의 "repo" 로 바꿀 수 있음 · 비어 있으면 확인하지 않음 · 업데이트는 알림만(강제 업데이트 없음)
# 11-27: 화면 인식 트래커와 같은 저장소를 써도 섞이지 않게 이 트래커는 'mem-' 으로 시작하는 태그(mem-1.2.0)만 새 버전으로 봄
REPO = 'azprguide/promilia-tracker-memory'   # 12-05: 메모리 트래커는 따로 저장소(사용자 지시 · 이미지 트래커는 azprguide/promilia-tracker-image — 옛 이름 promilia-tracker)
TAG_PREFIX = ''   # 12-05: 새 저장소는 이 트래커만 쓰므로 앞말 없는 태그(v2.4.0) · 2.3.8 이하는 옛 저장소의 'mem-' 태그를 봄
PORT = 46822
MAP_URL = 'https://azprguide.xyz/map'   # 11-27: 사이트 새 주소
# 이 사이트에서만 연결 허용 (11-27: 새 주소 azprguide.xyz · www 추가 — 화면 인식 트래커 2.0.3 과 같음)
ORIGINS = ('https://azur-promilia.pages.dev', 'https://azprguide.xyz', 'https://www.azprguide.xyz', 'http://localhost:8791', 'http://127.0.0.1:8791')
XMIN, XMAX, YMIN, YMAX = -1300.0, 2100.0, -400.0, 900.0
CHUNK = 16 << 20
PG = 0x1000 + 16
# 표식 (위 설명 1)
SIG_Q15625, SIG_OFF15625 = 0x0000000046742400, 0x228
SIG_R125, SIG_OFFR = 125.0, 0x1EC
SIG_Q6144, SIG_OFF6144 = 0x4500000045C00000, 0x258
POS_OFF = 0x1E0
SIG_SPAN = 0x300

HERE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, 'frozen', False) else __file__))
CFG_PATH = os.path.join(HERE, 'promilia-tracker.json')

# ---------- 메모리 읽기 (읽기 전용) ----------
k32 = ctypes.WinDLL('kernel32', use_last_error=True)
k32.OpenProcess.restype = W.HANDLE; k32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
k32.ReadProcessMemory.argtypes = [W.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.VirtualQueryEx.argtypes = [W.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]; k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.CloseHandle.argtypes = [W.HANDLE]
k32.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]


class MBI(ctypes.Structure):
    _fields_ = [('BaseAddress', ctypes.c_ulonglong), ('AllocationBase', ctypes.c_ulonglong), ('AllocationProtect', W.DWORD), ('PartitionId', W.WORD),
                ('RegionSize', ctypes.c_ulonglong), ('State', W.DWORD), ('Protect', W.DWORD), ('Type', W.DWORD)]


def find_pid(names=('AzurPromilia.exe', 'AzurPromiliaJP.exe')):   # 앞의 이름 우선
    for name in names:
        out = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {name}', '/FO', 'CSV', '/NH'], capture_output=True, text=True,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout.strip()
        if name in out:
            return int(out.split('","')[1])
    return None


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class Proc:
    def __init__(self, pid):
        self.pid = pid
        self.h = k32.OpenProcess(0x1000 | 0x0010, False, pid)        # QUERY_LIMITED_INFORMATION | VM_READ
        if not self.h:
            raise PermissionError(ctypes.get_last_error())
        self.t_open = self.ok_t = time.time(); self.denied = None      # 12-07 (2.4.5): 읽기가 막힌(오류 5) 순간 · 마지막으로 읽힌 시각

    def _deny(self, addr, n):
        """12-07 (2.4.5): 읽기가 오류 5(접근 거부)로 막힘 — 처음 막힌 순간에만 기록 + 보안 환경 진단(10분에 한 번까지)"""
        d = self.denied
        if d is None:
            now = time.time()
            d = self.denied = {'t': now, 'n': 0}
            diag.log('denied', first=time.strftime('%H:%M:%S', time.localtime(now)), since_open=round(now - self.t_open, 1),
                     since_ok=round(now - self.ok_t, 1), addr=hex(addr), size=n)
            if now - _SEC['t'] > 600:
                _SEC['t'] = now; sec_env_log('denied_env', self)
        d['n'] += 1

    def _undeny(self):
        d = self.denied; self.denied = None
        diag.log('denied_end', sec=round(time.time() - d['t'], 1), fails=d['n'])

    def alive(self):
        c = W.DWORD(); return bool(k32.GetExitCodeProcess(self.h, ctypes.byref(c))) and c.value == 259

    def close(self):
        if self.h:
            k32.CloseHandle(self.h); self.h = None

    # 12-06 (2.4.3 진단): 읽기 실패 수 · 마지막 오류 번호 · 큰 덩어리(16MB) 읽기 결과 — 찾기 단계마다 diag 에 남김 (rs_take)
    rs = None

    def rs_reset(self):
        self.rs = {'big': 0, 'big_fail': 0, 'big_part': 0, 'small_fail': 0, 'err': {}, 'mb': 0}

    def rs_take(self):
        r = self.rs or {}; self.rs_reset()
        return {k: v for k, v in r.items() if v}

    def read(self, addr, n):
        buf = ctypes.create_string_buffer(n); got = ctypes.c_size_t()
        ok = k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, n, ctypes.byref(got))
        err = 0 if ok else ctypes.get_last_error()                        # 아래 기록 중에 오류 번호가 바뀌지 않게 먼저 받아 둠
        if ok:
            self.ok_t = time.time()
            if self.denied is not None:
                self._undeny()
        elif err == 5:
            self._deny(addr, n)
        if self.rs is not None and (n >= 0x10000 or not ok):
            r = self.rs
            if n >= 0x10000:
                r['big'] += 1; r['mb'] += got.value >> 20
                if not ok:
                    r['big_fail' if not got.value else 'big_part'] += 1
            elif not ok:
                r['small_fail'] += 1
            if not ok:
                e = str(err); r['err'][e] = r['err'].get(e, 0) + 1
        return buf.raw[:got.value] if ok or got.value else b''

    def f3(self, a):
        b = self.read(a, 12); return struct.unpack('<3f', b) if len(b) == 12 else None

    def regions(self, wide=False):
        """개인 메모리 중 읽고 쓸 수 있는 곳 (wide=True: 읽기 전용 · 쓰기 시 복사까지 — 12-06 클래스 정보를 못 찾을 때 한 번 더)"""
        ok_prot = (0x02, 0x04, 0x08, 0x20, 0x40, 0x80) if wide else (0x04, 0x40)
        a = 0; m = MBI()
        while a < 0x7FFFFFFFFFFF:
            if not k32.VirtualQueryEx(self.h, ctypes.c_void_p(a), ctypes.byref(m), ctypes.sizeof(m)):
                break
            if m.State == 0x1000 and (m.Protect & 0xFF) in ok_prot and not (m.Protect & 0x100) and m.Type == 0x20000:
                if not wide or (m.Protect & 0xFF) not in (0x04, 0x40):     # wide: 기본에서 빠졌던 곳만
                    yield m.BaseAddress, m.RegionSize
            a = m.BaseAddress + m.RegionSize

    def chunks(self, overlap=0, near=None, wide=False):
        """개인 메모리를 16MB씩 읽음. near(주소)를 주면 그 주소가 든 영역부터 읽고 앞쪽은 맨 뒤로 (12-02: 지난번 객체 자리 근처부터)"""
        regs = list(self.regions(wide))
        if near:
            i = next((k for k, (b, s) in enumerate(regs) if near < b + s), 0)
            regs = regs[i:] + regs[:i]
        for base, size in regs:
            off = 0
            while off < size:
                n = min(CHUNK + overlap, size - off); b = self.read(base + off, n)
                if len(b) >= 16:
                    yield base + off, b
                off += CHUNK

    def reread(self, addrs):
        if not addrs.size:
            return np.zeros((0, 3), np.float32)
        pages, inv = np.unique(addrs >> np.uint64(12), return_inverse=True)
        buf = np.zeros(pages.size * PG, np.uint8); got = np.zeros(pages.size, np.int64)
        for i, pgn in enumerate(pages.tolist()):
            b = self.read(pgn << 12, PG)
            if len(b) < 0x1000:
                # 12-03 (2.3.7 · 「던전에 다녀오면 연결됨 ↔ 찾는 중 무한 반복」의 진짜 원인): 다음 쪽을 읽을 수 없으면(이 쪽이 메모리 영역의 마지막 쪽)
                #   쪽 + 16바이트 읽기가 통째로 실패(0바이트 · 오류 299)해서 좌표가 계속 「값 없음」이었음 — 객체는 멀쩡해 state() 는 ok 라 다시 찾아도 같은 자리.
                #   던전에서 돌아오면 플레이어 객체가 새 자리에 만들어지는데 그 자리가 영역 끝 쪽이면 걸림 → 이 쪽만 다시 읽음
                b = self.read(pgn << 12, 0x1000)
            if len(b) >= 0x1000:
                buf[i * PG:i * PG + len(b)] = np.frombuffer(b, np.uint8); got[i] = len(b)
        inoff = (addrs & np.uint64(0xFFF)).astype(np.int64)
        off = inv.astype(np.int64) * PG + inoff
        out = buf[off[:, None] + np.arange(12)].view(np.float32).reshape(-1, 3).copy()
        out[got[inv] < inoff + 12] = np.nan                               # 쪽을 못 읽었거나 · 값이 못 읽은 다음 쪽에 걸침
        return out


def mem_map(p):
    """12-06 (2.4.3 진단): 게임 메모리 영역을 종류별로 합침 → {'개인 RW': GB, …, 'n': 영역 수} (내용은 읽지 않음 · 크기만)"""
    out = {}; n = 0; a = 0; m = MBI()
    kind = {0x20000: '개인', 0x40000: '매핑', 0x1000000: '이미지'}
    prot = {0x02: 'R', 0x04: 'RW', 0x08: 'WC', 0x20: 'RX', 0x40: 'RWX', 0x80: 'RWC', 0x01: '접근불가'}
    while a < 0x7FFFFFFFFFFF:
        if not k32.VirtualQueryEx(p.h, ctypes.c_void_p(a), ctypes.byref(m), ctypes.sizeof(m)):
            break
        if m.State == 0x1000:
            k = f"{kind.get(m.Type, hex(m.Type))} {prot.get(m.Protect & 0xFF, hex(m.Protect & 0xFF))}" + (' 가드' if m.Protect & 0x100 else '')
            out[k] = out.get(k, 0) + m.RegionSize; n += 1
        a = m.BaseAddress + m.RegionSize
    res = {k: round(v / 2 ** 30, 2) for k, v in sorted(out.items(), key=lambda x: -x[1]) if v >= 2 ** 24}
    res['n'] = n
    return res


def game_info(p):
    """12-06 (2.4.3 진단): 게임 설치 위치(사용자 이름은 diag 가 가림) · 게임 파일 크기 · 날짜(빌드가 같은지) · 게임 켠 뒤 지난 분 · PC 메모리"""
    info = {}
    try:
        buf = ctypes.create_unicode_buffer(1024); n = W.DWORD(1024)
        k32.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
        if k32.QueryFullProcessImageNameW(p.h, 0, buf, ctypes.byref(n)):
            exe = buf.value; d = os.path.dirname(exe); info['path'] = exe
            for f in (exe, os.path.join(d, 'GameAssembly.dll'), os.path.join(d, os.path.splitext(os.path.basename(exe))[0] + '_Data', 'il2cpp_data', 'Metadata', 'global-metadata.dat')):
                if os.path.isfile(f):
                    stt = os.stat(f); info[os.path.basename(f)] = [stt.st_size, time.strftime('%Y-%m-%d %H:%M', time.localtime(stt.st_mtime))]
        ft = [W.FILETIME() for _ in range(4)]
        k32.GetProcessTimes.argtypes = [W.HANDLE] + [ctypes.POINTER(W.FILETIME)] * 4
        if k32.GetProcessTimes(p.h, *[ctypes.byref(f) for f in ft]):
            start = ((ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime) / 1e7 - 11644473600
            info['up_min'] = round((time.time() - start) / 60, 1)

        class MS(ctypes.Structure):
            _fields_ = [('len', W.DWORD), ('load', W.DWORD), ('total', ctypes.c_ulonglong), ('avail', ctypes.c_ulonglong)] + [(f'x{i}', ctypes.c_ulonglong) for i in range(5)]
        ms = MS(); ms.len = ctypes.sizeof(MS)
        if k32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            info['ram_gb'] = round(ms.total / 2 ** 30, 1); info['ram_free_gb'] = round(ms.avail / 2 ** 30, 1)
    except Exception as e:
        info['err'] = f'{type(e).__name__}: {e}'
    return info


# ---------- 12-07 (2.4.5 · 사용자 지시 「보안 프로그램이 연결을 끊을 수 있으니 메모리 · 돌아가는 프로그램 · Windows 보안 환경까지 로그로」) ----------
# 「연동 안 됨」 문의 2건: 읽기가 처음엔 되다가 Windows 오류 5(접근 거부)로 전부 막힘 — 무엇이 막는지 근거가 없어 진단만 넓힘(원인 단정 · 우회 없음)
# 남기는 것: 켤 때 한 번(평소 상태) + 읽기가 처음 막힌 순간 — 아래 이름 목록에 있는 보안 프로그램만(전체 프로세스 목록은 남기지 않음) ·
#   Windows 보안 설정 · 등록된 백신 이름 · 게임 보호 수준 · 메모리 · 새로 연결해 다시 읽어 본 결과. 읽기만 · 설정을 바꾸지 않음.
SEC_NAMES = {
    'msmpeng.exe': 'Defender', 'nissrv.exe': 'Defender 네트워크 검사', 'mssense.exe': 'Defender for Endpoint', 'securityhealthservice.exe': 'Windows 보안 센터',
    'v3lite.exe': 'V3 Lite', 'v3l4tray.exe': 'V3', 'v3svc.exe': 'V3', 'asdsvc.exe': 'V3', 'astxsvc.exe': 'AhnLab Safe Transaction',
    'aysvc.exe': '알약', 'ayagent.aye': '알약', 'alyac.exe': '알약',
    'avastsvc.exe': 'Avast', 'avgsvc.exe': 'AVG', 'avp.exe': 'Kaspersky', 'ekrn.exe': 'ESET', 'nortonsecurity.exe': 'Norton', 'ns.exe': 'Norton',
    'mcshield.exe': 'McAfee', 'mfemms.exe': 'McAfee', 'bdagent.exe': 'Bitdefender', 'vsserv.exe': 'Bitdefender', 'bdservicehost.exe': 'Bitdefender',
    'mbamservice.exe': 'Malwarebytes', 'avguard.exe': 'Avira', 'savservice.exe': 'Sophos', 'coreserviceshell.exe': 'Trend Micro', 'pccntmon.exe': 'Trend Micro',
    'i3gproc.exe': 'IPinside', 'nosstarter.npe': 'nProtect Online Security', 'gamemon.des': 'nProtect GameGuard', 'gamemon64.des': 'nProtect GameGuard',
    'sguard64.exe': 'ACE(Anti-Cheat Expert)', 'sguardsvc64.exe': 'ACE(Anti-Cheat Expert)',
    'easyanticheat.exe': 'EasyAntiCheat', 'easyanticheat_eos.exe': 'EasyAntiCheat', 'beservice.exe': 'BattlEye', 'vgc.exe': 'Vanguard', 'faceitservice.exe': 'FACEIT',
}
_SEC = {'t': 0.0}                       # 막힘 진단을 마지막으로 남긴 시각 (10분에 한 번까지)
_NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def sec_procs():
    """지금 실행 중인 것 중 SEC_NAMES 에 있는 이름만 → {'이름': '제품'} (다른 프로그램 이름은 남기지 않음)"""
    try:
        out = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True, encoding='mbcs', errors='replace',
                             timeout=15, creationflags=_NOWIN).stdout or ''
        names = {ln.split('","')[0].strip('"').lower() for ln in out.splitlines() if ln.startswith('"')}
        return {n: SEC_NAMES[n] for n in sorted(names & set(SEC_NAMES))}
    except Exception as e:
        return {'err': type(e).__name__}


# ---------- 12-09 (2.4.6 · 사용자 지시 「트래커 오류 시 보안 프로그램을 종료 후 사용하라는 안내 + 지금 작동 중인 보안 프로그램을 띄워 줘」) ----------
# 진단 2건(12-08): 연결 0.3~0.5초 뒤부터 읽기가 전부 오류 5 인데 창에는 「게임이 켜지는 중」 · 「캐릭터를 달려 주세요」만 번갈아 보였음
#   → 읽기가 막힌 채(오류 5 가 이어지고 한 번도 안 풀림) 찾기가 끝나면 표식 · 움직임 단계로 넘어가지 않고 안내 + 지금 도는 보안 프로그램(SEC_NAMES 이름표에 있는 것만)
#   Windows 기본 보안(Defender · 보안 센터)은 목록에 넣지 않음(끄라고 안내하지 않음) · 무엇이 막는지 단정하지 않는 문구 · 목록은 이 창 · 지도에 보임 (2.4.7~: 익명 통계를 켜 두면 제품 이름만 성공 · 실패와 함께 보냄 · 아래 ms_report)
SEC_KEEP = {'msmpeng.exe', 'nissrv.exe', 'mssense.exe', 'securityhealthservice.exe'}
# 12-13 (2.4.8 · 사용자 지시): 익명 통계(12-09~13 · 게임 2,116번 중 오류 5 로 막힘 약 25%)에서 보안 프로그램이 있다고 더 막히지 않았고(없음 28% · V3 22%),
#   V3 · nProtect 가 켜진 PC 도 몇 시간씩 안 막힘 → 「보안 프로그램 종료」 안내와 목록 표시를 뺌 · 이미지 트래커로 안내 (원인은 아직 모름 — 단정하지 않는 문구)
SEC_MSG = '게임 메모리 읽기가 막혔어요 — 이미지 트래커를 이용해 주세요'
IMG_URL = 'https://github.com/azprguide/promilia-tracker-image/releases/latest'   # 이미지 트래커 받는 곳 (사이트 지도 페이지의 이미지 트래커 링크와 같음)
BLOCK_N = 20                            # 오류 5 가 이만큼 이어지면(사이에 성공 없이) 막힌 것으로 봄


def sec_shown():
    """창에 보일 보안 프로그램 제품 이름 (Windows 기본 보안 제외 · 같은 제품은 한 번)"""
    r = sec_procs()
    return [] if 'err' in r else sorted({v for k, v in r.items() if k not in SEC_KEEP})


def read_blocked(p):
    return p.denied is not None and p.denied['n'] >= BLOCK_N


def probe_read(p):
    """처음 보이는 읽을 수 있는 메모리 한 쪽만 가볍게 읽어 봄 (막힘이 풀렸는지) — 성공하면 p.read 가 막힘 기록도 풂"""
    m = MBI(); a = 0
    while a < 0x7FFFFFFFFFFF and k32.VirtualQueryEx(p.h, ctypes.c_void_p(a), ctypes.byref(m), ctypes.sizeof(m)):
        if m.State == 0x1000 and (m.Protect & 0xFF) in (0x02, 0x04, 0x20, 0x40) and not (m.Protect & 0x100):
            return len(p.read(m.BaseAddress, 0x100)) == 0x100
        a = m.BaseAddress + m.RegionSize
    return False


def blocked_wait(p, stop):
    """읽기가 막힌 동안: 경고 카드(이미지 트래커 안내) · 1초마다 가볍게 다시 읽어 봄 → 풀리거나 「다시 찾기」면 돌아가 다시 찾음
    12-13 (2.4.8): 창 · 지도에 보안 프로그램 목록을 보이지 않음(St.secblock = [] · 카드만) — 진단 로그에는 막힌 때 한 번 남김"""
    diag.log('sec_notice', progs=sec_shown())
    St.secblock = []
    St.error = '게임 메모리 읽기가 막혔어요 (Windows 오류 5). 일부 PC에서 생기는 현상으로 원인을 확인하고 있어요 — 보안 프로그램을 꺼도 해결되지 않아요.'
    setstate('denied', SEC_MSG)
    while not stop() and not St.reacquire.is_set():
        if probe_read(p):
            diag.log('sec_notice', cleared=True); break
        time.sleep(1)
    St.secblock = None; St.error = ''


# ---------- 12-09 (2.4.7 · 사용자 지시 「메모리 트래커도 인식 성공 / 실패 익명으로 우리 사이트에 통계 보내게」) ----------
# 게임 한 번 켤 때(게임 프로세스 하나)마다: 처음 연결되면 성공 1번, 실패는 이유마다 1번씩만 → 이미지 트래커와 같은 주소(/api/tracker/stats · kind 'mem')
# 보내는 것: 트래커 버전 · 성공 / 실패 이유 · 찾은 방식 · 그때 실행 중인 보안 프로그램 제품 이름(SEC_NAMES 이름표에 있는 것만 · Windows 기본 보안 제외)
#   · 12-13 (2.4.8 · 사용자 지시): Windows 빌드 번호(예: 26200.7462 — 빌드 . 누적 업데이트 번호 · 같은 Windows 면 모든 PC 가 같은 값) — 오류 5 막힘이 빌드와 상관있는지 보려고
# 보내지 않는 것: 좌표 · 장면 · 계정 · PC 이름 · 다른 프로그램 이름 · 고유 번호(같은 PC 를 알아볼 수 있는 값 없음)
# 설정 → 「연결 성공 · 실패 익명으로 보내기」를 끄면 보내지 않음(promilia-tracker.json 의 "stats": false)
STATS_URL = os.environ.get('PG_STATS') or 'https://azprguide.xyz/api/tracker/stats'   # 시험할 땐 PG_STATS 로 로컬 서버 (운영에 쓰지 않게)
STUCK_SEC = 600                         # 게임이 켜진 뒤 이만큼 지나도 한 번도 연결 안 되면 「10분 넘게 연결 안 됨」(그때 창 상태별로 나눔)
STUCK_WHY = {'wait': '10분 넘게 연결 안 됨 (대기)', 'search': '10분 넘게 연결 안 됨 (찾는 중)', 'motion': '10분 넘게 연결 안 됨 (움직임)'}


class MS:                               # 지금 게임(프로세스) 한 번의 보고 상태
    pid = None; t0 = 0.0; ok = False; sent = set(); new = True


def ms_begin(pid):
    if MS.pid != pid:
        MS.pid, MS.t0, MS.ok, MS.sent, MS.new = pid, time.time(), False, set(), True


_WIN = {}


def win_build():
    """12-13 (2.4.8): Windows OS 빌드 '26200.7462'(winver 의 「OS 빌드」 · 빌드 . 누적 업데이트) — 못 읽으면 빌드만 · 그것도 못 읽으면 ''"""
    if 'v' not in _WIN:
        try:
            b = sys.getwindowsversion().build
            ubr = _reg(r'SOFTWARE\Microsoft\Windows NT\CurrentVersion', 'UBR')
            _WIN['v'] = f'{b}.{ubr}' if isinstance(ubr, int) else str(b)
        except Exception:
            _WIN['v'] = ''
    return _WIN['v']


def ms_report(why=None):
    """why=None → 연결 성공 · 문자열 → 실패 이유 (게임 한 번에 같은 것은 한 번만 · 뒤에서 보냄 · 실패해도 조용히)"""
    if not St.cfg.get('stats', True) or MS.pid is None:
        return
    key = why or 'ok'
    if key in MS.sent:
        return
    MS.sent.add(key); new = MS.new; MS.new = False
    if why is None:
        MS.ok = True
    method = St.method

    def run():
        try:
            sec = sec_shown()
            body = {'kind': 'mem', 'ver': VER, 'res': 'mem', 'sess': new, 'ok': 0 if why else 1, 'fail': {why: 1} if why else {},
                    'hi': {} if why else {method or '실시간': 1}, 'sec': {s: 1 for s in sec[:8]} or {'없음': 1}, 'secv': 'fail' if why else 'ok',
                    'win': win_build()}                                   # 2.4.8: Windows 빌드 (사이트가 win-sess · win-ok · win-deny · win-fail 로 셈)
            import urllib.request, tls
            req = urllib.request.Request(STATS_URL, data=json.dumps(body, ensure_ascii=False).encode(), method='POST',
                                         headers={'content-type': 'application/json', 'User-Agent': 'PromiliaTracker/' + VER})
            tls.urlopen(req, timeout=10).read()
            diag.log('stats', sent=key)
        except Exception as e:
            diag.log('stats', sent=key, err=type(e).__name__)
    threading.Thread(target=run, daemon=True).start()


def ms_watch():
    """게임이 켜진 채 10분 동안 한 번도 연결되지 않으면 그때 창 상태로 실패 1번 (대기 · 찾는 중 · 움직임)"""
    while not St.quit:
        time.sleep(10)
        if St.game == 'on' and MS.pid and not MS.ok and time.time() - MS.t0 > STUCK_SEC and St.state in STUCK_WHY \
                and not any(k.startswith('10분') for k in MS.sent):            # 게임 한 번에 한 번만
            ms_report(STUCK_WHY[St.state])


def _reg(path, name):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


_PS_SEC = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;$o=@{};"
           "try{$m=Get-MpComputerStatus -ErrorAction Stop;$o.defender=@{rtp=$m.RealTimeProtectionEnabled;behavior=$m.BehaviorMonitorEnabled;"
           "tamper=$m.IsTamperProtected;mode=$m.AMRunningMode;ver=$m.AMProductVersion}}catch{$o.defender_err=$_.Exception.GetType().Name};"
           "try{$o.av=@(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop|%{@{name=$_.displayName;state=('{0:X6}' -f $_.productState)}})}"
           "catch{$o.av_err=$_.Exception.GetType().Name};"
           "try{$d=Get-CimInstance -Namespace root/Microsoft/Windows/DeviceGuard -ClassName Win32_DeviceGuard -ErrorAction Stop;"
           "$o.deviceguard=@{vbs=$d.VirtualizationBasedSecurityStatus;running=@($d.SecurityServicesRunning)}}catch{};"
           "$o|ConvertTo-Json -Compress -Depth 4")


def win_security():
    """Windows 보안 설정(읽기만): 메모리 무결성 · 가상화 기반 보안 · 취약 드라이버 차단 · 스마트 앱 컨트롤 · UAC · Defender 실시간 보호 · 등록된 백신"""
    r = {'memory_integrity': _reg(r'SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity', 'Enabled'),
         'vbs': _reg(r'SYSTEM\CurrentControlSet\Control\DeviceGuard', 'EnableVirtualizationBasedSecurity'),
         'driver_blocklist': _reg(r'SYSTEM\CurrentControlSet\Control\CI\Config', 'VulnerableDriverBlocklistEnable'),
         'smart_app_control': _reg(r'SYSTEM\CurrentControlSet\Control\CI\Policy', 'VerifiedAndReputablePolicyState'),
         'uac': _reg(r'SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System', 'EnableLUA'),
         'defender_policy_rtp_off': _reg(r'SOFTWARE\Policies\Microsoft\Windows Defender\Real-Time Protection', 'DisableRealtimeMonitoring')}
    try:
        out = (subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', _PS_SEC], capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=30, creationflags=_NOWIN).stdout or '').strip()
        if out:
            r.update(json.loads(out))
    except Exception as e:
        r['ps_err'] = type(e).__name__
    return {k: v for k, v in r.items() if v is not None}


def proc_mem(p):
    """게임 보호 수준(PPL 여부) · 게임이 쓰는 메모리 · PC 메모리 (지금 값)"""
    r = {}
    try:
        lv = W.DWORD()
        k32.GetProcessInformation.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]
        if k32.GetProcessInformation(p.h, 7, ctypes.byref(lv), 4):        # ProcessProtectionLevelInfo · 0xFFFFFFFE = 보호 없음
            r['protect'] = 'none' if lv.value == 0xFFFFFFFE else hex(lv.value)
        else:
            r['protect_err'] = ctypes.get_last_error()

        class PMC(ctypes.Structure):
            _fields_ = [('cb', W.DWORD), ('faults', W.DWORD)] + [(n, ctypes.c_size_t) for n in ('peak_ws', 'ws', 'qpp', 'qp', 'qnpp', 'qnp', 'pagefile', 'peak_pagefile', 'private')]
        pmc = PMC(); pmc.cb = ctypes.sizeof(PMC)
        psapi = ctypes.WinDLL('psapi', use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [W.HANDLE, ctypes.c_void_p, W.DWORD]
        if psapi.GetProcessMemoryInfo(p.h, ctypes.byref(pmc), pmc.cb):
            r['game_ws_gb'] = round(pmc.ws / 2 ** 30, 2); r['game_private_gb'] = round(pmc.private / 2 ** 30, 2)
        g = game_info(p)
        r.update({k: g[k] for k in ('ram_gb', 'ram_free_gb', 'up_min') if k in g})
    except Exception as e:
        r['err'] = f'{type(e).__name__}: {e}'
    return r


def retry_read(p):
    """막힌 뒤 새로 연결해(같은 권한 · 읽기 전용) 처음 보이는 메모리 한 쪽을 다시 읽어 봄 — 원래 연결과 새 연결 결과를 같이"""
    r = {'alive': p.alive()}
    h = k32.OpenProcess(0x1000 | 0x0010, False, p.pid)
    if not h:
        r['open'] = ctypes.get_last_error(); return r
    r['open'] = 'ok'
    try:
        m = MBI(); a = 0; addr = None
        while a < 0x7FFFFFFFFFFF and k32.VirtualQueryEx(h, ctypes.c_void_p(a), ctypes.byref(m), ctypes.sizeof(m)):
            if m.State == 0x1000 and (m.Protect & 0xFF) in (0x02, 0x04, 0x20, 0x40) and not (m.Protect & 0x100):
                addr = m.BaseAddress; break
            a = m.BaseAddress + m.RegionSize
        if addr is None:
            r['query'] = ctypes.get_last_error(); return r
        for key, hh in (('new', h), ('old', p.h)):
            buf = ctypes.create_string_buffer(0x100); got = ctypes.c_size_t()
            ok = k32.ReadProcessMemory(hh, ctypes.c_void_p(addr), buf, 0x100, ctypes.byref(got))
            r[key] = 'ok' if ok else ctypes.get_last_error()
    finally:
        k32.CloseHandle(h)
    return r


def sec_env_log(kind, p=None, **kw):
    """보안 환경 진단 한 줄 (느린 조회가 있어 따로 도는 스레드에서) — kind: 'sec_env'(켤 때) · 'denied_env'(막힌 순간)"""
    if not diag.S['on']:
        return

    def run():
        d = dict(kw)
        if p is not None and kind == 'denied_env':
            d['retry'] = retry_read(p)
        d['procs'] = sec_procs(); d['win'] = win_security(); d['admin'] = is_admin()
        if p is not None:
            d.update(proc_mem(p))
        diag.log(kind, **d)
    threading.Thread(target=run, daemon=True).start()


def plausible(v):
    return v is not None and all(np.isfinite(v)) and XMIN < v[0] < XMAX and XMIN < v[2] < XMAX and YMIN < v[1] < YMAX and (abs(v[0]) > 0.01 or abs(v[2]) > 0.01)


def find_sig(p, stop):
    """표식 구조체를 찾음 → 위치 주소 목록(같은 값을 가진 사본 포함). 처음 찾은 묶음 근처까지만 보고 끝냄."""
    hits = []; first_at = None; t0 = time.time()
    n = {'q15625': 0, 'r125': 0, 'q6144': 0, 'pos_bad': 0}; bad = []     # 12-06 (2.4.3 진단): 표식 단계별로 몇 개가 걸렸는지
    for base, b in p.chunks(overlap=SIG_SPAN):
        if stop():
            return []
        q = np.frombuffer(b[:len(b) // 8 * 8], np.uint64)
        for i in np.nonzero(q == np.uint64(SIG_Q15625))[0]:
            o = int(i) * 8 - SIG_OFF15625
            if o < 0 or o + SIG_SPAN > len(b):
                continue
            n['q15625'] += 1
            if struct.unpack_from('<f', b, o + SIG_OFFR)[0] != SIG_R125:
                continue
            n['r125'] += 1
            if struct.unpack_from('<Q', b, o + SIG_OFF6144)[0] != SIG_Q6144:
                continue
            n['q6144'] += 1
            v = struct.unpack_from('<3f', b, o + POS_OFF)
            if plausible(v):
                hits.append(base + o + POS_OFF)
                first_at = first_at or time.time()
            else:
                n['pos_bad'] += 1
                if len(bad) < 3:
                    bad.append([round(x, 1) if np.isfinite(x) else None for x in v])   # 좌표 범위 밖이면 어떤 값이었는지 (게임 좌표계가 다른지)
        if hits and time.time() - first_at > 0.5:
            break
    diag.log('sig', hits=len(set(hits)), sec=round(time.time() - t0, 1), bad_pos=bad, **n, read=p.rs_take())
    return sorted(set(hits))


# ---------- IL2CPP 객체 찾기 (클래스 이름 → 클래스 정보 → 필드 위치 → 객체) ----------
# 실시간 좌표: PlayerEntityManageSystem.m_listenerPos (Vector3) — 게임이 매 프레임 플레이어 위치로 갱신
# 지금 장면(지역): WorldSceneLayerManager.m_CurrentCityId (int) — 지도 자료의 장면 번호(100 새싹 골짜기 · 101 플리스 성방 · 200 샤루루 마을 · 701 하우징)와 같은 번호
PLAYER = (b'Lens.Gameplay.Modules.BigWorld', b'PlayerEntityManageSystem', b'm_listenerPos', 0x50)
CITY = (b'Lens.Gameplay.Modules.WorldSceneLayer', b'WorldSceneLayerManager', b'm_CurrentCityId', None)
# 12-06 (2.4.4) 두 번째 좌표(Player.body_pos): 조종 중인 GameObject(IL2CPP) +0x10 → Unity GameObject · +0x30 컴포넌트 표(16바이트씩 · +8 = 컴포넌트) 첫 칸 = Transform
#   Transform +0x38 TransformHierarchy · +0x40 자기 번호 → 계층 +0x18 위치 · 회전 · 크기 표(48바이트씩) · +0x20 부모 번호 표 → 부모까지 합쳐 월드 위치
#   (2.3.5 의 BODY_PATH 0x10 → 0x130 → 0x8 → 0x190 은 지금 게임에서 끊김 · 위 body_pos 설명)
GO_NATIVE, GO_COMPS, TR_HIER, TR_INDEX, H_LOCAL, H_PARENT = 0x10, 0x30, 0x38, 0x40, 0x18, 0x20
BODY_NEAR = 5.0                      # 두 좌표가 이 거리(m) 안이면 listenerPos 를 씀 (몸 위치와 1~2m 차이는 늘 있음)


def _isptr(v):
    return 0x10000 < v < 0x7FFFFFFFFFFF


def _q(p, a):
    b = p.read(a, 8)
    return struct.unpack('<Q', b)[0] if len(b) == 8 else 0


def _go_transform(p, go):
    """IL2CPP GameObject → 그 Unity Transform 주소 (첫 컴포넌트) · 못 찾으면 0"""
    native = _q(p, go + GO_NATIVE)
    comps = _q(p, native + GO_COMPS) if _isptr(native) else 0
    tr = _q(p, comps + 8) if _isptr(comps) else 0
    return tr if _isptr(tr) else 0


def _tr_world(p, tr):
    """Unity Transform → 월드 위치 (x, y, z) · 부모마다 크기 → 회전 → 위치 순으로 합침 · 못 읽으면 None"""
    h = _q(p, tr + TR_HIER); b = p.read(tr + TR_INDEX, 4)
    if not _isptr(h) or len(b) < 4:
        return None
    i = struct.unpack('<i', b)[0]
    loc, par = _q(p, h + H_LOCAL), _q(p, h + H_PARENT)
    if not (_isptr(loc) and _isptr(par)) or not 0 <= i < 1 << 20:
        return None
    pos = None
    for _ in range(64):                                                 # 부모 단계 (보통 몇 단계)
        b = p.read(loc + i * 48, 40)
        if len(b) < 40:
            return None
        t = struct.unpack_from('<3f', b, 0)
        if pos is None:
            pos = t
        else:
            x, y, z, w = struct.unpack_from('<4f', b, 16); s = struct.unpack_from('<3f', b, 32)
            vx, vy, vz = pos[0] * s[0], pos[1] * s[1], pos[2] * s[2]
            tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
            pos = (vx + w * tx + (y * tz - z * ty) + t[0], vy + w * ty + (z * tx - x * tz) + t[1], vz + w * tz + (x * ty - y * tx) + t[2])
        b = p.read(par + i * 4, 4)
        if len(b) < 4:
            return None
        i = struct.unpack('<i', b)[0]
        if i < 0:
            return pos if all(np.isfinite(pos)) else None
    return None
FIELDINFO = 0x20                     # FieldInfo { char* name; Il2CppType* type; Il2CppClass* parent; int32 offset; uint32 token }
DBG = {}                             # 12-06 (2.4.3 진단): 실시간 좌표 찾기 단계별 결과 (클래스 · 필드 · 객체) → worker 가 진단 로그에 남김


def all_regions(p):
    """읽을 수 있는 모든 영역 (문자열은 개인 메모리 밖에 있을 수도 있음)."""
    a = 0; m = MBI()
    while a < 0x7FFFFFFFFFFF:
        if not k32.VirtualQueryEx(p.h, ctypes.c_void_p(a), ctypes.byref(m), ctypes.sizeof(m)):
            break
        if m.State == 0x1000 and (m.Protect & 0xFF) in (0x02, 0x04, 0x08, 0x20, 0x40, 0x80) and not (m.Protect & 0x100):
            yield m.BaseAddress, m.RegionSize
        a = m.BaseAddress + m.RegionSize


def find_strs(p, words, stop, cap=200):
    """여러 문자열('\0' 단어 '\0')의 모든 위치를 한 번 훑어 모음 → {단어: [주소]}"""
    # 이름 + '\0' 만 확인 — IL2CPP 메타데이터는 문자열 뒷부분을 공유해서, 클래스 이름이 다른 긴 문자열(예: …_MyPlayerData)의 끝을 가리키기도 함
    pats = {w: w + b'\0' for w in words}; out = {w: [] for w in words}
    for base, size in all_regions(p):
        off = 0
        while off < size:
            if stop():
                return out
            n = min(CHUNK + 80, size - off); b = p.read(base + off, n)
            for w, pat in pats.items():
                i = b.find(pat)
                while 0 <= i < CHUNK and len(out[w]) < cap:
                    out[w].append(base + off + i); i = b.find(pat, i + 1)
            off += CHUNK
    return out


def cstr(p, a, n=96):
    b = p.read(a, n); i = b.find(b'\0')
    return b[:i] if i >= 0 else b


def find_classes_fast(p, specs, stop):
    """12-02 빠른 길: 클래스 정보(Il2CppClass)는 +0x40 element_class · +0x48 castClass · +0x78 klass 가 모두 자기 자신을 가리킴 →
    이름 글자를 찾지 않고 이 모양만 개인 메모리에서 찾은 뒤, 그 자리의 이름(+0x10) · 네임스페이스(+0x18)를 읽어 맞춤.
    클래스 정보는 개인 메모리 앞쪽(월드에서 1GB 쯤)에 모여 있어 다 찾으면 바로 멈춤 → 1~2초 (예전: 이름 글자를 15GB 전체에서 찾느라 20초 넘게)"""
    names = {nm: ns for ns, nm in specs}; L = max(len(nm) for nm in names) + 1; out = {}
    t0 = time.time(); ncls = 0; nname = 0; ns_bad = []                    # 12-06 (2.4.3 진단)
    for base, b in p.chunks(overlap=0x80):
        if stop():
            break
        q = np.frombuffer(b[:len(b) // 8 * 8], np.uint64)
        if q.size < 16:
            continue
        self_ = np.uint64(base) + np.arange(q.size, dtype=np.uint64) * np.uint64(8) - np.uint64(0x40)   # 칸 j 가 +0x40 이라면 그 클래스 주소
        j = np.nonzero((q[:-8] == self_[:-8]) & (q[1:-7] == self_[:-8]) & (q[7:-1] == self_[:-8]))[0]
        ncls += int(j.size)
        for i in j.tolist():
            if i < 6:
                continue
            nm = cstr(p, int(q[i - 6]), L)
            if nm in names and (names[nm], nm) not in out:
                nname += 1
                ns = cstr(p, int(q[i - 5]), len(names[nm]) + 1)
                if ns == names[nm]:
                    out[(ns, nm)] = [base + i * 8 - 0x40]
                elif len(ns_bad) < 3:
                    ns_bad.append(ns.decode('latin-1')[:60])               # 이름은 맞는데 네임스페이스가 다름(게임 패치로 옮겨짐?)
        if all(sp in out for sp in specs):
            break
    DBG['fast'] = {'sec': round(time.time() - t0, 1), 'classes': ncls, 'name_hit': nname, 'found': [sp[1].decode() for sp in out], 'ns_bad': ns_bad}
    return out


def find_classes(p, specs, stop, quick=True):
    """specs = [(네임스페이스, 클래스 이름), …] → {(ns, name): [Il2CppClass 주소]} — +0x10 name · +0x18 namespace
    12-02: 클래스 이름만 찾음(네임스페이스는 클래스 정보의 포인터로 확인 — 예전엔 네임스페이스 글자도 메모리 전체에서 찾았음) ·
    먼저 빠른 길(find_classes_fast) → 하나라도 못 찾으면 예전 방식(이름 글자 → 그 글자를 가리키는 클래스 정보)으로
    12-06 (2.4.3): 예전 방식도 못 찾으면 읽기 전용 개인 메모리까지 넓혀 한 번 더(wide) — 클래스 정보가 쓰기 금지된 곳에 있는 PC 대비 · 단계별 결과는 DBG → 진단 로그"""
    if quick:
        out = find_classes_fast(p, specs, stop)
        if all(sp in out for sp in specs) or stop():
            return out
        return find_classes(p, specs, stop, quick=False)
    t0 = time.time()
    strs = find_strs(p, [sp[1] for sp in specs], stop, cap=20000)   # 흔한 이름(MyPlayerData 등)은 사본이 수백 개라 넉넉히
    want = {}
    for ns, nm in specs:
        for a in strs[nm]:
            want.setdefault(a, []).append((ns, nm))
    DBG['str'] = {'sec': round(time.time() - t0, 1), 'n': {nm.decode(): len(strs[nm]) for _, nm in specs}}
    if not want:
        return {}
    arr = np.array(sorted(want), np.uint64); out = {}; ptr = 0; t0 = time.time()
    for wide in (False, True):
        for base, b in p.chunks(overlap=16, wide=wide):
            if stop():
                break
            q = np.frombuffer(b[:len(b) // 8 * 8], np.uint64)
            for i in np.nonzero(np.isin(q, arr))[0]:
                if i + 1 >= q.size:
                    continue
                ptr += 1
                nsp = int(q[i + 1])
                for ns, nm in want[int(q[i])]:
                    if 0x10000 < nsp < 0x7FFFFFFFFFFF and cstr(p, nsp, len(ns) + 1) == ns:
                        out.setdefault((ns, nm), []).append(base + int(i) * 8 - 0x10)
            if all(sp in out for sp in specs):
                break
        DBG['slow_wide' if wide else 'slow'] = {'sec': round(time.time() - t0, 1), 'ptr': ptr, 'found': [sp[1].decode() for sp in out]}
        if PLAYER[:2] in out or stop():
            break
    return out


def field_offset(p, klass, field):
    """클래스 정보의 FieldInfo 배열에서 필드 이름으로 오프셋을 읽음 (게임 패치로 필드 순서가 바뀌어도 따라감).
    fields 포인터 자리는 버전마다 다를 수 있어 +0x60~+0x130 사이에서 이름이 맞는 배열을 찾음."""
    head = p.read(klass, 0x140)
    for o in range(0x60, 0x138, 8):
        f = struct.unpack_from('<Q', head, o)[0]
        if not (0x10000 < f < 0x7FFFFFFFFFFF):
            continue
        blob = p.read(f, FIELDINFO * 64)
        for k in range(0, len(blob) - FIELDINFO + 1, FIELDINFO):
            nm, _t, parent, off = struct.unpack_from('<QQQi', blob, k)
            if parent != klass or not (0x10000 < nm < 0x7FFFFFFFFFFF):
                break
            if cstr(p, nm, len(field) + 1) == field:
                return off
    return None


def find_instances(p, karr, offs, check, stop, need=(), near=None):
    """머리(klass)가 karr 중 하나인 객체를 찾음 → [(객체 주소, klass)]. check 로 값 확인.
    need = 꼭 찾아야 하는 klass 묶음들 — 묶음마다 하나 이상 찾은 뒤 조금 더 보고 멈춤 (없으면 끝까지) · near = 이 주소 근처부터 읽음"""
    hits = []; done_at = None; span = max(offs) + 16; t0 = time.time(); head = 0
    karr = np.array(sorted(set(karr)), np.uint64)
    for base, b in p.chunks(overlap=span, near=near):
        if stop():
            break
        q = np.frombuffer(b[:len(b) // 8 * 8], np.uint64)
        for i in np.nonzero(np.isin(q, karr))[0]:
            o = int(i) * 8; head += 1
            if o + span <= len(b) and check(b, o, int(q[i])):
                hits.append((base + o, int(q[i])))
        if need and not done_at and all(any(k in grp for _, k in hits) for grp in need):
            done_at = time.time()
        if done_at and time.time() - done_at > 0.3:
            break
    DBG['inst'] = {'sec': round(time.time() - t0, 1), 'head': head, 'hits': len(hits)}   # 12-06 (2.4.3 진단): 머리가 맞은 수 · 확인까지 통과한 수
    return hits


class Player:
    """찾아 둔 플레이어 객체 — 로딩 중에는 값이 없어도 객체는 있으니 객체를 가볍게 지켜보다가 캐릭터가 생기면 연결."""
    def __init__(self, objs, poff, goff, klass, cities):
        self.objs, self.poff, self.goff, self.klass, self.cities = objs, poff, goff, klass, cities

    go_ok = {}                                                         # 포인터 → UnityEngine.GameObject 객체인지 (한 번 확인하면 기억)

    def is_gameobject(self, p, a):
        """a 가 IL2CPP 객체이고 그 클래스 이름이 GameObject 인지 — 클래스 정보를 가리키는 다른 표의 값(가짜 객체)을 걸러냄"""
        if a not in self.go_ok:
            k = struct.unpack('<Q', p.read(a, 8))[0] if len(p.read(a, 8)) == 8 else 0
            nm = struct.unpack('<Q', p.read(k + 0x10, 8))[0] if 0x10000 < k < 0x7FFFFFFFFFFF and len(p.read(k + 0x10, 8)) == 8 else 0
            self.go_ok[a] = 0x10000 < nm < 0x7FFFFFFFFFFF and cstr(p, nm, 12) == b'GameObject'
        return self.go_ok[a]

    def state(self, p):
        """→ ('ok', 좌표 주소 목록) · ('wait', []) 로딩 · 캐릭터 없음 · ('gone', []) 객체가 사라짐(다시 찾아야 함)
        진짜 플레이어 객체 = 조종 중인 캐릭터(m_controllingGameObject)가 실제 GameObject 객체를 가리키고 좌표가 정상인 것"""
        alive, live = 0, []
        for o in self.objs:
            b = p.read(o, max(self.poff, self.goff or 0) + 16)
            if len(b) < 16 or struct.unpack_from('<Q', b, 0)[0] not in self.klass:
                continue
            alive += 1
            ctrl = struct.unpack_from('<Q', b, self.goff)[0] if self.goff is not None else 0
            ok_ctrl = (0x10000 < ctrl < 0x7FFFFFFFFFFF and self.is_gameobject(p, ctrl)) if self.goff is not None else True
            if ok_ctrl and plausible(struct.unpack_from('<3f', b, self.poff)):
                live.append(o + self.poff)
        return ('ok', live) if live else ('wait', []) if alive else ('gone', [])

    def why(self, p):
        """12-06 (2.4.3 진단): 객체는 있는데 연결이 안 될 때 객체마다 무엇이 안 맞는지 (최대 4개) — 좌표는 소수 1자리"""
        out = []
        for o in self.objs[:4]:
            b = p.read(o, max(self.poff, self.goff or 0) + 16)
            if len(b) < 16:
                out.append('읽기 실패'); continue
            if struct.unpack_from('<Q', b, 0)[0] not in self.klass:
                out.append('머리 바뀜'); continue
            ctrl = struct.unpack_from('<Q', b, self.goff)[0] if self.goff is not None else None
            v = struct.unpack_from('<3f', b, self.poff)
            out.append({'ctrl': 'none' if not ctrl else ('go' if 0x10000 < ctrl < 0x7FFFFFFFFFFF and self.is_gameobject(p, ctrl) else 'not_go'),
                        'pos': [round(x, 1) if np.isfinite(x) else None for x in v], 'ok_pos': plausible(v)})
        return out

    _tr = {}                                                           # 조종 중인 GameObject → 그 Transform 주소 (캐릭터가 바뀌면 다시 찾음)

    def body_pos(self, p):
        """두 번째 좌표 — 조종 중인 캐릭터 몸의 월드 위치 (Unity Transform). 못 읽으면 None
        listenerPos(소리 듣는 위치)는 날아다니는 탈것(12-02 실측)이나 게임 안 사진 촬영(12-06 실측 · 전망 지점 · 우미 찍기) 뒤에 갱신이 멈춤 → 그때 대신 씀.
        12-06 (2.4.4): 2.3.5 의 경로(GameObject +0x10 → +0x130 → +0x8 → +0x190)는 2.3.7 무렵부터 +0x130 이 0 이라 한 번도 안 읽혔음(로그 body ok:false) →
          Unity GameObject 의 첫 컴포넌트(= Transform)를 TransformHierarchy 로 따라가 부모까지 합친 월드 위치로 바꿈
          (실측 12-06 23:47: listenerPos 가 촬영 지점에 멈춘 40초 동안 이 값은 X 824 → 1139 로 캐릭터를 따라 움직임)"""
        if self.goff is None:
            return None
        for o in self.objs:
            ctrl = struct.unpack('<Q', p.read(o + self.goff, 8) or b'\0' * 8)[0]
            if not _isptr(ctrl):
                continue
            tr = self._tr.get(ctrl)
            if tr is None:
                tr = _go_transform(p, ctrl)
                if not tr:
                    continue
                self._tr = {ctrl: tr}
            v = _tr_world(p, tr)
            if plausible(v):
                return v
            self._tr.pop(ctrl, None)                                    # 못 읽으면 다음에 처음부터 다시 따라감
        return None


# 12-02 빨리 붙기: 클래스 정보는 게임이 켜져 있는 동안 자리가 안 바뀜 → 같은 게임 프로세스면 기억해 두고 다시 찾을 때는 객체만 찾음.
#   지난번 플레이어 객체가 있던 자리 근처부터 읽음(다음 객체도 비슷한 곳에 만들어지는 편 · 월드에선 개인 메모리 15GB 중 3GB 쯤)
_CLS = {}                            # {'pid', 'pk', 'ck', 'offs'} — 필드 자리까지 다 읽힌 뒤에만 기억
_NEAR = {}                           # {'pid', 'addr'} 지난번 플레이어 객체 주소


def _type_name(p, obj):
    """IL2CPP 객체 obj 의 클래스 이름 (머리 → 클래스 정보 +0x10 이름)"""
    b = p.read(obj, 8)
    k = struct.unpack('<Q', b)[0] if len(b) == 8 else 0
    if not 0x10000 < k < 0x7FFFFFFFFFFF:
        return b''
    b = p.read(k + 0x10, 8); nm = struct.unpack('<Q', b)[0] if len(b) == 8 else 0
    return cstr(p, nm, 24) if 0x10000 < nm < 0x7FFFFFFFFFFF else b''


def find_player(p, stop):
    """→ Player(객체가 아직 없으면 objs 가 빈 Player — 접속 전 화면) 또는 None(클래스를 못 찾음 — 게임이 아직 덜 켜졌거나 구조가 바뀜)"""
    DBG.clear()
    c = _CLS if _CLS.get('pid') == p.pid and all(cstr(p, struct.unpack('<Q', p.read(k + 0x10, 8) or b'\0' * 8)[0], 64) == PLAYER[1] for k in _CLS['pk']) else None
    DBG['cached'] = bool(c)
    if c:
        pk, ck = c['pk'], c['ck']; poff, goff, noff, coff, eoffs = c['offs']
    else:
        cls = find_classes(p, [PLAYER[:2], CITY[:2]], stop)
        pk, ck = cls.get(PLAYER[:2], []), cls.get(CITY[:2], [])
        if not pk:
            return None
        fo = lambda ks, f: next((o for o in (field_offset(p, k, f) for k in ks) if o is not None), None)
        poff = fo(pk, PLAYER[2]) or PLAYER[3]
        goff = fo(pk, b'm_controllingGameObject')                     # 조종 중인 캐릭터(GameObject) — 로딩 · 로비에서는 비어 있음
        noff = fo(pk, b'<className>k__BackingField')                  # 객체 확인용(문자열 포인터)
        coff = fo(ck, CITY[2]) if ck else None
        eoffs = [o for o in (fo(ck, b'm_CurrentEntries'), fo(ck, b'm_PreloadEntries')) if o is not None] if ck else []
        if goff is not None and noff is not None and (coff is not None or not ck):   # 접속 전엔 필드 표가 덜 채워져 있음 → 다 읽힌 뒤에만 기억
            _CLS.clear(); _CLS.update(pid=p.pid, pk=pk, ck=ck, offs=(poff, goff, noff, coff, eoffs))
    St.debug = f'좌표 필드 +{poff:#x} · 캐릭터 필드 ' + (f'+{goff:#x}' if goff is not None else '없음') + ' · 장면 필드 ' + (f'+{coff:#x}' if coff else '없음') + (' · 클래스 기억' if c else '')
    DBG['cls'] = {'player': len(pk), 'city': len(ck)}
    DBG['fields'] = {'pos': poff, 'ctrl': goff, 'name': noff, 'city': coff, 'entries': len(eoffs)}
    pset, cset = set(pk), set(ck)
    isptr = lambda v: 0x10000 < v < 0x7FFFFFFFFFFF

    rej = DBG.setdefault('rej', {'mon': 0, 'name': 0, 'city': 0})     # 12-06 (2.4.3 진단): 머리는 맞았는데 확인에서 빠진 이유별 수

    def check(b, o, k):
        mon = struct.unpack_from('<Q', b, o + 8)[0]
        if mon and not isptr(mon):
            rej['mon'] += 1
            return False                                              # IL2CPP 객체 머리: +8 monitor = 0 또는 포인터
        if k in pset:                                                 # 플레이어 객체: 값은 아직 없어도 됨(로딩 중) — 객체 모양만 확인
            # 12-02: 이름 칸이 진짜 문자열(System.String 객체)을 가리켜야 함 — 예전엔 포인터이기만 하면 통과해서 클래스 정보 · 메서드 표 안의
            #   가짜 '객체'(머리 자리에 우연히 클래스 주소가 있는 곳)를 먼저 잡고 멈춤 → 30초 기다렸다 처음부터 다시 찾기를 되풀이했음(월드에서 28초 × 여러 번)
            if noff is None:
                rej['name'] += 1
                return False
            nm = struct.unpack_from('<Q', b, o + noff)[0]
            ok = isptr(nm) and _type_name(p, nm) == b'String'
            rej['name'] += not ok
            return ok
        if coff is None:
            return False
        city = struct.unpack_from('<i', b, o + coff)[0]
        ok = scene_ok(city) and all(isptr(struct.unpack_from('<Q', b, o + e)[0]) for e in eoffs)   # 2.4.8: 게임 장면 표에 있는 번호만
        rej['city'] += not ok
        return ok
    offs = [poff] + ([goff] if goff is not None else []) + ([noff] if noff is not None else []) + ([coff] + eoffs if coff else [])
    near = _NEAR['addr'] if _NEAR.get('pid') == p.pid else None
    # 12-02 (2.3.4): 장면 객체는 꼭 찾지 않아도 멈춤(need = 플레이어만) — 로딩 직후엔 장면 번호가 아직 0 이라 끝까지 훑느라 다시 찾기가 10초 걸리고도 못 찾았음
    #   → 못 찾은 장면은 연결된 뒤 find_cities 가 따로 다시 찾음
    hits = find_instances(p, pk + ck, offs, check, stop, need=[pset], near=near)
    objs = sorted({a for a, k in hits if k in pset})
    if objs:                                                          # 플레이어 · 장면 객체 중 앞쪽 자리부터 다음에 읽음
        _NEAR.clear(); _NEAR.update(pid=p.pid, addr=min(a for a, _ in hits))
    cities = sorted({a + coff for a, k in hits if k in cset}) if coff else []
    return Player(objs, poff, goff, pset, cities)


def find_cities(p, stop):
    """12-02 (2.3.4): 연결된 뒤 장면 번호 자리만 다시 찾음 → [장면 번호 주소] (클래스를 아직 기억하지 못했으면 [])
    다시 찾기 때 장면 객체가 로딩 중(번호 0)이라 못 찾거나, 장면이 바뀌어 예전 객체가 사라지면 사이트가 어느 지도인지 몰라 점이 따라가지 않았음"""
    c = _CLS if _CLS.get('pid') == p.pid else None
    if not c or not c['ck'] or c['offs'][3] is None:
        return []
    ck, (_, _, _, coff, eoffs) = c['ck'], c['offs']
    cset = set(ck); isptr = lambda v: 0x10000 < v < 0x7FFFFFFFFFFF

    def check(b, o, k):
        mon = struct.unpack_from('<Q', b, o + 8)[0]
        if mon and not isptr(mon):
            return False
        city = struct.unpack_from('<i', b, o + coff)[0]
        return scene_ok(city) and all(isptr(struct.unpack_from('<Q', b, o + e)[0]) for e in eoffs)
    near = _NEAR['addr'] if _NEAR.get('pid') == p.pid else None
    hits = find_instances(p, ck, [coff] + eoffs, check, stop, need=[cset], near=near)
    return sorted({a + coff for a, k in hits if k in cset})


_CITYMEM = {}                        # 12-02 (2.3.5): {'pid', 'addrs'} 지난번에 읽은 장면 번호 자리


def scene_ok(n):
    """12-13 (2.4.8 · 사용자 지시 「게임 데이터의 장면 전부 반영」): 장면 번호가 게임 장면 표에 있는 번호인지
    기준 = 사이트 지도 자료의 cities(게임 표 world_city 전체 742줄 · 12-13 대조 일치) + 지도 번호 → St.scene_ids (load_scenes)
    예전엔 100 ~ 99,999 면 다 받아 ① 표에 없는 값(67978 · 문의 12-13)을 장면으로 보냈고 ② 100000 이상인 진짜 장면 16개
    (허둥지둥 배달의 여정 던전 6305011 · 6305013(사이트 지도 있음) · 거협관 6301101~ · 차콜 광산-상층 6201001~ · 시련 6504011~ 등)를 버렸음
    목록을 아직 못 받았으면(처음 켠 PC 가 인터넷이 안 될 때) 넓은 범위 100 ~ 9,999,999"""
    ids = St.scene_ids
    return n in ids if ids else 100 <= n < 10_000_000


def remember_cities(p, addrs, verified=False):
    """verified: 메모리를 새로 훑어 찾은 자리 (12-04: 같은 자리면 확인 표시를 이어 감 — 장면 이동마다 확인 훑기를 되풀이하지 않게)"""
    if addrs:
        same = _CITYMEM.get('pid') == p.pid and sorted(_CITYMEM.get('addrs') or []) == sorted(addrs)
        v = verified or (same and _CITYMEM.get('verified', False))
        _CITYMEM.clear(); _CITYMEM.update(pid=p.pid, addrs=list(addrs), verified=v)


def reuse_cities(p):
    """12-02 (2.3.5): 장면 이동 · 다시 연결 때 지난번 장면 번호 자리가 아직 같은 클래스 객체이고 번호가 정상이면 그대로 씀
    (예전엔 매번 메모리를 다시 훑느라 장면 번호가 10~20초 늦게 붙어, 그동안 사이트 지도가 어느 지도인지 몰랐음)"""
    c = _CLS if _CLS.get('pid') == p.pid else None
    if not c or _CITYMEM.get('pid') != p.pid or c['offs'][3] is None:
        return []
    coff, ck = c['offs'][3], set(c['ck']); out = []
    for a in _CITYMEM['addrs']:
        h, v = p.read(a - coff, 8), p.read(a, 4)
        if len(h) == 8 and len(v) == 4 and struct.unpack('<Q', h)[0] in ck and scene_ok(struct.unpack('<i', v)[0]):
            out.append(a)
    return out


def city_probe(p):
    """12-04 (2.3.8): 지난번 장면 번호 자리를 가볍게 봄 → (번호가 정상인 자리 목록, 로딩 중인지)
    게임은 장면을 옮길 때 m_CurrentCityId 를 0 으로 비웠다가(ClearCurrentScene) 새 장면에 들어가면 채움(OnEnterScene · dump.cs) —
    같은 객체가 계속 쓰이므로(실측: 100 → 5003 → 100 모두 같은 자리) 객체가 살아 있고 번호가 0 이면 「로딩 중」"""
    c = _CLS if _CLS.get('pid') == p.pid else None
    if not c or _CITYMEM.get('pid') != p.pid or c['offs'][3] is None:
        return [], False
    coff, ck = c['offs'][3], set(c['ck']); out = []; loading = False
    for a in _CITYMEM['addrs']:
        h, v = p.read(a - coff, 8), p.read(a, 4)
        if len(h) != 8 or len(v) != 4 or struct.unpack('<Q', h)[0] not in ck:
            continue
        n = struct.unpack('<i', v)[0]
        if scene_ok(n):
            out.append(a)
        elif n == 0:
            loading = True
    return out, loading and not out


def scan_candidates(p, stop):
    found = []; t0 = time.time()
    try:
        return _scan_candidates(p, stop, found)
    finally:
        diag.log('motion_scan', cand=int(sum(f.size for f in found)), sec=round(time.time() - t0, 1), read=p.rs_take())   # 12-06 (2.4.3 진단)


def _scan_candidates(p, stop, found):
    for base, b in p.chunks():
        if stop():
            break
        a = np.frombuffer(b[:len(b) // 4 * 4], np.float32)
        x, y, z = a[:-2], a[1:-1], a[2:]
        m = (x > XMIN) & (x < XMAX) & (z > XMIN) & (z < XMAX) & (y > YMIN) & (y < YMAX)
        m &= (np.abs(x) > 2) & (np.abs(z) > 2) & (np.abs(y) > 0.5) & (x != np.round(x)) & (z != np.round(z)) & (np.abs(x - z) > 0.5)
        idx = np.nonzero(m)[0]
        if idx.size:
            found.append(np.uint64(base) + idx.astype(np.uint64) * np.uint64(4))
    return np.concatenate(found) if found else np.zeros(0, np.uint64)


def find_by_motion(p, cand, stop):
    """표식이 안 맞을 때: 캐릭터가 달리는 동안 같은 경로로 크게 움직인 값 묶음을 고름 (2분)."""
    t_end = time.time() + 120; ts = time.time()
    a0 = p.reread(cand); t0 = time.time()
    st = {'cand': int(cand.size), 'rounds': 0, 'alive': int(np.isfinite(a0[:, 0]).sum()) if len(a0) else 0, 'moved_max': 0, 'group_max': 0, 'moved_rounds': 0}   # 12-06 (2.4.3 진단)
    while time.time() < t_end and not stop():
        time.sleep(1.5)
        a1 = p.reread(cand); dt = time.time() - t0
        d = np.hypot(a1[:, 0] - a0[:, 0], a1[:, 2] - a0[:, 2])
        mv = np.isfinite(d) & (d > 2.5 * dt) & (d < 15 * dt) & (np.abs(a1[:, 1] - a0[:, 1]) < 15)
        idx = np.nonzero(mv)[0]
        st['rounds'] += 1; st['moved_max'] = max(st['moved_max'], int(idx.size)); st['moved_rounds'] += idx.size > 0
        if idx.size >= 5:
            key = np.round(np.concatenate([a0[idx][:, [0, 2]], a1[idx][:, [0, 2]]], 1)).astype(np.int32)
            keys, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
            st['group_max'] = max(st['group_max'], int(cnt.max()))
            good = np.nonzero(cnt >= 5)[0]
            if good.size:
                dist = np.hypot(keys[good, 2] - keys[good, 0], keys[good, 3] - keys[good, 1])
                diag.log('motion', ok=True, sec=round(time.time() - ts, 1), **st)
                return list(cand[idx[inv.ravel() == good[np.argmax(dist)]]].tolist())
        if dt > 6:
            a0 = a1; t0 = time.time()
    # moved_max 0 = 달리는 동안 움직인 값이 하나도 없음(캐릭터가 안 움직였거나 좌표 후보를 못 모음) · group_max < 5 = 움직인 값은 있으나 같이 움직인 묶음이 작음
    diag.log('motion', ok=False, sec=round(time.time() - ts, 1), stopped=bool(stop()), **st, read=p.rs_take())
    return []


# ---------- 상태 ----------
class St:
    game = 'off'             # off · denied · on
    state = 'idle'           # idle · nogame · denied · search · motion · lock
    msg = '시작하는 중…'
    pos = None
    since = 0.0
    method = ''
    city = None
    city_addrs = []
    scenes = {}              # 장면 번호(문자) → 이름 (load_scenes · 사이트 지도 자료)
    scene_ids = set()        # 12-13 (2.4.8): 게임 장면 번호 전체(정수 · 이름이 비어도 포함) — scene_ok 기준 (load_scenes)
    gacha_count = 0
    gacha_status = ''
    debug = ''
    clients = 0
    server = 'off'           # off · on · error
    error = ''
    secblock = None          # 12-09 (2.4.6): 메모리 읽기가 막힌 동안 경고 카드 표시용 (막히지 않았으면 None · 12-13 2.4.8 부터 목록은 비워 둠 [])
    reacquire = threading.Event()
    reconnect = threading.Event()
    quit = False
    cfg = {'auto': True, 'motion': True}
    remote = 'off'           # 다른 기기 연결 (relay.py): off · wait · on · error
    viewers = 0
    remote_msg = ''
    remote_restart = False


def load_cfg():
    try:
        St.cfg.update(json.load(open(CFG_PATH, encoding='utf-8')))
    except Exception:
        pass


def save_cfg():
    try:
        json.dump(St.cfg, open(CFG_PATH, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    except Exception:
        pass


def setstate(s, msg=''):
    if (St.state, St.msg) != (s, msg) and s != 'lock':
        diag.once('state', 'state', s=s, msg=msg)                     # 12-06 (2.4.3 진단): 창에 보인 안내가 바뀔 때만 (연결됨은 locate 로 남음)
    St.state, St.msg = s, msg


# 장면 이름표 (2.3.1 · 11-30): 창의 장소 이름을 사이트 지도 자료의 cities(장면 번호 → 이름)로 — 게임 업데이트로 새 던전이 생겨도
#   사이트 자료만 바뀌면 트래커를 다시 받지 않아도 이름이 나옴(예: 6224 → 용의 종말을 쫓는 탑 (1)) · 받은 것은 exe 옆에 보관(인터넷이 끊겨도 씀)
#   gui.py 는 St.scenes 를 먼저 보고 없으면 기본 이름(SCENES) → '장면 <번호>'
SCENES_URL = 'https://azprguide.xyz/img/g/map/data.json'
SCENES_PATH = os.path.join(HERE, 'promilia-tracker-scenes.json')


def load_scenes():
    def use(d):
        names = {str(k): v for k, v in (d.get('cities') or {}).items() if v}
        for m in (d.get('maps') or []) + (d.get('exMaps') or []):   # 지도 이름이 장면 이름보다 정확함(같은 이름 구분 (1)(2) 포함)
            names[str(m['id'])] = m['name']
        if names:
            St.scenes = names
        # 12-13 (2.4.8): 장면 번호 전체(이름 유무와 상관없이 cities 의 모든 번호 + 지도 번호) → scene_ok 기준 · 숫자가 아닌 키는 건너뜀
        ids = {int(k) for k in list((d.get('cities') or {}).keys()) + [m.get('id') for m in (d.get('maps') or []) + (d.get('exMaps') or [])] + list(d.get('ids') or [])
               if str(k).isdigit()}                                      # ids = 이 PC 에 저장해 둔 번호 목록(아래 json.dump)
        if len(ids) >= 50:                                              # 자료가 잘린 경우(몇 개뿐)엔 쓰지 않고 넓은 범위로 둠
            St.scene_ids = ids
        return names
    try:
        use(json.load(open(SCENES_PATH, encoding='utf-8')))
    except Exception:
        pass
    for _ in range(3):
        try:
            import urllib.request
            import tls   # 12-02: 인증서 목록(Windows + certifi) — 공용 tls.py
            raw = tls.get(SCENES_URL, 20, 'PromiliaTracker')
            d = json.loads(raw)
            names = use(d)
            if names:
                json.dump({'cities': names, 'ids': sorted(St.scene_ids)}, open(SCENES_PATH, 'w', encoding='utf-8'), ensure_ascii=False)
            diag.log('scenes', ok=True, n=len(names)); return
        except Exception as e:
            diag.log('scenes', ok=False, err=f'{type(e).__name__}: {e}'); time.sleep(10)


def worker():
    while not St.quit:
        if not St.cfg.get('auto') and not St.reconnect.is_set():
            St.game = 'off'; setstate('idle', '게임 연결 버튼을 눌러 주세요'); time.sleep(0.5); continue
        St.reconnect.clear()
        pid = find_pid()
        if not pid:
            St.game = 'off'; St.pos = None; setstate('nogame', '게임이 켜져 있지 않아요'); diag.once('game', 'game', found=False); time.sleep(2); continue
        ms_begin(pid)                                                     # 2.4.7 익명 통계: 게임 한 번 = 보고 한 묶음
        try:
            p = Proc(pid)
        except PermissionError as e:
            St.game = 'denied'; St.error = f'게임 메모리를 읽을 수 없어요 (오류 {e}). 트래커를 관리자 권한으로 실행하세요.'
            diag.once('game', 'game', found=True, open=False, err=str(e), admin=is_admin())
            ms_report('게임 열기 거부 (관리자 권한 있음)' if is_admin() else '관리자 권한 없음')
            setstate('denied', '관리자 권한이 필요해요'); time.sleep(4); continue
        St.game = 'on'; St.error = ''; diag.once('game', 'game', found=True, open=True, admin=is_admin())
        p.rs_reset()
        if diag.S['on']:                                                  # 12-06 (2.4.3 진단): 게임 설치 위치 · 파일 크기 · 날짜 · 켠 뒤 지난 시간 · 메모리 영역 크기 (게임마다 한 번)
            diag.once('game_info', 'game_info', pid=pid, **game_info(p), mem=mem_map(p))
            if not _SEC.get('base'):                                      # 12-07 (2.4.5): 평소 보안 환경 한 번(막혔을 때와 비교용)
                _SEC['base'] = True; sec_env_log('sec_env', p)
        pwait = 0
        stop = lambda: St.quit or not p.alive() or St.reconnect.is_set()
        misses = 0
        noval = 0                                                         # 12-03 (2.3.6): 좌표 자리는 찾았는데 값이 한 번도 안 읽힌 채 끝난 횟수(연속)
        NOVAL_MSG = '게임 화면을 기다리는 중이에요 (던전 · 컷신 · 로딩 화면 — 좌표가 아직 없어요)'
        # 12-04 (2.3.8 · 사용자 제보 「지역을 넘어가거나 포탈을 타면(로딩 화면) 내 위치를 바로 못 가져옴」): 로딩 동안(장면 번호 0) 장면 번호 없이 좌표를 보내
        #   사이트가 좌표로 지도를 짐작해 엉뚱한 지도로 갔다 오거나, 다시 붙을 때 장면 자리를 못 써(번호 0) 메모리 전체를 다시 훑느라 13~15초 늦었음
        #   → 로딩 중(같은 장면 객체 · 번호 0)엔 좌표를 보내지 않고 기다렸다가, 새 장면 번호가 채워지는 즉시(0.25초마다 확인) 다시 보냄
        sc = {'loading': False, 'since': None}                           # 이 게임 프로세스 동안 유지(다시 붙어도 이어짐)
        LOAD_MSG = '장면을 옮기는 중이에요 (로딩 화면) — 새 장면에 들어가면 바로 이어서 보내요'
        while not stop():
            # 12-03 (2.3.6 · 사용자 제보 「연결됨 → 찾는 중 → 연결됨 무한 반복」): 실측 로그 — 게임이 좌표 값을 주지 않는 화면(장면 679 를 나온 뒤 10분)에서
            #   「자리 찾음(0.6초) → 연결됨 → 값 없음 0.64초 → 끊김 → 다시 찾기」가 1.3초마다 228번 반복(2.3.4 도 같음 · 다시 찾기가 빨라져 눈에 띔)
            #   → 값이 실제로 읽히기 전에는 「연결됨」으로 바꾸지 않고, 값이 없는 동안은 같은 안내로 기다리며 다시 찾는 간격을 늘림
            if St.reacquire.is_set():                                     # 사용자가 「다시 찾기」를 누름 → 기다림 횟수를 처음부터
                noval = 0
            St.pos = None; St.city = None; setstate('wait', NOVAL_MSG) if noval else setstate('search', '캐릭터 좌표를 찾는 중…'); St.reacquire.clear()
            t = time.time(); pl = find_player(p, stop); addrs = []; St.method = '실시간'; St.city_addrs = []
            # 12-06 (2.4.3 · 사용자 제보 「좌표를 못 찾음 → 표식 → 움직임까지 실패」): 예전 로그엔 실시간 단계가 왜 실패했는지 없었음 →
            #   한 번 찾을 때마다 단계별 결과(클래스 · 필드 · 객체 · 읽기 실패)를 남김 · 「게임에 들어가면 연결돼요」에서 멈춘 것도 처음과 20번마다
            if not stop():
                if not pl:
                    diag.log('player', ok=False, miss=misses + 1, sec=round(time.time() - t, 1), **DBG, read=p.rs_take(),
                             **({'mem': mem_map(p)} if misses in (0, 6) else {}))
                elif not pl.objs:
                    if pwait % 20 == 0:
                        diag.log('player', ok=True, objs=0, wait=pwait, sec=round(time.time() - t, 1), **DBG, read=p.rs_take())
                    pwait += 1
            if not pl and not stop() and read_blocked(p):                 # 12-09 (2.4.6): 읽기가 막혀 못 찾음 → 표식 · 움직임으로 넘어가지 않고 안내(풀리면 다시 찾음)
                ms_report('메모리 읽기 막힘 (오류 5)')
                blocked_wait(p, stop); misses = 0
                continue
            if pl and not pl.objs:                                      # 12-02: 클래스는 있는데 플레이어 객체가 아직 없음(접속 전 · 로그인 화면) → 잠깐 쉬고 다시
                misses = 0
                if not stop():
                    setstate('wait', '게임에 들어가면 연결돼요 (로딩 · 로비 화면)'); time.sleep(2)
                continue
            if pl:
                misses = 0; St.city_addrs = pl.cities
                waited = time.time()
                while not stop() and not St.reacquire.is_set():            # 로딩 · 로비: 캐릭터가 생길 때까지 객체만 가볍게 지켜봄
                    stt, addrs = pl.state(p)
                    if stt != 'wait' or time.time() - waited > 15:         # 15초(12-02: 30 → 15 · 다시 찾기가 빨라져서)가 지나도 그대로면 객체가 새로 만들어졌을 수 있어 다시 찾음
                        break
                    setstate('wait', '게임에 들어가면 연결돼요 (로딩 · 로비 화면)'); time.sleep(0.5)
                if not addrs:
                    if not stop():                                         # 12-06 (2.4.3 진단): 객체는 찾았는데 15초 동안 좌표가 안 맞음 — 처음과 20번마다
                        if pwait % 20 == 0:
                            diag.log('player_wait', n=len(pl.objs), wait=pwait, why=pl.why(p), fields=DBG.get('fields'))
                        pwait += 1
                    continue
            else:
                misses += 1
                if misses <= 6:                                           # 게임이 아직 덜 켜짐(클래스 정보가 아직 없음) — 예비 방식으로 넘어가지 않고 기다림
                    if not stop():
                        setstate('wait', '게임이 켜지는 중이에요 — 게임에 들어가면 연결돼요'); time.sleep(5)
                    continue
                setstate('search', '실시간 좌표를 찾지 못해 표식으로 찾는 중… (갱신이 1초쯤 느림)')
                addrs = find_sig(p, stop); St.method = '표식(느림)'
                if not addrs and St.cfg.get('motion') and not stop():
                    setstate('search', '표식을 찾지 못해 다른 방법으로 찾는 중… (약 30초)')
                    cand = scan_candidates(p, stop)
                    setstate('motion', '캐릭터를 몇 초 달려 주세요'); St.method = '움직임'
                    addrs = find_by_motion(p, cand, stop)
            if not addrs:
                if not stop():
                    diag.log('locate', ok=False, method=St.method, sec=round(time.time() - t, 1), player=bool(pl), debug=St.debug, read=p.rs_take())
                    ms_report('좌표 못 찾음 (표식 · 움직임까지)')
                    setstate('search', '좌표를 찾지 못했어요. 잠시 후 다시 찾아요'); time.sleep(3)
                continue
            A = np.array(addrs, np.uint64); bad = 0; chk = 0
            reused = False
            if pl and not St.city_addrs:                                  # 12-02 (2.3.5): 지난번 장면 자리가 아직 살아 있으면 바로 씀(뒤에서 한 번 더 확인)
                St.city_addrs = reuse_cities(p); reused = bool(St.city_addrs)
            elif pl:
                remember_cities(p, St.city_addrs, verified=True)          # 플레이어를 찾으면서 함께 찾은 자리(새로 훑은 것)
            diag.log('locate', ok=True, method=St.method, sec=round(time.time() - t, 1), addrs=len(addrs), cities=len(St.city_addrs), reused=reused, debug=St.debug)
            pwait = 0; p.rs_take()
            # 12-02 (2.3.5) 두 번째 좌표(캐릭터 몸 위치) · 12-06 (2.4.4): Unity Transform 월드 위치(body_pos)로 바꿈
            #   연결될 때 listenerPos 와 멀어도 씀(이미 멈춘 채로 연결될 수 있음 — 촬영 뒤 트래커를 다시 켠 경우 · 실측 12-06 23:43)
            bd = {'a': False, 'lp': None, 'lp_at': time.time(), 'on': False, 'off': None, 'b0': None}
            if pl:
                b0 = pl.body_pos(p); v0 = p.reread(A)
                bd['a'] = b0 is not None
                gap = float(np.hypot(*(np.array(b0)[[0, 2]] - np.nanmedian(v0, 0)[[0, 2]]))) if b0 is not None and len(v0) and np.isfinite(v0).all() else None
                diag.log('body', ok=bd['a'], gap=None if gap is None else round(gap, 1))
            lock_msg = f'캐릭터 좌표 연결됨 ({St.method} · {time.time() - t:.1f}초)'; locked = False; bad_at = None
            bad_max = min(2.0 * 2 ** noval, 30.0)                         # 값이 없을 때 이 자리를 지켜보는 시간: 처음 2초 · 연속으로 없으면 4 → 8 → 16 → 30초
            if noval:
                setstate('wait', NOVAL_MSG)
            # 12-02 (2.3.4): 장면 번호를 못 읽는 동안(찾지 못함 · 장면이 바뀌어 예전 객체가 사라짐) 좌표는 계속 보내면서 뒤에서 장면 자리만 다시 찾음
            #   처음 1.5초 기다린 뒤 · 못 찾으면 5 → 10 → 20 … 최대 60초 간격(메모리 전체를 자주 훑지 않게)
            # 12-04 (2.3.8): 지난번 자리를 다시 쓴 것의 확인 훑기는 그 자리를 한 번 확인한 뒤로는 하지 않음(같은 객체가 계속 쓰임 · 장면 이동마다 13초씩 메모리를 훑었음)
            cf = {'th': None, 'next': time.time() + 1.5, 'gap': 5.0, 'ok_at': time.time(), 'verify': reused and not _CITYMEM.get('verified')}
            lock_end = threading.Event()

            def city_job():
                res = find_cities(p, lambda: stop() or lock_end.is_set() or St.reacquire.is_set())
                if lock_end.is_set():
                    return                                                 # 연결이 끝나 그만둔 것(실패로 기록하지 않음)
                if res:
                    St.city_addrs = res; cf['gap'] = 5.0; remember_cities(p, res, verified=True)
                    diag.log('city_refind', ok=True, n=len(res))
                else:
                    cf['gap'] = min(cf['gap'] * 2, 60.0); diag.log('city_refind', ok=False, gap=cf['gap'])
                cf['next'] = time.time() + cf['gap']
            while not stop() and not St.reacquire.is_set():
                chk += 1
                # 12-04 (2.3.8): 전체 다시 찾기(13~15초 · 메모리를 훑음)는 지난번 자리를 쓸 수 없을 때만 — 로딩 중(번호 0)엔 하지 않음(로딩을 느리게 하지 않게)
                #   지난번 자리를 아는데 번호가 없으면 3초, 아예 모르면 1.5초 뒤 · 로딩이 25초 넘게 이어지면 객체가 바뀌었을 수 있어 찾음
                scan_after = 25.0 if sc['loading'] else 3.0 if _CITYMEM.get('pid') == p.pid else 1.5
                if St.city is not None and not cf['verify']:
                    cf['ok_at'] = time.time()
                elif pl and time.time() >= cf['next'] and (cf['verify'] or time.time() - cf['ok_at'] > scan_after) and not (cf['th'] and cf['th'].is_alive()):
                    cf['verify'] = False                                   # 지난번 자리를 다시 쓴 경우: 뒤에서 한 번 새로 찾아 맞는지 확인(다르면 새 자리로)
                    cf['next'] = float('inf'); cf['th'] = threading.Thread(target=city_job, daemon=True); cf['th'].start()
                if pl and chk % 15 == 0:                                   # 0.25초마다: 아직 캐릭터를 조종 중인지 (로비 · 로딩으로 가면 다시 기다림)
                    stt, now = pl.state(p)
                    if stt != 'ok':
                        diag.log('lost', why='캐릭터 조종 끝남(로비 · 로딩)' if stt == 'wait' else '객체가 사라짐', city=St.city)
                        break
                    A = np.array(now, np.uint64)
                if pl and chk % 15 == 1 and St.city is None:              # 12-04 (2.3.8): 장면 번호가 없는 동안 0.25초마다(연결 첫 순간 포함) 지난번 자리를 가볍게 봄
                    good, loading = city_probe(p)                          #   (예전엔 붙는 순간 한 번만 봐서, 그때 로딩 중(0)이면 전체 다시 찾기 13~15초를 기다렸음)
                    if good and sorted(good) != sorted(St.city_addrs):
                        St.city_addrs = good; diag.log('city_reuse', n=len(good))
                    if loading and not sc['loading']:
                        sc['since'] = time.time(); diag.log('scene_load', start=True, city=St.city)
                    sc['loading'] = loading
                v = p.reread(A)
                ok = np.all(np.isfinite(v), 1) & (v[:, 0] > XMIN) & (v[:, 0] < XMAX) & (v[:, 2] > XMIN) & (v[:, 2] < XMAX) & ((np.abs(v[:, 0]) > 0.01) | (np.abs(v[:, 2]) > 0.01))
                if ok.any():
                    med = np.median(v[ok], 0); nowt = time.time()
                    # 12-02 (2.3.5): listenerPos 가 멈췄는데(마지막 변화 뒤) 몸 위치만 움직여 5m 넘게 벌어지면 몸 위치를 보냄
                    #   (날아다니는 탈것에서 listenerPos 가 20초 넘게 멈춘 일 · 사이트 지도가 안 따라감) · 둘이 다시 가까워지면 listenerPos 로
                    # 12-06 (2.4.4 · 사용자 제보 「전망 지점 · 우미 찍기 등 게임 안 사진 촬영 뒤 모험맵 멈춤」): 촬영 뒤 listenerPos 가 촬영 자리에 멈춘 채
                    #   정상 값으로 읽혀 「연결됨」인데 지도가 안 움직였음(트래커를 다시 켜도 같은 값) · 2.3.5 대체 좌표는 경로가 끊겨 못 썼음 → 새 body_pos 로 같은 규칙 적용
                    use = med
                    b = pl.body_pos(p) if pl else None
                    bv = np.array(b, np.float32) if b is not None else None
                    if bv is not None and not bd['a']:
                        bd['a'] = True; diag.log('body', ok=True, late=True)
                    if bd['lp'] is None or np.any(np.abs(med - bd['lp']) > 0.01):
                        bd['lp'] = med.copy(); bd['lp_at'] = nowt
                        if bv is not None and np.hypot(*(bv - med)[[0, 2]]) < BODY_NEAR:
                            bd['off'] = bv - med                            # 몸 위치 − listenerPos (보통 1~2m · 멀면 지난 값 유지)
                        bd['b0'] = bv
                    if bv is not None and bd['b0'] is None:
                        bd['b0'] = bv                                       # 몸 위치가 나중에 읽히기 시작한 경우
                    if bv is not None:
                        # listenerPos 가 0.5초 넘게 그대로인데 몸 위치가 그때 자리에서 2m 넘게 움직였으면 → 몸 위치 − 그때 차이를 보냄(점이 튀지 않게)
                        #   차이를 모르면(멈춘 채로 연결됨) 몸 위치 그대로
                        moved = float(np.hypot(*(bv - bd['b0'])[[0, 2]]))
                        on = bd['on'] or (nowt - bd['lp_at'] > 0.5 and moved > 2.0)
                        if on != bd['on']:
                            bd['on'] = on; diag.log('body', on=on, moved=round(moved, 1), still=round(nowt - bd['lp_at'], 1), off=bd['off'] is not None)
                        if on:
                            use = bv - bd['off'] if bd['off'] is not None else bv
                    elif bd['on']:
                        bd['on'] = False; diag.log('body', on=False, why='몸 위치 없음')
                    if bd['on'] and nowt - bd['lp_at'] < 0.05:             # listenerPos 가 다시 움직이면 원래대로
                        bd['on'] = False; diag.log('body', on=False, why='listenerPos 다시 움직임')
                        use = med
                    St.pos = tuple(float(x) for x in use); St.since = nowt; bad = 0; bad_at = None
                    if not locked:                                         # 값이 실제로 읽힌 뒤에야 「연결됨」(아래에서 상태를 정함)
                        locked = True
                        ms_report()                                        # 2.4.7 익명 통계: 게임 한 번에 처음 연결된 때만 보냄
                        if noval:
                            diag.log('value', ok=True, after=noval)
                        noval = 0; bad_max = 2.0
                    if St.city_addrs:
                        raw = [struct.unpack('<i', b)[0] for b in (p.read(a, 4) for a in St.city_addrs) if len(b) == 4]
                        cs = [c for c in raw if scene_ok(c)]                # 2.4.8: 게임 장면 표에 있는 번호만 (scene_ok)
                        junk = sorted({c for c in raw if c and not scene_ok(c)})   # (이 반복문의 bad 는 값 없음 횟수라 다른 이름)
                        if junk:
                            diag.once('scene_bad', 'scene_bad', vals=junk[:4])   # 표에 없는 값이 읽힘(예전엔 그대로 보냈음) — 같은 값이면 한 번만
                        if cs:                                             # 가장 많이 나온 번호 · 같은 수면 지금 장면을 그대로(객체가 둘일 때 번갈아 바뀌지 않게)
                            top = max(cs.count(c) for c in set(cs))
                            St.city = St.city if St.city in cs and cs.count(St.city) == top else max(set(cs), key=cs.count)
                        else:
                            St.city = None
                        if not cs and 0 in raw and not sc['loading']:      # 12-04: 번호가 0 으로 비워지는 순간 바로 「로딩 중」(0.25초 확인을 기다리지 않음)
                            sc['loading'] = True; sc['since'] = nowt; diag.log('scene_load', start=True, city=None)
                        diag.once('city', 'city', city=St.city)
                    else:
                        St.city = None                                     # 장면 자리를 아직 못 찾음 → 위에서 뒤에서 다시 찾음
                    # 12-04 (2.3.8): 로딩 중(장면 번호 0)이면 좌표를 보내지 않고 「장면을 옮기는 중」— 사이트가 장면 번호 없는 좌표로 지도를 짐작하지 않게
                    #   새 장면 번호가 읽히는 즉시 「연결됨」으로 돌아감 · 25초 넘게 이어지면(드문 경우) 예전처럼 장면 번호 없이 보냄
                    if St.city is not None and sc['loading']:
                        sc['loading'] = False; diag.log('scene_load', city=St.city, sec=round(nowt - sc['since'], 1))
                    hold = St.city is None and sc['loading'] and nowt - sc['since'] < 25.0
                    want = ('wait', LOAD_MSG) if hold else ('lock', lock_msg)
                    if (St.state, St.msg) != want:
                        setstate(*want)
                else:
                    bad += 1; bad_at = bad_at or time.time()
                    if time.time() - bad_at > bad_max:                     # 값이 없음(처음 2초 · 12-03: 횟수 40번 = 0.64초였던 것을 시간으로) → 다시 찾기
                        if locked or noval == 0:
                            diag.log('lost', why='좌표 값이 2초 넘게 없음', city=St.city, raw=[None if not np.isfinite(x) else round(float(x), 2) for x in np.asarray(v, np.float64).ravel()[:3]])
                        noval = noval + 1 if not locked else 1
                        St.pos = None
                        break
                time.sleep(0.016)                                         # 약 60회/초
            lock_end.set()                                                # 뒤에서 장면을 찾던 것은 그만(다음 연결이 새로 찾음)
        p.close(); St.game = 'off'; St.pos = None


# ---------- 웹소켓 (표준 라이브러리만) ----------
GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


def frame(text):
    b = text.encode(); n = len(b)
    hdr = bytes([0x81, n]) if n < 126 else bytes([0x81, 126]) + struct.pack('>H', n) if n < 65536 else bytes([0x81, 127]) + struct.pack('>Q', n)
    return hdr + b


async def read_frame(r):
    h = await r.readexactly(2); op = h[0] & 0x0F; n = h[1] & 0x7F
    if n == 126:
        n = struct.unpack('>H', await r.readexactly(2))[0]
    elif n == 127:
        n = struct.unpack('>Q', await r.readexactly(8))[0]
    mask = await r.readexactly(4) if h[1] & 0x80 else b'\0\0\0\0'
    data = bytearray(await r.readexactly(n))
    for i in range(n):
        data[i] ^= mask[i % 4]
    return op, bytes(data)


def pos_msg():
    """지도에 보내는 위치 메시지 (이 PC 의 지도 연결 · 다른 기기 연결 공용)"""
    msg = {'t': 'pos', 'app': 'promilia-tracker', 'v': 1, 'state': St.state, 'msg': St.msg}
    # 12-13 (2.4.8): 막혔을 때 지도 안내 줄에 보안 프로그램 목록을 붙이지 않음(2.4.6 ~ 2.4.7 은 붙였음) — 안내 문구(SEC_MSG)만
    if GHM:
        msg['gacha'] = St.gacha_count
    if St.state == 'lock' and St.pos and time.time() - St.since < 2:
        msg.update(x=round(St.pos[0], 2), y=round(St.pos[1], 2), z=round(St.pos[2], 2))
        if St.city:
            msg['scene'] = St.city                              # 지금 장면(지역) 번호
    return json.dumps(msg, ensure_ascii=False)


async def client(r, w):
    counted = False
    try:
        req = (await r.readuntil(b'\r\n\r\n')).decode('latin-1')
        hdr = {k.strip().lower(): v.strip() for k, v in (l.split(':', 1) for l in req.split('\r\n')[1:] if ':' in l)}
        if hdr.get('origin') not in ORIGINS or 'sec-websocket-key' not in hdr:
            diag.log('ws', ok=False, origin=hdr.get('origin', '')[:80], reason='허용 안 된 사이트' if hdr.get('origin') not in ORIGINS else '웹소켓 아님')
            w.write(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n'); await w.drain(); w.close(); return
        acc = base64.b64encode(hashlib.sha1((hdr['sec-websocket-key'] + GUID).encode()).digest()).decode()
        w.write(f'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n'.encode())
        await w.drain(); St.clients += 1; counted = True; diag.log('ws', ok=True, origin=hdr.get('origin'), clients=St.clients)

        async def rx():
            while True:
                op, data = await read_frame(r)
                if op == 8:
                    return
                if op == 1:
                    try:
                        if json.loads(data).get('t') == 'reacquire':
                            St.reacquire.set()
                    except Exception:
                        pass
                    rep = GHM.on_message(data) if GHM else None          # 관측 기록 요청 (gacha_history.py)
                    if rep:
                        w.write(frame(rep)); await w.drain()
        task = asyncio.create_task(rx()); last = None
        while not task.done() and not St.quit:
            s = pos_msg()
            if s != last:
                w.write(frame(s)); await w.drain(); last = s
            await asyncio.sleep(0.033)                                     # 약 30회/초로 보냄
    except (asyncio.IncompleteReadError, ConnectionError, OSError):
        pass
    finally:
        if counted:
            St.clients -= 1
        try:
            w.close()
        except Exception:
            pass


def server_thread():
    async def run():
        try:
            srv = await asyncio.start_server(client, '127.0.0.1', PORT)
        except OSError as e:
            St.server = 'error'; St.error = f'웹소켓 포트 {PORT} 를 열 수 없어요 (이미 트래커가 켜져 있는지 확인): {e}'; diag.log('server', ok=False, port=PORT, err=str(e)); return
        St.server = 'on'
        async with srv:
            while not St.quit:
                await asyncio.sleep(0.3)
    asyncio.run(run())


GHM = None


def single_instance():
    """트래커는 하나만 (11-26): 이미 켜져 있으면 안내하고 끝냄 — 둘이 켜지면 뒤에 켠 쪽이 웹소켓 포트를 못 열어 '서버 오류'가 남"""
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateMutexW.restype = W.HANDLE; k.CreateMutexW.argtypes = [ctypes.c_void_p, W.BOOL, W.LPCWSTR]
    h = k.CreateMutexW(None, False, 'Local\\PromiliaMapsTracker')
    err = ctypes.get_last_error()
    if (h and err == 183) or (not h and err == 5):                 # 이미 있음 · (권한이 다른 쪽이 만든 것) 접근 거부
        ctypes.windll.user32.MessageBoxW(None, '프로밀리아 모험맵 트래커가 이미 켜져 있어요.\n작업 표시줄에서 열려 있는 트래커를 사용해 주세요.', APP, 0x40)
        return None
    return h                                                        # 끝날 때까지 쥐고 있음


def main():
    global GHM
    import updater
    UPDATED = updater.after_update()                                   # 2.4.2: 트래커 안에서 업데이트하고 다시 켜졌으면 옛 트래커가 끝나길 기다리고 옛 exe 를 지움 (중복 실행 검사 전에)
    if '--nogui' not in sys.argv:
        St.mutex = single_instance()
        if not St.mutex:
            return
    load_cfg()
    diag.init(St.cfg, HERE, VER, 'mem')                              # 진단 로그 (동의했을 때만 · exe 옆 promilia-tracker-diag.log)
    try:                                                             # 관측 기록 모으기 (부가 기능)
        import gacha_history as GHM
        GHM.start(sys.modules[__name__], St)
    except Exception as e:
        GHM = None; St.debug = f'관측 기록 기능을 켜지 못했어요: {e}'
    threading.Thread(target=server_thread, daemon=True).start()
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=load_scenes, daemon=True).start()         # 2.3.1: 장면 이름표 (사이트 지도 자료)
    threading.Thread(target=ms_watch, daemon=True).start()            # 2.4.7: 10분 넘게 연결 안 됨 → 익명 통계 실패 1번
    import relay                                                  # 다른 기기 연결 (2.3.0 · 공용 relay.py · 켜 두었을 때만 사이트 서버에 붙음)
    relay.start(St, pos_msg, VER, diag.log)
    if '--nogui' in sys.argv:
        try:
            while True:
                time.sleep(1); print(St.state, St.msg, St.pos, flush=True)
        except KeyboardInterrupt:
            St.quit = True
    else:
        import gui, updater
        upd = updater.Updater(St, St.cfg.get('repo') or REPO, VER, APP, prefix=TAG_PREFIX, auto=lambda: St.cfg.get('autoupdate', True), asset='PromiliaTracker_memory.exe')
        upd.start_auto()                                             # 켤 때 + 켜 둔 동안 6시간마다 조용히 확인 (실패해도 알리지 않음 · 설정에서 끌 수 있음)

        ico = os.path.join(getattr(sys, '_MEIPASS', HERE), 'assets', 'tracker.ico')
        gui.App(St, save_cfg, {'app': APP, 'ver': VER, 'port': PORT, 'map': MAP_URL, 'ico': ico, 'admin': is_admin, 'diag': diag,
                               'admin_msg': '관리자 권한으로 실행되지 않았어요. 게임 메모리를 읽으려면 관리자 권한이 필요해요.',
                               'upd': upd, 'repo_url': upd.repo_page(), 'remote': {'new_code': relay.new_code},
                               'toggles': [('auto', '게임 자동 연결 (켜져 있으면 알아서 연결)'), ('motion', '못 찾으면 움직임으로 찾기 (캐릭터를 달려야 함)'), ('stats', '연결 성공 · 실패 익명으로 보내기')],
                               'gacha_hint': '게임에서 관측 기록 화면을 열면 모여요',
                               'gacha_clear': GHM.clear if GHM else None, 'updated': UPDATED,
                               'game_alive': lambda: St.game != 'off',     # 2.4.1 게임을 끄면 트래커도 종료 (게임 프로그램이 없으면 worker 가 off)
                               'img_url': IMG_URL,                          # 2.4.8 메모리 읽기가 막혔을 때 경고 카드의 「이미지 트래커 받기」
                               'info': f'웹소켓 ws://127.0.0.1:{PORT} · 연결 허용: azprguide.xyz · azur-promilia.pages.dev\n게임 메모리는 읽기만 해요 (쓰기 · 주입 · 보안 우회 없음)\n다른 기기 연결: 켜 둔 동안만 위치를 사이트 서버(azprguide.xyz)를 거쳐 코드로 연결한 기기에 전달해요 (저장하지 않음)\n익명 통계: 게임마다 연결 성공 · 실패 이유 · 버전 · 실행 중인 보안 프로그램 이름 · Windows 빌드 번호만 azprguide.xyz 로 보내요 (좌표 · 계정 · PC 이름 · 고유 번호 없음 · 위 설정에서 끌 수 있음)'}).run()


if __name__ == '__main__':
    main()
