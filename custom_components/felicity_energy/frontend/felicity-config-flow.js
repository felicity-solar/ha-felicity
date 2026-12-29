/* Felicity Energy setup dialog: cloud/local auto-switch, device cards, plant picker. */
(() => {
  "use strict";

  if (window.__felicityConfigFlowInstalled) return;
  window.__felicityConfigFlowInstalled = true;

  const HELP_URL =
    "https://felicity-solar.github.io/ha-felicity/how-to/setup/";

  const ICON_CLOSE =
    '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M19 6.41 17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z"/></svg>';
  const ICON_HELP =
    '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M11,18H13V16H11V18M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M12,20C7.59,20 4,16.41 4,12C4,7.59 7.59,4 12,4C16.41,4 20,7.59 20,12C20,16.41 16.41,20 12,20M12,6A4,4 0 0,0 8,10H10A2,2 0 0,1 12,8A2,2 0 0,1 14,10C14,12 11,11.75 11,15H13C13,12.75 16,12.5 16,10A4,4 0 0,0 12,6Z"/></svg>';
  const ICON_EYE =
    '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12,9A3,3 0 0,0 9,12A3,3 0 0,0 12,15A3,3 0 0,0 15,12A3,3 0 0,0 12,9M12,17A5,5 0 0,1 7,12A5,5 0 0,1 12,7A5,5 0 0,1 17,12A5,5 0 0,1 12,17M12,4.5C7,4.5 2.73,7.61 1,12C2.73,16.39 7,19.5 12,19.5C17,19.5 21.27,16.39 23,12C21.27,7.61 17,4.5 12,4.5Z"/></svg>';
  const ICON_EYE_OFF =
    '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M11.83,9L15,12.16C15,12.11 15,12.05 15,12A3,3 0 0,0 12,9C11.94,9 11.89,9 11.83,9M7.53,9.8L9.08,11.35C9.03,11.56 9,11.77 9,12A3,3 0 0,0 12,15C12.22,15 12.44,14.97 12.65,14.92L14.2,16.47C13.53,16.8 12.79,17 12,17A5,5 0 0,1 7,12C7,11.21 7.2,10.47 7.53,9.8M2,4.27L4.28,6.55L4.73,7C3.08,8.3 1.78,10 1,12C2.73,16.39 7,19.5 12,19.5C13.55,19.5 15.03,19.2 16.38,18.66L16.81,19.08L19.73,22L21,20.73L3.27,3M12,7A5,5 0 0,1 17,12C17,12.64 16.87,13.26 16.64,13.82L19.57,16.75C21.07,15.5 22.27,13.86 23,12C21.27,7.61 17,4.5 12,4.5C10.6,4.5 9.26,4.75 8,5.2L10.17,7.35C10.74,7.13 11.35,7 12,7Z"/></svg>';

  const STRINGS = {
    en: {
      app_title: "Felicity Energy",
      close: "Close",
      help: "Help",
      connection: "Connection",
      cloud: "Cloud connection (Open-API)",
      local: "Local TCP connection",
      cloud_hint:
        "Cloud connections need the Open-API password that Felicity issued for this account; the FSolar app password does not work.",
      local_hint:
        "Connect inverters directly over the local network. Each device needs its IP address, port and plant name; devices with the same plant name are merged into one energy system.",
      server: "Server",
      international: "International",
      europe: "Europe",
      login_method: "Login method",
      login_method_value: "E-mail address and Open API password",
      username: "E-mail address",
      username_ph: "E-mail address",
      password: "Open-API password",
      password_ph: "Open-API password",
      show_password: "Show password",
      hide_password: "Hide password",
      next: "Next",
      device: "Device {n}",
      delete: "Delete",
      ip: "IP address",
      ip_ph: "192.168.1.100",
      port: "Port",
      port_ph: "502",
      modbus_address: "Modbus address",
      modbus_address_ph: "1",
      plant: "Plant name",
      plant_ph: "Plant name",
      add_device: "+ Add device",
      merge_preview: "Plant merge preview",
      merged_count: "{n} plant(s) in total",
      device_count: "{n} device(s)",
      merge_empty: "Enter plant names to preview how devices are merged.",
      select_plants_title: "Select plants",
      select_plants_desc:
        "Choose the plants this account should read. Each plant becomes its own energy system; parallel plants keep all master/slave data together without double-counting energy.",
      cloud_plants: "Cloud plants",
      selected_summary: "{n} plant(s) selected ({total} device(s))",
      parallel_summary: "Parallel plant · {n} device(s) (master/slaves)",
      single_summary: "Standalone plant · {n} device(s)",
      expand: "Expand",
      collapse: "Collapse",
      prev: "Back",
      submit: "Submit",
      confirm_tcp_title: "Confirm TCP plant setup",
      confirm_tcp_desc:
        "These plants are merged automatically by plant name. Each plant becomes its own energy system.",
      merged_badge: "{n} devices merged",
      single_badge: "1 device",
      tcp_link: "TCP link",
      back_edit: "Back to edit",
      role_master: "Master",
      role_slave: "Slave {n}",
      role_standalone: "Standalone",
      role_battery: "Battery",
      role_unknown: "Device",
      reading_device: "Reading device {i}/{n}…",
      validating: "Validating…",
      submitting: "Submitting…",
      submitting_plants: "Validating plants…",
      no_devices: "Add at least one device.",
      no_plants_selected: "Select at least one plant.",
      no_plant_devices: "No device details were returned for this plant.",
      required: "This field is required.",
      invalid_host: "Enter a host name or IP address without scheme or path.",
      invalid_port: "Enter a TCP port between 1 and 65535.",
      invalid_unit_id: "Enter a Modbus address between 1 and 247.",
      errors: {
        invalid_auth: "The e-mail address or Open-API password was rejected.",
        cannot_connect: "Could not reach Felicity Cloud or the token endpoint.",
        no_data:
          "Authentication succeeded, but the account returned no usable measurements.",
        api_error: "Felicity Cloud returned an unexpected API error.",
        server_upgrade_required:
          "The selected server refused this client generation. Check the server (International/Europe) and update the integration.",
        no_plants:
          "The account has no readable plant with a master or standalone inverter.",
        modbus_cannot_connect:
          "Could not reach the Modbus device at this IP address and port.",
        no_modbus_data:
          "The device answered but reported no usable measurement.",
        modbus_profile_unmatched:
          "No verified device profile matched this inverter.",
        no_verified_profiles:
          "No verified Modbus profile is available, so local TCP cannot be added.",
        modbus_register_rejected:
          "The device rejected a register block; its register map differs from the verified profile.",
        endpoint_taken: "This host, port and unit id are already configured.",
        invalid_host: "Enter a host name or IP address without scheme or path.",
        invalid_port: "Enter a TCP port between 1 and 65535.",
        invalid_unit_id: "Enter a Modbus address between 1 and 247.",
        required: "This field is required.",
        unknown: "Unexpected error. Check the Home Assistant log for details.",
      },
    },
    de: {
      app_title: "Felicity Energy",
      close: "Schließen",
      help: "Hilfe",
      connection: "Verbindungsart",
      cloud: "Cloud-Verbindung (Open-API)",
      local: "Lokale TCP-Verbindung",
      cloud_hint:
        "Cloud-Verbindungen benötigen das Open-API-Passwort, das Felicity für dieses Konto ausgestellt hat; das FSolar-App-Passwort funktioniert nicht.",
      local_hint:
        "Verbinde Wechselrichter direkt über das lokale Netzwerk. Pro Gerät werden IP-Adresse, Port und Anlagenname benötigt; Geräte mit gleichem Anlagennamen werden zu einer Energieanlage zusammengeführt.",
      server: "Server",
      international: "International",
      europe: "Europe",
      login_method: "Anmeldemethode",
      login_method_value: "E-Mail-Adresse und Open-API-Passwort",
      username: "E-Mail-Adresse",
      username_ph: "E-Mail-Adresse",
      password: "Open-API-Passwort",
      password_ph: "Open-API-Passwort",
      show_password: "Passwort anzeigen",
      hide_password: "Passwort verbergen",
      next: "Weiter",
      device: "Gerät {n}",
      delete: "Entfernen",
      ip: "IP-Adresse",
      ip_ph: "192.168.1.100",
      port: "Port",
      port_ph: "502",
      modbus_address: "Modbus-Adresse",
      modbus_address_ph: "1",
      plant: "Anlagenname",
      plant_ph: "Anlagenname",
      add_device: "+ Gerät hinzufügen",
      merge_preview: "Vorschau der Anlagenzusammenführung",
      merged_count: "{n} Anlage(n) gesamt",
      device_count: "{n} Gerät(e)",
      merge_empty: "Anlagennamen eingeben, um die Zusammenführung zu sehen.",
      select_plants_title: "Anlagen auswählen",
      select_plants_desc:
        "Wähle die Anlagen, die dieses Konto lesen soll. Jede Anlage wird ein eigenes Energiesystem; Parallelanlagen führen Master/Slave-Daten ohne doppelte Energiezählung zusammen.",
      cloud_plants: "Cloud-Anlagen",
      selected_summary: "{n} Anlage(n) ausgewählt ({total} Gerät(e))",
      parallel_summary: "Parallelanlage · {n} Gerät(e) (Master/Slaves)",
      single_summary: "Einzelanlage · {n} Gerät(e)",
      expand: "Aufklappen",
      collapse: "Zuklappen",
      prev: "Zurück",
      submit: "Absenden",
      confirm_tcp_title: "TCP-Anlagen bestätigen",
      confirm_tcp_desc:
        "Diese Anlagen wurden automatisch nach Anlagenname zusammengeführt. Jede Anlage wird ein eigenes Energiesystem.",
      merged_badge: "{n} Geräte zusammengeführt",
      single_badge: "1 Gerät",
      tcp_link: "TCP-Verbindung",
      back_edit: "Zurück zum Bearbeiten",
      role_master: "Master",
      role_slave: "Slave {n}",
      role_standalone: "Standalone",
      role_battery: "Batterie",
      role_unknown: "Gerät",
      reading_device: "Lese Gerät {i}/{n}…",
      validating: "Prüfe…",
      submitting: "Sende…",
      submitting_plants: "Prüfe Anlagen…",
      no_devices: "Bitte mindestens ein Gerät hinzufügen.",
      no_plants_selected: "Bitte mindestens eine Anlage auswählen.",
      no_plant_devices: "Für diese Anlage wurden keine Gerätedetails geliefert.",
      required: "Dieses Feld ist erforderlich.",
      invalid_host: "Hostname oder IP-Adresse ohne Schema oder Pfad eingeben.",
      invalid_port: "Einen TCP-Port zwischen 1 und 65535 eingeben.",
      invalid_unit_id: "Modbus-Adresse zwischen 1 und 247 eingeben.",
      errors: {
        invalid_auth: "E-Mail-Adresse oder Open-API-Passwort wurde abgelehnt.",
        cannot_connect:
          "Felicity Cloud oder der Token-Endpunkt ist nicht erreichbar.",
        no_data:
          "Anmeldung erfolgreich, aber das Konto lieferte keine nutzbaren Messwerte.",
        api_error: "Felicity Cloud meldete einen unerwarteten API-Fehler.",
        server_upgrade_required:
          "Der gewählte Server lehnte diese Client-Generation ab. Server prüfen und Integration aktualisieren.",
        no_plants:
          "Das Konto enthält keine lesbare Anlage mit Master oder Stand-alone-Wechselrichter.",
        modbus_cannot_connect:
          "Das Modbus-Gerät unter dieser IP-Adresse und diesem Port ist nicht erreichbar.",
        no_modbus_data:
          "Das Gerät antwortete, lieferte aber keinen nutzbaren Messwert.",
        modbus_profile_unmatched:
          "Kein verifiziertes Geräteprofil passt zu diesem Wechselrichter.",
        no_verified_profiles:
          "Kein verifiziertes Modbus-Profil verfügbar; lokales TCP kann nicht eingerichtet werden.",
        modbus_register_rejected:
          "Das Gerät lehnte einen Registerblock ab; die Registerkarte passt nicht zum Profil.",
        endpoint_taken:
          "Diese Adresse, dieser Port und diese Unit-ID sind bereits konfiguriert.",
        invalid_host: "Hostname oder IP-Adresse ohne Schema oder Pfad eingeben.",
        invalid_port: "Einen TCP-Port zwischen 1 und 65535 eingeben.",
        invalid_unit_id: "Modbus-Adresse zwischen 1 und 247 eingeben.",
        required: "Dieses Feld ist erforderlich.",
        unknown:
          "Unerwarteter Fehler. Details stehen im Home-Assistant-Log.",
      },
    },
    zh: {
      app_title: "Felicity Energy",
      close: "关闭",
      help: "帮助",
      connection: "连接方式",
      cloud: "云端连接 (Open-API)",
      local: "本地 TCP 连接",
      cloud_hint:
        "使用云端连接需要 Felicity 为您账号开通的 Open-API 密码，FSolar App 密码无法使用。",
      local_hint:
        "通过局域网 TCP 连接设备：每台设备需填写 IP 地址、端口及所属电站名称；名称相同的电站将自动合并为同一能源系统。",
      server: "服务器 (Server)",
      international: "International",
      europe: "Europe",
      login_method: "登录方式",
      login_method_value: "E-mail address and Open API password",
      username: "邮箱地址",
      username_ph: "邮箱地址",
      password: "Open-API 密码",
      password_ph: "Open-API 密码",
      show_password: "显示密码",
      hide_password: "隐藏密码",
      next: "下一步",
      device: "设备 {n}",
      delete: "删除",
      ip: "IP 地址",
      ip_ph: "192.168.1.100",
      port: "端口",
      port_ph: "502",
      modbus_address: "Modbus 地址",
      modbus_address_ph: "1",
      plant: "所属电站",
      plant_ph: "所属电站",
      add_device: "+ 添加设备",
      merge_preview: "电站合并预览",
      merged_count: "共合并为 {n} 个电站",
      device_count: "{n}台设备",
      merge_empty: "填写所属电站名称后显示合并预览",
      select_plants_title: "选择电站",
      select_plants_desc:
        "选择此账号要读取的电站。每个电站将作为独立能源系统导入，主控电站汇总数据及下属所有主从设备，避免重复统计电量。",
      cloud_plants: "云端电站列表",
      selected_summary: "已选 {n} 个电站 (共 {total} 台设备)",
      parallel_summary: "并机电站 · 共 {n} 台设备 (含主从机)",
      single_summary: "独立电站 · 共 {n} 台设备",
      expand: "展开",
      collapse: "收起",
      prev: "上一步",
      submit: "提交",
      confirm_tcp_title: "确认 TCP 电站配置",
      confirm_tcp_desc:
        "以下为根据电站名称自动合并后的结果。每个电站将成为独立的能源系统。",
      merged_badge: "{n} 台设备已合并",
      single_badge: "1 台设备",
      tcp_link: "TCP 链路",
      back_edit: "返回修改",
      role_master: "主机",
      role_slave: "从机{n}",
      role_standalone: "单机",
      role_battery: "电池",
      role_unknown: "设备",
      reading_device: "正在读取设备 {i}/{n}…",
      validating: "正在验证…",
      submitting: "提交中…",
      submitting_plants: "正在验证电站…",
      no_devices: "请至少添加一台设备。",
      no_plants_selected: "请至少选择一个电站。",
      no_plant_devices: "该电站没有返回设备明细。",
      required: "请填写此字段。",
      invalid_host: "请输入 IP 地址或主机名（不含协议和路径）。",
      invalid_port: "请输入 1–65535 的端口。",
      invalid_unit_id: "请输入 1–247 之间的 Modbus 地址。",
      errors: {
        invalid_auth: "邮箱地址或 Open-API 密码不正确。",
        cannot_connect: "无法连接 Felicity Cloud 或令牌端点。",
        no_data: "登录成功，但账号没有返回可用测量数据。",
        api_error: "Felicity Cloud 返回了意外的 API 错误。",
        server_upgrade_required:
          "所选服务器拒绝了当前客户端版本，请检查服务器（International/Europe）并更新集成。",
        no_plants: "该账号没有可读取的主机或单机电站。",
        modbus_cannot_connect: "无法连接该 IP 地址和端口上的 Modbus 设备。",
        no_modbus_data: "设备有响应，但没有返回可用测量值。",
        modbus_profile_unmatched: "没有匹配该逆变器的已验证设备档案。",
        no_verified_profiles: "没有可用的已验证 Modbus 档案，无法添加本地 TCP。",
        modbus_register_rejected:
          "设备拒绝了一个寄存器读块，其寄存器表与已验证档案不符。",
        endpoint_taken: "该地址、端口和单元 ID 已配置。",
        invalid_host: "请输入 IP 地址或主机名（不含协议和路径）。",
        invalid_port: "请输入 1–65535 的端口。",
        invalid_unit_id: "请输入 1–247 之间的 Modbus 地址。",
        required: "请填写此字段。",
        unknown: "发生未知错误，请查看 Home Assistant 日志。",
      },
    },
  };

  const CSS = `
    * { box-sizing: border-box; }
    .cf-backdrop {
      position: fixed; inset: 0; z-index: 100000;
      display: flex; align-items: flex-start; justify-content: center;
      padding: 18px 12px; overflow-y: auto;
      background: rgba(0, 0, 0, 0.45);
      font-family: var(--paper-font-body1_-_font-family, Roboto, "Noto Sans SC", "Segoe UI", sans-serif);
      color: var(--primary-text-color, #212121);
      -webkit-font-smoothing: antialiased;
    }
    .cf-dialog {
      width: min(480px, 100%); max-height: calc(100vh - 36px);
      display: flex; flex-direction: column; overflow: hidden;
      background: var(--card-background-color, #ffffff);
      border-radius: 12px;
      box-shadow: 0 12px 40px rgba(0, 0, 0, 0.32);
      pointer-events: auto;
    }
    .cf-dialog.wide { width: min(560px, 100%); }
    .cf-header {
      display: flex; align-items: center; gap: 4px;
      padding: 12px 10px 8px 10px; flex: 0 0 auto;
    }
    .cf-title {
      flex: 1; min-width: 0; font-size: 18px; font-weight: 500;
      line-height: 1.3; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      padding-left: 2px;
    }
    .cf-icon-btn {
      width: 36px; height: 36px; border: none; border-radius: 50%;
      display: inline-flex; align-items: center; justify-content: center;
      background: transparent; color: var(--primary-text-color, #212121);
      cursor: pointer; text-decoration: none; flex: 0 0 auto; padding: 0;
    }
    .cf-icon-btn:hover { background: rgba(0, 0, 0, 0.06); }
    .cf-close { color: var(--secondary-text-color, #727272); }
    .cf-help { color: var(--secondary-text-color, #727272); }
    .cf-body {
      flex: 1 1 auto; min-height: 0; overflow-y: auto;
      padding: 2px 22px 8px; outline: none;
    }
    .cf-footer {
      flex: 0 0 auto; display: flex; align-items: center; gap: 10px;
      padding: 14px 22px 18px;
    }
    .cf-status {
      font-size: 12.5px; color: var(--secondary-text-color, #727272);
      flex: 1; min-width: 0; overflow-wrap: anywhere;
    }
    .cf-actions { display: flex; align-items: center; gap: 8px; margin-left: auto; }
    .cf-btn {
      border: none; border-radius: 20px; padding: 9px 22px;
      font: inherit; font-size: 14px; font-weight: 500; cursor: pointer;
      background: transparent; color: var(--primary-color, #03a9f4);
      min-height: 36px; white-space: nowrap;
    }
    .cf-btn.primary {
      background: var(--primary-color, #03a9f4);
      color: var(--text-primary-color, #ffffff); min-width: 78px;
    }
    .cf-btn.secondary { color: var(--primary-text-color, #212121); }
    .cf-btn:disabled { opacity: 0.5; cursor: default; }
    .cf-section-title {
      font-size: 12.5px; color: var(--secondary-text-color, #727272);
      margin: 12px 0 6px;
    }
    .cf-radio-list { display: flex; flex-direction: column; gap: 8px; }
    .cf-radio {
      display: flex; align-items: center; gap: 8px;
      font-size: 14px; cursor: pointer; line-height: 1.35;
    }
    .cf-radio input {
      width: 16px; height: 16px; margin: 0; flex: 0 0 auto;
      accent-color: var(--primary-color, #03a9f4);
    }
    .cf-hint {
      margin: 8px 0 14px; font-size: 12.5px;
      color: var(--secondary-text-color, #727272); line-height: 1.55;
    }
    .cf-desc {
      margin: 0 0 12px; font-size: 12.5px;
      color: var(--secondary-text-color, #727272); line-height: 1.55;
    }
    .cf-field-wrap { margin-bottom: 12px; min-width: 0; }
    .cf-field {
      display: flex; flex-direction: column; gap: 2px;
      border: 1px solid var(--divider-color, #d4d9de);
      border-radius: 8px; padding: 8px 12px 7px;
      background: var(--card-background-color, #ffffff);
      transition: border-color 0.15s, box-shadow 0.15s;
      min-width: 0;
    }
    .cf-field:focus-within {
      border-color: var(--primary-color, #03a9f4);
      box-shadow: 0 0 0 1px var(--primary-color, #03a9f4);
    }
    .cf-field.cf-invalid { border-color: var(--error-color, #c62828); }
    .cf-label {
      font-size: 11.5px; color: var(--secondary-text-color, #727272);
      line-height: 1.25;
    }
    .cf-req { color: var(--error-color, #c62828); }
    .cf-input {
      border: 0; outline: 0; background: transparent;
      color: var(--primary-text-color, #212121);
      font: inherit; font-size: 15px; width: 100%; min-width: 0;
      padding: 1px 0; line-height: 1.4;
    }
    .cf-input:disabled { opacity: 0.8; cursor: default; }
    select.cf-input {
      appearance: none; -webkit-appearance: none; cursor: pointer;
    }
    .cf-field-error {
      color: var(--error-color, #c62828); font-size: 12px;
      line-height: 1.4; margin: 3px 2px 0;
    }
    .cf-field-error:empty { display: none; }
    .cf-alert {
      background: rgba(198, 40, 40, 0.08);
      border: 1px solid rgba(198, 40, 40, 0.28);
      color: var(--error-color, #c62828);
      border-radius: 8px; padding: 9px 12px;
      font-size: 13px; line-height: 1.45; margin: 8px 0 12px;
    }
    .cf-password { position: relative; display: flex; align-items: center; }
    .cf-password .cf-input { padding-right: 30px; }
    .cf-eye {
      position: absolute; right: -4px; top: 50%; transform: translateY(-50%);
      border: none; background: transparent; padding: 4px; margin: 0;
      display: inline-flex; color: var(--secondary-text-color, #727272);
      cursor: pointer;
    }
    .cf-device-card {
      border: 1px solid var(--divider-color, #d4d9de);
      border-radius: 10px; padding: 12px 12px 2px;
      margin-bottom: 12px;
      background: var(--card-background-color, #ffffff);
    }
    .cf-device-head {
      display: flex; align-items: center; justify-content: space-between;
      gap: 8px; margin-bottom: 8px;
    }
    .cf-device-title {
      font-size: 12.5px; color: var(--secondary-text-color, #727272);
    }
    .cf-link-danger {
      border: none; background: transparent; padding: 2px 0;
      color: var(--error-color, #d32f2f);
      font: inherit; font-size: 12px; cursor: pointer;
    }
    .cf-grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .cf-grid-2 .cf-field-wrap { margin-bottom: 10px; }
    .cf-add-btn {
      width: 100%; border: 1px solid var(--divider-color, #d4d9de);
      border-radius: 10px; background: transparent;
      color: var(--primary-text-color, #212121);
      padding: 10px 12px; font: inherit; font-size: 13.5px;
      cursor: pointer; margin: 2px 0 14px;
    }
    .cf-add-btn:hover {
      border-color: var(--primary-color, #03a9f4);
      color: var(--primary-color, #03a9f4);
    }
    .cf-preview {
      border-radius: 10px; padding: 11px 12px;
      background: rgba(3, 169, 244, 0.08); margin-top: 2px;
    }
    .cf-preview-head {
      display: flex; align-items: baseline; justify-content: space-between;
      gap: 8px; font-size: 12px; margin-bottom: 4px;
    }
    .cf-preview-title { color: var(--primary-color, #03a9f4); font-weight: 600; }
    .cf-preview-count { color: var(--secondary-text-color, #727272); }
    .cf-preview-empty {
      font-size: 11.5px; color: var(--secondary-text-color, #727272);
      padding: 2px 0;
    }
    .cf-preview-group {
      background: var(--card-background-color, #ffffff);
      border-radius: 8px; padding: 8px 10px; margin-top: 6px;
    }
    .cf-preview-group-head {
      display: flex; align-items: center; justify-content: space-between;
      gap: 8px; margin-bottom: 5px;
    }
    .cf-preview-group-name {
      font-size: 12.5px; font-weight: 600; overflow-wrap: anywhere;
    }
    .cf-chip {
      display: inline-flex; align-items: center; font-size: 10.5px;
      padding: 1px 7px; border-radius: 10px; white-space: nowrap;
      background: rgba(3, 169, 244, 0.12);
      color: var(--primary-color, #03a9f4);
    }
    .cf-endpoint-list { display: flex; flex-wrap: wrap; gap: 5px; }
    .cf-endpoint {
      font-size: 11px; font-variant-numeric: tabular-nums;
      color: var(--secondary-text-color, #616161);
      border: 1px solid rgba(3, 169, 244, 0.3);
      border-radius: 4px; padding: 1px 6px;
      background: rgba(3, 169, 244, 0.05);
      overflow-wrap: anywhere;
    }
    .cf-list-head {
      display: flex; align-items: center; justify-content: space-between;
      gap: 8px; flex-wrap: wrap; margin: 2px 0 8px;
      font-size: 12px; color: var(--secondary-text-color, #727272);
    }
    .cf-plant-card {
      border: 1px solid var(--divider-color, #d4d9de);
      border-radius: 12px; padding: 10px 12px; margin-bottom: 10px;
      background: var(--card-background-color, #ffffff);
      transition: border-color 0.15s, background 0.15s;
    }
    .cf-plant-card.selected {
      border-color: var(--primary-color, #03a9f4);
      background: rgba(3, 169, 244, 0.07);
    }
    .cf-plant-main { display: flex; align-items: flex-start; gap: 9px; }
    .cf-check {
      position: relative; display: inline-flex; flex: 0 0 auto;
      margin-top: 1px; cursor: pointer;
    }
    .cf-check input {
      position: absolute; opacity: 0; width: 17px; height: 17px;
      margin: 0; cursor: pointer;
    }
    .cf-checkbox {
      width: 17px; height: 17px; border-radius: 4px;
      border: 1.5px solid var(--secondary-text-color, #9e9e9e);
      display: inline-flex; align-items: center; justify-content: center;
      transition: all 0.12s; pointer-events: none;
    }
    .cf-check input:checked + .cf-checkbox {
      background: var(--primary-color, #03a9f4);
      border-color: var(--primary-color, #03a9f4);
    }
    .cf-check input:checked + .cf-checkbox::after {
      content: ""; width: 4px; height: 8px; margin-top: -2px;
      border: solid #ffffff; border-width: 0 2px 2px 0;
      transform: rotate(45deg);
    }
    .cf-plant-info { flex: 1; min-width: 0; }
    .cf-plant-name {
      font-size: 14px; font-weight: 500; line-height: 1.3;
      overflow-wrap: anywhere;
    }
    .cf-plant-sub {
      font-size: 11.5px; color: var(--secondary-text-color, #727272);
      margin-top: 2px; line-height: 1.4;
    }
    .cf-expand-btn {
      border: none; background: transparent; padding: 2px 0 2px 6px;
      color: var(--secondary-text-color, #727272);
      font: inherit; font-size: 11.5px; cursor: pointer;
      white-space: nowrap; flex: 0 0 auto;
    }
    .cf-expand-btn:disabled { opacity: 0.35; cursor: default; }
    .cf-plant-devices {
      margin-top: 10px; padding-top: 4px;
      border-top: 1px solid var(--divider-color, rgba(0, 0, 0, 0.12));
    }
    .cf-device-row {
      display: grid; grid-template-columns: auto minmax(0, 1fr) auto;
      gap: 8px; align-items: center; padding: 5px 0; font-size: 11.5px;
    }
    .cf-role-badge {
      display: inline-flex; align-items: center; justify-content: center;
      padding: 1px 6px; border-radius: 4px; font-size: 10.5px;
      font-weight: 600; white-space: nowrap;
      background: rgba(3, 169, 244, 0.14);
      color: var(--primary-color, #03a9f4);
    }
    .cf-role-badge.slave {
      background: rgba(158, 158, 158, 0.18);
      color: var(--secondary-text-color, #616161);
    }
    .cf-role-badge.battery {
      background: rgba(255, 152, 0, 0.16); color: #ef6c00;
    }
    .cf-device-model { overflow-wrap: anywhere; }
    .cf-device-sn {
      color: var(--secondary-text-color, #727272);
      font-variant-numeric: tabular-nums; text-align: right;
      overflow-wrap: anywhere;
    }
    .cf-confirm-card {
      border: 1px solid var(--divider-color, #d4d9de);
      border-radius: 12px; padding: 11px 12px; margin-bottom: 12px;
      background: var(--card-background-color, #ffffff);
    }
    .cf-confirm-head {
      display: flex; align-items: center; justify-content: space-between;
      gap: 8px; margin-bottom: 4px;
    }
    .cf-confirm-name {
      font-size: 14px; font-weight: 600; overflow-wrap: anywhere;
    }
    .cf-badge {
      display: inline-flex; align-items: center; font-size: 10.5px;
      padding: 2px 8px; border-radius: 10px; white-space: nowrap;
      background: rgba(3, 169, 244, 0.13);
      color: var(--primary-color, #03a9f4);
    }
    .cf-confirm-row {
      display: flex; align-items: center; justify-content: space-between;
      gap: 8px; padding: 7px 0; font-size: 12px;
    }
    .cf-confirm-row + .cf-confirm-row {
      border-top: 1px solid var(--divider-color, rgba(0, 0, 0, 0.12));
    }
    .cf-confirm-row:first-of-type {
      border-top: 1px solid var(--divider-color, rgba(0, 0, 0, 0.12));
    }
    .cf-badge-soft {
      font-size: 10.5px; padding: 1px 6px; border-radius: 4px;
      background: rgba(3, 169, 244, 0.1);
      color: var(--primary-color, #03a9f4); white-space: nowrap;
    }
    @media (max-width: 420px) {
      .cf-grid-2 { grid-template-columns: 1fr; }
      .cf-body { padding-left: 16px; padding-right: 16px; }
      .cf-footer { padding-left: 16px; padding-right: 16px; }
      .cf-header { padding-left: 6px; padding-right: 6px; }
      .cf-device-row { grid-template-columns: auto minmax(0, 1fr); }
      .cf-device-sn { grid-column: 1 / -1; text-align: left; padding-left: 2px; }
    }
  `;

  const esc = (value) =>
    String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");

  const format = (template, params) =>
    String(template).replace(/\{(\w+)\}/g, (match, key) =>
      Object.prototype.hasOwnProperty.call(params, key)
        ? String(params[key])
        : match
    );

  const parseJson = (raw, fallback) => {
    if (!raw || typeof raw !== "string") return fallback;
    try {
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : fallback;
    } catch (_err) {
      return fallback;
    }
  };

  class FelicityFlowUI {
    constructor(dialog, params, step) {
      this.dialog = dialog;
      this.params = params || {};
      this.hass =
        dialog.hass ||
        document.querySelector("home-assistant")?.hass ||
        window.hass;
      this.flowId = step?.flow_id || "";
      this.step = step || null;
      this.needsRestart = false;
      this.alive = true;
      this._deviceSeq = 0;
      this.state = {
        view: "cloud",
        connection: "cloud",
        server: "international",
        loginMethod: "open_api",
        username: "",
        password: "",
        showPassword: false,
        devices: [this._newDevice()],
        plants: [],
        selectedPlants: new Set(),
        expandedPlants: new Set(),
        tcpGroups: [],
        busy: false,
        busyText: "",
        errors: {},
      };
      this._mount();
      this._setStep(step);
      this._render();
    }

    _newDevice() {
      this._deviceSeq += 1;
      return {
        id: this._deviceSeq,
        host: "",
        port: "502",
        unit_id: "1",
        plant_name: "",
        errors: {},
      };
    }

    _language() {
      const raw = String(
        this.hass?.locale?.language ||
          this.hass?.language ||
          document.documentElement?.lang ||
          "en"
      ).toLowerCase();
      if (raw.startsWith("zh")) return "zh";
      if (raw.startsWith("de")) return "de";
      return "en";
    }

    _t() {
      return STRINGS[this._language()] || STRINGS.en;
    }

    _localizeError(key) {
      if (!key) return "";
      const raw = String(key);
      if (
        raw.length > 40 ||
        raw.includes(" ") ||
        raw.includes("。" ) ||
        raw.includes(".")
      ) {
        return raw;
      }
      const translated = this.hass?.localize?.(
        `component.felicity_energy.config.error.${raw}`
      );
      if (
        typeof translated === "string" &&
        translated &&
        translated !== raw &&
        !translated.startsWith("component.")
      ) {
        return translated;
      }
      const t = this._t();
      return t.errors?.[raw] || t[raw] || raw;
    }

    _findNativeDialog() {
      const queue = [this.dialog];
      const seen = new Set();
      while (queue.length) {
        const node = queue.shift();
        if (!node || seen.has(node)) continue;
        seen.add(node);
        if (node.tagName === "DIALOG" && typeof node.close === "function") {
          this._nativeDialog = node;
          return node;
        }
        if (node.shadowRoot) queue.push(...node.shadowRoot.children);
        if (node.children) queue.push(...node.children);
      }
      return null;
    }

    _closeNativeModal() {
      const dlg = this._findNativeDialog();
      if (!dlg || !dlg.open) return false;
      try {
        dlg.close();
      } catch (_err) {
        /* ignore: the dialog may already be closing */
      }
      return true;
    }

    _openNativeModal() {
      const dlg = this._nativeDialog || this._findNativeDialog();
      if (!dlg || dlg.open) return;
      try {
        if (typeof dlg.showModal === "function") dlg.showModal();
        else dlg.show();
      } catch (_err) {
        /* ignore: hand-off is best effort */
      }
    }

    _dismissNativeModal(attempt = 0) {
      if (this._closeNativeModal()) return;
      if (attempt >= 20) return;
      this._nativeCloseTimer = setTimeout(() => {
        if (this.alive) this._dismissNativeModal(attempt + 1);
      }, 50);
    }

    _mount() {
      const host = document.createElement("div");
      host.id = "felicity-config-flow-host";
      host.style.position = "fixed";
      host.style.inset = "0";
      host.style.zIndex = "100000";
      const root = host.attachShadow({ mode: "open" });
      root.innerHTML = `<style>${CSS}</style><div class="cf-backdrop"></div>`;
      // Mount inside the flow dialog's own shadow root. HA 2025.12 renders
      // <ha-dialog> (mwc-dialog) there, while HA 2026.10 uses a modal
      // <dialog>. Sharing that root avoids inert / top-layer click blocking
      // on both versions without closing the native modal.
      const innerUi = this.dialog?.shadowRoot?.querySelector("ha-dialog");
      const mountRoot = innerUi ? this.dialog.shadowRoot : document.body;
      mountRoot.appendChild(host);
      this.host = host;
      this.root = root;
      this.backdrop = root.querySelector(".cf-backdrop");
      // Hide only HA's dialog UI, not the flow element itself: its state is
      // needed for the hand-off back to the native step renderer. When
      // <ha-dialog> is not rendered yet, fall back to hiding the host and
      // mounting the overlay in <body> instead.
      this._nativeUi = innerUi || this.dialog;
      this._onDialogClosed = () => {
        this.cleanup();
        if (this._nativeUi) this._nativeUi.style.display = "";
        this.dialog?.removeEventListener("dialog-closed", this._onDialogClosed);
      };
      this.dialog.addEventListener("dialog-closed", this._onDialogClosed);
      if (this._nativeUi) this._nativeUi.style.display = "none";
      // HA 2026.10 renders a modal <dialog> inside <ha-dialog>. While it is in
      // the browser's top layer the rest of the page is inert and clicks on
      // the overlay are dropped. HA 2025.12 uses <ha-dialog> (mwc-dialog)
      // with no native <dialog>, so this is a no-op there.
      this._dismissNativeModal();
    }

    _setStep(step, syncNative = true) {
      if (!step) return;
      this.step = step;
      if (step.flow_id) this.flowId = step.flow_id;
      if (syncNative && this.dialog) this.dialog._step = step;
    }

    _title() {
      const t = this._t();
      if (this.state.view === "plants") return t.select_plants_title;
      if (this.state.view === "tcp_confirm") return t.confirm_tcp_title;
      return t.app_title;
    }

    _helpUrl() {
      return this.params?.manifest?.documentation || HELP_URL;
    }

    _fieldWrap(label, innerHtml, errorKey, errorId, required) {
      const error = errorKey ? this._localizeError(errorKey) : "";
      return `
        <div class="cf-field-wrap" data-field-wrap="${esc(errorId)}">
          <label class="cf-field${errorKey ? " cf-invalid" : ""}">
            <span class="cf-label">${esc(label)}${required ? ' <span class="cf-req">*</span>' : ""}</span>
            ${innerHtml}
          </label>
          <div class="cf-field-error" data-error-for="${esc(errorId)}">${esc(error)}</div>
        </div>`;
    }

    _baseError() {
      const key = this.state.errors?._base;
      if (!key) return "";
      return `<div class="cf-alert" role="alert">${esc(
        this._localizeError(key)
      )}</div>`;
    }

    _headerHtml() {
      const t = this._t();
      return `
        <div class="cf-header">
          <button type="button" class="cf-icon-btn cf-close" data-action="close"
            aria-label="${esc(t.close)}" title="${esc(t.close)}">${ICON_CLOSE}</button>
          <div class="cf-title">${esc(this._title())}</div>
          <a class="cf-icon-btn cf-help" href="${esc(this._helpUrl())}"
            target="_blank" rel="noreferrer noopener"
            aria-label="${esc(t.help)}" title="${esc(t.help)}">${ICON_HELP}</a>
        </div>`;
    }

    _connectionBlock() {
      const t = this._t();
      const selected = this.state.connection;
      const hint = selected === "cloud" ? t.cloud_hint : t.local_hint;
      return `
        <div class="cf-section-title">${esc(t.connection)}</div>
        <div class="cf-radio-list">
          <label class="cf-radio">
            <input type="radio" name="cf-connection" value="cloud" ${
              selected === "cloud" ? "checked" : ""
            }>
            <span>${esc(t.cloud)}</span>
          </label>
          <label class="cf-radio">
            <input type="radio" name="cf-connection" value="local_tcp" ${
              selected === "local_tcp" ? "checked" : ""
            }>
            <span>${esc(t.local)}</span>
          </label>
        </div>
        <div class="cf-hint">${esc(hint)}</div>`;
    }

    _cloudBody() {
      const t = this._t();
      const s = this.state;
      const errors = s.errors || {};
      const serverBlock = `
        <div class="cf-section-title">${esc(t.server)}</div>
        <div class="cf-radio-list">
          <label class="cf-radio">
            <input type="radio" name="cf-server" value="international" ${
              s.server === "international" ? "checked" : ""
            }>
            <span>${esc(t.international)}</span>
          </label>
          <label class="cf-radio">
            <input type="radio" name="cf-server" value="europe" ${
              s.server === "europe" ? "checked" : ""
            }>
            <span>${esc(t.europe)}</span>
          </label>
        </div>`;
      const loginMethod = this._fieldWrap(
        t.login_method,
        `<select class="cf-input" data-cloud-field="loginMethod" ${
          s.busy ? "disabled" : ""
        }><option value="open_api">${esc(t.login_method_value)}</option></select>`,
        errors.login_method,
        "cloud-login_method",
        true
      );
      const username = this._fieldWrap(
        t.username,
        `<input class="cf-input" type="email" inputmode="email"
          autocomplete="username" spellcheck="false"
          data-cloud-field="username"
          placeholder="${esc(t.username_ph)}"
          value="${esc(s.username)}" ${s.busy ? "disabled" : ""}>`,
        errors.username,
        "cloud-username",
        true
      );
      const password = this._fieldWrap(
        t.password,
        `<div class="cf-password">
          <input class="cf-input" type="${s.showPassword ? "text" : "password"}"
            autocomplete="current-password" spellcheck="false"
            data-cloud-field="password"
            placeholder="${esc(t.password_ph)}"
            value="${esc(s.password)}" ${s.busy ? "disabled" : ""}>
          <button type="button" class="cf-eye" data-action="toggle-password"
            aria-label="${esc(
              s.showPassword ? t.hide_password : t.show_password
            )}" title="${esc(
              s.showPassword ? t.hide_password : t.show_password
            )}">${s.showPassword ? ICON_EYE_OFF : ICON_EYE}</button>
        </div>`,
        errors.password,
        "cloud-password",
        true
      );
      return `
        ${serverBlock}
        <div style="height:12px"></div>
        ${loginMethod}
        ${username}
        ${password}
        ${this._baseError()}`;
    }

    _mergeGroups() {
      const groups = new Map();
      for (const device of this.state.devices) {
        const name = String(device.plant_name || "").trim();
        if (!name) continue;
        const key = name.toLocaleLowerCase();
        if (!groups.has(key)) {
          groups.set(key, { name, endpoints: [] });
        }
        const host = String(device.host || "").trim();
        const port = String(device.port || "").trim() || "502";
        const unit = Number(String(device.unit_id ?? "").trim() || "1");
        const suffix =
          Number.isInteger(unit) && unit > 1 && unit <= 247 ? `#${unit}` : "";
        groups
          .get(key)
          .endpoints.push(host ? `${host}:${port}${suffix}` : "—");
      }
      return [...groups.values()];
    }

    _mergePreviewHtml() {
      const t = this._t();
      const groups = this._mergeGroups();
      if (!groups.length) {
        return `<div class="cf-preview-empty">${esc(t.merge_empty)}</div>`;
      }
      return groups
        .map(
          (group) => `
          <div class="cf-preview-group">
            <div class="cf-preview-group-head">
              <span class="cf-preview-group-name">${esc(group.name)}</span>
              <span class="cf-chip">${esc(
                format(t.device_count, { n: group.endpoints.length })
              )}</span>
            </div>
            <div class="cf-endpoint-list">
              ${group.endpoints
                .map((endpoint) => `<span class="cf-endpoint">${esc(endpoint)}</span>`)
                .join("")}
            </div>
          </div>`
        )
        .join("");
    }

    _mergeCountHtml() {
      const t = this._t();
      return esc(format(t.merged_count, { n: this._mergeGroups().length }));
    }

    _deviceCard(device, index) {
      const t = this._t();
      const disabled = this.state.busy ? "disabled" : "";
      const hostField = this._fieldWrap(
        t.ip,
        `<input class="cf-input" type="text" inputmode="url"
          autocomplete="off" spellcheck="false"
          data-device-index="${index}" data-device-field="host"
          placeholder="${esc(t.ip_ph)}" value="${esc(device.host)}" ${disabled}>`,
        device.errors?.host,
        `dev-${index}-host`,
        true
      );
      const portField = this._fieldWrap(
        t.port,
        `<input class="cf-input" type="text" inputmode="numeric"
          autocomplete="off" spellcheck="false"
          data-device-index="${index}" data-device-field="port"
          placeholder="${esc(t.port_ph)}" value="${esc(device.port)}" ${disabled}>`,
        device.errors?.port,
        `dev-${index}-port`,
        true
      );
      const unitField = this._fieldWrap(
        t.modbus_address,
        `<input class="cf-input" type="text" inputmode="numeric"
          autocomplete="off" spellcheck="false"
          data-device-index="${index}" data-device-field="unit_id"
          placeholder="${esc(t.modbus_address_ph)}"
          value="${esc(device.unit_id ?? "1")}" ${disabled}>`,
        device.errors?.unit_id,
        `dev-${index}-unit_id`,
        true
      );
      const plantField = this._fieldWrap(
        t.plant,
        `<input class="cf-input" type="text" autocomplete="off"
          data-device-index="${index}" data-device-field="plant_name"
          placeholder="${esc(t.plant_ph)}" value="${esc(device.plant_name)}" ${disabled}>`,
        device.errors?.plant_name,
        `dev-${index}-plant_name`,
        true
      );
      const baseError = device.errors?._base
        ? `<div class="cf-field-error" data-error-for="dev-${index}-base">${esc(
            this._localizeError(device.errors._base)
          )}</div>`
        : "";
      return `
        <div class="cf-device-card" data-device-index="${index}">
          <div class="cf-device-head">
            <span class="cf-device-title">${esc(
              format(t.device, { n: index + 1 })
            )}</span>
            <button type="button" class="cf-link-danger" data-action="delete-device"
              data-index="${index}" ${disabled}>${esc(t.delete)}</button>
          </div>
          ${hostField}
          <div class="cf-grid-2">
            ${portField}
            ${unitField}
          </div>
          ${plantField}
          ${baseError}
        </div>`;
    }

    _localBody() {
      const t = this._t();
      const s = this.state;
      return `
        <div class="cf-devices">
          ${s.devices.map((device, index) => this._deviceCard(device, index)).join("")}
        </div>
        <button type="button" class="cf-add-btn" data-action="add-device" ${
          s.busy ? "disabled" : ""
        }>${esc(t.add_device)}</button>
        <div class="cf-preview">
          <div class="cf-preview-head">
            <span class="cf-preview-title">${esc(t.merge_preview)}</span>
            <span class="cf-preview-count" id="cf-merge-count">${this._mergeCountHtml()}</span>
          </div>
          <div id="cf-merge-body">${this._mergePreviewHtml()}</div>
        </div>
        ${this._baseError()}`;
    }

    _roleLabel(device, slaveCounter) {
      const t = this._t();
      const type = String(device.device_type || "").trim().toUpperCase();
      if (type === "BP") {
        return { label: t.role_battery, cls: "battery" };
      }
      const role = String(device.role || "unknown");
      if (role === "master") return { label: t.role_master, cls: "master" };
      if (role === "standalone") {
        return { label: t.role_standalone, cls: "master" };
      }
      if (role === "slave") {
        slaveCounter.n += 1;
        return {
          label: format(t.role_slave, { n: slaveCounter.n }),
          cls: "slave",
        };
      }
      return { label: t.role_unknown, cls: "slave" };
    }

    _plantDeviceCount(plant) {
      const count = Number(plant?.device_count);
      if (Number.isFinite(count)) return count;
      return Array.isArray(plant?.devices) ? plant.devices.length : 0;
    }

    _plantCard(plant) {
      const t = this._t();
      const id = String(plant.plant_id ?? "");
      const selected = this.state.selectedPlants.has(id);
      const expanded = this.state.expandedPlants.has(id);
      const count = this._plantDeviceCount(plant);
      const summary = plant.is_parallel
        ? format(t.parallel_summary, { n: count })
        : format(t.single_summary, { n: count });
      const devices = Array.isArray(plant.devices) ? plant.devices : [];
      const slaveCounter = { n: 0 };
      const rows = devices
        .map((device) => {
          const role = this._roleLabel(device, slaveCounter);
          return `
            <div class="cf-device-row">
              <span class="cf-role-badge ${role.cls}">${esc(role.label)}</span>
              <span class="cf-device-model">${esc(device.model || "—")}</span>
              <span class="cf-device-sn">${esc(device.device_sn || "")}</span>
            </div>`;
        })
        .join("");
      return `
        <div class="cf-plant-card${selected ? " selected" : ""}" data-plant-card="${esc(id)}">
          <div class="cf-plant-main">
            <label class="cf-check" title="${esc(plant.plant_name || id)}">
              <input type="checkbox" data-action="toggle-plant"
                data-plant-id="${esc(id)}" ${selected ? "checked" : ""}>
              <span class="cf-checkbox"></span>
            </label>
            <div class="cf-plant-info">
              <div class="cf-plant-name">${esc(plant.plant_name || id)}</div>
              <div class="cf-plant-sub">${esc(summary)}</div>
            </div>
            <button type="button" class="cf-expand-btn" data-action="toggle-expand"
              data-plant-id="${esc(id)}" ${devices.length ? "" : "disabled"}>
              ${esc(expanded ? t.collapse : t.expand)} ${expanded ? "▴" : "▾"}
            </button>
          </div>
          ${
            expanded
              ? `<div class="cf-plant-devices">${
                  rows ||
                  `<div class="cf-preview-empty">${esc(t.no_plant_devices)}</div>`
                }</div>`
              : ""
          }
        </div>`;
    }

    _selectedSummary() {
      const t = this._t();
      const selected = this.state.plants.filter((plant) =>
        this.state.selectedPlants.has(String(plant.plant_id ?? ""))
      );
      const total = selected.reduce(
        (sum, plant) => sum + this._plantDeviceCount(plant),
        0
      );
      return format(t.selected_summary, { n: selected.length, total });
    }

    _plantsBody() {
      const t = this._t();
      const plants = this.state.plants || [];
      return `
        <div class="cf-desc">${esc(t.select_plants_desc)}</div>
        <div class="cf-list-head">
          <span>${esc(t.cloud_plants)}</span>
          <span id="cf-selected-summary">${esc(this._selectedSummary())}</span>
        </div>
        ${this._baseError()}
        ${plants.map((plant) => this._plantCard(plant)).join("")}`;
    }

    _tcpConfirmBody() {
      const t = this._t();
      const groups = this.state.tcpGroups || [];
      const cards = groups
        .map((group) => {
          const members = Array.isArray(group.members) ? group.members : [];
          const badge =
            members.length > 1
              ? format(t.merged_badge, { n: members.length })
              : members.length === 1
                ? t.single_badge
                : format(t.device_count, { n: 0 });
          return `
            <div class="cf-confirm-card">
              <div class="cf-confirm-head">
                <span class="cf-confirm-name">${esc(group.name || "—")}</span>
                <span class="cf-badge">${esc(badge)}</span>
              </div>
              ${members
                .map(
                  (member) => `
                  <div class="cf-confirm-row">
                    <span class="cf-endpoint">${esc(member.endpoint || "—")}</span>
                    <span class="cf-badge-soft">${esc(t.tcp_link)}</span>
                  </div>`
                )
                .join("")}
            </div>`;
        })
        .join("");
      return `
        <div class="cf-desc">${esc(t.confirm_tcp_desc)}</div>
        ${this._baseError()}
        ${
          cards ||
          `<div class="cf-preview-empty">${esc(t.no_plant_devices)}</div>`
        }`;
    }

    _footerHtml() {
      const t = this._t();
      const s = this.state;
      const busy = s.busy;
      const status = busy ? s.busyText || t.submitting : "";
      let left = "";
      let primary = "";
      if (s.view === "cloud" || s.view === "local") {
        if (s.view === "local") {
          primary = `<button type="button" class="cf-btn primary" data-action="next-local"
            ${busy ? "disabled" : ""}>${esc(busy ? t.submitting : t.next)}</button>`;
        } else {
          primary = `<button type="button" class="cf-btn primary" data-action="next-cloud"
            ${busy ? "disabled" : ""}>${esc(busy ? t.submitting : t.next)}</button>`;
        }
      } else if (s.view === "plants") {
        left = `<button type="button" class="cf-btn secondary" data-action="back-cloud"
          ${busy ? "disabled" : ""}>${esc(t.prev)}</button>`;
        primary = `<button type="button" class="cf-btn primary" data-action="submit-plants"
          ${busy ? "disabled" : ""}>${esc(busy ? t.submitting : t.submit)}</button>`;
      } else if (s.view === "tcp_confirm") {
        left = `<button type="button" class="cf-btn secondary" data-action="back-tcp"
          ${busy ? "disabled" : ""}>${esc(t.back_edit)}</button>`;
        primary = `<button type="button" class="cf-btn primary" data-action="submit-tcp"
          ${busy ? "disabled" : ""}>${esc(busy ? t.submitting : t.submit)}</button>`;
      }
      return `
        <div class="cf-footer">
          ${left}
          <div class="cf-status" role="status">${esc(status)}</div>
          <div class="cf-actions">${primary}</div>
        </div>`;
    }

    _render(preserveScroll = false) {
      if (!this.alive) return;
      let scrollTop = 0;
      if (preserveScroll) {
        const oldBody = this.root.querySelector(".cf-body");
        if (oldBody) scrollTop = oldBody.scrollTop;
      }
      const view = this.state.view;
      let body = "";
      if (view === "cloud") {
        body = `${this._connectionBlock()}${this._cloudBody()}`;
      } else if (view === "local") {
        body = `${this._connectionBlock()}${this._localBody()}`;
      } else if (view === "plants") {
        body = this._plantsBody();
      } else if (view === "tcp_confirm") {
        body = this._tcpConfirmBody();
      }
      const wide = view === "plants" || view === "tcp_confirm" ? " wide" : "";
      this.backdrop.innerHTML = `
        <section class="cf-dialog${wide}" role="dialog" aria-modal="true" aria-label="${esc(
          this._title()
        )}">
          ${this._headerHtml()}
          <div class="cf-body" tabindex="-1">${body}</div>
          ${this._footerHtml()}
        </section>`;
      if (preserveScroll) {
        const newBody = this.root.querySelector(".cf-body");
        if (newBody) newBody.scrollTop = scrollTop;
      }
      this._bind();
    }

    _clearError(errorId, targetErrors, key, fieldWrapId = errorId) {
      if (targetErrors) delete targetErrors[key];
      const errEl = this.root.querySelector(`[data-error-for="${errorId}"]`);
      if (errEl) {
        errEl.textContent = "";
        errEl.style.display = "none";
      }
      const wrapEl = this.root.querySelector(
        `[data-field-wrap="${fieldWrapId}"]`
      );
      if (wrapEl) {
        const field = wrapEl.querySelector(".cf-field");
        if (field) field.classList.remove("cf-invalid");
      }
    }

    _updatePreview() {
      const count = this.root.querySelector("#cf-merge-count");
      const body = this.root.querySelector("#cf-merge-body");
      if (count) count.innerHTML = this._mergeCountHtml();
      if (body) body.innerHTML = this._mergePreviewHtml();
    }

    _bind() {
      const root = this.root;
      root
        .querySelectorAll('[data-action="close"]')
        .forEach((el) => el.addEventListener("click", () => this._close()));

      // Handle clicks on the whole label rather than relying on the native
      // radio change event, which some HA frontend versions swallow while the
      // flow dialog is being taken over.
      root.querySelectorAll("label.cf-radio").forEach((label) => {
        label.addEventListener("click", (ev) => {
          ev.preventDefault();
          const input = label.querySelector('input[type="radio"]');
          if (!input || input.disabled || this.state.busy) return;
          if (input.name === "cf-connection") {
            if (this.state.connection === input.value) return;
            this.state.connection = input.value;
            this.state.view = input.value === "local_tcp" ? "local" : "cloud";
            this.state.errors = {};
            this._render(true);
          } else if (input.name === "cf-server") {
            if (this.state.server === input.value) return;
            this.state.server = input.value;
            this._render(true);
          }
        });
      });

      root.querySelectorAll("[data-cloud-field]").forEach((el) => {
        el.addEventListener("input", () => {
          const field = el.dataset.cloudField;
          this.state[field] = el.value;
          this._clearError(
            `cloud-${field}`,
            this.state.errors,
            field,
            `cloud-${field}`
          );
          const errorEl = root.querySelector(`[data-error-for="cloud-${field}"]`);
          if (errorEl) {
            errorEl.textContent = "";
          }
          const wrap = root.querySelector(
            `[data-field-wrap="cloud-${field}"] .cf-field`
          );
          if (wrap) wrap.classList.remove("cf-invalid");
        });
      });

      const eye = root.querySelector('[data-action="toggle-password"]');
      if (eye) {
        eye.addEventListener("click", () => {
          this.state.showPassword = !this.state.showPassword;
          const input = root.querySelector('[data-cloud-field="password"]');
          if (input) {
            input.type = this.state.showPassword ? "text" : "password";
          }
          eye.innerHTML = this.state.showPassword ? ICON_EYE_OFF : ICON_EYE;
          const t = this._t();
          const label = this.state.showPassword
            ? t.hide_password
            : t.show_password;
          eye.setAttribute("aria-label", label);
          eye.setAttribute("title", label);
        });
      }

      root.querySelectorAll("[data-device-field]").forEach((el) => {
        el.addEventListener("input", () => {
          const index = Number(el.dataset.deviceIndex);
          const field = el.dataset.deviceField;
          const device = this.state.devices[index];
          if (!device) return;
          device[field] = el.value;
          delete device.errors[field];
          const errEl = root.querySelector(
            `[data-error-for="dev-${index}-${field}"]`
          );
          if (errEl) errEl.textContent = "";
          const wrap = root.querySelector(
            `[data-field-wrap="dev-${index}-${field}"] .cf-field`
          );
          if (wrap) wrap.classList.remove("cf-invalid");
          this._updatePreview();
        });
      });

      const addBtn = root.querySelector('[data-action="add-device"]');
      if (addBtn) {
        addBtn.addEventListener("click", () => {
          if (this.state.busy) return;
          this.state.devices.push(this._newDevice());
          this._render(true);
          const cards = this.root.querySelectorAll(".cf-device-card");
          const last = cards[cards.length - 1];
          last?.querySelector("input[data-device-field]")?.focus();
        });
      }

      root.querySelectorAll('[data-action="delete-device"]').forEach((el) => {
        el.addEventListener("click", () => {
          if (this.state.busy) return;
          const index = Number(el.dataset.index);
          this.state.devices.splice(index, 1);
          this.state.errors = {};
          this._render(true);
        });
      });

      root.querySelectorAll('[data-action="toggle-plant"]').forEach((el) => {
        el.addEventListener("change", () => {
          if (this.state.busy) return;
          const id = String(el.dataset.plantId || "");
          if (el.checked) {
            this.state.selectedPlants.add(id);
            this.state.expandedPlants.add(id);
          } else {
            this.state.selectedPlants.delete(id);
          }
          this.state.errors = {};
          this._render(true);
        });
      });

      root.querySelectorAll('[data-action="toggle-expand"]').forEach((el) => {
        el.addEventListener("click", () => {
          const id = String(el.dataset.plantId || "");
          if (this.state.expandedPlants.has(id)) {
            this.state.expandedPlants.delete(id);
          } else {
            this.state.expandedPlants.add(id);
          }
          this._render(true);
        });
      });

      const nextCloud = root.querySelector('[data-action="next-cloud"]');
      if (nextCloud) {
        nextCloud.addEventListener("click", () =>
          this._handleAction(() => this._submitCloud())
        );
      }
      const nextLocal = root.querySelector('[data-action="next-local"]');
      if (nextLocal) {
        nextLocal.addEventListener("click", () =>
          this._handleAction(() => this._submitLocal())
        );
      }
      const submitPlants = root.querySelector('[data-action="submit-plants"]');
      if (submitPlants) {
        submitPlants.addEventListener("click", () =>
          this._handleAction(() => this._submitPlants())
        );
      }
      const backCloud = root.querySelector('[data-action="back-cloud"]');
      if (backCloud) {
        backCloud.addEventListener("click", () =>
          this._handleAction(() => this._backFromPlants())
        );
      }
      const submitTcp = root.querySelector('[data-action="submit-tcp"]');
      if (submitTcp) {
        submitTcp.addEventListener("click", () =>
          this._handleAction(() => this._submitTcpConfirm())
        );
      }
      const backTcp = root.querySelector('[data-action="back-tcp"]');
      if (backTcp) {
        backTcp.addEventListener("click", () =>
          this._handleAction(() => this._backFromTcpConfirm())
        );
      }
    }

    async _handleAction(action) {
      if (this.state.busy) return;
      try {
        await action();
      } catch (err) {
        this.state.busy = false;
        this.state.busyText = "";
        this.state.errors = {
          ...(this.state.errors || {}),
          _base: this._errorFromException(err),
        };
        this._render(true);
      }
    }

    _errorFromException(err) {
      const body = err?.body;
      if (body?.errors) {
        const first = Object.values(body.errors)[0];
        if (first) return String(first);
      }
      if (body?.message) return String(body.message);
      if (err?.message) return String(err.message);
      return "unknown";
    }

    async _postFlow(data) {
      try {
        return await this.hass.callApi(
          "POST",
          `config/config_entries/flow/${this.flowId}`,
          data
        );
      } catch (err) {
        const body = err?.body;
        if (body?.errors) {
          return {
            type: "form",
            step_id: this.step?.step_id,
            flow_id: this.flowId,
            errors: body.errors,
          };
        }
        throw err;
      }
    }

    async _deleteFlow() {
      if (!this.flowId) return;
      const old = this.flowId;
      this.flowId = "";
      try {
        await this.hass.callApi(
          "DELETE",
          `config/config_entries/flow/${old}`
        );
      } catch (_err) {
        /* already gone or finished */
      }
    }

    async _createFreshFlow() {
      await this._deleteFlow();
      const step = await this.hass.callApi(
        "POST",
        "config/config_entries/flow",
        { handler: "felicity_energy" }
      );
      this._setStep(step);
      return step;
    }

    async _handOffNative(step) {
      const dialog = this.dialog;
      this.alive = false;
      this.cleanup();
      if (!dialog) return;
      if (this._nativeUi) this._nativeUi.style.display = "";
      dialog.style.display = "";
      dialog.removeEventListener("dialog-closed", this._onDialogClosed);
      // The native modal was closed while the overlay was active; reopen it
      // so create_entry/abort/external steps remain visible.
      this._openNativeModal();
      if (typeof dialog._processStep === "function") {
        try {
          await dialog._processStep(Promise.resolve(step), true);
          return;
        } catch (_err) {
          /* fall through to direct assignment */
        }
      }
      dialog._step = step;
      dialog.requestUpdate?.();
    }

    _close() {
      if (!this.dialog) return;
      const dialog = this.dialog;
      this._cleanupOverlayOnly();
      try {
        dialog.closeDialog();
      } catch (_err) {
        /* ignore */
      }
      this.cleanup();
      if (this._nativeUi) this._nativeUi.style.display = "";
      dialog.style.display = "";
      dialog.removeEventListener("dialog-closed", this._onDialogClosed);
    }

    _cleanupOverlayOnly() {
      if (this.host) {
        this.host.remove();
        this.host = null;
      }
      this.alive = false;
    }

    cleanup() {
      this.alive = false;
      if (this._nativeCloseTimer) {
        clearTimeout(this._nativeCloseTimer);
        this._nativeCloseTimer = null;
      }
      if (this.host) {
        this.host.remove();
        this.host = null;
      }
      if (this.dialog) {
        this.dialog.__felicityAttached = false;
        this.dialog.__felicityController = null;
      }
    }

    _showFlowErrors(errors) {
      const mapped = {};
      for (const [key, value] of Object.entries(errors || {})) {
        if (key === "base") mapped._base = value;
        else mapped[key] = value;
      }
      this.state.errors = mapped;
    }

    _parsePlants(step) {
      const raw = step?.description_placeholders?.plants_json;
      const parsed = parseJson(raw, []);
      return parsed.map((plant) => {
        const devices = Array.isArray(plant.devices) ? plant.devices : [];
        const count = Number(plant.device_count);
        return {
          plant_id: String(plant.plant_id ?? ""),
          plant_name: String(plant.plant_name ?? plant.plant_id ?? ""),
          device_count: Number.isFinite(count) ? count : devices.length,
          is_parallel: Boolean(plant.is_parallel),
          devices,
        };
      });
    }

    _parseTcpGroups(step) {
      const raw = step?.description_placeholders?.devices_json;
      const parsed = parseJson(raw, []);
      return parsed.map((group) => ({
        name: String(group.name ?? ""),
        members: (Array.isArray(group.members) ? group.members : []).map(
          (member) => ({
            endpoint: String(member.endpoint ?? ""),
            device_name: String(member.device_name ?? ""),
            profile: String(member.profile ?? ""),
          })
        ),
      }));
    }

    async _ensureCloudLogin() {
      let step = this.step;
      if (
        this.needsRestart ||
        !step ||
        !["user", "cloud_login"].includes(step.step_id)
      ) {
        step = await this._createFreshFlow();
        this.needsRestart = false;
      }
      if (step.type !== "form" || step.step_id === "user") {
        const conn = await this._postFlow({ connection: "cloud" });
        if (!(conn.type === "form" && conn.step_id === "cloud_login")) {
          return conn;
        }
        this._setStep(conn);
        step = conn;
      }
      return step;
    }

    async _submitCloud() {
      const t = this._t();
      this.state.errors = {};
      const username = String(this.state.username || "").trim();
      const password = String(this.state.password || "");
      let missing = false;
      if (!username) {
        this.state.errors.username = "required";
        missing = true;
      }
      if (!password) {
        this.state.errors.password = "required";
        missing = true;
      }
      if (missing) {
        this._render();
        return;
      }
      this.state.busy = true;
      this.state.busyText = t.submitting;
      this._render(true);
      const ready = await this._ensureCloudLogin();
      if (!(ready.type === "form" && ready.step_id === "cloud_login")) {
        if (ready.type === "form") {
          this._setStep(ready);
          this._showFlowErrors(ready.errors);
          this.state.busy = false;
          this.state.busyText = "";
          this._render(true);
          return;
        }
        await this._handOffNative(ready);
        return;
      }
      const resp = await this._postFlow({
        server: this.state.server,
        login_method: this.state.loginMethod || "open_api",
        username,
        password,
      });
      if (resp.type === "form" && resp.step_id === "cloud_login") {
        this._setStep(resp);
        this._showFlowErrors(resp.errors);
        this.state.busy = false;
        this.state.busyText = "";
        this._render(true);
        return;
      }
      await this._afterLoginStep(resp);
    }

    async _afterLoginStep(resp) {
      if (resp.type === "form" && resp.step_id === "plants") {
        this._setStep(resp);
        this.state.plants = this._parsePlants(resp);
        this.state.selectedPlants = new Set();
        this.state.expandedPlants = new Set();
        this.state.view = "plants";
        this.state.errors = {};
        this.state.busy = false;
        this.state.busyText = "";
        this._render();
        return;
      }
      if (resp.type === "form" && resp.step_id === "dashboard") {
        this._setStep(resp);
        await this._submitDashboard(this.state.view);
        return;
      }
      if (resp.type === "form") {
        this._setStep(resp);
        this._showFlowErrors(resp.errors);
        this.state.busy = false;
        this.state.busyText = "";
        this._render(true);
        return;
      }
      await this._handOffNative(resp);
    }

    async _submitDashboard(failureView) {
      const t = this._t();
      this.state.busy = true;
      this.state.busyText = t.submitting_plants;
      this._render(true);
      const resp = await this._postFlow({ aggregated_dashboard: true });
      if (resp.type === "form" && resp.step_id === "dashboard") {
        this._setStep(resp);
        this._showFlowErrors(resp.errors);
        if (!Object.keys(resp.errors || {}).length) {
          this.state.errors = { _base: "unknown" };
        }
        this.state.view = failureView;
        this.needsRestart = true;
        this.state.busy = false;
        this.state.busyText = "";
        this._render(true);
        return;
      }
      if (resp.type === "form") {
        await this._afterLoginStep(resp);
        return;
      }
      await this._handOffNative(resp);
    }

    async _ensureCloudPlants() {
      if (!this.needsRestart && this.step?.step_id === "plants") {
        return this.step;
      }
      const fresh = await this._createFreshFlow();
      this.needsRestart = false;
      const conn = await this._postFlow({ connection: "cloud" });
      if (!(conn.type === "form" && conn.step_id === "cloud_login")) {
        return conn;
      }
      this._setStep(conn);
      return await this._postFlow({
        server: this.state.server,
        login_method: this.state.loginMethod || "open_api",
        username: String(this.state.username || "").trim(),
        password: String(this.state.password || ""),
      });
    }

    async _submitPlants() {
      const t = this._t();
      this.state.errors = {};
      const selected = [...this.state.selectedPlants];
      if (!selected.length) {
        this.state.errors = { _base: "no_plants_selected" };
        this._render(true);
        return;
      }
      this.state.busy = true;
      this.state.busyText = t.submitting_plants;
      this._render(true);
      let step = await this._ensureCloudPlants();
      if (step.type === "form" && step.step_id === "cloud_login") {
        this._setStep(step);
        this._showFlowErrors(step.errors);
        this.state.view = "cloud";
        this.state.busy = false;
        this.state.busyText = "";
        this._render();
        return;
      }
      if (step.type === "form" && step.step_id === "plants") {
        this._setStep(step);
        this.state.plants = this._parsePlants(step);
      } else if (step.type === "form" && step.step_id === "dashboard") {
        this._setStep(step);
        await this._submitDashboard("plants");
        return;
      } else if (step.type !== "form") {
        await this._handOffNative(step);
        return;
      } else {
        this._setStep(step);
        this._showFlowErrors(step.errors);
        this.state.busy = false;
        this.state.busyText = "";
        this._render(true);
        return;
      }
      const resp = await this._postFlow({ plants: selected });
      if (resp.type === "form" && resp.step_id === "plants") {
        this._setStep(resp);
        this._showFlowErrors(resp.errors);
        this.state.busy = false;
        this.state.busyText = "";
        this._render(true);
        return;
      }
      if (resp.type === "form" && resp.step_id === "dashboard") {
        this._setStep(resp);
        await this._submitDashboard("plants");
        return;
      }
      if (resp.type === "form") {
        this._setStep(resp);
        this._showFlowErrors(resp.errors);
        this.state.busy = false;
        this.state.busyText = "";
        this._render(true);
        return;
      }
      await this._handOffNative(resp);
    }

    async _backFromPlants() {
      const t = this._t();
      this.state.busy = true;
      this.state.busyText = t.validating;
      this._render(true);
      const step = await this._createFreshFlow();
      this.needsRestart = false;
      this.state.view = "cloud";
      this.state.plants = [];
      this.state.selectedPlants = new Set();
      this.state.expandedPlants = new Set();
      this.state.errors = {};
      this.state.busy = false;
      this.state.busyText = "";
      this._setStep(step);
      this._render();
    }

    _validateLocal() {
      let ok = true;
      const seen = new Set();
      for (const device of this.state.devices) {
        device.errors = {};
        const host = String(device.host || "").trim();
        const portText = String(device.port ?? "").trim();
        const unitText = String(device.unit_id ?? "").trim();
        const plant = String(device.plant_name || "").trim();
        if (!host) {
          device.errors.host = "required";
          ok = false;
        } else if (
          host.includes("://") ||
          host.includes("/") ||
          /\s/.test(host)
        ) {
          device.errors.host = "invalid_host";
          ok = false;
        }
        const port = Number(portText);
        let portOk = true;
        if (!portText) {
          device.errors.port = "required";
          ok = false;
          portOk = false;
        } else if (!Number.isInteger(port) || port < 1 || port > 65535) {
          device.errors.port = "invalid_port";
          ok = false;
          portOk = false;
        }
        const unit = Number(unitText);
        let unitOk = true;
        if (!unitText) {
          device.errors.unit_id = "required";
          ok = false;
          unitOk = false;
        } else if (!Number.isInteger(unit) || unit < 1 || unit > 247) {
          device.errors.unit_id = "invalid_unit_id";
          ok = false;
          unitOk = false;
        }
        if (!plant) {
          device.errors.plant_name = "required";
          ok = false;
        }
        if (host && portOk && unitOk) {
          const key = `${host}:${port}:${unit}`;
          if (seen.has(key)) {
            device.errors._base = "endpoint_taken";
            ok = false;
          } else {
            seen.add(key);
          }
        }
      }
      if (!this.state.devices.length) {
        this.state.errors = { _base: "no_devices" };
        return false;
      }
      return ok;
    }

    _applyDeviceErrors(index, errors) {
      const device = this.state.devices[index];
      if (!device) return;
      device.errors = {};
      const mapped = {};
      for (const [key, value] of Object.entries(errors || {})) {
        if (key === "base") {
          device.errors._base = value;
          mapped._base = value;
        } else if (["host", "port", "unit_id", "plant_name"].includes(key)) {
          device.errors[key] = value;
          mapped[key] = value;
        } else {
          device.errors._base = value;
          mapped._base = value;
        }
      }
      if (!Object.keys(mapped).length) {
        device.errors._base = "unknown";
      }
    }

    async _submitLocal() {
      const t = this._t();
      this.state.errors = {};
      if (!this.state.devices.length) {
        this.state.errors = { _base: "no_devices" };
        this._render(true);
        return;
      }
      if (!this._validateLocal()) {
        this._render(true);
        return;
      }
      this.state.busy = true;
      this.state.busyText = t.validating;
      this._render(true);
      let step = this.step;
      if (
        this.needsRestart ||
        !step ||
        !["user", "tcp_device"].includes(step.step_id)
      ) {
        step = await this._createFreshFlow();
        this.needsRestart = false;
      }
      if (step.type !== "form" || step.step_id === "user") {
        const conn = await this._postFlow({ connection: "local_tcp" });
        if (conn.type === "form" && conn.step_id === "user") {
          this._setStep(conn);
          this._showFlowErrors(conn.errors);
          this.state.view = "local";
          this.state.busy = false;
          this.state.busyText = "";
          this._render(true);
          return;
        }
        if (!(conn.type === "form" && conn.step_id === "tcp_device")) {
          await this._handleLocalUnexpected(conn);
          return;
        }
        this._setStep(conn);
        step = conn;
      }
      const devices = this.state.devices;
      const total = devices.length;
      for (let index = 0; index < total; index += 1) {
        const device = devices[index];
        this.state.busyText = format(t.reading_device, {
          i: index + 1,
          n: total,
        });
        this._render(true);
        const resp = await this._postFlow({
          connection: "local_tcp",
          host: String(device.host || "").trim(),
          port: Number(String(device.port || "").trim()),
          plant_name: String(device.plant_name || "").trim(),
          unit_id: Number(String(device.unit_id || "").trim() || "1"),
          device_name: "",
        });
        if (resp.type === "form" && resp.step_id === "tcp_device") {
          this._setStep(resp);
          this._applyDeviceErrors(index, resp.errors);
          this.needsRestart = true;
          this.state.busy = false;
          this.state.busyText = "";
          this._render(true);
          return;
        }
        if (!(resp.type === "form" && resp.step_id === "tcp_add_another")) {
          await this._handleLocalUnexpected(resp);
          return;
        }
        this._setStep(resp);
        if (index < total - 1) {
          const next = await this._postFlow({ add_another: true });
          if (!(next.type === "form" && next.step_id === "tcp_device")) {
            await this._handleLocalUnexpected(next);
            return;
          }
          this._setStep(next);
        }
      }
      const confirm = await this._postFlow({ add_another: false });
      if (confirm.type === "form" && confirm.step_id === "tcp_confirm") {
        this._setStep(confirm);
        this.state.tcpGroups = this._parseTcpGroups(confirm);
        this.state.view = "tcp_confirm";
        this.state.errors = {};
        this.state.busy = false;
        this.state.busyText = "";
        this.needsRestart = false;
        this._render();
        return;
      }
      await this._handleLocalUnexpected(confirm);
    }

    async _handleLocalUnexpected(step) {
      if (step.type === "form" && step.step_id === "tcp_confirm") {
        this._setStep(step);
        this.state.tcpGroups = this._parseTcpGroups(step);
        this.state.view = "tcp_confirm";
        this.state.errors = {};
        this.state.busy = false;
        this.state.busyText = "";
        this.needsRestart = false;
        this._render();
        return;
      }
      if (step.type === "form" && step.step_id === "tcp_add_another") {
        // Before creating the entry the flow expects a final answer.
        const confirm = await this._postFlow({ add_another: false });
        if (confirm.type === "form" && confirm.step_id === "tcp_confirm") {
          this._setStep(confirm);
          this.state.tcpGroups = this._parseTcpGroups(confirm);
          this.state.view = "tcp_confirm";
          this.state.errors = {};
          this.state.busy = false;
          this.state.busyText = "";
          this.needsRestart = false;
          this._render();
          return;
        }
        await this._handleLocalUnexpected(confirm);
        return;
      }
      if (step.type === "form") {
        this._setStep(step);
        this._showFlowErrors(step.errors);
        this.state.busy = false;
        this.state.busyText = "";
        this.needsRestart = true;
        this._render(true);
        return;
      }
      await this._handOffNative(step);
    }

    async _submitTcpConfirm() {
      const t = this._t();
      this.state.errors = {};
      this.state.busy = true;
      this.state.busyText = t.submitting;
      this._render(true);
      const resp = await this._postFlow({});
      if (resp.type === "form") {
        this._setStep(resp);
        this._showFlowErrors(resp.errors);
        this.state.busy = false;
        this.state.busyText = "";
        this._render(true);
        return;
      }
      await this._handOffNative(resp);
    }

    async _backFromTcpConfirm() {
      const t = this._t();
      this.state.busy = true;
      this.state.busyText = t.validating;
      this._render(true);
      const fresh = await this._createFreshFlow();
      this.needsRestart = false;
      if (fresh.type !== "form" || fresh.step_id !== "user") {
        await this._handOffNative(fresh);
        return;
      }
      const conn = await this._postFlow({ connection: "local_tcp" });
      if (conn.type === "form" && conn.step_id === "tcp_device") {
        this._setStep(conn);
        this.state.view = "local";
        this.state.errors = {};
        this.state.busy = false;
        this.state.busyText = "";
        this._render();
        return;
      }
      if (conn.type === "form" && conn.step_id === "user") {
        this._setStep(conn);
        this._showFlowErrors(conn.errors);
        this.state.view = "local";
        this.state.busy = false;
        this.state.busyText = "";
        this._render(true);
        return;
      }
      await this._handleLocalUnexpected(conn);
    }
  }

  const waitForStep = async (dialog, timeoutMs = 4000) => {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      if (dialog._step && dialog._step.flow_id) return dialog._step;
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
    return null;
  };

  const isFelicityParams = (params) =>
    Boolean(
      params &&
        (params.startFlowHandler === "felicity_energy" ||
          (params.domain === "felicity_energy" &&
            params.flowConfig?.flowType === "config_flow"))
    );

  const attachFlow = (dialog, params, step) => {
    if (dialog.__felicityAttached) return;
    if (!dialog.hass) {
      dialog.hass =
        document.querySelector("home-assistant")?.hass || window.hass;
    }
    dialog.__felicityAttached = true;
    try {
      dialog.__felicityController = new FelicityFlowUI(dialog, params, step);
    } catch (err) {
      dialog.__felicityAttached = false;
      dialog.style.display = "";
      console.error("Felicity setup dialog failed to initialise", err);
    }
  };

  const patchDialog = () => {
    const elementClass = customElements.get("dialog-data-entry-flow");
    if (!elementClass || elementClass.prototype.__felicityPatched) return false;
    const proto = elementClass.prototype;
    const originalShow = proto.showDialog;
    if (typeof originalShow !== "function") return false;
    proto.showDialog = async function patchedShowDialog(params) {
      const result = await originalShow.call(this, params);
      if (!isFelicityParams(params)) return result;
      const step = await waitForStep(this);
      if (!step) return result;
      // Only take over when this is the integration setup flow, not a
      // reauth/options dialog that reuses the same element.
      if (step.handler && step.handler !== "felicity_energy") {
        return result;
      }
      attachFlow(this, params, step);
      return result;
    };
    proto.__felicityPatched = true;
    return true;
  };

  const install = () => {
    if (patchDialog()) return;
    if (typeof customElements !== "undefined" && customElements.whenDefined) {
      customElements
        .whenDefined("dialog-data-entry-flow")
        .then(() => {
          patchDialog();
        })
        .catch(() => {});
    }
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", install, { once: true });
  } else {
    install();
  }
})();
