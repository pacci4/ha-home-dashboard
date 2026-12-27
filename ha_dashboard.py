"""우리 집 온도: 24시간 그래프, 저온 경고, 습도, 로그인 (표준 라이브러리만 사용)"""
import base64
import hmac
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "config.json"), encoding="utf-8-sig") as f:
    CFG = json.load(f)
HA_URL = CFG["ha_url"].rstrip("/")
TOKEN = os.environ.get("HA_TOKEN", "")
PASSWORD = os.environ.get("APP_PASSWORD", "")
WARN = float(CFG["warn_temp"])

# (이름, 온도 센서 ID, 습도 센서 ID)
ROOMS = [(r["name"], r["temp"], r.get("humidity", "")) for r in CFG["rooms"]]

# 요금 추정 (원/kWh): 누진 단가 + 추가 요금에 세금 비율을 곱함
TIER = int(CFG["house_tier"])
PRICE = (CFG["tier_rates"][TIER - 1] + CFG["extra_per_kwh"]) * CFG["tax_factor"]


def find_plugs():
    """HA에서 전력량 플러그를 자동으로 찾아 (이름, ID 공통 부분) 목록 반환"""
    plugs = []
    for st in ha("/api/states"):
        eid, attr = st["entity_id"], st["attributes"]
        if (eid.startswith("sensor.") and eid.endswith("_total_energy")
                and attr.get("device_class") == "energy"):
            base = eid[:-len("_total_energy")]
            name = attr.get("friendly_name", base).replace(" 총 에너지", "")
            plugs.append((name, base))
    return sorted(plugs)


WEATHER_URL = ("https://api.open-meteo.com/v1/forecast?latitude={}&longitude={}".format(CFG["latitude"], CFG["longitude"])
    + "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code"
    "&daily=temperature_2m_min,temperature_2m_max&forecast_days=2&timezone=Asia%2FSeoul")
weather_cache = [0.0, None]


def weather():
    """현재 날씨 (10분 캐시)"""
    now = datetime.now().timestamp()
    if now - weather_cache[0] > 600:
        try:
            with urllib.request.urlopen(WEATHER_URL, timeout=5) as res:
                weather_cache[:] = [now, json.load(res)]
        except Exception as e:
            print("weather", e)
            weather_cache[:] = [now - 540, None]  # 1분 뒤 재시도
    return weather_cache[1]


def ha(path, body=None):
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(HA_URL + path, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as res:
        return json.load(res)


def number(text):
    try:
        return float(text)
    except ValueError:
        return None


def current(entity):
    if not entity:
        return None
    try:
        return number(ha(f"/api/states/{entity}")["state"])
    except Exception as e:
        print(entity, e)
        return None


def find_humidity(temp_id, states):
    """온도 센서와 같은 기기의 습도 센서 ID 찾기"""
    prefix = temp_id.split("_temperature")[0] + "_"
    for s in states:
        if (s["entity_id"].startswith(prefix) and s["entity_id"].startswith("sensor.")
                and s["attributes"].get("device_class") == "humidity"):
            return s["entity_id"]
    return ""


def humidifier_humidity(temp_id, states):
    """습도 센서가 없으면 가습기 본체의 current_humidity 속성 사용"""
    target = "humidifier." + temp_id.split(".")[1].split("_temperature")[0]
    for s in states:
        if s["entity_id"] == target:
            return s["attributes"].get("current_humidity")
    return None


def history(entity):
    start = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        data = ha(f"/api/history/period/{start}?filter_entity_id={entity}"
                  "&minimal_response&no_attributes")
        points = []
        for row in data[0] if data else []:
            value = number(row["state"])
            if value is not None:
                when = datetime.fromisoformat(row["last_changed"].replace("Z", "+00:00"))
                points.append([when.timestamp(), value])
        return points
    except Exception as e:
        print(entity, e)
        return []


def power_data():
    """현재 W, 24시간 그래프, HA 장기 통계로 오늘/이번 달 kWh"""
    today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        found = find_plugs()
    except Exception as e:
        print("plugs", e)
        found = []
    ids = [f"{base}_total_energy" for _, base in found]
    try:
        stats = ha("/api/services/recorder/get_statistics?return_response",
                   {"start_time": today.replace(day=1).isoformat(), "statistic_ids": ids,
                    "period": "day", "types": ["change"]})["service_response"]["statistics"]
    except Exception as e:
        print("statistics", e)
        stats = None
    plugs = []
    for (name, base), energy in zip(found, ids):
        day = month = None
        if stats is not None:
            day = month = 0.0
            for row in stats.get(energy, []):
                change = row.get("change") or 0
                month += change
                if datetime.fromisoformat(row["start"].replace("Z", "+00:00")) >= today:
                    day += change
        plugs.append({"name": name, "watt": current(f"{base}_power"), "today": day,
                      "month": month, "history": history(f"{base}_power")})
    return {"plugs": plugs, "price": PRICE, "tier": TIER}


PAGE = """<!doctype html>
<html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>우리 집 온도</title>
<style>
:root{color-scheme:light dark;font-family:"Malgun Gothic",sans-serif}
body{max-width:480px;margin:0 auto;padding:16px}
section{border:2px solid #8884;border-radius:12px;padding:16px;margin-bottom:16px}
section.cold{border-color:#e5484d;background:#e5484d22}
b{font-size:44px}
svg{width:100%;height:110px;margin-top:8px}
small{opacity:.7}
svg{touch-action:pan-y;cursor:crosshair}
.tip{display:block;height:1.4em;font-size:14px;font-weight:bold}
button{font-size:18px;padding:8px 28px;margin:0 8px 16px 0;border-radius:8px}
button.on{background:#3b82f6;color:#fff}
</style>
<h1>우리 집</h1>
<nav><button onclick="show('temp')" id="t_temp">온도</button>
<button onclick="show('power')" id="t_power">전력</button></nav><div id="list"></div><p id="msg">불러오는 중</p>
<script>
function graph(points, unit="°C"){
  const now = Date.now()/1000, from = now - 86400;
  if(!points.length) return "<p><small>그래프 기록 없음</small></p>";
  const v = points.map(p => p[1]);
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  const x = t => (Math.max(t, from) - from) / 86400 * 300;
  const y = n => 90 - (n - lo) / span * 80;
  const line = [...points, [now, v.at(-1)]].map(p => x(p[0]) + "," + y(p[1])).join(" ");
  return `<span class="tip"></span><svg viewBox="0 0 300 100" preserveAspectRatio="none"
    data-p="${JSON.stringify(points)}" data-unit="${unit}">
    <line y1="0" y2="100" stroke="currentColor" opacity="0" vector-effect="non-scaling-stroke"/>
    <polyline points="${line}" fill="none" stroke="#3b82f6" stroke-width="2"
    vector-effect="non-scaling-stroke"/></svg>
    <small>최근 24시간 · 최저 ${lo}${unit} · 최고 ${hi}${unit}</small>`;
}
let tab = "temp";
function hover(e){
  const svg = e.target.closest("svg");
  if(!svg) return;
  const box = svg.getBoundingClientRect();
  const ratio = Math.min(1, Math.max(0, (e.clientX - box.left) / box.width));
  const points = JSON.parse(svg.dataset.p);
  const t = Math.max(points[0][0], Date.now()/1000 - 86400 + ratio * 86400);
  const hit = points.filter(p => p[0] <= t).at(-1);
  const line = svg.querySelector("line"), x = ratio * 300;
  line.setAttribute("x1", x); line.setAttribute("x2", x); line.setAttribute("opacity", .5);
  svg.previousElementSibling.textContent = new Date(t*1000).toLocaleString("ko-KR",
    {day:"numeric", hour:"numeric", minute:"2-digit"}) + " · " + hit[1] + svg.dataset.unit;
}
document.addEventListener("pointermove", hover);
document.addEventListener("pointerdown", hover);
const won = (n, price) => n === null ? "--" : Math.round(n * price).toLocaleString("ko-KR");
const kwh = n => n === null ? "--" : n.toFixed(2);
function show(name){ tab = name; list.innerHTML = ""; msg.textContent = "불러오는 중"; load(); }
async function loadPower(){
  const res = await fetch("/power");
  if(!res.ok) throw new Error(res.status);
  const d = await res.json();
  if(tab !== "power") return;
  const sum = k => d.plugs.some(p => p[k] === null) ? null : d.plugs.reduce((a,p) => a + p[k], 0);
  list.innerHTML = `<section><div>플러그 ${d.plugs.length}개 합계</div><b>${kwh(sum("watt"))} W</b>
    <p>오늘 ${kwh(sum("today"))} kWh · 이번 달 ${kwh(sum("month"))} kWh · 약 ${won(sum("month"), d.price)}원</p></section>` +
    d.plugs.map(p => `<section><div>${p.name}</div><b>${p.watt ?? "--"} W</b>
    <p>오늘 ${kwh(p.today)} kWh · 이번 달 ${kwh(p.month)} kWh · 약 ${won(p.month, d.price)}원</p>${graph(p.history, "W")}</section>`).join("");
  msg.textContent = `갱신 ${new Date().toLocaleTimeString("ko-KR")} · 요금은 ${d.tier}단계 ${d.price.toFixed(1)}원/kWh 추정(기본요금 제외)`;
}
function sky(c){
  if(c === 0) return "☀️ 맑음";
  if(c <= 3) return "⛅ 구름";
  if(c <= 48) return "🌫️ 안개";
  if((c >= 71 && c <= 77) || c === 85 || c === 86) return "❄️ 눈";
  if(c >= 95) return "⛈️ 뇌우";
  return "🌧️ 비";
}
function outside(w){
  if(!w) return "<section><div>날씨를 가져오지 못했습니다</div></section>";
  const c = w.current, d = w.daily;
  return `<section><div>바깥 · ${sky(c.weather_code)}</div><b>${c.temperature_2m}°C</b>
    <span> 습도 ${c.relative_humidity_2m}% · 체감 ${c.apparent_temperature}°C</span>
    <p>오늘 ${d.temperature_2m_min[0]} ~ ${d.temperature_2m_max[0]}°C · 내일 ${d.temperature_2m_min[1]} ~ ${d.temperature_2m_max[1]}°C</p>
    <small>날씨: Open-Meteo</small></section>`;
}
async function load(){
  t_temp.className = tab === "temp" ? "on" : "";
  t_power.className = tab === "power" ? "on" : "";
  try{
    if(tab === "power") return await loadPower();
    const res = await fetch("/data");
    if(!res.ok) throw new Error(res.status);
    const d = await res.json();
    if(tab !== "temp") return;
    list.innerHTML = outside(d.weather) + d.rooms.map(r => {
      const cold = r.temp !== null && r.temp <= d.warn;
      return `<section class="${cold ? "cold" : ""}">
        <div>${r.name}${cold ? " ⚠️ 동파 주의" : ""}</div>
        <b>${r.temp ?? "--"}°C</b>
        ${r.humidity !== null ? `<span> 습도 ${r.humidity}%</span>` : ""}
        ${graph(r.history)}</section>`;
    }).join("");
    msg.textContent = `갱신 ${new Date().toLocaleTimeString("ko-KR")} · 경고 기준 ${d.warn}°C 이하`;
  }catch(e){
    msg.textContent = "연결에 실패했습니다. 1분 후 다시 시도합니다.";
  }
}
load(); setInterval(load, 60000);
</script></html>"""


class Handler(BaseHTTPRequestHandler):
    def authorized(self):
        try:
            raw = base64.b64decode(self.headers.get("Authorization", "")[6:])
            given = raw.split(b":", 1)[1]
        except Exception:
            return False
        return hmac.compare_digest(given, PASSWORD.encode())

    def do_GET(self):
        if not self.authorized():
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="home"')
            self.end_headers()
            return
        if self.path == "/power":
            body, ctype = json.dumps(power_data()), "application/json"
        elif self.path == "/data":
            try:
                states = ha("/api/states")
            except Exception as e:
                print(e)
                states = []
            rooms = []
            for n, t, h in ROOMS:
                sensor = h or find_humidity(t, states)
                humidity = current(sensor) if sensor else humidifier_humidity(t, states)
                rooms.append({"name": n, "temp": current(t),
                              "humidity": humidity, "history": history(t)})
            body, ctype = json.dumps({"warn": WARN, "rooms": rooms, "weather": weather()}), "application/json"
        else:
            body, ctype = PAGE, "text/html"
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    if sys.stderr is None:  # pythonw(창 없음) 실행 시 로그를 파일로
        log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ha_temp.log")
        sys.stdout = sys.stderr = open(log, "w", encoding="utf-8", buffering=1)
    if not TOKEN or not PASSWORD:
        raise SystemExit("환경변수 HA_TOKEN과 APP_PASSWORD를 먼저 설정하세요.")
    print("http://localhost:8000")
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
