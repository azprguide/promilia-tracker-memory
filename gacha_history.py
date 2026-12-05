"""관측 기록 모으기 (2026-11-26) — 트래커 부가 기능

게임이 '관측 기록' 화면을 열 때 서버에서 받아 온 기록을, 게임 메모리에서 읽기만 해서 모음 (통신을 가로채거나 서버에 요청하지 않음).
  GachaManager(Azur.Gameplay.PlayerModule).listHistory : List<GachaManager.GachaHistory>
  GachaHistory 한 줄 = itemId · itemType · itemNum · recordId · poolId(배너 번호) · gachaTime
기록은 페이지 단위로 오므로 게임에서 기록 페이지를 넘길 때마다 새 줄이 쌓이고, 겹치는 줄은 한 번만 저장함.
모은 기록은 exe 옆 promilia-gacha-history.json 에만 저장(이 PC 안) · 사이트 관측 기록 페이지가 웹소켓으로 요청하면 보냄.
필드 위치는 게임의 클래스 정보에서 필드 이름으로 읽음(게임 패치로 순서가 바뀌어도 따라감).
"""
import json, os, struct, threading, time

NS, CLS = b'Azur.Gameplay.PlayerModule', b'GachaManager'
F_LIST, F_TYPE = b'listHistory', b'currentGachaType'
ITEM_CLASS = b'GachaHistory'
# 내 계정 UID (11-26): 게임 화면의 UID = 서버 구역 번호 << 32 | 플레이어 번호 — MyPlayerData(부모 AzurPlayerData)의 두 필드
PNS, PCLS, PBASE = b'Azur.Gameplay.PlayerModule', b'MyPlayerData', b'AzurPlayerData'
F_PID, F_ZONE = b'<playerId>k__BackingField', b'<globalZoneId>k__BackingField'
ITEM_FIELDS = (b'itemId', b'itemType', b'itemNum', b'recordId', b'poolId', b'gachaTime')
LIST_ITEMS, LIST_SIZE, ARR_DATA, ARR_LEN = 0x10, 0x18, 0x20, 0x18     # IL2CPP List<T>: _items · _size / T[]: max_length · 원소 시작


class GH:
    T = None; St = None
    _status = ''
    path = ''
    records = {}            # 키 'recordId:순번' → {r, i, t, n, p, at}
    count = 0
    last_new = 0
    status = '게임에서 관측 기록 화면을 열면 모여요'
    uid = 0                  # 지금 게임에 접속한 계정 UID (기록마다 u 로 붙임)
    lock = threading.Lock()


def collapse(rows):
    """같은 기록 번호 안에서 같은 묶음이 되풀이되면(게임이 기록 화면을 다시 열 때 목록에 같은 기록을 또 붙임) 한 번만 남김.
    rows: 한 기록 번호의 줄들(순서대로) → 되풀이를 뺀 줄들"""
    sig = [(x['i'], x['t'], x['n'], x['p'], x['at']) for x in rows]; n = len(sig)
    for k in range(1, n):
        if n % k == 0 and all(sig[j] == sig[j % k] for j in range(n)):
            return rows[:k]
    return rows


def put_group(r, rows):
    """한 기록 번호의 줄들을 통째로 바꿔 넣음(순번 0부터) → 새로 생긴 줄 수"""
    rows = collapse(rows); new = 0
    old = [k for k in GH.records if k.split(':')[0] == str(r)]
    keep = set()
    for s, x in enumerate(rows):
        key = f'{r}:{s}'; keep.add(key)
        if key not in GH.records:
            new += 1
        GH.records[key] = dict(x, r=r, s=s)
    for k in old:
        if k not in keep:
            del GH.records[k]
    return new


def load():
    try:
        d = json.load(open(GH.path, encoding='utf-8'))
        GH.records = {}
        groups = {}
        for x in sorted(d.get('records', []), key=lambda x: (x['r'], x['s'])):
            groups.setdefault(x['r'], []).append(x)
        for r, rows in groups.items():                                  # 예전 판이 저장한 중복도 여기서 정리
            put_group(r, rows)
        if len(GH.records) != len(d.get('records', [])):
            save()                                                      # 정리된 내용을 바로 파일에
    except Exception:
        GH.records = {}
    GH.count = len(GH.records)


def save():
    try:
        rows = sorted(GH.records.values(), key=lambda x: (x['at'], x['r'], x['s']))
        tmp = GH.path + '.tmp'
        json.dump({'v': 1, 'app': 'promilia-tracker', 'records': rows}, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, GH.path)
    except Exception:
        pass


def find_uid(p, stop):
    """→ UID (못 찾으면 0). 클래스 정보에서 필드 이름으로 위치를 읽고, 머리가 MyPlayerData 인 객체에서 두 값을 읽음"""
    T = GH.T
    cls = T.find_classes(p, [(PNS, PCLS), (PNS, PBASE)], stop)
    mk, bk = cls.get((PNS, PCLS), []), cls.get((PNS, PBASE), [])
    if not mk or not bk:
        return 0
    fo = lambda f: next((o for o in (T.field_offset(p, k, f) for k in bk) if o is not None), None)
    po, zo = fo(F_PID), fo(F_ZONE)
    if po is None or zo is None:
        return 0

    mo, mp = fo(b'<modeType>k__BackingField'), fo(b'mapData')

    def check(b, o, k):                                               # 진짜 객체만: 머리 +8(monitor) · 작은 구역 번호 · 모드 번호 · 지도 정보 포인터
        mon = struct.unpack_from('<Q', b, o + 8)[0]
        if mon and not ok_ptr(mon):
            return False
        pid, zone = struct.unpack_from('<I', b, o + po)[0], struct.unpack_from('<I', b, o + zo)[0]
        if not (pid > 1000 and 0 < zone < 10000):
            return False
        if abs(zo - po) == 4 and len(p.read((zone << 32) | pid if zo > po else (pid << 32) | zone, 1)):
            return False                                              # 두 칸을 합친 값이 읽히는 주소면 UID 가 아니라 포인터(클래스 정보 표의 값)
        if mo is not None and not (0 <= struct.unpack_from('<i', b, o + mo)[0] < 64):
            return False
        if mp is not None:
            v = struct.unpack_from('<Q', b, o + mp)[0]
            if v and not ok_ptr(v):
                return False
        return True
    offs = [po, zo] + [x for x in (mo, mp) if x is not None]
    hits = T.find_instances(p, mk, offs, check, stop)
    vals = {}
    for a, _ in hits:
        b = p.read(a, max(po, zo) + 4)
        if len(b) >= max(po, zo) + 4:
            v = (struct.unpack_from('<I', b, zo)[0] << 32) | struct.unpack_from('<I', b, po)[0]
            vals[v] = vals.get(v, 0) + 1
    return max(vals, key=vals.get) if vals else 0


def u64(p, a):
    b = p.read(a, 8); return struct.unpack('<Q', b)[0] if len(b) == 8 else 0


def ok_ptr(v):
    return 0x10000 < v < 0x7FFFFFFFFFFF


def worker():
    T, St = GH.T, GH.St
    while not St.quit:
        # 위치를 먼저 잡은 뒤에(무거운 훑기를 겹치지 않게) 관측 관리자를 찾음
        if St.state != 'lock' or St.game != 'on':
            time.sleep(1); continue
        pid = T.find_pid()
        try:
            p = T.Proc(pid)
        except Exception:
            time.sleep(3); continue
        stop = lambda: St.quit or not p.alive()
        GH.status = '관측 기록 자리를 찾는 중…'; _sync()
        cls = T.find_classes(p, [(NS, CLS)], stop).get((NS, CLS), [])
        offs = [o for o in (T.field_offset(p, k, F_LIST) for k in cls) if o]
        toff = next((o for o in (T.field_offset(p, k, F_TYPE) for k in cls) if o), None)
        if not cls or not offs:
            GH.status = '관측 기록 자리를 찾지 못했어요 (게임 업데이트로 구조가 바뀌었을 수 있어요)'; p.close(); _sync(); time.sleep(30); continue
        loff = offs[0]

        def check(b, o, k):
            v = struct.unpack_from('<Q', b, o + loff)[0]
            return v == 0 or ok_ptr(v)
        inst = [a for a, k in T.find_instances(p, cls, [loff, toff or 0], check, stop)]
        if not inst:
            GH.status = '관측 기록 자리를 찾지 못했어요'; p.close(); _sync(); time.sleep(30); continue
        GH.uid = find_uid(p, stop) or GH.uid
        GH.status = '준비됨 — 게임에서 관측 기록 화면을 열고 페이지를 넘겨 주세요'
        fo = None; seen_list = 0
        while not stop():
            for obj in inst:
                lst = u64(p, obj + loff)
                if not ok_ptr(lst):
                    continue
                lk = u64(p, lst)                                          # 가짜 후보 거르기: 정말 List 객체인지 (클래스 이름)
                if not ok_ptr(lk) or not T.cstr(p, u64(p, lk + 0x10), 8).startswith(b'List'):
                    continue
                arr = u64(p, lst + LIST_ITEMS); size = struct.unpack('<i', p.read(lst + LIST_SIZE, 4) or b'\0\0\0\0')[0]
                if not ok_ptr(arr) or not (0 < size <= 100000):
                    continue
                ptrs = struct.unpack(f'<{size}Q', p.read(arr + ARR_DATA, 8 * size) or b'') if size else ()
                if len(ptrs) != size:
                    continue
                ek = u64(p, ptrs[0]) if ok_ptr(ptrs[0]) else 0           # 원소가 정말 GachaHistory 객체인지 (클래스 이름)
                if not ok_ptr(ek) or T.cstr(p, u64(p, ek + 0x10), 16) != ITEM_CLASS:
                    continue
                if fo is None:                                            # 기록 한 줄 클래스의 필드 위치
                    fo = {f: T.field_offset(p, ek, f) for f in ITEM_FIELDS}
                    if None in fo.values():
                        fo = None; continue
                gtype = struct.unpack('<i', p.read(obj + toff, 4))[0] if toff else 0
                new = 0; groups = {}
                for ptr in ptrs:
                    if not ok_ptr(ptr) or u64(p, ptr) != ek:
                        continue
                    b = p.read(ptr, max(fo.values()) + 8)
                    if len(b) < max(fo.values()) + 8:
                        continue
                    i, t, n, r, pool = (struct.unpack_from('<i', b, fo[f])[0] for f in ITEM_FIELDS[:5])
                    at = struct.unpack_from('<q', b, fo[b'gachaTime'])[0]
                    if r <= 0 or i <= 0:
                        continue
                    groups.setdefault(r, []).append({'r': r, 's': 0, 'i': i, 't': t, 'n': n, 'p': pool, 'at': at, 'g': gtype, 'u': GH.uid})
                with GH.lock:                                             # 기록 번호(한 번의 관측 · 10연이면 10줄)마다 통째로 — 되풀이는 collapse 가 뺌
                    before = len(GH.records)
                    for r, rows in groups.items():
                        new += put_group(r, rows)
                    changed = new or len(GH.records) != before
                if changed:
                    GH.count = len(GH.records); GH.last_new = time.time(); save()
                    GH.status = f'관측 기록 {GH.count:,}건 모음 (방금 {new}건 추가)'
                seen_list = size
            _sync()
            time.sleep(1.0)
        p.close()


def _sync():
    if GH.St is not None:
        GH.St.gacha_count, GH.St.gacha_status = GH.count, GH.status


def on_message(data):
    """사이트에서 온 웹소켓 메시지 처리 → 보낼 답(문자열) 또는 None"""
    try:
        m = json.loads(data)
    except Exception:
        return None
    if m.get('t') == 'gacha_get':
        # 12-04 (사용자 제보 · 「10연 안의 순서가 거꾸로 — 한요요가 모르윈보다 나중인데 먼저로 셈」): 저장한 순번 s 는 게임 기록 목록 순서(화면 위 → 아래)인데,
        #   게임 기록은 10연 안에서도 최근이 위(게임의 5성 카운트로 확인된 제보) — 사이트는 s 가 작을수록 먼저 뽑은 것으로 셈 → 보낼 때 한 기록 번호 안에서 순번을 뒤집음
        #   (저장 파일은 그대로 · 예전에 모은 기록도 다시 보낼 때 바로잡힘 · 사이트는 기록 번호마다 통째로 바꿔 넣음)
        with GH.lock:
            n = {}
            for x in GH.records.values():
                n[x['r']] = max(n.get(x['r'], 0), x['s'] + 1)
            rows = sorted((dict(x, s=n[x['r']] - 1 - x['s']) for x in GH.records.values()), key=lambda x: (x['at'], x['r'], x['s']))
        # v 3 (12-04): 바로잡은 순번 — 사이트는 v 2 이하만 고쳐 씀
        return json.dumps({'t': 'gacha', 'app': 'promilia-tracker', 'v': 3, 'uid': GH.uid, 'records': rows, 'status': GH.status}, ensure_ascii=False, separators=(',', ':'))
    return None


def clear():
    """관측 기록 삭제하기 (2.4.1 · 12-05 사용자 지시): 이 PC 의 기록 파일을 지우고 처음부터 다시 모음 — 잘못 읽힌 기록이 사이트에 중복으로 들어가는 것을 막으려고"""
    with GH.lock:
        GH.records = {}; GH.count = 0; GH.last_new = 0
        GH.status = '관측 기록을 모두 지웠어요 — 게임에서 기록 화면을 열면 다시 모아요'
        for p in (GH.path, GH.path + '.tmp'):
            try:
                os.remove(p)
            except OSError:
                pass
    _sync()


def info():
    return {'count': GH.count, 'status': GH.status}


def start(T, St):
    GH.T, GH.St = T, St
    GH.path = os.path.join(T.HERE, 'promilia-gacha-history.json')
    load(); _sync()
    threading.Thread(target=worker, daemon=True).start()
