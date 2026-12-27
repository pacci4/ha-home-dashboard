# HA Home Dashboard

A tiny Home Assistant dashboard in a single Python file, with no extra packages.
Temperature, humidity, power usage, estimated cost (Korean rates) and weather.
The UI is in Korean.

Home Assistant의 온도·습도·전력을 보여주는 파이썬 웹앱입니다. 추가 패키지가 필요 없습니다.

## 기능
- 방별 온도·습도, 24시간 그래프, 저온 경고(화면 표시)
- 전력 플러그 자동 검색, 오늘·이번 달 사용량과 예상 요금
- 바깥 날씨, 비밀번호 로그인

## 설치
1. Python 3.11 이상을 설치합니다.
2. `config.example.json`을 `config.json`으로 복사하고 HA 주소, 센서 ID, 좌표를 고칩니다.
3. HA 프로필 → 보안에서 장기 액세스 토큰을 만듭니다.
4. 실행합니다 (Windows PowerShell).

```powershell
$env:HA_TOKEN = "토큰"
$env:APP_PASSWORD = "길고 어려운 비밀번호"
python ha_dashboard.py
```

`http://localhost:8000`에 접속합니다. 아이디는 아무 값이나 입력합니다.

## 참고
- 전력: `_total_energy`로 끝나는 센서를 찾고, 같은 이름의 `_power` 센서를 읽습니다.
- 요금: 한국전력 주택용 저압 2026년 4분기 기준의 추정치입니다. 기본요금과 할인은 제외합니다. 단가는 `config.json`에서 수정합니다.
- 날씨: [Open-Meteo](https://open-meteo.com) (무료 사용은 비상업 용도)

## 보안
- 토큰과 `config.json`은 저장소에 올리지 마세요.
- 앱은 HTTP이며 로그인 시도 제한이 없습니다. 외부에 공개할 때는 HTTPS 터널과 Cloudflare Access 같은 추가 인증을 사용하세요.
## 화면

| 온도 | 전력 |
|---|---|
| ![온도 화면](temp.png) | ![전력 화면](power.png) |
