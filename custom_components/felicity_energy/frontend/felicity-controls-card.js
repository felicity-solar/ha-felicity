/* Felicity Energy controls card: edit, then save all changed values at once. */
const CARD_TYPE = "felicity-controls-card";

const FIELDS = [
  { key: "operated_mode", kind: "mode" },
  { key: "grid_auto_start_charge_soc", kind: "number" },
  { key: "grid_auto_exit_charge_soc", kind: "number" },
  { key: "gen_auto_start_charge_soc", kind: "number" },
  { key: "gen_auto_exit_charge_soc", kind: "number" },
  { key: "battery_max_charged_current", kind: "number" },
  { key: "battery_max_discharge_current", kind: "number" },
];

const STRINGS = {
  en: {
    title: "Settings",
    hint: "Changes are sent only when you press Save.",
    save: "Save",
    saving: "Saving…",
    saved: "Saved – reading back within 30 s",
    no_changes: "No changes - values already match",
    failed: "Save failed",
    unavailable: "unavailable",
    unknown: "unknown",
    applied: "Applied",
    not_applied: "Not applied",
    reading_back: "Reading back…",
    missing: "The control entities are not available yet.",
  },
  de: {
    title: "Einstellungen",
    hint: "Änderungen werden erst mit Speichern gesendet.",
    save: "Speichern",
    saving: "Speichern…",
    saved: "Gespeichert – Rücklesung in 30 s",
    no_changes: "Keine Änderungen - Werte stimmen bereits",
    failed: "Speichern fehlgeschlagen",
    unavailable: "nicht verfügbar",
    unknown: "unbekannt",
    applied: "Übernommen",
    not_applied: "Nicht übernommen",
    reading_back: "Rücklesung…",
    missing: "Die Steuerungs-Entities sind noch nicht verfügbar.",
  },
  zh: {
    title: "设置",
    hint: "只有点击保存后才会发送更改。",
    save: "保存",
    saving: "正在保存…",
    saved: "已保存 – 30 秒内回读",
    no_changes: "没有更改 - 数值已一致",
    failed: "保存失败",
    unavailable: "不可用",
    unknown: "未知",
    applied: "已生效",
    not_applied: "未生效",
    reading_back: "正在回读…",
    missing: "控制实体尚不可用。",
  },
};

class FelicityControlsCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._built = false;
    this._dirty = new Set();
    this._rows = new Map();
    this._saving = false;
    this._status = "";
    this._statusError = false;
    this._pending = null;
    this._pendingTimer = null;
  }

  static getStubConfig() {
    return { entry_id: "", plant_id: "", entities: {} };
  }

  setConfig(config) {
    if (!config || !config.entry_id || !config.plant_id) {
      throw new Error("entry_id and plant_id are required");
    }
    this._config = config;
    this._built = false;
    this._dirty.clear();
    this._pending = null;
    if (this._pendingTimer) {
      window.clearTimeout(this._pendingTimer);
      this._pendingTimer = null;
    }
    if (this._hass) this._build();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._built) this._build();
    else this._sync();
  }

  getCardSize() {
    return 2 + Object.keys(this._config?.entities || {}).length;
  }

  _t() {
    const base = STRINGS.en;
    const configured = this._config?.strings;
    if (configured) return { ...base, ...configured };
    const language = (
      this._hass?.locale?.language ||
      this._hass?.language ||
      "en"
    ).toLowerCase();
    if (language.startsWith("zh")) return STRINGS.zh;
    return language.startsWith("de") ? STRINGS.de : STRINGS.en;
  }

  _label(key, state) {
    return this._config?.labels?.[key] || state?.attributes?.friendly_name || key;
  }

  _entity(key) {
    const entities = this._config?.entities || {};
    return entities[key] || entities[`select_${key}`] || entities[`number_${key}`];
  }

  _state(key) {
    const id = this._entity(key);
    return id ? this._hass?.states?.[id] : undefined;
  }

  _build() {
    if (!this._hass || !this._config || this._building) return;
    this._building = true;
    const t = this._t();
    const root = this.shadowRoot;
    root.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 16px; }
        .head { display:flex; align-items:baseline; justify-content:space-between; gap:8px; }
        h3 { margin: 0 0 2px 0; font-size: 1.1rem; font-weight: 600; }
        .hint { color: var(--secondary-text-color); font-size: .85rem; margin-bottom: 12px; }
        .rows { display: flex; flex-direction: column; gap: 10px; }
        .row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; align-items: center; }
        .name { min-width: 0; overflow-wrap: anywhere; }
        .control { display: flex; align-items: center; gap: 6px; }
        input, select {
          font: inherit; color: var(--primary-text-color);
          background: var(--card-background-color, var(--secondary-background-color));
          border: 1px solid var(--divider-color); border-radius: 8px;
          padding: 6px 8px; width: 110px; text-align: right;
        }
        select { width: 190px; text-align: left; }
        input:disabled, select:disabled { opacity: .55; }
        .unit { color: var(--secondary-text-color); min-width: 18px; }
        .namevalue { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
        .value { font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; }
        .row.slider-row { display: block; }
        .row.slider-row .control { display: block; }
        input[type="range"] {
          width: 100%; margin: 6px 0 0 0; padding: 0;
          accent-color: var(--primary-color);
        }
        .actions { display:flex; align-items:center; gap: 12px; margin-top: 16px; flex-wrap: wrap; }
        @media (max-width: 520px) {
          .row { grid-template-columns: 1fr; gap: 4px; }
          .control { justify-content: flex-start; }
          input, select { width: 100%; max-width: 240px; text-align: left; }
        }
        button {
          font: inherit; font-weight: 600; cursor: pointer;
          color: var(--text-primary-color, #fff);
          background: var(--primary-color); border: none; border-radius: 8px;
          padding: 8px 18px;
        }
        button:disabled { opacity: .5; cursor: default; }
        .status { color: var(--secondary-text-color); font-size: .85rem; }
        .status.error { color: var(--error-color, #c62828); }
        .missing { color: var(--secondary-text-color); }
      </style>
      <ha-card>
        <div class="head"><h3>${t.title}</h3></div>
        <div class="hint">${t.hint}</div>
        <div class="rows"></div>
        <div class="actions">
          <button type="button" disabled>${t.save}</button>
          <span class="status"></span>
        </div>
      </ha-card>`;

    const rows = root.querySelector(".rows");
    const button = root.querySelector("button");
    const status = root.querySelector(".status");
    this._rows.clear();

    for (const field of FIELDS) {
      const entityId = this._entity(field.key);
      if (!entityId) continue;
      const state = this._hass.states[entityId];
      if (!state) continue;
      const row = document.createElement("div");
      row.className = "row";
      const name = document.createElement("div");
      name.className = "name";
      name.textContent = this._label(field.key, state);
      const control = document.createElement("div");
      control.className = "control";
      let input;
      if (field.kind === "mode") {
        input = document.createElement("select");
        const options = [...(state.attributes.options || [])];
        if (!options.includes(state.state) && state.state !== "unknown") {
          options.push(state.state);
        }
        for (const option of options) {
          const element = document.createElement("option");
          element.value = option;
          element.textContent = option;
          input.appendChild(element);
        }
        if (state.state === "unknown") {
          const element = document.createElement("option");
          element.value = "unknown";
          element.textContent = t.unknown;
          input.appendChild(element);
          input.value = "unknown";
        } else if (options.includes(state.state)) {
          input.value = state.state;
        }
        input.addEventListener("change", () => this._markDirty(field.key));
        if (state.state === "unavailable" || state.state === "unknown") {
          input.disabled = true;
        }
        control.appendChild(input);
        row.appendChild(name);
        row.appendChild(control);
        rows.appendChild(row);
        this._rows.set(field.key, { kind: field.kind, input });
        continue;
      }

      row.className = "row slider-row";
      const header = document.createElement("div");
      header.className = "namevalue";
      header.appendChild(name);
      const valueEl = document.createElement("span");
      valueEl.className = "value";
      header.appendChild(valueEl);
      const unit = state.attributes.unit_of_measurement || "";
      input = document.createElement("input");
      input.type = "range";
      const min = state.attributes.min ?? 0;
      const max = state.attributes.max ?? 100;
      const step = state.attributes.step ?? 1;
      input.min = String(min);
      input.max = String(max);
      input.step = String(step);
      const value = Number.parseFloat(state.state);
      input.value = Number.isFinite(value) ? String(value) : String(min);
      const renderValue = () => {
        valueEl.textContent = Number.isFinite(Number.parseFloat(input.value))
          ? `${input.value}${unit ? ` ${unit}` : ""}`
          : "—";
      };
      renderValue();
      input.addEventListener("input", () => {
        renderValue();
        this._markDirty(field.key);
      });
      if (state.state === "unknown" || state.state === "unavailable") {
        input.disabled = true;
        valueEl.textContent =
          state.state === "unknown" ? t.unknown : t.unavailable;
      }
      control.appendChild(input);
      row.appendChild(header);
      row.appendChild(control);
      rows.appendChild(row);
      this._rows.set(field.key, { kind: field.kind, input, valueEl, unit });
    }

    if (!this._rows.size) {
      rows.innerHTML = `<div class="missing">${t.missing}</div>`;
    }
    button.addEventListener("click", () => this._save());
    this._button = button;
    this._statusEl = status;
    this._built = true;
    this._building = false;
    this._updateButton();
    this._sync();
  }

  _sync() {
    if (!this._built || !this._hass) return;
    if (
      this._rows.size === 0 &&
      Object.keys(this._config?.entities || {}).some((key) => this._state(key))
    ) {
      // The card can be created before Home Assistant has loaded the entity
      // states; build the rows as soon as they are available.
      this._build();
      return;
    }
    const t = this._t();
    for (const [key, row] of this._rows) {
      const state = this._state(key);
      if (!state) continue;
      if (this._dirty.has(key)) continue;
      if (
        this._pending &&
        Object.prototype.hasOwnProperty.call(this._pending.expected, key)
      ) {
        // Keep the submitted value visible until the read-back decides.
        continue;
      }
      const missing =
        state.state === "unavailable" || state.state === "unknown";
      row.input.disabled = missing;
      if (row.kind === "mode") {
        if (state.state === "unavailable") {
          row.input.value = "";
          continue;
        }
        if (state.state === "unknown") {
          if (![...row.input.options].some((o) => o.value === "unknown")) {
            const element = document.createElement("option");
            element.value = "unknown";
            element.textContent = t.unknown;
            row.input.appendChild(element);
          }
          row.input.value = "unknown";
          continue;
        }
        for (const option of [...row.input.options]) {
          if (option.value === "unknown") option.remove();
        }
        const options = [...(state.attributes.options || [])];
        if (!options.includes(state.state)) {
          const element = document.createElement("option");
          element.value = state.state;
          element.textContent = state.state;
          row.input.appendChild(element);
        }
        row.input.value = state.state;
      } else {
        if (state.state === "unknown" || state.state === "unavailable") {
          if (row.valueEl) {
            row.valueEl.textContent =
              state.state === "unknown" ? t.unknown : t.unavailable;
          }
          continue;
        }
        const value = Number.parseFloat(state.state);
        if (!Number.isFinite(value)) continue;
        row.input.value = String(value);
        if (row.valueEl) {
          row.valueEl.textContent = `${row.input.value}${row.unit ? ` ${row.unit}` : ""}`;
        }
      }
    }
    this._updateButton();
  }

  _markDirty(key) {
    this._dirty.add(key);
    this._setStatus("");
    this._updateButton();
  }

  _updateButton() {
    if (!this._button) return;
    this._button.disabled = this._saving || this._dirty.size === 0;
    this._button.textContent = this._saving ? this._t().saving : this._t().save;
  }

  _setStatus(message, error = false) {
    this._status = message;
    this._statusError = error;
    if (!this._statusEl) return;
    this._statusEl.textContent = message;
    this._statusEl.classList.toggle("error", error);
  }

  _collect() {
    const settings = {};
    const expected = {};
    for (const key of this._dirty) {
      const row = this._rows.get(key);
      if (!row) continue;
      if (row.kind === "mode") {
        const label = row.input.value;
        if (label === "unknown") continue;
        const codes = this._state(key)?.attributes?.mode_codes || {};
        settings.operated_mode =
          codes[label] !== undefined ? Number(codes[label]) : label;
        expected.operated_mode = label;
      } else {
        const value = row.input.valueAsNumber;
        if (Number.isFinite(value)) {
          settings[key] = value;
          expected[key] = value;
        }
      }
    }
    return { settings, expected };
  }

  _schedulePendingCheck(delay) {
    if (this._pendingTimer) window.clearTimeout(this._pendingTimer);
    this._pendingTimer = window.setTimeout(() => {
      this._pendingTimer = null;
      this._checkPending();
    }, delay);
  }

  _checkPending() {
    if (!this._pending || !this._hass) return;
    const t = this._t();
    const mismatches = [];
    for (const [key, expected] of Object.entries(this._pending.expected)) {
      const state = this._state(key);
      if (!state || state.state === "unknown" || state.state === "unavailable") {
        mismatches.push(key);
        continue;
      }
      if (key === "operated_mode") {
        if (state.state !== expected) mismatches.push(key);
      } else {
        const actual = Number.parseFloat(state.state);
        if (
          !Number.isFinite(actual) ||
          Math.abs(actual - Number(expected)) > 1e-6
        ) {
          mismatches.push(key);
        }
      }
    }
    if (mismatches.length && this._pending.checks < 1) {
      this._pending.checks += 1;
      this._setStatus(t.reading_back);
      this._schedulePendingCheck(20000);
      return;
    }
    this._pending = null;
    if (!mismatches.length) {
      this._setStatus(t.applied);
      this._sync();
      window.setTimeout(() => {
        if (this.isConnected) this._setStatus("");
      }, 5000);
      return;
    }
    const labels = mismatches
      .map((key) => this._config.labels?.[key] || key)
      .join(", ");
    this._setStatus(`${t.not_applied}: ${labels}`, true);
    this._sync();
  }

  async _save() {
    if (this._saving || this._dirty.size === 0) return;
    const t = this._t();
    const { settings, expected } = this._collect();
    if (!Object.keys(settings).length) {
      this._setStatus(t.no_changes);
      return;
    }
    this._saving = true;
    this._setStatus(t.saving);
    this._updateButton();
    try {
      const serviceData = {
        entry_id: this._config.entry_id,
        plant_id: this._config.plant_id,
        settings,
      };
      if (this._config.device_key) {
        serviceData.device_key = this._config.device_key;
      }
      const response = await this._hass.callService(
        "felicity_energy",
        "set_settings",
        serviceData,
        undefined,
        true,
        true,
      );
      const payload = response?.response ?? response;
      const changed = payload?.changed;
      this._dirty.clear();
      if (Array.isArray(changed) && changed.length === 0) {
        this._pending = null;
        this._setStatus(t.no_changes);
        if (this._built) this._sync();
        return;
      }
      this._pending = { expected, checks: 0 };
      this._setStatus(t.saved);
      if (this._built) this._sync();
      // The device reads back after 30 s; allow a late poll before judging.
      this._schedulePendingCheck(40000);
    } catch (err) {
      this._setStatus(`${t.failed}: ${err?.message || err}`, true);
    } finally {
      this._saving = false;
      this._updateButton();
    }
  }
}

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE, FelicityControlsCard);
}

// Home Assistant 2026.10 installs a scoped CustomElementRegistry during boot,
// after this module is imported. Register the card in every registry we see so
// the dashboard can upgrade the element.
const __registries = new Set();
function __registerCard(registry) {
  if (!registry || __registries.has(registry)) return;
  __registries.add(registry);
  try {
    if (!registry.get(CARD_TYPE)) registry.define(CARD_TYPE, FelicityControlsCard);
  } catch (err) {
    if (!registry.get(CARD_TYPE)) {
      console.error("Failed to register the Felicity controls card", err);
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
    name: "Felicity Controls",
    description: "Edit Felicity device settings and save them together",
    preview: false,
  });
}
