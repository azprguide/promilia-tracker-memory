"""프로밀리아 맵스 트래커 (2026-11-26) — 포터블 GUI

게임(AzurPromilia.exe) 메모리를 '읽기만' 해서 캐릭터 좌표를 찾고, 내 PC 안의 웹소켓(ws://127.0.0.1:46822)으로
프로밀리아 가이드 지도(azur-promilia.pages.dev/map)에 보냄. 게임에 쓰기 · 코드 주입 · 보안 우회는 하지 않음.
관리자 권한이 필요함(게임이 관리자 권한으로 실행되어, 일반 권한으로는 읽기 권한이 거부됨 — exe 는 실행할 때 관리자 권한을 요청).

좌표 찾기
  0) 실시간(기본): IL2CPP 객체 PlayerEntityManageSystem.m_listenerPos + 지역 번호 WorldSceneLayerManager.m_CurrentCityId
     (클래스 이름 → 클래스 정보 → 필드 이름으로 오프셋 → 객체 · 아래 find_player)
  1) 표식으로 바로(0 이 실패할 때 · 1초쯤 느림): 캐릭터 주변 불러오기 범위를 관리하는 게임 구조체 — 위치(x, y, z) +0x1E0 · 반경 125.0 +0x1EC ·
     125² = 15625.0 +0x228 · (6144, 2048) +0x258 — 세 값이 함께 맞는 곳을 개인 메모리에서 찾음 (보통 몇 초 · 전체를 훑어도 10초 안팎)
  2) 표식이 안 맞으면(게임 패치로 구조가 바뀐 경우): 후보를 모은 뒤 캐릭터가 달리면 같은 경로로 크게 움직인 값 묶음을 고름
  붙은 뒤에는 초당 20번 읽어 보냄 · 값이 사라지면(장면 이동 등) 다시 찾음
설정은 exe 옆 promilia-tracker.json 에 저장(포터블)
"""
import asyncio, base64, hashlib, json, os, struct, sys, time, threading, webbrowser, subprocess
import ctypes, ctypes.wintypes as W
import numpy as np

APP = '프로밀리아 맵스 트래커'
VER = '1.1.0'
# 자동 업데이트를 확인할 GitHub 저장소 '계정/저장소' (updater.py · 새 버전은 이 저장소의 Releases 에 올림)
# promilia-tracker.json 의 "repo" 로 바꿀 수 있음 · 비어 있으면 업데이트 확인을 하지 않음
REPO = 'azprguide/promilia-tracker'
PORT = 46822
MAP_URL = 'https://azur-promilia.pages.dev/map'
ORIGINS = ('https://azur-promilia.pages.dev', 'http://localhost:8791', 'http://127.0.0.1:8791')   # 이 사이트에서만 연결 허용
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


def find_pid(name='AzurPromilia.exe'):
    out = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {name}', '/FO', 'CSV', '/NH'], capture_output=True, text=True,
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout.strip()
    return int(out.split('","')[1]) if name in out else None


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

    def alive(self):
        c = W.DWORD(); return bool(k32.GetExitCodeProcess(self.h, ctypes.byref(c))) and c.value == 259

    def close(self):
        if self.h:
            k32.CloseHandle(self.h); self.h = None

    def read(self, addr, n):
        buf = ctypes.create_string_buffer(n); got = ctypes.c_size_t()
        ok = k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, n, ctypes.byref(got))
        return buf.raw[:got.value] if ok or got.value else b''

    def f3(self, a):
        b = self.read(a, 12); return struct.unpack('<3f', b) if len(b) == 12 else None

    def regions(self):
        a = 0; m = MBI()
        while a < 0x7FFFFFFFFFFF:
            if not k32.VirtualQueryEx(self.h, ctypes.c_void_p(a), ctypes.byref(m), ctypes.sizeof(m)):
                break
            if m.State == 0x1000 and (m.Protect & 0xFF) in (0x04, 0x40) and not (m.Protect & 0x100) and m.Type == 0x20000:
                yield m.BaseAddress, m.RegionSize
            a = m.BaseAddress + m.RegionSize

    def chunks(self, overlap=0):
        for base, size in self.regions():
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
        buf = np.zeros(pages.size * PG, np.uint8); good = np.zeros(pages.size, bool)
        for i, pgn in enumerate(pages.tolist()):
            b = self.read(pgn << 12, PG)
            if len(b) >= 0x1000:
                buf[i * PG:i * PG + len(b)] = np.frombuffer(b, np.uint8); good[i] = True
        off = inv.astype(np.int64) * PG + (addrs & np.uint64(0xFFF)).astype(np.int64)
        out = buf[off[:, None] + np.arange(12)].view(np.float32).reshape(-1, 3).copy()
        out[~good[inv]] = np.nan
        return out


def plausible(v):
    return v is not None and all(np.isfinite(v)) and XMIN < v[0] < XMAX and XMIN < v[2] < XMAX and YMIN < v[1] < YMAX and (abs(v[0]) > 0.01 or abs(v[2]) > 0.01)


def find_sig(p, stop):
    """표식 구조체를 찾음 → 위치 주소 목록(같은 값을 가진 사본 포함). 처음 찾은 묶음 근처까지만 보고 끝냄."""
    hits = []; first_at = None
    for base, b in p.chunks(overlap=SIG_SPAN):
        if stop():
            return []
        q = np.frombuffer(b[:len(b) // 8 * 8], np.uint64)
        for i in np.nonzero(q == np.uint64(SIG_Q15625))[0]:
            o = int(i) * 8 - SIG_OFF15625
            if o < 0 or o + SIG_SPAN > len(b):
                continue
            if struct.unpack_from('<f', b, o + SIG_OFFR)[0] != SIG_R125 or struct.unpack_from('<Q', b, o + SIG_OFF6144)[0] != SIG_Q6144:
                continue
            v = struct.unpack_from('<3f', b, o + POS_OFF)
            if plausible(v):
                hits.append(base + o + POS_OFF)
                first_at = first_at or time.time()
        if hits and time.time() - first_at > 0.5:
            break
    return sorted(set(hits))


# ---------- IL2CPP 객체 찾기 (클래스 이름 → 클래스 정보 → 필드 위치 → 객체) ----------
# 실시간 좌표: PlayerEntityManageSystem.m_listenerPos (Vector3) — 게임이 매 프레임 플레이어 위치로 갱신
# 지금 장면(지역): WorldSceneLayerManager.m_CurrentCityId (int) — 지도 자료의 장면 번호(100 새싹 골짜기 · 101 플리스 성방 · 200 샤루루 마을 · 701 하우징)와 같은 번호
PLAYER = (b'Lens.Gameplay.Modules.BigWorld', b'PlayerEntityManageSystem', b'm_listenerPos', 0x50)
CITY = (b'Lens.Gameplay.Modules.WorldSceneLayer', b'WorldSceneLayerManager', b'm_CurrentCityId', None)
FIELDINFO = 0x20                     # FieldInfo { char* name; Il2CppType* type; Il2CppClass* parent; int32 offset; uint32 token }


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


def find_classes(p, specs, stop):
    """specs = [(네임스페이스, 클래스 이름), …] → {(ns, name): [Il2CppClass 주소]} — +0x10 name · +0x18 namespace"""
    strs = find_strs(p, [w for sp in specs for w in sp], stop, cap=20000)   # 흔한 이름(MyPlayerData 등)은 사본이 수백 개라 넉넉히
    want = {}
    for ns, nm in specs:
        for a in strs[nm]:
            want.setdefault(a, []).append((ns, nm))
    if not want:
        return {}
    arr = np.array(sorted(want), np.uint64); out = {}
    for base, b in p.chunks(overlap=16):
        if stop():
            break
        q = np.frombuffer(b[:len(b) // 8 * 8], np.uint64)
        for i in np.nonzero(np.isin(q, arr))[0]:
            if i + 1 >= q.size:
                continue
            nsp = int(q[i + 1])
            for ns, nm in want[int(q[i])]:
                if 0x10000 < nsp < 0x7FFFFFFFFFFF and cstr(p, nsp, len(ns) + 1) == ns:
                    out.setdefault((ns, nm), []).append(base + int(i) * 8 - 0x10)
        if all(sp in out for sp in specs):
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


def find_instances(p, karr, offs, check, stop, need=()):
    """머리(klass)가 karr 중 하나인 객체를 찾음 → [(객체 주소, klass)]. check 로 값 확인.
    need = 꼭 찾아야 하는 klass 묶음들 — 묶음마다 하나 이상 찾은 뒤 조금 더 보고 멈춤 (없으면 끝까지)"""
    hits = []; done_at = None; span = max(offs) + 16
    karr = np.array(sorted(set(karr)), np.uint64)
    for base, b in p.chunks(overlap=span):
        if stop():
            break
        q = np.frombuffer(b[:len(b) // 8 * 8], np.uint64)
        for i in np.nonzero(np.isin(q, karr))[0]:
            o = int(i) * 8
            if o + span <= len(b) and check(b, o, int(q[i])):
                hits.append((base + o, int(q[i])))
        if need and not done_at and all(any(k in grp for _, k in hits) for grp in need):
            done_at = time.time()
        if done_at and time.time() - done_at > 0.3:
            break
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


def find_player(p, stop):
    """→ Player 또는 None(클래스를 못 찾음 — 게임이 아직 덜 켜졌거나 구조가 바뀜)"""
    cls = find_classes(p, [PLAYER[:2], CITY[:2]], stop)
    pk, ck = cls.get(PLAYER[:2], []), cls.get(CITY[:2], [])
    if not pk:
        return None
    fo = lambda ks, f: next((o for o in (field_offset(p, k, f) for k in ks) if o is not None), None)
    poff = fo(pk, PLAYER[2]) or PLAYER[3]
    goff = fo(pk, b'm_controllingGameObject')                         # 조종 중인 캐릭터(GameObject) — 로딩 · 로비에서는 비어 있음
    noff = fo(pk, b'<className>k__BackingField')                      # 객체 확인용(문자열 포인터)
    coff = fo(ck, CITY[2]) if ck else None
    eoffs = [o for o in (fo(ck, b'm_CurrentEntries'), fo(ck, b'm_PreloadEntries')) if o is not None] if ck else []
    St.debug = f'좌표 필드 +{poff:#x} · 캐릭터 필드 ' + (f'+{goff:#x}' if goff is not None else '없음') + ' · 장면 필드 ' + (f'+{coff:#x}' if coff else '없음')
    pset, cset = set(pk), set(ck)
    isptr = lambda v: 0x10000 < v < 0x7FFFFFFFFFFF

    def check(b, o, k):
        mon = struct.unpack_from('<Q', b, o + 8)[0]
        if mon and not isptr(mon):
            return False                                              # IL2CPP 객체 머리: +8 monitor = 0 또는 포인터
        if k in pset:                                                 # 플레이어 객체: 값은 아직 없어도 됨(로딩 중) — 객체 모양만 확인
            return noff is None or isptr(struct.unpack_from('<Q', b, o + noff)[0])
        if coff is None:
            return False
        city = struct.unpack_from('<i', b, o + coff)[0]
        return 100 <= city < 100000 and all(isptr(struct.unpack_from('<Q', b, o + e)[0]) for e in eoffs)
    offs = [poff] + ([goff] if goff is not None else []) + ([noff] if noff is not None else []) + ([coff] + eoffs if coff else [])
    hits = find_instances(p, pk + ck, offs, check, stop, need=[pset] + ([cset] if coff else []))
    objs = sorted({a for a, k in hits if k in pset})
    if not objs:
        return None
    cities = sorted({a + coff for a, k in hits if k in cset}) if coff else []
    return Player(objs, poff, goff, pset, cities)


def scan_candidates(p, stop):
    found = []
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
    t_end = time.time() + 120
    a0 = p.reread(cand); t0 = time.time()
    while time.time() < t_end and not stop():
        time.sleep(1.5)
        a1 = p.reread(cand); dt = time.time() - t0
        d = np.hypot(a1[:, 0] - a0[:, 0], a1[:, 2] - a0[:, 2])
        mv = np.isfinite(d) & (d > 2.5 * dt) & (d < 15 * dt) & (np.abs(a1[:, 1] - a0[:, 1]) < 15)
        idx = np.nonzero(mv)[0]
        if idx.size >= 5:
            key = np.round(np.concatenate([a0[idx][:, [0, 2]], a1[idx][:, [0, 2]]], 1)).astype(np.int32)
            keys, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
            good = np.nonzero(cnt >= 5)[0]
            if good.size:
                dist = np.hypot(keys[good, 2] - keys[good, 0], keys[good, 3] - keys[good, 1])
                return list(cand[idx[inv.ravel() == good[np.argmax(dist)]]].tolist())
        if dt > 6:
            a0 = a1; t0 = time.time()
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
    gacha_count = 0
    gacha_status = ''
    debug = ''
    clients = 0
    server = 'off'           # off · on · error
    error = ''
    reacquire = threading.Event()
    reconnect = threading.Event()
    quit = False
    cfg = {'auto': True, 'motion': True}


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
    St.state, St.msg = s, msg


def worker():
    while not St.quit:
        if not St.cfg.get('auto') and not St.reconnect.is_set():
            St.game = 'off'; setstate('idle', '게임 연결 버튼을 눌러 주세요'); time.sleep(0.5); continue
        St.reconnect.clear()
        pid = find_pid()
        if not pid:
            St.game = 'off'; St.pos = None; setstate('nogame', '게임이 켜져 있지 않아요'); time.sleep(2); continue
        try:
            p = Proc(pid)
        except PermissionError as e:
            St.game = 'denied'; St.error = f'게임 메모리를 읽을 수 없어요 (오류 {e}). 트래커를 관리자 권한으로 실행하세요.'
            setstate('denied', '관리자 권한이 필요해요'); time.sleep(4); continue
        St.game = 'on'; St.error = ''
        stop = lambda: St.quit or not p.alive() or St.reconnect.is_set()
        misses = 0
        while not stop():
            St.pos = None; St.city = None; setstate('search', '캐릭터 좌표를 찾는 중…'); St.reacquire.clear()
            t = time.time(); pl = find_player(p, stop); addrs = []; St.method = '실시간'; St.city_addrs = []
            if pl:
                misses = 0; St.city_addrs = pl.cities
                waited = time.time()
                while not stop() and not St.reacquire.is_set():            # 로딩 · 로비: 캐릭터가 생길 때까지 객체만 가볍게 지켜봄
                    stt, addrs = pl.state(p)
                    if stt != 'wait' or time.time() - waited > 30:         # 30초가 지나도 그대로면 객체가 새로 만들어졌을 수 있어 다시 찾음
                        break
                    setstate('wait', '게임에 들어가면 연결돼요 (로딩 · 로비 화면)'); time.sleep(0.5)
                if not addrs:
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
                    setstate('search', '좌표를 찾지 못했어요. 잠시 후 다시 찾아요'); time.sleep(3)
                continue
            A = np.array(addrs, np.uint64); bad = 0; chk = 0
            setstate('lock', f'캐릭터 좌표 연결됨 ({St.method} · {time.time() - t:.1f}초)')
            while not stop() and not St.reacquire.is_set():
                chk += 1
                if pl and chk % 15 == 0:                                   # 0.25초마다: 아직 캐릭터를 조종 중인지 (로비 · 로딩으로 가면 다시 기다림)
                    stt, now = pl.state(p)
                    if stt != 'ok':
                        break
                    A = np.array(now, np.uint64)
                v = p.reread(A)
                ok = np.all(np.isfinite(v), 1) & (v[:, 0] > XMIN) & (v[:, 0] < XMAX) & (v[:, 2] > XMIN) & (v[:, 2] < XMAX) & ((np.abs(v[:, 0]) > 0.01) | (np.abs(v[:, 2]) > 0.01))
                if ok.any():
                    med = np.median(v[ok], 0); St.pos = tuple(float(x) for x in med); St.since = time.time(); bad = 0
                    if St.city_addrs:
                        cs = [struct.unpack('<i', b)[0] for b in (p.read(a, 4) for a in St.city_addrs) if len(b) == 4]
                        cs = [c for c in cs if 100 <= c < 100000]
                        St.city = max(set(cs), key=cs.count) if cs else None
                else:
                    bad += 1
                    if bad > 40:                                           # 2초 넘게 값이 없음 → 다시 찾기
                        break
                time.sleep(0.016)                                         # 약 60회/초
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


async def client(r, w):
    counted = False
    try:
        req = (await r.readuntil(b'\r\n\r\n')).decode('latin-1')
        hdr = {k.strip().lower(): v.strip() for k, v in (l.split(':', 1) for l in req.split('\r\n')[1:] if ':' in l)}
        if hdr.get('origin') not in ORIGINS or 'sec-websocket-key' not in hdr:
            w.write(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n'); await w.drain(); w.close(); return
        acc = base64.b64encode(hashlib.sha1((hdr['sec-websocket-key'] + GUID).encode()).digest()).decode()
        w.write(f'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n'.encode())
        await w.drain(); St.clients += 1; counted = True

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
            msg = {'t': 'pos', 'app': 'promilia-tracker', 'v': 1, 'state': St.state, 'msg': St.msg}
            if GHM:
                msg['gacha'] = St.gacha_count
            if St.state == 'lock' and St.pos and time.time() - St.since < 2:
                msg.update(x=round(St.pos[0], 2), y=round(St.pos[1], 2), z=round(St.pos[2], 2))
                if St.city:
                    msg['scene'] = St.city                              # 지금 장면(지역) 번호
            s = json.dumps(msg, ensure_ascii=False)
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
        # 업데이트 직후(--updated)에는 예전 트래커가 포트를 놓을 때까지 잠깐 다시 시도
        tries = 20 if '--updated' in sys.argv else 1
        for i in range(tries):
            try:
                srv = await asyncio.start_server(client, '127.0.0.1', PORT); break
            except OSError as e:
                if i < tries - 1:
                    await asyncio.sleep(0.5); continue
                St.server = 'error'; St.error = f'웹소켓 포트 {PORT} 를 열 수 없어요 (이미 트래커가 켜져 있는지 확인): {e}'; return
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
    k.CloseHandle.argtypes = [W.HANDLE]
    for i in range(30 if '--updated' in sys.argv else 1):          # 업데이트 직후: 예전 트래커가 닫힐 때까지 최대 15초 기다림
        h = k.CreateMutexW(None, False, 'Local\\PromiliaMapsTracker')
        err = ctypes.get_last_error()
        if not ((h and err == 183) or (not h and err == 5)):
            break
        if h:
            k.CloseHandle(h)
        time.sleep(0.5)
    if (h and err == 183) or (not h and err == 5):                 # 이미 있음 · (권한이 다른 쪽이 만든 것) 접근 거부
        ctypes.windll.user32.MessageBoxW(None, '프로밀리아 맵스 트래커가 이미 켜져 있어요.\n작업 표시줄에서 열려 있는 트래커를 사용해 주세요.', APP, 0x40)
        return None
    return h                                                        # 끝날 때까지 쥐고 있음


def main():
    global GHM
    if '--nogui' not in sys.argv:
        St.mutex = single_instance()
        if not St.mutex:
            return
    load_cfg()
    try:                                                             # 관측 기록 모으기 (부가 기능)
        import gacha_history as GHM
        GHM.start(sys.modules[__name__], St)
    except Exception as e:
        GHM = None; St.debug = f'관측 기록 기능을 켜지 못했어요: {e}'
    threading.Thread(target=server_thread, daemon=True).start()
    threading.Thread(target=worker, daemon=True).start()
    if '--nogui' in sys.argv:
        try:
            while True:
                time.sleep(1); print(St.state, St.msg, St.pos, flush=True)
        except KeyboardInterrupt:
            St.quit = True
    else:
        import gui, updater
        upd = updater.Updater(St, St.cfg.get('repo') or REPO, VER, APP)
        upd.cleanup()
        if St.cfg.get('autoupdate', True):
            upd.check(quiet=True)                                    # 켤 때 한 번 조용히 확인 (실패해도 알리지 않음)

        def release_mutex():
            if getattr(St, 'mutex', None):
                ctypes.WinDLL('kernel32').CloseHandle(W.HANDLE(St.mutex)); St.mutex = None

        def restart(exe):                                            # 새 exe 로 바꿔 끼운 뒤: 웹소켓 · 읽기를 멈추고 새 트래커 실행 → 이 창 닫기
            St.quit = True; time.sleep(0.6)
            try:
                updater.relaunch(exe, release_mutex)
            except Exception:                                        # 새 트래커를 못 띄웠으면 안내 (파일은 이미 새 버전)
                ctypes.windll.user32.MessageBoxW(None, '새 버전으로 바꿨어요. 트래커를 다시 실행해 주세요.', APP, 0x40)
            St.restart = True
        ico = os.path.join(getattr(sys, '_MEIPASS', HERE), 'assets', 'tracker.ico')
        gui.App(St, save_cfg, {'app': APP, 'ver': VER, 'port': PORT, 'map': MAP_URL, 'ico': ico, 'admin': is_admin,
                               'upd': upd, 'restart': restart, 'frozen': updater.FROZEN}).run()


if __name__ == '__main__':
    main()
