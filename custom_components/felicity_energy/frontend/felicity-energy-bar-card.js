/* Felicity Energy bar card: day/month energy counters with a live current period. */
const CARD_TYPE = "felicity-energy-bar-card";

const COLORS = [
  "#488fc2",
  "#ff9800",
  "#f44336",
  "#4caf50",
  "#9c27b0",
  "#e91e63",
  "#00bcd4",
  "#795548",
  "#3f51b5",
  "#cddc39",
  "#ff5722",
  "#607d8b",
];

const STRINGS = {
  en: { no_data: "No data yet", unit: "kWh" },
  de: { no_data: "Noch keine Daten", unit: "kWh" },
  zh: { no_data: "暂无数据", unit: "kWh" },
};

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function niceMax(value) {
  if (!(value > 0)) return 1;
  const exponent = Math.floor(Math.log10(value));
  const base = 10 ** exponent;
  const fraction = value / base;
  let nice;
  if (fraction <= 1) nice = 1;
  else if (fraction <= 2) nice = 2;
  else if (fraction <= 2.5) nice = 2.5;
  else if (fraction <= 5) nice = 5;
  else nice = 10;
  return nice * base;
}

class FelicityEnergyBarCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._stats = null;
    this._hidden = new Set();
    this._timer = null;
    this._observer = null;
    this._built = false;
    this._lastKey = "";
    this._chartWidth = 0;
  }

  static getStubConfig() {
    return { title: "Energy", period: "day", periods: 7, entities: [] };
  }

  setConfig(config) {
    if (!config || !Array.isArray(config.entities) || !config.entities.length) {
      throw new Error("entities is required");
    }
    this._config = config;
    this._stats = null;
    this._hidden = new Set();
    this._lastKey = "";
    if (this._built) this._render();
    if (this._hass && this.isConnected) this._fetch();
  }

  set hass(hass) {
    this._hass = hass;
    const key = this._valueKey();
    if (!this._built || key !== this._lastKey) {
      this._lastKey = key;
      this._render();
    }
  }

  connectedCallback() {
    this._render();
    this._fetch();
    if (this._timer) clearInterval(this._timer);
    this._timer = window.setInterval(() => this._fetch(), 5 * 60 * 1000);
  }

  disconnectedCallback() {
    if (this._timer) {
      clearInterval(this._timer);
      this._timer = null;
    }
    if (this._observer) {
      this._observer.disconnect();
      this._observer = null;
    }
  }

  getCardSize() {
    return 5;
  }

  _t() {
    const language = (
      this._hass?.locale?.language ||
      this._hass?.language ||
      "en"
    ).toLowerCase();
    if (language.startsWith("zh")) return STRINGS.zh;
    return language.startsWith("de") ? STRINGS.de : STRINGS.en;
  }

  _lang() {
    return (
      this._hass?.locale?.language || this._hass?.language || "en"
    ).toLowerCase();
  }

  _entities() {
    return this._config.entities
      .map((item) => (typeof item === "string" ? { entity: item } : item))
      .filter((item) => item && item.entity);
  }

  _periodStarts() {
    const period = this._config.period === "month" ? "month" : "day";
    const fallback = period === "month" ? 12 : 7;
    const requested = Number(this._config.periods) || fallback;
    const count = Math.max(1, Math.min(24, requested));
    const now = new Date();
    const starts = [];
    for (let i = count - 1; i >= 0; i--) {
      if (period === "month") {
        starts.push(new Date(now.getFullYear(), now.getMonth() - i, 1));
      } else {
        starts.push(
          new Date(now.getFullYear(), now.getMonth(), now.getDate() - i),
        );
      }
    }
    return { period, starts };
  }

  _periodKey(date, period) {
    if (period === "month") {
      return `${date.getFullYear()}-${date.getMonth() + 1}`;
    }
    return `${date.getFullYear()}-${date.getMonth() + 1}-${date.getDate()}`;
  }

  _isCounter(entityId) {
    const state = this._hass?.states?.[entityId];
    return state?.attributes?.state_class === "total";
  }

  _liveValue(entityId) {
    const state = this._hass?.states?.[entityId];
    if (!state || state.state === "" || state.state == null) return null;
    const value = Number(state.state);
    return Number.isFinite(value) ? value : null;
  }

  _valueKey() {
    if (!this._config) return "";
    const parts = [
      this._config.period || "",
      this._config.periods || "",
      this._config.title || "",
      [...this._hidden].sort().join(","),
    ];
    for (const item of this._entities()) {
      const state = this._hass?.states?.[item.entity];
      parts.push(
        item.entity,
        state ? state.state : "",
        state?.attributes?.state_class || "",
      );
    }
    return parts.join("|");
  }

  _ensureDom() {
    if (this._built) return;
    const root = this.shadowRoot;
    root.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 16px; }
        .header { font-size: 1.1rem; font-weight: 600; margin-bottom: 4px; }
        .header:empty { display: none; }
        .chart { position: relative; width: 100%; min-height: 200px; }
        .chart svg { display: block; width: 100%; height: 200px; }
        .legend { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 8px; }
        .legend button {
          display: inline-flex; align-items: center; gap: 6px;
          border: none; background: none; padding: 2px 0; cursor: pointer;
          font: inherit; font-size: .85rem; color: var(--primary-text-color);
        }
        .legend button.off { opacity: .4; }
        .dot { width: 10px; height: 10px; border-radius: 50%; flex: none; }
        .empty { color: var(--secondary-text-color); font-size: .9rem; padding: 64px 0; text-align: center; }
        .tip {
          position: absolute; pointer-events: none; z-index: 5;
          background: var(--card-background-color, #fff);
          color: var(--primary-text-color);
          border: 1px solid var(--divider-color, #ddd);
          border-radius: 8px; padding: 8px 10px;
          box-shadow: 0 2px 8px rgba(0, 0, 0, .2);
          font-size: .82rem; white-space: nowrap;
        }
        .tip .tip-title { font-weight: 600; margin-bottom: 4px; }
        .tip .tip-row { display: flex; align-items: center; gap: 6px; line-height: 1.5; }
        .tip .tip-value { margin-left: auto; font-variant-numeric: tabular-nums; }
        .y-label, .x-label { fill: var(--secondary-text-color); font-size: 10px; }
        .grid { stroke: var(--divider-color); stroke-width: 1; opacity: .6; }
      </style>
      <ha-card>
        <div class="header"></div>
        <div class="chart"></div>
        <div class="legend"></div>
      </ha-card>`;
    this._built = true;
    this._header = root.querySelector(".header");
    this._chart = root.querySelector(".chart");
    this._legend = root.querySelector(".legend");
    this._legend.addEventListener("click", (event) => {
      const button = event.target.closest("button[data-entity]");
      if (!button) return;
      const entity = button.dataset.entity;
      if (this._hidden.has(entity)) this._hidden.delete(entity);
      else this._hidden.add(entity);
      this._lastKey = "";
      this._render();
    });
    if (typeof ResizeObserver !== "undefined") {
      this._observer = new ResizeObserver((entries) => {
        const width = Math.floor(entries[0]?.contentRect?.width || 0);
        if (width && Math.abs(width - this._chartWidth) >= 4) {
          this._chartWidth = width;
          this._render();
        }
      });
      this._observer.observe(this._chart);
    }
  }

  async _fetch() {
    if (!this._hass || !this._config || !this.isConnected) return;
    const { period, starts } = this._periodStarts();
    const ids = this._entities().map((item) => item.entity);
    const cumulative = ids.some((id) => !this._isCounter(id));
    try {
      const result = await this._hass.callWS({
        type: "recorder/statistics_during_period",
        start_time: starts[0].toISOString(),
        end_time: new Date().toISOString(),
        statistic_ids: ids,
        period,
        types: cumulative ? ["state", "change"] : ["state"],
      });
      this._stats = result || {};
    } catch (err) {
      this._stats = this._stats || {};
    }
    this._render();
  }

  _series() {
    const { period, starts } = this._periodStarts();
    const keys = starts.map((date) => this._periodKey(date, period));
    const entities = this._entities();
    const rowsByEntity = {};
    for (const item of entities) {
      const map = {};
      const rows = this._stats?.[item.entity] || [];
      for (const row of rows) {
        if (!row || row.start == null) continue;
        map[this._periodKey(new Date(row.start), period)] = row;
      }
      rowsByEntity[item.entity] = map;
    }
    const series = entities.map((item, index) => {
      const state = this._hass?.states?.[item.entity];
      const counter = this._isCounter(item.entity);
      const live = this._liveValue(item.entity);
      const rows = rowsByEntity[item.entity];
      const values = [];
      let lastState = null;
      for (let i = 0; i < keys.length; i++) {
        const row = rows[keys[i]];
        const current = i === keys.length - 1;
        let value = null;
        if (counter) {
          // Day/month counters reset at the period boundary, so their state is
          // the period's value. The current period uses the live entity state
          // because the recorder only compiles the hourly row after the hour.
          if (current && live != null) value = live;
          else if (row && typeof row.state === "number") value = row.state;
        } else {
          // Cumulative totals: use the daily/monthly change from statistics and
          // derive the current period from the live state and the last period's
          // cumulative value.
          if (!current) {
            if (row && typeof row.change === "number") value = row.change;
            if (row && typeof row.state === "number") lastState = row.state;
          } else if (live != null && lastState != null) {
            value = Math.max(0, live - lastState);
          } else if (row && typeof row.change === "number") {
            value = row.change;
          }
        }
        values.push(value);
      }
      return {
        entity: item.entity,
        name: item.name || state?.attributes?.friendly_name || item.entity,
        unit: state?.attributes?.unit_of_measurement || this._t().unit,
        color: item.color || COLORS[index % COLORS.length],
        values,
        hidden: this._hidden.has(item.entity),
      };
    });
    return { period, starts, keys, series };
  }

  _render() {
    if (!this._config) return;
    this._ensureDom();
    this._header.textContent = this._config.title || "";
    const data = this._series();
    this._renderChart(data);
    this._renderLegend(data);
  }

  _renderLegend(data) {
    this._legend.innerHTML = data.series
      .map(
        (series) =>
          `<button type="button" data-entity="${escapeHtml(series.entity)}" class="${series.hidden ? "off" : ""}">` +
          `<span class="dot" style="background:${series.color}"></span>` +
          `<span>${escapeHtml(series.name)}</span></button>`,
      )
      .join("");
  }

  _axisLabel(date, period) {
    if (period === "month") {
      const month = String(date.getMonth() + 1).padStart(2, "0");
      return `${String(date.getFullYear()).slice(2)}-${month}`;
    }
    return `${date.getMonth() + 1}/${date.getDate()}`;
  }

  _formatTick(value, top) {
    const digits = top >= 100 ? 0 : top >= 10 ? 1 : 2;
    return value.toLocaleString(undefined, { maximumFractionDigits: digits });
  }

  _renderChart(data) {
    const container = this._chart;
    const width = Math.max(
      280,
      Math.floor(container.clientWidth || this._chartWidth || 600),
    );
    const height = 200;
    const margin = { left: 44, right: 10, top: 10, bottom: 24 };
    const plotW = Math.max(40, width - margin.left - margin.right);
    const plotH = height - margin.top - margin.bottom;
    const visible = data.series.filter((series) => !series.hidden);
    let max = 0;
    for (const series of visible) {
      for (const value of series.values) {
        if (typeof value === "number" && value > max) max = value;
      }
    }
    if (!visible.length || max <= 0) {
      container.innerHTML = `<div class="empty">${escapeHtml(this._t().no_data)}</div>`;
      return;
    }
    const top = niceMax(max);
    const ticks = 4;
    const svg = [
      `<svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="img">`,
    ];
    for (let i = 0; i <= ticks; i++) {
      const value = (top * i) / ticks;
      const y = margin.top + plotH - (plotH * i) / ticks;
      svg.push(
        `<line class="grid" x1="${margin.left}" y1="${y.toFixed(1)}" x2="${width - margin.right}" y2="${y.toFixed(1)}"></line>`,
      );
      svg.push(
        `<text class="y-label" x="${margin.left - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end">${escapeHtml(this._formatTick(value, top))}</text>`,
      );
    }
    const count = data.starts.length;
    const slotW = plotW / count;
    const groupW = slotW * 0.78;
    const barW = Math.max(1, groupW / visible.length);
    const labelEvery = slotW < 30 ? 2 : 1;
    for (let i = 0; i < count; i++) {
      const slotX = margin.left + i * slotW;
      if (i % labelEvery === 0) {
        svg.push(
          `<text class="x-label" x="${(slotX + slotW / 2).toFixed(1)}" y="${height - 6}" text-anchor="middle">${escapeHtml(this._axisLabel(data.starts[i], data.period))}</text>`,
        );
      }
      visible.forEach((series, j) => {
        const value = series.values[i];
        if (typeof value !== "number" || !(value > 0)) return;
        let barH = (value / top) * plotH;
        if (barH < 1) barH = 1;
        const x = slotX + (slotW - groupW) / 2 + j * barW;
        const y = margin.top + plotH - barH;
        const barWidth = Math.max(1, barW - (barW > 3 ? 1 : 0));
        svg.push(
          `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barWidth.toFixed(1)}" height="${barH.toFixed(1)}" rx="1" fill="${series.color}"></rect>`,
        );
      });
      svg.push(
        `<rect class="hit" data-index="${i}" x="${slotX.toFixed(1)}" y="${margin.top}" width="${slotW.toFixed(1)}" height="${plotH}" fill="transparent"></rect>`,
      );
    }
    svg.push("</svg>");
    container.innerHTML = `${svg.join("")}<div class="tip" hidden></div>`;
    const tip = container.querySelector(".tip");
    const svgEl = container.querySelector("svg");
    svgEl.addEventListener("mousemove", (event) => {
      const hit = event.target.closest(".hit");
      if (!hit) {
        tip.hidden = true;
        return;
      }
      this._showTip(
        tip,
        container,
        data,
        visible,
        Number(hit.dataset.index),
        event,
      );
    });
    svgEl.addEventListener("mouseleave", () => {
      tip.hidden = true;
    });
  }

  _showTip(tip, container, data, visible, index, event) {
    const rect = container.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    const lang = this._lang();
    const date = data.starts[index];
    const title =
      data.period === "month"
        ? date.toLocaleDateString(lang, { year: "numeric", month: "long" })
        : date.toLocaleDateString(lang, {
            year: "numeric",
            month: "short",
            day: "numeric",
          });
    const rows = visible
      .map((series) => {
        const value = series.values[index];
        const text =
          typeof value === "number"
            ? `${value.toLocaleString(lang, { maximumFractionDigits: 2 })} ${series.unit}`
            : "—";
        return (
          `<div class="tip-row"><span class="dot" style="background:${series.color}"></span>` +
          `<span>${escapeHtml(series.name)}</span>` +
          `<span class="tip-value">${escapeHtml(text)}</span></div>`
        );
      })
      .join("");
    tip.innerHTML = `<div class="tip-title">${escapeHtml(title)}</div>${rows}`;
    tip.hidden = false;
    const tipW = tip.offsetWidth;
    const tipH = tip.offsetHeight;
    const left = Math.min(
      Math.max(4, x + 12),
      Math.max(4, rect.width - tipW - 4),
    );
    const topPos = Math.min(
      Math.max(4, y - tipH - 8),
      Math.max(4, rect.height - tipH - 4),
    );
    tip.style.left = `${left}px`;
    tip.style.top = `${topPos}px`;
  }
}

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE, FelicityEnergyBarCard);
}

// Home Assistant 2026.10 installs a scoped CustomElementRegistry during boot,
// after this module is imported. Register the card in every registry we see so
// the dashboard can upgrade the element.
const __registries = new Set();
function __registerCard(registry) {
  if (!registry || __registries.has(registry)) return;
  __registries.add(registry);
  try {
    if (!registry.get(CARD_TYPE)) {
      registry.define(CARD_TYPE, FelicityEnergyBarCard);
    }
  } catch (err) {
    if (!registry.get(CARD_TYPE)) {
      console.error("Failed to register the Felicity energy bar card", err);
    }
  }
}
__registerCard(customElements);
const __registerStart = performance.now();
const __registerTimer = setInterval(() => {
  __registerCard(customElements);
  if (performance.now() - __registerStart > 30000) clearInterval(__registerTimer);
}, 10);

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === CARD_TYPE)) {
  window.customCards.push({
    type: CARD_TYPE,
    name: "Felicity Energy Bars",
    description: "Daily and monthly Felicity energy counters as a bar chart",
    preview: false,
  });
}
