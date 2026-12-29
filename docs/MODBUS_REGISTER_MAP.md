# Felicity Energy — IVGM8K Modbus 寄存器映射（VERIFIED）

| 项目 | 内容 |
| --- | --- |
| 文档状态 | **VERIFIED（IVGM8K）** — 地址来自厂商寄存器协议文档 |
| 目标版本 | `0.20.0` |
| 配套设计 | `docs/MODBUS_DESIGN.md` |
| 适用 profile | `ivgm8k_v1`（`modbus_profiles.IVGM8K_PROFILE`） |
| 数据来源 | `FLS INVERTER Communication Protocol RS485 20230328(5)_IVGM8K(1).pdf` §3.1/§3.2 + 客户字段映射表 `Fsolar_HA_市场需求字段映射 V6.04`（IVGM8K 页） + 白名单 `Felicity_HA_字段映射与控制白名单 V0.1`（E-01…E-07 电量口径） + 客户 2026-12-25 确认的日/月电量寄存器与 Home Load 映射 |
| 交叉核对 | `IVGM50K对外通讯协议.pdf`：同族但功率寄存器为 0.1 kW，**8K 为整数 W**，不可混用 |
| 适用实体 | 由 `VERIFIED_PROFILES` 驱动；`trex_ivgm_v1_simulated` 仅存在于测试 |

---

## 0. 使用限制

1. 本页是 `ivgm8k_v1` 的唯一地址来源；`modbus_profiles.py` 与本文不一致时视为缺陷。
2. 厂商文档把 **PV3/PV4 功率与累计电量、电池 2、C 相电网/负载** 标注为“8K donot support”。
   `ReadPlan.execute()` 遇到被拒绝的地址会让**整个读块**失败（整次轮询 `UpdateFailed`），
   因此这些寄存器**不进入** 8K 档案；换型号时新增 profile id，不修改 `ivgm8k_v1`。
3. 缺失值一律 `None` → HA `unknown`；不填 `0`，不做 stale fallback。
4. 该型号文档未给出角色寄存器，档案以 `identity.default_role="standalone"` 声明直接连接的单机角色；写实体按 §5 的档案范围生成，仅 `master`/`standalone` 可写，仍遵守写前读、同值跳过、限流与 30 秒回读。

---

## 1. 地址与编码约定

| 项 | 约定 |
| --- | --- |
| 地址基准 | 0-based，直接传给 `ModbusUnit.read_holding_registers()` |
| 区 | 全部 Holding（协议文档 §2.3.1 功能码 `0x03`） |
| 字宽 | `u16` / `s16` 占 1 个寄存器；`u32` 占 2 个，**高位在前**（`word_order="big"`） |
| 功率符号 | 电网 / 负载 / 电池 / PV 均为 `s16`，负值表示反向（售电、放电） |
| 倍率 | 功率为整数 W；SOC 与所有电量计数器为 0.1（`scale=0.1`） |
| 读块 | 见 §7；单块不超过 125 个寄存器 |

---

## 2. Profile 总览

| profile id | 型号 | 角色判定 | 原生电量 | 写支持 | 状态 |
| --- | --- | --- | --- | --- | --- |
| `ivgm8k_v1` | IVGM8K（单相双 MPPT + 电池 1） | 无角色寄存器；档案声明 `standalone` | 是 | 是（§5） | VERIFIED |
| `trex_ivgm_v1_simulated` | 测试样本 | 模拟 `0/1/2` | 否 | 否 | SIMULATED（仅测试） |

---

## 2.1 统一寄存器管理

TCP 通道只从 `modbus_profiles.REGISTER_CATALOG` 解析寄存器定义：

- **大类表**以设备大类为键。IVGM8K 的大类是 `0x151`，由 `0xF800` 读取；
  表内按 `(寄存器空间, 地址)` 索引，每条定义同时携带字段名、编码、倍率、
  标签与可写规格。身份寄存器也在目录中，但只用于分类和档案选择，不进入
  快照字段或实体。
- **小类表**以 `(大类, 小类)` 为键，小类由 `0xF801` 读取。解析时先取大类表，
  再用命中的小类表**整条替换**相同地址的父定义；未登记的小类只使用大类表，
  不猜测寄存器。只覆盖一部分字节、同一字段重复声明或写地址与读地址不一致
  会在构建目录时直接报错。
- 试读把 `0xF800` / `0xF801` 存入 device subentry，运行时 `DeviceRef` 携带
  两值，`get_profile()` 据此生成最终 `ModbusProfile`。旧条目没有这两项时
  仍使用已验证的大类表，不会改变现有轮询与控制行为。
- 大类/小类只决定寄存器定义；角色、写权限、能量聚合和读块校验仍由生成的
  profile 按原有规则验证，不绕过 `AGENTS.md` 的写保护。
- 试读读到的 `0xF800` 大类若不在 `REGISTER_CATALOG.major` 中，配置流程返回
  `modbus_device_class_unsupported`，明确提示该设备不受支持，而不是笼统地
  报“档案不匹配”。

---

## 3. 读取寄存器表

`profile field` 是 `modbus_profiles` 里的字段名；`snapshot` 是最终进入 `FelicitySnapshot` 的字段。
没有直接寄存器的快照字段由 `sums` 聚合（见 §6）。

| profile field | 地址 | 原始类型 | scale | 单位 | snapshot | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `work_mode` | `0x1100` | u16 | 1 | — | `work_mode` | VERIFIED | 经 `open_api.WORK_MODE_LABELS` 转为运行状态文本；未知码保留原始数字 |
| `collector_sn` | `0x5104`–`0x5113` | ASCII × 16 | 1 | — | `collector_sn` | VERIFIED（客户 2026-12-15） | 每字两位数字，高字节在前；`0x0000` 为填充 |
| `battery_max_charged_current` | `0x2117` | u16 | 0.1 | A | `battery_max_charged_current` | VERIFIED（客户 2026-12-15） | 服务字段范围 `0..1900`；可写（§5） |
| `battery_max_discharge_current` | `0x2118` | u16 | 0.1 | A | `battery_max_discharge_current` | VERIFIED（客户 2026-12-15） | 服务字段范围 `0..1900`；可写（§5） |
| `grid_auto_start_charge_soc` | `0x2120` | u16 | 1 | % | `grid_auto_start_charge_soc` | VERIFIED（客户 2026-12-15） | `0..100`；可写（§5） |
| `grid_auto_exit_charge_soc` | `0x2121` | u16 | 1 | % | `grid_auto_exit_charge_soc` | VERIFIED（客户 2026-12-15） | `0..100`；可写（§5） |
| `gen_auto_start_charge_soc` | `0x2122` | u16 | 1 | % | `gen_auto_start_charge_soc` | VERIFIED（客户 2026-12-15） | `0..100`；可写（§5） |
| `gen_auto_exit_charge_soc` | `0x2123` | u16 | 1 | % | `gen_auto_exit_charge_soc` | VERIFIED（客户 2026-12-15） | `0..100`；可写（§5） |
| `operated_mode` | `0x2144` | u16 | 1 | — | `operated_mode` | VERIFIED（客户 2026-12-15） | `0..52`；可写（§5） |
| `warning_word_0`…`warning_word_5` | `0x110B`–`0x1110` | u16 × 6 | 1 | — | `alarm`（告警码） | VERIFIED（客户 2026-12-15） | 跨字按位序 +1，取最低置位 bit；与故障互不影响 |
| 未映射 | `0x1111` | u16 | — | — | — | VERIFIED（未使用） | 故障类型 bit；未映射到实体 |
| `fault_word_0`…`fault_word_5` | `0x1112`–`0x1117` | u16 × 6 | 1 | — | `problem`（故障码） | VERIFIED（客户 2026-12-15） | `0x1112` bit0→`01`，`0x1117` bit0→`81`；与告警互不影响 |
| `pv1_power_w` | `0x1128` | s16 | 1 | W | `solar_power_w`（求和） | VERIFIED | 文档：`PV1 Power W` |
| `pv2_power_w` | `0x1129` | s16 | 1 | W | `solar_power_w`（求和） | VERIFIED | 文档：`PV2 Power W` |
| `battery_power_w` | `0x1131` | s16 | 1 | W | `battery_power_w` | VERIFIED | `Bat1Power W` |
| `battery_soc` | `0x1138` | u16 | 0.1 | % | `battery_soc` | VERIFIED（客户 2026-12-15） | 电池 1 SOC；优先显示 |
| `battery_soc_2` | `0x113B` | u16 | 0.1 | % | `battery_soc`（回退） | VERIFIED（客户 2026-12-15） | 电池 2 SOC；仅电池 1 缺席时使用 |
| `heat_sink_temp_a` | `0x1144` | s16 | 1 | °C | `heat_sink_temp_c`（最大值） | VERIFIED（客户 2026-12-15） | 散热器探头 A |
| `heat_sink_temp_b` | `0x1145` | s16 | 1 | °C | `heat_sink_temp_c`（最大值） | VERIFIED（客户 2026-12-15） | 散热器探头 B；任一探头缺值则 `None` |
| `ambient_temp_c` | `0x1146` | s16 | 1 | °C | `ambient_temp_c` | VERIFIED（客户 2026-12-15） | 环境温度 |
| `home_a_power_w` | `0x1120` | s16 | 1 | W | `home_power_w`（求和） | VERIFIED（客户 2026-12-15） | A 相家庭负载 |
| `home_b_power_w` | `0x1121` | s16 | 1 | W | `home_power_w`（求和） | VERIFIED（客户 2026-12-15） | B 相家庭负载 |
| `home_c_power_w` | `0x1122` | s16 | 1 | W | `home_power_w`（求和） | VERIFIED（客户 2026-12-15） | C 相家庭负载 |
| `grid_a_power_w` | `0x1173` | s16 | 1 | W | `grid_power_w`（求和） | VERIFIED（客户 2026-12-15） | A 相购/售电 |
| `grid_b_power_w` | `0x1174` | s16 | 1 | W | `grid_power_w`（求和） | VERIFIED（客户 2026-12-15） | B 相 |
| `grid_c_power_w` | `0x1175` | s16 | 1 | W | `grid_power_w`（求和） | VERIFIED（客户 2026-12-15） | C 相 |

`grid_import_power_w` / `grid_export_power_w` 保持 `None`：该型号每个相只有一个带符号的
功率寄存器，无法在不猜测的前提下拆出购/售两个物理通道。

### 3.1 明确排除的寄存器（8K 不支持）

| 地址 | 文档标注 | 影响 |
| --- | --- | --- |
| `0x112A` / `0x112B` | `PV3/PV4 Power(8K donot support)` | 4 MPPT 机型需新增 profile |
| `0x1133` | `Bat2 Power(8K donot support)` | 双电池机型需新增 profile |
| `0x117B` | `Load_CPhaseP(8K donot support)` | 三相 8K 需新增 profile |
| `0x1199`–`0x119C` | PV3/PV4 累计电量 | 同上 |
| `0x11A1`–`0x11A4` | 电池 2 充/放电量 | 同上 |

客户 2026-12-15 实测确认 `0x113B`（电池 2 SOC，见 §3 `battery_soc_2`）与
`0x1175`（电网 C 相功率，见 §3 `grid_c_power_w`）在 IVGM8K 上可用，因此不在此排除表中。

---

## 4. 身份寄存器

| 用途 | 地址 | 原始类型 | 说明 | 状态 |
| --- | --- | --- | --- | --- |
| 设备大类 | `0xF800` | u16 | 文档 `Device TypeID`；IVGM8K 为 `0x151`，选择大类寄存器表 | VERIFIED（统一目录） |
| 设备子类 | `0xF801` | u16 | `Device SubTypeID`；与大类组成 `(0x151, 小类)` 覆盖键 | VERIFIED（统一目录） |
| 序列号 | `0xF804`–`0xF808` | u16 × 5 | 每组为一个 4 位十进制数，高位补零；例如 `209/600/4800/0000/0001` → `02090600480000000001`（合成示例）。写入 Device Registry 的 `device_sn` | VERIFIED（客户 2026-12-15） |
| SN 长度 | `0xF809` | u16 | `SNLen`，序列号位数；拼接后按此长度截取，非法长度或分组按 `None` 处理 | VERIFIED（客户 2026-12-15） |
| 显示板软件版本 | `0xF80A` | u16 | 单寄存器版本码，未映射到 HA 字段 | VERIFIED（未使用） |
| cloud `firmwareVersion` | `0xF80B` | u16 | 版本号原始码，按十进制字符串写入 `firmware_version` | VERIFIED（客户 2026-12-15） |
| cloud `fwVersion` | `0xF80C` | u16 | `firmwareVersion` 无值时回退，写入同一个 `firmware_version` | VERIFIED（客户 2026-12-15） |
| MCU1/MCU2/硬件版本 | `0xF80D`–`0xF80F` | u16 | 未映射 | VERIFIED（未使用） |
| Flash 数据版本 | `0xF814` | u16 | 未映射 | VERIFIED（未使用） |

该型号**没有**角色寄存器，也没有型号字符串寄存器，因此：

- `identity.role = None`、`identity.default_role = "standalone"`：直接连接的本地单机声明为 `standalone`，`supports_writes=True`，写实体按 §5 创建；只允许 `master`/`standalone`，Slave 和未知角色仍被拒绝；
- `identity.model = None` → `device_model` 不由身份寄存器决定；档案由 `0xF800`/`0xF801`
  组成的设备类与型号前缀共同判定。同族小型号优先通过小类覆盖表复用大类定义，
  只有大类不同才新增 profile id。

TCP 兼容规则（客户 2026-12-15）：

- 只要一次快照来自成功的寄存器读取，`device_status` 就是 `normal`（在线）；
  Poll 失败时 coordinator 把实体标记为 unavailable，而不是伪造 offline 快照。
- `device_model` 与 `rated_power_kwp` 由 SN 前 10 位查客户提供的
  `custom_components/felicity_energy/data/product_model.csv`：
  `product_code` 对应 SN 前 10 位，`device_model` 是型号，
  `nameplate_rated_power`（如 `29.9kW`）换算为 kWp。CSV 在模块加载时读取一次；
  未收录的前缀、位数不足或额定功率无法解析时均保持 `None`，不猜测型号或功率。
  新增/修正匹配关系只需维护该 CSV，无需改代码。

---

## 5. 写入寄存器表

`ivgm8k_v1` 已声明可写（`supports_writes=True`），生成与云模式相同的 `select`/`number`
控制实体，并由同一 `custom:felicity-controls-card` 保存。每个字段只写自身寄存器：

| profile field | 地址 | 类型 | scale | 工程范围 | 标签/说明 |
| --- | --- | --- | --- | --- | --- |
| `operated_mode` | `0x2144` | u16 | 1 | `0..52` | `OPERATED_MODE_LABELS`（0/1/2/4）；只接受已确认标签/码 |
| `grid_auto_start_charge_soc` | `0x2120` | u16 | 1 | `0..100` | %；与 stop 校验 |
| `grid_auto_exit_charge_soc` | `0x2121` | u16 | 1 | `0..100` | %；与 start 校验 |
| `gen_auto_start_charge_soc` | `0x2122` | u16 | 1 | `0..100` | %；与 stop 校验 |
| `gen_auto_exit_charge_soc` | `0x2123` | u16 | 1 | `0..100` | %；与 start 校验 |
| `battery_max_charged_current` | `0x2117` | u16 | 0.1 | `0..190` A | 线上值 `0..1900` |
| `battery_max_discharge_current` | `0x2118` | u16 | 0.1 | `0..190` A | 线上值 `0..1900` |

约束与云模式一致：先读后写（读不到或当前值相同则不写），仅写变化字段，同一
`deviceKey` 每分钟最多两次写入，SOC start 必须小于 stop。协议文档不含
`deviceSetting/params`，因此范围与标签来自已确认的 register profile（V6.04 客户映射）；
设备不按所写值执行时，30 秒后的回读仍显示设备实际值，不做乐观更新。

---

## 6. 日/月电量寄存器与聚合

**口径（方案 A，2026-12-25 起）**：TCP 与云端统一使用设备本地的**当日电量**与
**当月电量**，而不是历史累计表的日差值。设备在每日 00:00 与每月 1 日 00:00
将对应寄存器归零，HA 实体使用 `state_class: total` 并在
`energy_reset_day` / `energy_reset_month`（本地午夜）设置 `last_reset`，
因此 00:00 漏采或连续几天断连都不会让当日/当日变化值算错。
全部电量寄存器倍率均为 `0.1 kWh`；日电量为 `u16`，月电量为 `u32`（高/低字大端）。

**可选块探测**：日/月寄存器并非所有 IVGM8K 网关/固件都支持（早期映射表把 PV 日/月
写成 `0x1181` 起，实测设备对该区间返回 `IllegalDataAddressError`，异常码 2；客户
2026-12-29 的 `HomeAssistant ModbusTCP协议 V1.1` 已给出正确地址 `0x11B1` 起）。因此
日/月读块按通道细分为 `IVGM8K_OPTIONAL_ENERGY_BLOCKS`，设备首次轮询前逐块探测；返回
Modbus 异常响应的块会被 `restrict_fields()` 从读计划中剔除，对应计数器保持 `unknown`，
其余通道与基础读数不受影响。若全部日电量块都被拒绝，则 `native_day_energy=False`，
此时改用旧累计寄存器（`0x1195`–`0x11B0`）作为数据源：
`EnergyTracker.update_cumulative()` 保存每日/每月边界前最后一次累计值作为基线，用
`C(t) - 基线` 派生日/月电量，仍以 `total` + `last_reset` 展示并持久化。若某通道既无
日/月寄存器也无累计寄存器，则保持 `unknown`，不用功率积分或 `0` 替代。瞬时超时/断连
不会被当作“不支持”。

### 6.1 日电量（→ `*_energy_kwh`，today）

| profile field | 地址 | 原始类型 | App / 客户字段 | snapshot |
| --- | --- | --- | --- | --- |
| `pv1_day_gen_kwh` | `0x11B1` | u16 | PV1 日发电量（V1.1 表） | `solar_energy_kwh`（4 路求和） |
| `pv2_day_gen_kwh` | `0x11B6` | u16 | PV2 日发电量（V1.1 表） | 同上 |
| `pv3_day_gen_kwh` | `0x11BB` | u16 | PV3 日发电量（V1.1 表） | 同上 |
| `pv4_day_gen_kwh` | `0x11C0` | u16 | PV4 日发电量 | 同上 |
| `bat1_charge_day_kwh` | `0x11C7` | u16 | 电池 1 日充电量（客户 2026-12-25 确认） | `battery_charge_energy_kwh` |
| `bat1_discharge_day_kwh` | `0x11CC` | u16 | 电池 1 日放电量（客户 2026-12-25 确认） | `battery_discharge_energy_kwh` |
| `grid_import_day_kwh` | `0x11DB` | u16 | 电网日购电量 | `grid_import_energy_kwh` |
| `grid_export_day_kwh` | `0x11E0` | u16 | 电网日售电量 | `grid_export_energy_kwh` |
| `home_load_day_kwh` | `0x11F4` | u16 | `eAnaHomeLoadDayCostEnergy`（Home Load / 家庭用电，对应云端 `gridTiedEnergy`，客户 2026-12-25 确认） | `home_energy_kwh` |

### 6.2 月电量（→ `*_energy_month_kwh`，本月）

| profile field | 地址 | 原始类型 | 说明 | snapshot |
| --- | --- | --- | --- | --- |
| `pv1_month_gen_kwh` | `0x11B2`/`0x11B3` | u32 | PV1 月发电量 | `solar_energy_month_kwh`（4 路求和） |
| `pv2_month_gen_kwh` | `0x11B7`/`0x11B8` | u32 | PV2 月发电量 | 同上 |
| `pv3_month_gen_kwh` | `0x11BC`/`0x11BD` | u32 | PV3 月发电量 | 同上 |
| `pv4_month_gen_kwh` | `0x11C1`/`0x11C2` | u32 | PV4 月发电量 | 同上 |
| `bat1_charge_month_kwh` | `0x11C8`/`0x11C9` | u32 | 电池 1 月充电量（V1.1 表：高字 `0x11C8`、低字 `0x11C9`） | `battery_charge_energy_month_kwh` |
| `bat1_discharge_month_kwh` | `0x11CD`/`0x11CE` | u32 | 电池 1 月放电量 | `battery_discharge_energy_month_kwh` |
| `grid_import_month_kwh` | `0x11DC`/`0x11DD` | u32 | 电网月购电量 | `grid_import_energy_month_kwh` |
| `grid_export_month_kwh` | `0x11E1`/`0x11E2` | u32 | 电网月售电量 | `grid_export_energy_month_kwh` |

**Home Load 月电量**：按 V1.1 表读取 `0x11F5`/`0x11F6`（u32，高字在前，年电量为
`0x11F7`/`0x11F8` 不读）。部分 IVGM6K 固件的高字是脏值（实测 `0x11F5=3208`、低字
`0x11F6=34780`，按 u32 解释为 21,027,426.8 kWh；累计总量 `0x11AF`/`0x11B0` 同样给出
93,404,065.9 kWh），因此 `to_snapshot()` 对这两个寄存器做 100,000 kWh 上限校验，拒绝
异常读数并置为 `None`。当 `0x11F5`/`0x11F6` 正常而累计总量异常时，直接使用月寄存器；
当两者都异常时，`EnergyTracker` 回退为当月已测日电量求和（与云端路径一致），并在
`.storage` 中持久化当月已测日值，重启不会丢失已测部分。

### 6.3 历史累计寄存器（仅参考，不再映射到 snapshot）

| profile field | 地址 | 原始类型 | 客户字段 |
| --- | --- | --- | --- |
| `pv1_energy_kwh` | `0x1195`/`0x1196` | u32 | PV1 累计发电量 |
| `pv2_energy_kwh` | `0x1197`/`0x1198` | u32 | PV2 累计发电量 |
| `battery_charge_total_energy_kwh` | `0x119D`/`0x119E` | u32 | 电池 1 累计充电量 |
| `battery_discharge_total_energy_kwh` | `0x119F`/`0x11A0` | u32 | 电池 1 累计放电量 |
| `grid_import_total_energy_kwh` | `0x11A5`/`0x11A6` | u32 | `Grid Total Cost Energy` |
| `grid_export_total_energy_kwh` | `0x11A7`/`0x11A8` | u32 | `Grid Total Gen Energy` |
| `home_total_energy_kwh` | `0x11AF`/`0x11B0` | u32 | `HomeLoad Total Cost Energy`（客户 2026-12-15 确认） |

`balances`（能量守恒派生，任一项缺失即为 `None`）仍是通用的档案能力，但
IVGM8K 已不再使用它。

`sums` 定义的聚合：

| 聚合字段 | 组成 | 规则 |
| --- | --- | --- |
| `solar_power_w` | `pv1_power_w` + `pv2_power_w` | 只有全部来源都缺席时才为 `None` |
| `grid_power_w` | `grid_a_power_w` + `grid_b_power_w` + `grid_c_power_w` | 同上（售电相为负，自然抵消） |
| `home_power_w` | `home_a_power_w` + `home_b_power_w` + `home_c_power_w` | 同上 |
| `solar_energy_kwh` | `pv1_day_gen_kwh` + `pv2_day_gen_kwh` + `pv3_day_gen_kwh` + `pv4_day_gen_kwh` | 同上 |
| `solar_energy_month_kwh` | `pv1_month_gen_kwh` + `pv2_month_gen_kwh` + `pv3_month_gen_kwh` + `pv4_month_gen_kwh` | 同上 |
| 其余 9 个日/月电量 | 对应的单一寄存器字段 | 缺失即 `None` |

读块是整块成功/失败，因此正常轮询不会出现“部分来源”；该规则用于防止将来引入
`sentinel → None` 时把缺值当 0。

---

## 7. 读块规划

| 块 | 地址区间 | 字段 |
| --- | --- | --- |
| A | `0x1100`–`0x1100` | `work_mode` |
| A2 | `0x110B`–`0x1117` | 告警位、故障类型位与故障位 |
| B2 | `0x1120`–`0x1122` | 家庭负载 A/B/C 相 |
| B | `0x1128`–`0x1129` | PV1/PV2 功率 |
| C | `0x1131`–`0x1131` | 电池 1 功率 |
| D | `0x1138`–`0x1138` | 电池 1 SOC |
| D1 | `0x113B`–`0x113B` | 电池 2 SOC |
| D2 | `0x1144`–`0x1146` | 两个散热器探头与环境温度 |
| E | `0x1173`–`0x1175` | 电网 A/B/C 相 |
| G | `0x1195`–`0x1198` | PV1/PV2 历史累计电量（参考） |
| H | `0x119D`–`0x11A0` | 电池 1 历史累计充/放电量（参考） |
| I | `0x11A5`–`0x11A8` | 历史累计购电/售电电量（参考） |
| I2 | `0x11AF`–`0x11B0` | 历史累计家庭用电量（`HomeLoad Total Cost Energy`，参考） |
| J | `0x2117`–`0x2118` | 最大充/放电电流 |
| K | `0x2120`–`0x2123` | 电网/发电机充电启停 SOC |
| L | `0x2144`–`0x2144` | 工作模式（可写，§5） |
| M | `0x5104`–`0x5113` | 采集器序列号（ASCII，NUL 填充） |
| N0 | `0xF800`–`0xF801` | 设备大类与子类（统一寄存器目录） |
| N | `0xF804`–`0xF809` | 序列号分组与 `SNLen` |
| O | `0xF80B`–`0xF80C` | `firmwareVersion` 与 `fwVersion` |

可选日/月电量块（`IVGM8K_OPTIONAL_ENERGY_BLOCKS`，首次轮询逐块探测，被拒绝则剔除）：

| 块 | 地址区间 | 字段 |
| --- | --- | --- |
| E1 | `0x11B1`–`0x11B3` | PV1 日/月发电量 |
| E2 | `0x11B6`–`0x11B8` | PV2 日/月发电量 |
| E3 | `0x11BB`–`0x11BD` | PV3 日/月发电量 |
| E4 | `0x11C0`–`0x11C2` | PV4 日/月发电量 |
| E5 | `0x11C7` | 电池 1 日充电量 |
| E6 | `0x11C8`–`0x11C9` | 电池 1 月充电量 |
| E7 | `0x11CC` | 电池 1 日放电量 |
| E8 | `0x11CD`–`0x11CE` | 电池 1 月放电量 |
| E9 | `0x11DB`–`0x11DD` | 电网日/月购电量 |
| E10 | `0x11E0`–`0x11E2` | 电网日/月售电量 |
| E11 | `0x11F4` | Home Load 日用电量 |

---

## 8. 数据诚实检查表

对应 `AGENTS.md` §3.1：

- [x] 不伪造 `0`：缺失值一律 `None`。
- [x] 不做 stale fallback：读块失败即整次轮询 `UpdateFailed`，实体 `unavailable`。
- [x] 不盲目写入：档案声明 `standalone` 单机角色，仅 `master`/`standalone` 可写；写前先读、同值跳过、范围校验、按 `deviceKey` 限流并回读。
- [x] 聚合不重复计数：各相是独立物理通道，求和即总量。
- [x] 家庭用电直接读取 `eAnaHomeLoadDayCostEnergy`（`0x11F4`，对应云端 `gridTiedEnergy`）；月电量优先读取 `0x11F5`/`0x11F6`（u32，并用 `0x11AF`/`0x11B0` 及 100,000 kWh 上限校验），两者均异常时回退为当月已测日电量求和（日值持久化到 `.storage`）。尚未读取或读块失败时为 `None`，不推算、不填 `0`。
- [x] 日/月电量使用 `state_class: total` + 本地午夜 `last_reset`；只有无日/月寄存器、退回功率积分时才切换为 `total_increasing` 且不设 `last_reset`。
- [x] 不支持寄存器不进入档案，避免整块读取被拒（如 E-07 备电负载 `0x11A9`/`0x11AA` 不读）。
