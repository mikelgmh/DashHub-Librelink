const D = window.DashHub;
const { html, state, registerWidget, run, Key, Empty, Icon, t } = D;

const TRENDS = ["", "↓", "↘", "→", "↗", "↑"];
const TREND_ANGLE = { 1: 90, 2: 45, 3: 0, 4: -45, 5: -90 };
const ARROW_D = "M31 50H68M54 35L69 50L54 65";
const COOKIE_D = (() => {
	let d = "";
	for (let i = 0; i <= 180; i++) {
		const a = (i / 180) * 2 * Math.PI;
		const r = 46 + 3 * Math.cos(9 * a);
		d += (i ? "L" : "M") + (50 + r * Math.cos(a)).toFixed(2) + " " + (50 + r * Math.sin(a)).toFixed(2);
	}
	return d + "Z";
})();

function loc() {
	try {
		return D.locale ? D.locale() : undefined;
	} catch (e) {
		return undefined;
	}
}

function nowS() {
	return D.now ? D.now() : Date.now() / 1000;
}

function unitsOf(w) {
	return w && w.units === "mmoll" ? "mmoll" : "mgdl";
}

function conv(v, units) {
	return units === "mmoll" ? v / 18 : v;
}

function fmt(v, units) {
	if (v == null || !isFinite(v)) return "–";
	return units === "mmoll" ? conv(v, units).toFixed(1) : String(Math.round(v));
}

function unitLabel(units) {
	return units === "mmoll" ? "mmol/L" : "mg/dL";
}

function hm(at) {
	const d = new Date(at * 1000);
	return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
}

function clock(at) {
	try {
		return new Date(at * 1000).toLocaleTimeString(loc(), { hour: "2-digit", minute: "2-digit" });
	} catch (e) {
		return "";
	}
}

function ago(at) {
	const s = Math.round(nowS() - at);
	if (!(s >= 0)) return t("librelink.now");
	if (s < 60) return t("librelink.seconds_ago", { count: s });
	const m = Math.round(s / 60);
	if (m < 60) return t("librelink.minutes_ago", { count: m });
	return t("librelink.hours_ago", { count: Math.round(m / 60) });
}

function dateLabel(at) {
	const d = new Date(at * 1000);
	const n = new Date(nowS() * 1000);
	const time = clock(at);
	if (d.toDateString() === n.toDateString()) return time;
	try {
		return d.toLocaleDateString(loc(), { day: "numeric", month: "short" }) + " " + time;
	} catch (e) {
		return time;
	}
}

function gmiPeriod(s) {
	const g = (s && s.gmi) || {};
	const hours = isFinite(g.hours) ? g.hours : (g.days || 0) * 24;
	if (hours < 48) return t("librelink.period_hours", { count: Math.max(1, Math.round(hours)) });
	return t("librelink.period_days", { count: Math.max(1, Math.round(hours / 24)) });
}

const PER_STATE_KEY = { "8h": "h8", day: "day", week: "week" };

function periodLabel(s, key) {
	const st = (s && (s[PER_STATE_KEY[key] || key] || s.day)) || null;
	const hours = st && isFinite(st.hours) ? st.hours : key === "week" ? 168 : 24;
	if (key === "week") {
		const days = Math.max(1, Math.round(hours / 24));
		return days === 1 ? t("librelink.period_day_singular") : t("librelink.period_days", { count: days });
	}
	return t("librelink.period_hours", { count: Math.max(1, Math.round(hours)) });
}

function isStale(s) {
	const at = s && s.latest && s.latest.at;
	if (!at) return false;
	return nowS() - at > (s.staleAfterSec || 600);
}

function stalePill(s) {
	return (
		isStale(s) &&
		html`<span class="librelink-pill librelink-stalepill">${t("librelink.stale")} · ${ago(s.latest.at)}</span>`
	);
}

function insufficientPill(cond) {
	return (
		cond &&
		html`<span class="librelink-pill librelink-stalepill">${t("librelink.insufficient_data")}</span>`
	);
}

function sparkline(points, lo, hi, color, showBands, bandLines, bandSegs) {
	if (points.length < 1) return null;
	const vs = points.map((p) => p.v);
	const mn = Math.min(...vs, lo) - 18;
	const mx = Math.max(...vs, hi) + 18;
	const X = (i) => (points.length < 2 ? 150 : (i * 300) / (points.length - 1)).toFixed(1);
	const Y = (v) => (112 - ((v - mn) * 104) / (mx - mn)).toFixed(1);
	const pts = points.map((p, i) => X(i) + "," + Y(p.v)).join(" ");
	const last = points[points.length - 1];
	const single = color || "var(--accent-hi)";
	const segMode = !color && bandSegs && bandSegs.length === 5;
	let body = [];
	const bandIdx = (v) =>
		!bandSegs ? 2 : v <= bandSegs[0].max ? 0 : v < bandSegs[1].max ? 1 : v <= bandSegs[2].max ? 2 : v < bandSegs[3].max ? 3 : 4;
	if (segMode && points.length > 1) {
		const runs = [];
		let cur = [points[0]];
		let curBand = bandIdx(points[0].v);
		for (let i = 1; i < points.length; i++) {
			const b = bandIdx(points[i].v);
			if (b !== curBand) {
				cur.push(points[i]);
				runs.push({ band: curBand, pts: cur });
				cur = [points[i - 1], points[i]];
				curBand = b;
			} else {
				cur.push(points[i]);
			}
		}
		runs.push({ band: curBand, pts: cur });
		for (const r of runs) {
			const c = bandSegs[r.band].c;
			const startIdx = points.indexOf(r.pts[0]);
			const rp = r.pts.map((p, j) => X(startIdx + j) + "," + Y(p.v)).join(" ");
			const x0 = X(startIdx);
			const x1 = X(startIdx + r.pts.length - 1);
			body.push(html`<polygon key=${"f" + startIdx} points=${x0 + ",120 " + rp + " " + x1 + ",120"} fill=${c} opacity="0.14" />`);
			body.push(
				html`<polyline key=${"l" + startIdx} points=${rp} fill="none" stroke=${c} stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke" />`
			);
		}
	} else {
		body = [
			html`<polygon key="f" points=${"0,120 " + pts + " 300,120"} fill=${single} opacity="0.16" />`,
			html`<polyline key="l" points=${pts} fill="none" stroke=${single} stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke" />`,
		];
	}
	const lines = [];
	if (showBands && bandLines) {
		for (const b of bandLines) {
			if (b.v < mn || b.v > mx) continue;
			lines.push(
				html`<line key=${b.k} x1="0" x2="300" y1=${Y(b.v)} y2=${Y(b.v)} stroke=${b.c} stroke-width="1" stroke-dasharray="4 4" opacity="0.55" vector-effect="non-scaling-stroke" />`
			);
			lines.push(
				html`<text key=${b.k + "t"} x="296" y=${parseFloat(Y(b.v)) - 3} text-anchor="end" class="librelink-axislabel" fill=${b.c}>${b.t}</text>`
			);
		}
	}
	const lastColor = segMode ? bandSegs[bandIdx(last.v)].c : single;
	return html`
		<svg class="librelink-art" viewBox="0 0 300 120" preserveAspectRatio="none" aria-hidden="true">
			${lines}${body}
			<circle cx=${X(points.length - 1)} cy=${Y(last.v)} r="4" fill=${lastColor} />
		</svg>
	`;
}

const BAND_DEFAULTS = {
	thresholds: { severeLow: 55, low: 70, high: 180, veryHigh: 250 },
	colors: { severeLow: "#d33b36", low: "#3284d0", in: "#158d57", high: "#c5770f", veryHigh: "#d33b36" },
};

function onColor(hex) {
	const m = /^#([0-9a-f]{6})$/i.exec(hex || "");
	if (!m) return "#fff";
	const n = parseInt(m[1], 16);
	const lum = (0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
	return lum > 0.6 ? "#1d1b1c" : "#fff";
}

function bandsConfig(s) {
	const bc = (s && s.bandsConfig) || {};
	return {
		thresholds: { ...BAND_DEFAULTS.thresholds, ...(bc.thresholds || {}) },
		colors: { ...BAND_DEFAULTS.colors, ...(bc.colors || {}) },
	};
}

function patientState(root, w) {
	if (!root) return root;
	const sel = w && w.patient;
	if (sel == null || sel === "") return root;
	return root["librelink_p" + sel] || { available: false };
}

function patientChip(s) {
	return s && s.patient && s.patients && s.patients.length > 1
		? html`<span class="librelink-pill librelink-patientchip">${s.patient}</span>`
		: "";
}

function statusOf(value, th, co) {
	if (value <= th.severeLow) return { text: t("librelink.state_severe_low"), color: co.severeLow };
	if (value < th.low) return { text: t("librelink.state_low"), color: co.low };
	if (value <= th.high) return { text: t("librelink.in_range"), color: co.in };
	if (value < th.veryHigh) return { text: t("librelink.state_high"), color: co.high };
	return { text: t("librelink.state_very_high"), color: co.veryHigh };
}

function refresh(w) {
	run(w, "librelink.refresh");
}

function Big({ w }) {
	const s = patientState(state.value.librelink, w);
	if (!s || !s.available || !s.latest) {
		return html`<${Empty} icon="pulse" title=${t("librelink.no_data")} hint=${t("librelink.setup_hint")} />`;
	}
	const units = unitsOf(w);
	const lo = w.low > 0 ? +w.low : s.range.low;
	const hi = w.high > 0 ? +w.high : s.range.high;
	const hours = parseInt(w.hours || "8", 10) || 8;
	const color = w.color || null;
	const latest = s.latest;
	const points = (s.readings || [])
		.filter((r) => r.t >= latest.at - hours * 3600)
		.map((r) => ({ v: conv(r.v, units), t: r.t }));
	const bc = bandsConfig(s);
	const thEff = { ...bc.thresholds, low: lo, high: hi };
	const st = statusOf(latest.value, thEff, bc.colors);
	const bandLines = [
		{ k: "severeLow", v: conv(thEff.severeLow, units), c: bc.colors.severeLow, t: fmt(thEff.severeLow, units) },
		{ k: "low", v: conv(lo, units), c: bc.colors.low, t: fmt(lo, units) },
		{ k: "high", v: conv(hi, units), c: bc.colors.high, t: fmt(hi, units) },
		{ k: "veryHigh", v: conv(thEff.veryHigh, units), c: bc.colors.veryHigh, t: fmt(thEff.veryHigh, units) },
	];
	const bandSegs = [
		{ max: conv(thEff.severeLow, units), c: bc.colors.severeLow },
		{ max: conv(lo, units), c: bc.colors.low },
		{ max: conv(hi, units), c: bc.colors.in },
		{ max: conv(thEff.veryHigh, units), c: bc.colors.high },
		{ max: Infinity, c: bc.colors.veryHigh },
	];
	const showSpark = w.sparkline !== false;
	let timeTicks = [];
	if (showSpark && points.length > 1) {
		const t0 = points[0].t;
		const t1 = points[points.length - 1].t;
		const span = t1 - t0;
		if (span > 0) {
			const steps = [1800, 3600, 7200, 10800, 14400, 21600, 43200, 86400];
			const step = steps.find((s) => span / s <= 5) || 86400;
			const d0 = new Date(t0 * 1000);
			const midnight = new Date(d0.getFullYear(), d0.getMonth(), d0.getDate()).getTime() / 1000;
			let tt = midnight + Math.ceil((t0 - midnight) / step) * step;
			const ticks = [t0];
			while (tt < t1) {
				if (tt - t0 >= span * 0.12 && t1 - tt >= span * 0.12) ticks.push(tt);
				tt += step;
			}
			ticks.push(t1);
			timeTicks = ticks.map((tk) => ({ t: tk, pct: ((tk - t0) / span) * 100 }));
		}
	}
	return html`
		<${Key} class=${"librelink-big" + (showSpark ? "" : " librelink-nospark") + (isStale(s) ? " librelink-is-stale" : "")} label=${t("librelink.big_widget")} onPress=${() => refresh(w)}>
			<div class="librelink-top">
				<span class="librelink-title">${t("librelink.big_widget")}</span>
				${patientChip(s)}
				${w.pill !== false && !isStale(s) && html`<span class="librelink-pill" style=${{ color: st.color, background: st.color + "2e" }}>${st.text}</span>`}
				${stalePill(s)}
				<span class="librelink-period">${ago(latest.at)}</span>
			</div>
			${showSpark && sparkline(points, conv(lo, units), conv(hi, units), color, w.bands !== false, bandLines, bandSegs)}
			${timeTicks.length > 1 &&
			html`<div class="librelink-charttimes">${timeTicks.map(
				(tk, i) =>
					html`<span key=${tk.t} class=${"librelink-charttime" + (i === 0 ? " first" : i === timeTicks.length - 1 ? " last" : " mid")} style=${{ left: tk.pct + "%" }}>${hm(tk.t)}</span>`
			)}</div>`}
		<//>
	`;
}

function Tir({ w }) {
	const s = patientState(state.value.librelink, w);
	const perKey = ["8h", "day", "week"].includes(w.period) ? w.period : "8h";
	const per = s && (s[PER_STATE_KEY[perKey]] || s.day);
	if (!s || !s.available || !per || !per.count) {
		return html`<${Empty} icon="target" title=${t("librelink.no_data")} hint=${t("librelink.setup_hint")} />`;
	}
	const bc = bandsConfig(s);
	const cols = bc.colors;
	const label = periodLabel(s, perKey);
	if (per.reliable === false) {
		return html`<${Empty} icon="target" title=${t("librelink.insufficient_data")} hint=${label} />`;
	}
	const bands = per.bands || {};
	const defs = [
		{ k: "severeLow", c: cols.severeLow },
		{ k: "low", c: cols.low },
		{ k: "in", c: cols.in },
		{ k: "high", c: cols.high },
		{ k: "veryHigh", c: cols.veryHigh },
	];
	const present = defs.filter((b) => (bands[b.k] || 0) > 0);
	const gap = present.length > 1 ? 6 : 0;
	const total = 100 - gap * present.length;
	let acc = 0;
	const arcs = present.map((b) => {
		const pct = Math.max(0, Math.min(100, bands[b.k] || 0));
		const draw = (pct / 100) * total;
		const off = -acc;
		acc += draw + gap;
		return html`<circle key=${b.k} cx="60" cy="60" r="48" pathLength="100" fill="none" stroke=${b.c} stroke-width="12" stroke-linecap="round" stroke-dasharray=${draw.toFixed(2) + " " + (100 - draw).toFixed(2)} stroke-dashoffset=${off.toFixed(2)} />`;
	});
	const pillDefs = [
		{ k: "severeLow", label: t("librelink.state_severe_low"), c: cols.severeLow },
		{ k: "low", label: t("librelink.state_low"), c: cols.low },
		{ k: "high", label: t("librelink.state_high"), c: cols.high },
		{ k: "veryHigh", label: t("librelink.state_very_high"), c: cols.veryHigh },
	];
	const pills = pillDefs
		.filter((b) => (bands[b.k] || 0) > 0)
		.map(
			(b) =>
				html`<span key=${b.k} class="librelink-ringpill" style=${{ background: b.c, color: onColor(b.c) }}>${b.label} ${bands[b.k]}%</span>`
		);
	return html`
		<${Key} class=${"librelink-tir" + (isStale(s) ? " librelink-is-stale" : "") + (per.reliable === false ? " librelink-insufficient" : "")} label=${t("librelink.time_in_range")} onPress=${() => refresh(w)}>
			<div class="librelink-top">
				<span class="librelink-title">${t("librelink.time_in_range")}</span>
				${patientChip(s)}
				${stalePill(s)}
				<span class="librelink-period">${label}</span>
			</div>
			<svg class="librelink-ring" viewBox="0 0 120 120" aria-hidden="true">
				<g transform="rotate(-90 60 60)">${arcs}</g>
				<text x="60" y="69" text-anchor="middle" class="librelink-ringpct" fill="var(--text)">${per.tir}%</text>
			</svg>
			${pills.length > 0 && html`<div class="librelink-ringlegend">${pills}</div>`}
		<//>
	`;
}

function Stat({ w }) {
	const s = patientState(state.value.librelink, w);
	if (!s || !s.available) {
		return html`<${Empty} icon="chart" title=${t("librelink.no_data")} hint=${t("librelink.setup_hint")} />`;
	}
	const mode = ["latest", "gmi", "tir", "hypos", "hypers"].includes(w.mode) ? w.mode : "latest";
	const perKey = ["8h", "day", "week"].includes(w.period) ? w.period : "8h";
	if (mode === "latest") {
		const l = s.latest;
		const bc = bandsConfig(s);
		const th = bc.thresholds;
		const ageMin = l ? Math.floor((nowS() - l.at) / 60) : 999;
		const stale = !l || isStale(s);
		const bcCol = !l
			? null
			: l.value <= th.severeLow
				? bc.colors.severeLow
				: l.value < th.low
					? bc.colors.low
					: l.value <= th.high
						? bc.colors.in
						: l.value < th.veryHigh
							? bc.colors.high
							: bc.colors.veryHigh;
		const stCol = stale ? "var(--raise)" : bcCol;
		const stText = !l
			? t("librelink.no_data")
			: stale
				? `${t("librelink.stale")} · ${ago(l.at)}`
				: l.value <= th.severeLow
					? t("librelink.state_severe_low")
					: l.value < th.low
						? t("librelink.state_low")
						: l.value <= th.high
							? t("librelink.in_range")
							: l.value < th.veryHigh
								? t("librelink.state_high")
								: t("librelink.state_very_high");
		const angle = !stale && l && TREND_ANGLE[l.trend] != null ? TREND_ANGLE[l.trend] : null;
		return html`
			<${Key} class=${"librelink-big librelink-stat librelink-statlatest" + (stale ? " librelink-is-stale" : "")} label=${t("librelink.glucose")} onPress=${() => refresh(w)}>
				<div class="librelink-info">
					<span class="librelink-title">${t("librelink.glucose")}</span>
					<span class="librelink-value" data-fit="0.6">${l ? fmt(l.value, "mgdl") : "–"}<small>mg/dL</small></span>
					<span class="librelink-pill" style=${{ background: stCol, color: stale ? "var(--text)" : "#fff" }}>${stText}</span>
				</div>
				<div class="librelink-badge" role="img" aria-label=${angle == null ? t("librelink.no_trend") : t("librelink.trend")}>
					<svg viewBox="0 0 100 100" aria-hidden="true">
						<path d=${COOKIE_D} fill=${stCol} />
						<g class="librelink-badge-arrows" style=${{ transform: angle == null ? "none" : "rotate(" + angle + "deg)" }}>
							<path d=${angle == null ? "M38 50h24" : ARROW_D} />
						</g>
					</svg>
				</div>
			<//>
		`;
	}
	const insufficient =
		(mode === "gmi" && s.gmi && s.gmi.reliable === false) ||
		(mode === "tir" && s[PER_STATE_KEY[perKey]] && s[PER_STATE_KEY[perKey]].reliable === false) ||
		((mode === "hypos" || mode === "hypers") &&
			s[PER_STATE_KEY[perKey]] &&
			s[PER_STATE_KEY[perKey]].reliable === false);
	if (insufficient) {
		return html`<${Empty} icon="chart" title=${t("librelink.insufficient_data")} hint=${mode === "gmi" ? gmiPeriod(s) : periodLabel(s, perKey)} />`;
	}
	let title = t("librelink.glucose");
	let value = "–";
	let sub = "";
	let subNode = null;
	let valueNode = null;
	if (mode === "gmi") {
		title = t("librelink.gmi_label");
		const g = s.gmi || {};
		value = g.value == null ? "–" : g.value + "%";
		sub = gmiPeriod(s);
		subNode = html`<span class="librelink-gmimean"> · ${t("librelink.mean")} ${g.mean == null ? "–" : g.mean} mg/dL</span>`;
	} else if (mode === "tir") {
		title = t("librelink.time_in_range");
		const per = s[PER_STATE_KEY[perKey]] || s.day || {};
		value = per.tir == null ? "–" : per.tir + "%";
		sub = periodLabel(s, perKey);
	} else if (mode === "hypos" || mode === "hypers") {
		const hypo = mode === "hypos";
		title = t(hypo ? "librelink.hypos" : "librelink.hypers");
		const ev = (s.events && (s.events[PER_STATE_KEY[perKey]] || s.events.day)) || {};
		const n = hypo ? ev.hypos : ev.hypers;
		value = n == null ? "–" : String(n);
		const last = hypo ? ev.lastLow : ev.lastHigh;
		sub = periodLabel(s, perKey) + (last ? " · " + fmt(last.value, "mgdl") + " mg/dL · " + dateLabel(last.at) : "");
	}
	return html`
		<${Key} class=${"librelink-big librelink-stat" + (isStale(s) ? " librelink-is-stale" : "") + (insufficient ? " librelink-insufficient" : "")} label=${title} onPress=${() => refresh(w)}>
			<div class="librelink-top">
				<span class="librelink-title">${title}</span>
				${patientChip(s)}${stalePill(s)}
			</div>
			<div class="librelink-main">
				<div class="librelink-valuebox">
					${valueNode || html`<span class="librelink-value" data-fit="0.6">${value}</span>`}
					<span class="librelink-sub">${sub}${subNode}</span>
				</div>
			</div>
		<//>
	`;
}

registerWidget("librelink.stat", Stat);
registerWidget("librelink.big", Big);
registerWidget("librelink.tir", Tir);
