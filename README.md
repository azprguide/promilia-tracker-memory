# 프로밀리아 맵스 트래커

**아주르 프로밀리아** 캐릭터의 실시간 위치를 [프로밀리아 가이드 지도](https://azur-promilia.pages.dev/map)에 표시해 주는 Windows 데스크톱 프로그램입니다. 설치 없이 실행되는 포터블 exe로 배포합니다.

- 게임 메모리를 **읽기만** 합니다. 게임 파일이나 메모리에 쓰지 않고, 코드를 주입하지 않으며, 보안 프로그램을 우회하지 않습니다.
- 캐릭터 좌표와 지금 있는 지역(장면 번호)을 읽어서 내 PC 안의 웹소켓(`ws://127.0.0.1:46822`)으로 보냅니다. 인터넷으로는 아무것도 보내지 않습니다.
- 웹소켓은 프로밀리아 가이드 사이트에서 온 연결만 받습니다. 다른 웹사이트는 위치를 읽을 수 없습니다.

> 이 프로그램은 비공식 팬 도구이며 게임사(Manjuu · NEXON)와 관련이 없습니다. 사용에 따른 책임은 이용자에게 있습니다.

## 사용 방법

1. 게임을 실행하고 로그인합니다.
2. `PromiliaTracker.exe`를 실행합니다. 게임이 관리자 권한으로 실행되기 때문에 트래커도 관리자 권한을 요청합니다.
3. 몇 초~20초 정도 지나면 **게임 연결됨** · **캐릭터 좌표 연결됨**으로 바뀝니다.
4. 사이트 지도에서 왼쪽 아래 **내 위치** 버튼을 누릅니다. 지금 지역의 지도로 바뀌고 내 위치를 따라갑니다.
   - 지도를 끌면 따라가기가 멈추고, 버튼을 다시 누르면 다시 따라갑니다. 한 번 더 누르면 연결을 끊습니다.
   - 지도가 없는 지역(던전 등)에서는 점을 숨기고 지역 이름만 보여 줍니다.

설정(`promilia-tracker.json`)은 exe 옆에 저장됩니다.

## 동작 원리

게임은 Unity(IL2CPP)로 만들어져 있습니다. 트래커는 실행 중인 게임에서 다음 값을 찾아 읽습니다.

| 값 | 위치 | 설명 |
|---|---|---|
| 캐릭터 좌표 | `Lens.Gameplay.Modules.BigWorld.PlayerEntityManageSystem.m_listenerPos` (Vector3) | 게임이 매 프레임 플레이어 위치로 갱신하는 소리 청취 위치 |
| 지역(장면) 번호 | `Lens.Gameplay.Modules.WorldSceneLayer.WorldSceneLayerManager.m_CurrentCityId` (int) | 게임 표 `world_city`의 번호와 같음 (100 새싹 골짜기 · 101 플리스 성방 · 200 샤루루 마을 …) |

찾는 순서는 이렇습니다.

1. 메모리에서 클래스 이름 문자열을 찾습니다.
2. 그 이름과 네임스페이스를 가리키는 클래스 정보(`Il2CppClass`)를 찾습니다.
3. 클래스 정보의 필드 목록(`FieldInfo`)에서 필드 이름으로 오프셋을 읽습니다. 게임 패치로 필드 순서가 바뀌어도 따라갑니다.
4. 머리(klass)가 그 클래스인 객체를 찾아 필드 값을 읽습니다.

이 방법이 실패하면(구조가 크게 바뀐 경우) 주변 지형 불러오기 기준점 구조체(갱신이 1초쯤 느림)로, 그것도 안 되면 캐릭터가 달릴 때 같이 움직이는 값을 찾는 방법으로 넘어갑니다.

### 웹소켓 메시지

```json
{"t": "pos", "app": "promilia-tracker", "v": 1, "state": "lock", "msg": "캐릭터 좌표 연결됨 (실시간 · 9.1초)",
 "x": 3.12, "y": 21.03, "z": -8.1, "scene": 200}
```

`state`: `nogame`(게임 꺼짐) · `denied`(권한 없음) · `search`(찾는 중) · `motion`(달리기로 찾는 중) · `lock`(연결됨). 클라이언트가 `{"t": "reacquire"}`를 보내면 다시 찾습니다.

## 관측 기록 (나의 관측 결산)

게임에서 **관측 → 관측 기록** 화면을 열면, 게임이 서버에서 받아 온 기록(`GachaManager.listHistory`)을 메모리에서 읽어 exe 옆 `promilia-gacha-history.json` 에 모읍니다. 기록 화면을 다시 열면 게임이 같은 기록을 목록에 또 붙이는데, 같은 묶음이 되풀이되면 한 번만 저장합니다.

- 계정 UID 는 `MyPlayerData`(부모 `AzurPlayerData`)의 `playerId` · `globalZoneId` 로 만듭니다 (게임 화면 UID = 구역 번호 × 2³² + 플레이어 번호). 기록마다 `u` 로 붙여 계정이 섞이지 않게 합니다.
- 사이트 '나의 관측 결산'에서 **트래커에서 불러오기**를 누르면 웹소켓으로 `{"t": "gacha_get"}` 을 보내고, 트래커가 `{"t": "gacha", "uid", "records"}` 로 답합니다.
- 사이트는 관측 통계를 위해 기록을 서버로 보냅니다. 서버는 UID 를 비밀값을 섞은 해시로만 저장합니다. 사이트의 '관측 통계에 보내지 않기'로 끌 수 있습니다.

## 자동 업데이트

트래커를 켜면 이 저장소의 **최신 릴리스**(GitHub Releases)를 한 번 확인합니다. 새 버전이 있으면 화면 위에 알림이 뜨고, **지금 업데이트**를 누르면 새 `PromiliaTracker.exe` 를 받아 바꾼 뒤 다시 켜집니다.

- 받은 파일은 릴리스에 적힌 SHA-256 과 맞을 때만 바꿉니다. 값이 다르면 그대로 둡니다.
- 버전은 릴리스 태그(`v1.1.0`)와 `tracker.py` 의 `VER` 를 숫자로 비교합니다.
- 고급 설정에서 **켤 때 새 버전 확인**을 끌 수 있고, **업데이트 확인**으로 직접 확인할 수 있습니다.
- 확인할 저장소는 `tracker.py` 의 `REPO`(`계정/저장소`)입니다. `promilia-tracker.json` 의 `"repo"` 로 바꿀 수도 있습니다.
- 소스(`python tracker.py`)로 실행 중이면 알림만 하고, 업데이트는 `git pull` 로 합니다.

### 새 버전 올리기 (관리자)

1. `tracker.py` 의 `VER` 를 올립니다 (예: `1.1.0` → `1.1.1`).
2. `build.bat` 을 실행합니다 → `dist\PromiliaTracker.exe` · `dist\PromiliaTracker.exe.sha256`
3. 바뀐 소스를 커밋 · 푸시합니다.
4. GitHub 저장소 → **Releases → Draft a new release** → 태그 `v1.1.1` → 바뀐 점을 적고 위 두 파일을 첨부 → **Publish release**.
   - 첨부 파일 이름은 반드시 `PromiliaTracker.exe` 그대로 둡니다.

## 소스에서 실행 · 빌드

Python 3.11 이상(Windows)이 필요합니다.

```powershell
pip install -r requirements.txt
python tracker.py          # 관리자 권한 PowerShell 에서 (또는 tracker.bat)
```

포터블 exe 빌드:

```powershell
pip install pyinstaller
.\build.bat                # dist\PromiliaTracker.exe
```

## 파일

| 파일 | 내용 |
|---|---|
| `tracker.py` | 메모리 읽기 · 좌표 찾기 · 웹소켓 서버 |
| `gui.py` | 화면 (tkinter · 라운디드 카드 · 벡터 아이콘) |
| `updater.py` | 자동 업데이트 (GitHub Releases 확인 · SHA-256 검사 · exe 바꿔 끼우기) |
| `gacha_history.py` | 관측 기록 모으기 |
| `assets/tracker.ico` | 앱 아이콘 |
| `build.bat` | PyInstaller 단일 exe 빌드 (관리자 권한 요청 포함) |

## 라이선스

MIT License — [LICENSE](LICENSE)
