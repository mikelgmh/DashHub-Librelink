import asyncio
import hashlib
import json
import math
import re
import time
from datetime import datetime

from dashhub.api import Plugin, action, field, preset, read_capped

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
TOKEN_WORDS = (
    "token", "jwt", "unauthorized", "unauthenticated", "authentication",
    "expired", "invalid token", "access denied", "malformed jwt",
    "missing jwt", "login", "session",
)
FINGERPRINT_WORDS = (
    "requiredheader", "required header", "minimumversion", "minimum version",
    "client version", "app version", "version not allowed", "unsupported version",
    "invalid version", "outdated version", "version too old", "update required",
    "upgrade required",
)

DEFAULT_API_URL = "https://api.libreview.io"
DEFAULT_PRODUCT = "llu.android"
REMOTE_VERSION_URLS = [
    "https://raw.githubusercontent.com/mikelgmh/libre-link-unofficial-api"
    "/main/llu-versions.json",
    "https://cdn.jsdelivr.net/gh/mikelgmh/libre-link-unofficial-api@main"
    "/llu-versions.json",
]
BUNDLED_INFO = {
    "latest": "4.220.0",
    "product": DEFAULT_PRODUCT,
    "ladder": [
        "4.220.0", "4.219.0", "4.218.0", "4.217.0",
        "4.216.0", "4.215.0", "4.214.0", "4.213.0",
        "4.19.0", "4.18.0", "4.17.0", "4.16.0", "4.12.0", "4.7.0",
    ],
}
REGION_HOSTS = {
    "global": "api.libreview.io",
    "eu": "api-eu.libreview.io",
    "us": "api-us.libreview.io",
    "de": "api-de.libreview.io",
    "fr": "api-fr.libreview.io",
    "jp": "api-jp.libreview.io",
    "ap": "api-ap.libreview.io",
    "au": "api-au.libreview.io",
    "ae": "api-ae.libreview.io",
    "ca": "api-ca.libreview.io",
    "la": "api-la.libreview.io",
}
TREND_NAMES = [
    "NotComputable", "SingleDown", "FortyFiveDown",
    "Flat", "FortyFiveUp", "SingleUp",
]
BAND_KEYS = ("severeLow", "low", "in", "high", "veryHigh")
DEFAULT_THRESHOLDS = {"severeLow": 55, "low": 70, "high": 180, "veryHigh": 250}
DEFAULT_BAND_COLORS = {
    "severeLow": "#d33b36",
    "low": "#3284d0",
    "in": "#158d57",
    "high": "#c5770f",
    "veryHigh": "#d33b36",
}
HISTORY_SECONDS = 30 * 86400
GAP_SECONDS = 900


class _VersionBlocked(Exception):
    pass


def _api_url_for_region(region):
    host = REGION_HOSTS.get((region or "global").lower(), REGION_HOSTS["global"])
    return "https://" + host


def _mentions(message, words):
    text = (message or "").lower()
    return any(word in text for word in words)


def _is_token_error(status, message):
    if status == 401:
        return True
    if status in (403, 400):
        return _mentions(message, TOKEN_WORDS)
    return False


def _is_version_blocked(status, message):
    if _mentions(message, TOKEN_WORDS):
        return False
    if status == 403:
        return True
    if status == 400:
        return _mentions(message, FINGERPRINT_WORDS)
    return False


def _parse_ts(value):
    """LLU timestamps arrive as local ISO-like strings; return epoch seconds."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value / 1000) if value > 1e11 else int(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return int(dt.timestamp())
    except ValueError:
        pass
    for fmt in (
        "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p",
        "%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S",
        "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M",
    ):
        try:
            return int(datetime.strptime(text, fmt).timestamp())
        except ValueError:
            continue
    return None


def _valid_info(info):
    if not isinstance(info, dict):
        return None
    latest = info.get("latest")
    ladder = info.get("ladder") or []
    if not isinstance(latest, str) or not VERSION_RE.match(latest):
        return None
    ladder = [v for v in ladder if isinstance(v, str) and VERSION_RE.match(v)][:10]
    if latest not in ladder:
        ladder.insert(0, latest)
    return {"latest": latest, "product": info.get("product") or DEFAULT_PRODUCT, "ladder": ladder}


def _window(readings, now, span_seconds):
    start = now - span_seconds
    return [(t, v) for (t, v, _trend) in readings if t >= start]


def _bands(values, thresholds):
    counts = {key: 0 for key in BAND_KEYS}
    for v in values:
        if v <= thresholds["severeLow"]:
            counts["severeLow"] += 1
        elif v < thresholds["low"]:
            counts["low"] += 1
        elif v <= thresholds["high"]:
            counts["in"] += 1
        elif v < thresholds["veryHigh"]:
            counts["high"] += 1
        else:
            counts["veryHigh"] += 1
    n = len(values)
    if not n:
        return {key: 0 for key in BAND_KEYS}
    return {key: round(100 * count / n) for key, count in counts.items()}


def _stats(readings, thresholds):
    values = [v for (_t, v) in readings]
    if not values:
        return {
            "count": 0, "mean": None, "gmi": None, "tir": None,
            "tbr": None, "tar": None, "cv": None, "min": None, "max": None,
            "from": None, "to": None, "hours": 0,
            "bands": {key: 0 for key in BAND_KEYS},
        }
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / len(values)
    n = len(values)
    bands = _bands(values, thresholds)
    return {
        "count": n,
        "mean": round(mean, 1),
        "gmi": round(3.31 + 0.02392 * mean, 1),
        "tir": bands["in"],
        "tbr": bands["severeLow"] + bands["low"],
        "tar": bands["high"] + bands["veryHigh"],
        "cv": round(100 * math.sqrt(var) / mean, 1) if mean else None,
        "min": min(values),
        "max": max(values),
        "from": readings[0][0],
        "to": readings[-1][0],
        "hours": round((readings[-1][0] - readings[0][0]) / 3600, 1) if len(readings) > 1 else 0,
        "bands": bands,
    }


def _episodes(readings, lo, hi):
    hypos = hypers = 0
    last_low = last_high = None
    state = None
    extreme = start = None
    prev_t = None

    def close():
        nonlocal hypos, hypers, last_low, last_high
        item = {"at": start, "value": extreme}
        if state == "low":
            hypos += 1
            last_low = item
        elif state == "high":
            hypers += 1
            last_high = item

    for t, v in readings:
        if prev_t is not None and state is not None and t - prev_t > GAP_SECONDS:
            close()
            state = None
        current = "low" if v < lo else "high" if v > hi else None
        if current != state:
            if state is not None:
                close()
            state, start, extreme = current, t, v
        elif state is not None:
            extreme = min(extreme, v) if state == "low" else max(extreme, v)
        prev_t = t
    if state is not None:
        close()
    return {"hypos": hypos, "hypers": hypers, "lastLow": last_low, "lastHigh": last_high}


class LibreLink(Plugin):
    id = "librelink"
    name = "librelink.name"
    description = "librelink.description"
    icon = "pulse"
    interval = 120
    on_demand = True
    reads = ()
    scope = "network"
    opt_in = True
    private_storage = True
    setup_help = "librelink.setup_help"
    keywords = ["FreeStyle Libre", "Libre 2", "Libre 3", "LibreLinkUp", "CGM", "glucosa", "diabetes"]
    credits = [("libre-link-unofficial-api", "https://github.com/mikelgmh/libre-link-unofficial-api")]

    settings = [
        field("email", "librelink.email", help="librelink.email_help"),
        field("password", "librelink.password", kind="secret", help="librelink.password_help"),
        field("patient", "librelink.patient", help="librelink.patient_help"),
        field("region", "librelink.region", kind="select", default="", choices=[
            ["", "librelink.region_auto"],
            ["eu", "librelink.region_eu"],
            ["de", "librelink.region_de"],
            ["fr", "librelink.region_fr"],
            ["us", "librelink.region_us"],
            ["ca", "librelink.region_ca"],
            ["jp", "librelink.region_jp"],
            ["ap", "librelink.region_ap"],
            ["au", "librelink.region_au"],
            ["ae", "librelink.region_ae"],
        ]),
        field("band_severe_low", "librelink.band_severe_low", kind="number", default=55, help="librelink.band_help"),
        field("band_low", "librelink.low", kind="number", default=70, help="librelink.band_help"),
        field("band_high", "librelink.high", kind="number", default=180, help="librelink.band_help"),
        field("band_very_high", "librelink.band_very_high", kind="number", default=250, help="librelink.band_help"),
        field("color_severe_low", "librelink.color_severe_low", kind="bgcolor", default="#d33b36"),
        field("color_low", "librelink.color_low", kind="bgcolor", default="#3284d0"),
        field("color_in", "librelink.color_in", kind="bgcolor", default="#158d57"),
        field("color_high", "librelink.color_high", kind="bgcolor", default="#c5770f"),
        field("color_very_high", "librelink.color_very_high", kind="bgcolor", default="#d33b36"),
    ]

    widgets = [
        dict(type="librelink.big", label="librelink.big_widget", icon="pulse", w=8, h=4,
             may=["librelink.refresh"], needs=["email", "password"], fields=[
                 field("color", "librelink.line_color", kind="bgcolor", default=""),
                 field("low", "librelink.low", kind="number", default=0),
                 field("high", "librelink.high", kind="number", default=0),
                 field("hours", "librelink.hours", kind="select", default="8", choices=[
                     ["2", "2 h"], ["4", "4 h"], ["8", "8 h"], ["12", "12 h"], ["24", "24 h"],
                 ]),
                 field("units", "librelink.units", kind="select", default="mgdl", choices=[
                     ["mgdl", "librelink.units_mgdl"], ["mmoll", "librelink.units_mmoll"],
                 ]),
                 field("bands", "librelink.show_bands", kind="bool", default=False),
                 field("sparkline", "librelink.show_sparkline", kind="bool", default=True),
                 field("pill", "librelink.show_pill", kind="bool", default=True),
             ]),
        dict(type="librelink.tir", label="librelink.tir_widget", icon="target", w=4, h=4,
             may=["librelink.refresh"], needs=["email", "password"], fields=[
                 field("period", "librelink.period", kind="select", default="day", choices=[
                     ["day", "librelink.period_day"], ["week", "librelink.period_week"],
                 ]),
             ]),
        dict(type="librelink.stat", label="librelink.stat_widget", icon="chart", w=4, h=2,
             may=["librelink.refresh"], needs=["email", "password"], fields=[
                 field("mode", "librelink.mode", kind="select", default="latest", choices=[
                     ["latest", "librelink.glucose"], ["gmi", "librelink.gmi_label"],
                     ["tir", "librelink.time_in_range"], ["hypos", "librelink.hypos"],
                     ["hypers", "librelink.hypers"],
                 ]),
                 field("period", "librelink.period", kind="select", default="day", choices=[
                     ["day", "librelink.period_day"], ["week", "librelink.period_week"],
                 ]),
             ]),
    ]

    presets = [
    ]

    # -- lifecycle ---------------------------------------------------------

    def _creds(self):
        email = str(self.config.get("email") or "").strip()
        password = str(self.config.get("password") or "")
        return email, password

    def _thresholds(self):
        keys = {
            "severeLow": "band_severe_low",
            "low": "band_low",
            "high": "band_high",
            "veryHigh": "band_very_high",
        }
        try:
            values = {key: int(self.config.get(setting)) for key, setting in keys.items()}
        except (TypeError, ValueError):
            return dict(DEFAULT_THRESHOLDS)
        ordered = [values["severeLow"], values["low"], values["high"], values["veryHigh"]]
        if not (0 < ordered[0] < ordered[1] < ordered[2] < ordered[3] < 1000):
            return dict(DEFAULT_THRESHOLDS)
        return values

    def _band_colors(self):
        keys = {
            "severeLow": "color_severe_low",
            "low": "color_low",
            "in": "color_in",
            "high": "color_high",
            "veryHigh": "color_very_high",
        }
        out = {}
        for key, setting in keys.items():
            raw = str(self.config.get(setting) or "").strip()
            out[key] = raw if re.fullmatch(r"#[0-9a-fA-F]{3,8}", raw) else DEFAULT_BAND_COLORS[key]
        return out

    async def start(self):
        self._token = None
        self._token_expires = 0
        self._user_id = None
        self._patient_id = None
        self._api_url = _api_url_for_region(self.config.get("region"))
        self._version = BUNDLED_INFO["latest"]
        self._product = DEFAULT_PRODUCT
        saved = await self.storage.get("session", {}) or {}
        if saved.get("token"):
            self._token = saved.get("token")
            self._token_expires = int(saved.get("expires") or 0)
            self._user_id = saved.get("userId")
            self._patient_id = saved.get("patientId")
            self._api_url = saved.get("apiUrl") or self._api_url
            self._version = saved.get("version") or self._version
        last = await self.storage.get("last_state")
        self.publish(last if isinstance(last, dict) else {"available": False})

    async def configure(self):
        email, _password = self._creds()
        fingerprint = email.lower()
        previous = await self.storage.get("config_email", "")
        if previous and previous != fingerprint:
            await self.storage.delete("session")
            await self.storage.delete("readings_v1")
            await self.storage.delete("last_state")
            self._token = None
            self._user_id = None
            self._patient_id = None
            self.publish({"available": False})
        await self.storage.set("config_email", fingerprint)
        try:
            self.refresh()
        except Exception:
            pass

    def status(self):
        email, password = self._creds()
        if not email:
            return ("warn", self.t("librelink.missing_email"), "email")
        if not password:
            return ("warn", self.t("librelink.missing_password"), "password")
        if self.error:
            return ("error", str(self.error)[:200])
        return None

    @action("refresh", "librelink.refresh", icon="refresh", short="librelink.refresh")
    async def refresh_data(self):
        self.refresh()

    # -- version handling (port of version-resolver.ts) --------------------

    async def _version_info(self, force=False):
        cached = await self.storage.get("version_cache", {}) or {}
        fetched_at = int(cached.get("fetchedAt") or 0)
        info = _valid_info(cached.get("info"))
        if info and not force and time.time() - fetched_at < 6 * 3600:
            return info
        for url in REMOTE_VERSION_URLS:
            try:
                async with self.http.get(
                    url, headers={"accept": "application/json"}
                ) as answer:
                    if answer.status == 200:
                        body = await read_capped(answer, 65536)
                        parsed = _valid_info(json.loads(body.decode("utf-8", "replace")))
                        if parsed:
                            await self.storage.set(
                                "version_cache", {"info": parsed, "fetchedAt": int(time.time())}
                            )
                            return parsed
            except Exception:
                continue
        return info or BUNDLED_INFO

    async def _resolve_version(self, force=False):
        info = await self._version_info(force=force)
        if not force and self._version and self._version != BUNDLED_INFO["latest"]:
            # A version already proven in this install wins over the file.
            pass
        elif info:
            self._version = info["latest"]
            self._product = info.get("product") or self._product
        return self._version

    def _ladder(self, info, tried):
        out = []
        for candidate in [self._version] + list(info.get("ladder") or []) + BUNDLED_INFO["ladder"]:
            if candidate and VERSION_RE.match(str(candidate)) and candidate not in tried and candidate not in out:
                out.append(candidate)
        return out

    async def _next_version(self, tried):
        info = await self._version_info(force=True)
        self._product = info.get("product") or self._product
        ladder = self._ladder(info, tried)
        # The blocked current version is excluded by the caller via `tried`.
        return ladder[0] if ladder else None

    # -- HTTP layer ---------------------------------------------------------

    async def _raw(self, method, path, body=None, extra_headers=None, auth=True):
        headers = {
            "product": self._product,
            "version": self._version,
            "content-type": "application/json",
        }
        if extra_headers:
            headers.update(extra_headers)
        if auth and self._token:
            headers["Authorization"] = "Bearer " + self._token
        url = self._api_url.rstrip("/") + "/" + path
        last = (0, {}, "")
        for attempt in range(3):
            kwargs = {"headers": headers}
            if body is not None:
                kwargs["json"] = body
            async with self.http.request(method, url, **kwargs) as answer:
                raw = await read_capped(answer, 2_000_000)
                text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
                try:
                    payload = json.loads(text) if text else {}
                except ValueError:
                    payload = {}
                if answer.status in (429, 430) and attempt < 2:
                    retry_after = answer.headers.get("Retry-After") if answer.headers else None
                    try:
                        wait = min(float(retry_after), 20.0) if retry_after else min(2.0 ** attempt * 2, 20.0)
                    except (TypeError, ValueError):
                        wait = 2.0
                    await asyncio.sleep(wait)
                    last = (answer.status, payload if isinstance(payload, dict) else {}, text)
                    continue
                return answer.status, payload if isinstance(payload, dict) else {}, text
        return last

    async def _save_session(self):
        await self.storage.set("session", {
            "token": self._token,
            "expires": self._token_expires,
            "userId": self._user_id,
            "patientId": self._patient_id,
            "apiUrl": self._api_url,
            "version": self._version,
        })

    async def _clear_session(self):
        self._token = None
        self._token_expires = 0
        await self._save_session()

    async def _request(self, method, path, body=None, extra_headers=None):
        status, payload, text = await self._raw(method, path, body, extra_headers)
        if _is_version_blocked(status, text):
            raise _VersionBlocked(text[:200])
        if _is_token_error(status, text):
            await self._clear_session()
            await self._ensure_token()
            status, payload, text = await self._raw(method, path, body, extra_headers)
            if _is_version_blocked(status, text):
                raise _VersionBlocked(text[:200])
            if _is_token_error(status, text):
                raise RuntimeError(self.t("librelink.session_error"))
        if status >= 400:
            raise RuntimeError("{} {}: {}".format(method, status, text[:200]))
        return payload

    def _account_headers(self):
        if self._user_id:
            digest = hashlib.sha256(str(self._user_id).encode("utf-8")).hexdigest()
            return {"Account-Id": digest}
        return {}

    # -- login / region ------------------------------------------------------

    async def _region_url(self, region):
        status, payload, _text = await self._raw(
            "GET", "llu/config/country?country=DE", auth=False
        )
        if status != 200:
            raise RuntimeError(self.t("librelink.region_error"))
        regional = ((payload.get("data") or {}).get("regionalMap") or {})
        for key in (region, str(region).upper(), str(region).lower()):
            entry = regional.get(key)
            if entry and entry.get("lslApi"):
                return entry["lslApi"]
        raise RuntimeError(self.t("librelink.region_error"))

    async def _login_once(self, redirected=False):
        email, password = self._creds()
        status, payload, text = await self._raw(
            "POST", "llu/auth/login", {"email": email, "password": password}, auth=False
        )
        if _is_version_blocked(status, text):
            raise _VersionBlocked(text[:200])
        if status >= 400:
            raise RuntimeError(self.t("librelink.login_failed", status=status, detail=text[:160]))
        body_status = payload.get("status")
        if body_status == 2:
            raise RuntimeError(self.t("librelink.invalid_credentials"))
        if body_status == 4:
            raise RuntimeError(self.t("librelink.account_action"))
        data = payload.get("data") or {}
        if data.get("redirect") and not redirected:
            self._api_url = await self._region_url(data.get("region"))
            return await self._login_once(redirected=True)
        ticket = data.get("authTicket") or {}
        if not ticket.get("token"):
            raise RuntimeError(self.t("librelink.login_failed", status=status, detail=text[:160]))
        self._token = ticket["token"]
        expires = int(ticket.get("expires") or 0)
        self._token_expires = expires // 1000 if expires > 1e11 else expires
        user = data.get("user") or {}
        self._user_id = user.get("id") or self._user_id
        await self._save_session()

    async def _ensure_token(self):
        if self._token and self._token_expires > time.time() + 60:
            return
        await self._resolve_version()
        tried = []
        while True:
            try:
                await self._login_once()
                return
            except _VersionBlocked:
                tried.append(self._version)
                nxt = await self._next_version(tried)
                if not nxt:
                    raise RuntimeError(self.t("librelink.version_blocked", versions=", ".join(tried)))
                self._version = nxt
                await self._clear_session()

    # -- data ------------------------------------------------------------------

    async def _patient(self):
        configured = str(self.config.get("patient") or "").strip()
        if configured:
            return configured
        if self._patient_id:
            return self._patient_id
        payload = await self._request("GET", "llu/connections", extra_headers=self._account_headers())
        connections = (payload.get("data") or [])
        if not connections:
            raise RuntimeError(self.t("librelink.no_connection"))
        self._patient_id = connections[0].get("patientId")
        await self._save_session()
        return self._patient_id

    async def _graph_once(self):
        patient_id = await self._patient()
        payload = await self._request(
            "GET",
            "llu/connections/{}/graph".format(patient_id),
            extra_headers=self._account_headers(),
        )
        return payload.get("data") or {}

    async def _fetch_graph(self):
        tried = []
        while True:
            try:
                await self._ensure_token()
                return await self._graph_once()
            except _VersionBlocked:
                tried.append(self._version)
                nxt = await self._next_version(tried)
                if not nxt:
                    raise RuntimeError(self.t("librelink.version_blocked", versions=", ".join(tried)))
                self._version = nxt
                await self._clear_session()

    @staticmethod
    def _parse_reading(raw):
        if not isinstance(raw, dict):
            return None
        value = raw.get("ValueInMgPerDl")
        ts = _parse_ts(raw.get("Timestamp"))
        if value is None or ts is None:
            return None
        try:
            trend = int(raw.get("TrendArrow") or 0)
        except (TypeError, ValueError):
            trend = 0
        return ts, int(round(float(value))), trend

    async def poll(self):
        email, password = self._creds()
        if not email or not password:
            return {"available": False}
        graph = await self._fetch_graph()
        connection = graph.get("connection") or {}
        thresholds = self._thresholds()
        colors = self._band_colors()
        lo, hi = thresholds["low"], thresholds["high"]

        stored = await self.storage.get("readings_v1", []) or []
        by_ts = {}
        for row in stored:
            try:
                by_ts[int(row[0])] = [int(row[0]), int(row[1]), int(row[2]) if len(row) > 2 else 0]
            except (TypeError, ValueError, IndexError):
                continue
        for raw in graph.get("graphData") or []:
            parsed = self._parse_reading(raw)
            if parsed:
                by_ts[parsed[0]] = list(parsed)
        latest_parsed = self._parse_reading(connection.get("glucoseMeasurement"))
        if latest_parsed:
            by_ts[latest_parsed[0]] = list(latest_parsed)

        now = int(time.time())
        cutoff = now - HISTORY_SECONDS
        readings = [by_ts[t] for t in sorted(by_ts) if t >= cutoff]
        await self.storage.set("readings_v1", readings)

        tuples = [(t, v, tr) for (t, v, tr) in readings]
        day = _window(tuples, now, 86400)
        week = _window(tuples, now, 7 * 86400)
        gmi_window = _window(tuples, now, 14 * 86400)
        gmi_stats = _stats(gmi_window, thresholds)
        days_covered = 0.0
        if len(gmi_window) > 1:
            days_covered = round((gmi_window[-1][0] - gmi_window[0][0]) / 86400, 1)

        latest_row = latest_parsed or (tuples[-1] if tuples else None)
        latest = None
        if latest_row:
            trend = latest_row[2] if 0 <= latest_row[2] < len(TREND_NAMES) else 0
            latest = {
                "value": latest_row[1],
                "trend": trend,
                "trendName": TREND_NAMES[trend],
                "at": latest_row[0],
                "isLow": latest_row[1] < lo,
                "isHigh": latest_row[1] > hi,
            }

        series = day
        if len(series) > 720:
            step = math.ceil(len(series) / 720)
            series = series[::step]
            if day and series[-1] != day[-1]:
                series.append(day[-1])

        state = {
            "available": bool(readings),
            "updatedAt": now,
            "patient": connection.get("firstName"),
            "latest": latest,
            "range": {"low": lo, "high": hi},
            "bandsConfig": {"thresholds": thresholds, "colors": colors},
            "readings": [{"t": t, "v": v} for (t, v) in series],
            "day": _stats(day, thresholds),
            "week": _stats(week, thresholds),
            "gmi": {"value": gmi_stats["gmi"], "mean": gmi_stats["mean"],
                    "count": gmi_stats["count"], "days": days_covered, "hours": gmi_stats["hours"]},
            "events": {
                "day": _episodes(day, lo, hi),
                "week": _episodes(week, lo, hi),
            },
        }
        await self.storage.set("last_state", state)
        return state
