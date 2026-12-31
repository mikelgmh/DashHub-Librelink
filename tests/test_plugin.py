import asyncio
import importlib.util
import json
import sys
import time
import types
from datetime import datetime, timedelta

from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SRC = str(ROOT / "plugin.py")
LOCALES = str(ROOT / "locales" / "en.json")
TEXTS = json.load(open(LOCALES))


class FakeStorage:
    def __init__(self):
        self.data = {}

    async def get(self, key, default=None):
        return self.data.get(key, default)

    async def set(self, key, value):
        self.data[key] = value

    async def delete(self, key):
        self.data.pop(key, None)


class FakeResponse:
    def __init__(self, status, payload, headers=None):
        self.status = status
        self.headers = headers or {}
        self.body = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload).encode()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def make_readings(recent=False):
    now = datetime.now().replace(microsecond=0, second=0)
    values = []
    base_t = now - timedelta(minutes=185 if recent else 5 * 40)
    pattern = [120] * 14 + [65, 62, 68] + [110] * 8 + [190, 205, 185] + [130] * 8 + [122]
    readings = []
    for i, v in enumerate(pattern):
        ts = (base_t + timedelta(minutes=5 * i)).strftime("%m/%d/%Y %I:%M:%S %p")
        readings.append({"Timestamp": ts, "ValueInMgPerDl": v, "TrendArrow": 3})
    latest_ts = (base_t + timedelta(minutes=5 * (len(pattern) - 1))).strftime("%m/%d/%Y %I:%M:%S %p")
    return readings, {"Timestamp": latest_ts, "ValueInMgPerDl": 122, "TrendArrow": 3}


class FakeHttp:
    def __init__(self, block_version=None, redirect_first=False, recent=False):
        self.block_version = block_version
        self.redirect_first = redirect_first
        self.recent = recent
        self.calls = []

    def get(self, url, headers=None):
        self.calls.append(("GET", url, headers))
        info = {"latest": "4.220.0", "product": "llu.android",
                "ladder": ["4.220.0", "4.219.0", "4.218.0"]}
        return FakeResponse(200, info)

    def request(self, method, url, json=None, headers=None):
        self.calls.append((method, url, headers))
        body = json or {}
        if "llu/auth/login" in url:
            version = (headers or {}).get("version")
            if self.block_version and version == self.block_version:
                return FakeResponse(403, {"message": "blocked"})
            if self.redirect_first:
                self.redirect_first = False
                return FakeResponse(200, {"status": 0, "data": {"redirect": True, "region": "EU"}})
            expires = int(time.time()) + 3600
            return FakeResponse(200, {"status": 0, "data": {
                "user": {"id": "user-123"},
                "authTicket": {"token": "tok123", "expires": expires},
            }})
        if "llu/config/country" in url:
            return FakeResponse(200, {"status": 0, "data": {"regionalMap": {
                "EU": {"lslApi": "https://api-eu.libreview.io"}}}})
        if url.rstrip("/").endswith("llu/connections"):
            assert (headers or {}).get("Account-Id"), "Account-Id header missing"
            return FakeResponse(200, {"status": 0, "data": [
                {"patientId": "pat1", "firstName": "Mikel", "lastName": "G"},
                {"patientId": "pat2", "firstName": "Ana", "lastName": "G"},
            ]})
        if "/graph" in url:
            assert (headers or {}).get("Account-Id"), "Account-Id header missing on graph"
            assert (headers or {}).get("Authorization") == "Bearer tok123"
            pid = url.split("/connections/")[1].split("/")[0]
            now = datetime.now().replace(microsecond=0, second=0)
            if pid == "pat2":
                readings = [
                    {"Timestamp": (now - timedelta(minutes=5 * (9 - i))).strftime("%m/%d/%Y %I:%M:%S %p"),
                     "ValueInMgPerDl": 200, "TrendArrow": 4}
                    for i in range(10)
                ]
                latest = dict(readings[-1])
                first = "Ana"
            else:
                readings, latest = make_readings(self.recent)
                first = "Mikel"
            return FakeResponse(200, {"status": 0, "data": {
                "connection": {"firstName": first, "targetLow": 70, "targetHigh": 180,
                               "patientId": pid, "glucoseMeasurement": latest},
                "graphData": readings,
            }})
        return FakeResponse(404, {"message": "not found: " + url})


# ---- stub dashhub.api ------------------------------------------------------
api = types.ModuleType("dashhub.api")


class Plugin:
    def __init__(self):
        self.config = {}
        self.http = None
        self.storage = FakeStorage()
        self.error = None
        self.published = None
        self.parts = {}
        self.refresh_calls = 0

    def publish(self, state, part=None):
        self.published = state
        if part:
            self.parts[part] = state

    def refresh(self):
        self.refresh_calls += 1

    def t(self, key, **kw):
        text = TEXTS.get(key, key)
        for k, v in kw.items():
            text = text.replace("{" + k + "}", str(v))
        return text


def _action(name, label, **kw):
    def deco(fn):
        fn._action_id = name
        return fn
    return deco


api.Plugin = Plugin
api.action = _action
api.field = lambda *a, **kw: (a, kw)
api.preset = lambda *a, **kw: (a, kw)
api.button = lambda *a, **kw: (a, kw)
api.slider = lambda *a, **kw: (a, kw)
async def _read_capped(r, limit):
    return r.body


api.read_capped = _read_capped
pkg = types.ModuleType("dashhub")
pkg.api = api
sys.modules["dashhub"] = pkg
sys.modules["dashhub.api"] = api

aiohttp_stub = types.ModuleType("aiohttp")
web_stub = types.SimpleNamespace(json_response=lambda data=None, **kw: data)
aiohttp_stub.web = web_stub
sys.modules.setdefault("aiohttp", aiohttp_stub)

spec = importlib.util.spec_from_file_location("librelink_plugin", SRC)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        raise SystemExit(1)


async def scenario(block_version=None, redirect_first=False, label="happy", expected_logins=1, recent=False):
    p = mod.LibreLink()
    p.config = {"email": "a@b.c", "password": "secret", "patient": "", "region": "",
                "band_severe_low": 55, "band_low": 70, "band_high": 180, "band_very_high": 250,
                "color_severe_low": "#d33b36", "color_low": "#3284d0", "color_in": "#158d57",
                "color_high": "#c5770f", "color_very_high": "#d33b36", "stale_minutes": 10}
    p.http = FakeHttp(block_version=block_version, redirect_first=redirect_first, recent=recent)
    await p.start()
    state = await p.poll()
    check(state["available"] is True, label + ": available")
    check(state["latest"]["value"] == 122, label + ": latest=122 -> %s" % state["latest"])
    check(state["latest"]["trend"] == 3 and state["latest"]["trendName"] == "Flat", label + ": trend Flat")
    readings, _ = make_readings()
    check(len(state["readings"]) == len(readings), label + ": readings preserved %d == %d" % (len(state["readings"]), len(readings)))
    check(state["day"]["count"] == len(readings), label + ": day count")
    check(state["events"]["day"]["hypos"] == 1, label + ": hypos==1 -> %s" % state["events"]["day"])
    check(state["events"]["day"]["hypers"] == 1, label + ": hypers==1")
    check(state["events"]["day"]["lastLow"]["value"] == 62, label + ": lastLow 62")
    check(state["events"]["day"]["lastHigh"]["value"] == 205, label + ": lastHigh 205")
    values = [r["ValueInMgPerDl"] for r in readings]
    mean = sum(values) / len(values)
    check(abs(state["day"]["mean"] - round(mean, 1)) < 1e-9, label + ": mean %s vs %s" % (state["day"]["mean"], round(mean, 1)))
    expected_gmi = round(3.31 + 0.02392 * mean, 1)
    check(state["gmi"]["value"] == expected_gmi, label + ": gmi %s vs %s" % (state["gmi"]["value"], expected_gmi))
    expected_tir = round(100 * sum(1 for v in values if 70 <= v <= 180) / len(values))
    check(state["day"]["tir"] == expected_tir, label + ": tir %s vs %s" % (state["day"]["tir"], expected_tir))
    check(state["day"]["bands"] == {"severeLow": 0, "low": 8, "in": expected_tir, "high": 8, "veryHigh": 0},
          label + ": bands -> %s" % state["day"]["bands"])
    check(state["bandsConfig"]["thresholds"]["severeLow"] == 55, label + ": bandsConfig thresholds")
    check(state["gmi"]["hours"] == 3.0, label + ": gmi hours -> %s" % state["gmi"]["hours"])
    check(state["staleAfterSec"] == 600, label + ": staleAfterSec=600")
    check(state["stale"] is (not recent), label + ": stale flag -> %s (recent=%s)" % (state["stale"], recent))
    check(state["day"]["reliable"] is False, label + ": day unreliable with 3h coverage")
    check(state["h8"]["count"] == len(readings), label + ": h8 window count -> %s" % state["h8"]["count"])
    check(state["gmi"]["reliable"] is False, label + ": gmi unreliable with 3h coverage")
    check(len(state["patients"]) == 2, label + ": patients published")
    check("p0" in p.parts and "p1" in p.parts, label + ": per-patient parts published")
    # second poll: token reused, readings deduped
    state2 = await p.poll()
    check(state2["day"]["count"] == len(readings), label + ": dedupe on second poll")
    logins = [c for c in p.http.calls if "llu/auth/login" in c[1]]
    check(len(logins) == expected_logins, label + ": login attempts %d == %d" % (len(logins), expected_logins))
    print(label + ": login attempts:", [(c[2] or {}).get("version") for c in logins])
    return p


async def test_patients():
    p = mod.LibreLink()
    base_config = {"email": "a@b.c", "password": "secret", "patient": "pat1", "region": "",
                   "band_severe_low": 55, "band_low": 70, "band_high": 180, "band_very_high": 250,
                   "color_severe_low": "#d33b36", "color_low": "#3284d0", "color_in": "#158d57",
                   "color_high": "#c5770f", "color_very_high": "#d33b36", "stale_minutes": 10}
    p.config = dict(base_config)
    p.http = FakeHttp()
    await p.start()
    s1 = await p.poll()
    check(s1["latest"]["value"] == 122 and s1["day"]["count"] == 37, "patients: pat1 baseline -> %s" % s1["latest"])
    check(p.parts["p1"]["latest"]["value"] == 200, "patients: part for pat2 present")
    p.config["patient"] = "pat2"
    s2 = await p.poll()
    check(s2["latest"]["value"] == 200 and s2["day"]["count"] == 10, "patients: pat2 isolated -> %s count=%s" % (s2["latest"], s2["day"]["count"]))
    p.config["patient"] = "pat1"
    s3 = await p.poll()
    check(s3["latest"]["value"] == 122 and s3["day"]["count"] == 37, "patients: pat1 history intact, no mixing -> count=%s" % s3["day"]["count"])


def test_stats_reliable():
    th = dict(mod.DEFAULT_THRESHOLDS)
    t0 = 1798600000
    dense = [(t0 + i * 900, 120) for i in range(96)]
    st = mod._stats(dense, th, 86400, 5400, 20)
    check(st["reliable"] is True and st["coverage"] >= 0.8, "stats: dense 24h reliable -> %s" % st["coverage"])
    sparse = [(t0, 120), (t0 + 80000, 120)]
    st2 = mod._stats(sparse, th, 86400, 5400, 20)
    check(st2["reliable"] is False, "stats: sparse unreliable")
    gappy = [(t0 + i * 900, 120) for i in range(48)] + [(t0 + 47 * 900 + 20000 + j * 900, 120) for j in range(48)]
    st3 = mod._stats(gappy, th, 86400, 5400, 20)
    check(st3["reliable"] is False and st3["maxGapMinutes"] > 90, "stats: gap unreliable -> %s" % st3["maxGapMinutes"])


def test_locales():
    import json as _json
    from pathlib import Path as _P
    root = _P(__file__).resolve().parent.parent / "locales"
    for loc in ("en", "es", "fr"):
        data = _json.load(open(root / f"{loc}.json"))
        for key in ("librelink.disclaimer", "librelink.stale", "librelink.stale_minutes",
                    "librelink.insufficient_data", "librelink.patient_widget", "librelink.patient_default"):
            assert key in data, f"{loc} missing {key}"
    en = _json.load(open(root / "en.json"))
    assert "not a medical device" in en["librelink.disclaimer"]
    assert "treatment decisions" in en["librelink.disclaimer"]
    print("PASS locales: disclaimer + stale keys in en/es/fr")


async def main():
    await scenario(label="happy")
    await scenario(label="fresh", recent=True)
    await scenario(block_version="4.220.0", label="version-ladder", expected_logins=2)
    await scenario(redirect_first=True, label="region-redirect", expected_logins=2)
    # missing credentials
    p = mod.LibreLink()
    p.config = {"email": "", "password": "", "patient": "", "region": ""}
    p.http = FakeHttp()
    await p.start()
    state = await p.poll()
    check(state == {"available": False}, "missing-creds: poll unavailable -> %s" % state)
    st = p.status()
    check(isinstance(st, tuple) and st[0] == "warn", "missing-creds: status warn -> %s" % (st,))
    await test_patients()
    test_stats_reliable()
    test_locales()
    print("ALL OK")


asyncio.run(main())
