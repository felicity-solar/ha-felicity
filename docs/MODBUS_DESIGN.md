# Felicity Energy — Modbus-TCP 兼容总体设计

| 项目 | 内容 |
| --- | --- |
| 文档状态 | 0.18.0 实施中；§0 覆盖下文旧基线 |
| 目标版本 | `0.18.0` |
| 适用范围 | `felicity_energy` Custom Integration |
| 关联文档 | `AGENTS.md`、`docs/DESIGN.md`|
| 阅读约定 | 本文描述“如何改”。历史文档与代码冲突时以代码为准；现状以 `custom_components/felicity_energy/` 为准。 |

---

## 0. 实现现状（2026-12-14，优先于下文）

本地 TCP 改为**集成自持连接**，不再要求 YAML Modbus hub；本文 §3.1、§6、§7、§11 中“`get_hub` 为当前主线”的表述只对旧 Entry 成立。

- **配置**：`async_step_user` 只问 `connection`（`cloud` / `local_tcp`）与云端 `login_method`。选择 `local_tcp` 后进入 `tcp_device` → `tcp_add_another` → `tcp_confirm`，逐台收集 `host` / `port` / `plant_name` / 可选 `unit_id`（默认 1）/ 可选设备名。没有 `auth_mode=modbus` 表单，也不再询问 hub 名、profile 或 role hint。
- **电站合并**：`plant_groups()` 按电站名（去空格、不分大小写、保留首次拼写）合并；每个名字生成一个 plant subentry（`plant_id()` → `tcp-<slug>`，冲突加 `-2`），其下挂对应 device subentries。Entry 身份 = 排序后的 `host:port#unit` 列表。
- **传输**：`modbus_tcp_link.TcpUnitPool` 每个 `host:port` 持有一条 `modbus_connection.pymodbus.connect_tcp()` 连接，按 `unit_id` 复用 handle，`connected` 为假时重连，Entry 卸载时 `async_close()`；设备模型仍只认 `modbus_connection.ModbusUnit`。
- **档案匹配**：试读阶段调用 `modbus_profiles.match_profile_id_by_device_class()`，先读 `0xF800`/`0xF801` 确认大类/小类，再以型号前缀兜底；空注册表 → `no_verified_profiles`，大类不匹配或匹配不唯一 → `modbus_profile_unmatched`，绝不猜档案，也不建写实体。
- **统一寄存器目录**：`modbus_profiles.REGISTER_CATALOG` 保存 `<大类, 寄存器定义>` 与 `<大类_小类, 寄存器定义>` 两级表。IVGM8K 大类为 `0x151`；小类定义按物理地址整条覆盖大类定义，解析后生成不可变 `ModbusProfile`，读块、标签、写范围与聚合仍走原有校验。
- **已验证档案（2026-12-14，2026-12-15 写入启用）**：`VERIFIED_PROFILES` 现在包含 `ivgm8k_v1`（地址与倍率见 `docs/MODBUS_REGISTER_MAP.md`）。厂商文档把 PV3/PV4、电池 2 与 C 相标注为“8K donot support”，而单个被拒地址会让整块读取失败，所以这些寄存器**刻意不进入**档案；同族差异应登记大类/小类覆盖，不同大类再新增 profile id。IVGM8K 文档没有角色寄存器也没有型号字符串寄存器，因此档案以 `identity.default_role="standalone"` 声明直接连接的单机角色，`device_model` 为 `None`；写实体、同一卡片与云模式护栏见 §5 和 `MODBUS_REGISTER_MAP.md` §5。
- **聚合字段**：`ModbusProfile.sums` 让一个快照字段由若干已声明寄存器求和（`solar_power_w` = PV1+PV2，`grid_power_w`/`home_power_w` = A+B 相，`solar_energy_kwh` = PV1+PV2 电量）。只有全部来源缺席时才为 `None`，绝不用 0 补位。
- **平衡派生字段**：`ModbusProfile.balances` 用已声明的求和/寄存器按能量守恒算出一个快照字段，任一项缺失即为 `None`。IVGM8K 当前不使用它：客户 2026-12-15 确认家庭用电量位于 `0x11AF`/`0x11B0`（`HomeLoad Total Cost Energy`，u32，0.1 kWh），`home_energy_kwh` 直接作为寄存器字段读取；`0x11A9`/`0x11AA` 备电负载仍被排除。
- **旧 Entry**：仅当 `entry.data` 带 `hub_name` 时走 `modbus_link.acquire_unit()` + `get_hub`，并注册 `modbus.reload` 监听；新 TCP Entry 不注册该监听（没有 hub 可 reload）。
- **唯一 ID**：见 §11.3 的 TCP 格式。

---

## 1. 背景与目标

当前集成是纯云轮询：

- `manifest.json` 的 `iot_class` 为 `cloud_polling`。
- Config Entry 按账号建立，账号下每个电站一个 `SUBENTRY_PLANT`。
- 每个电站 subentry 中只保存一台被选中的 `device_sn`；实时值来自这台逆变器，`plant_*` 来自云端 `plantPowerData`。
- Modbus 没有账号，本设计把“连接主体”（YAML hub）作为 Entry 身份；兼容映射见第 5.0 节。
- 实体层只消费不可变快照 `FelicitySnapshot`，不关心数据来自哪里。

`docs/DESIGN.md` 仍把 “Lokale Modbus-Anbindung” 列为非目标，但同文档 §16.2 已把“保持 `FelicitySnapshot` 契约不变，引入本地 Modbus 第二数据源”列为下一步候选。

本设计的目标：

1. 新增 Modbus-TCP 作为第二数据源，保持 `FelicitySnapshot` 字段语义不变。
2. 保留现有 cloud / demo 行为，不破坏已有实体 unique_id。
3. 支持一个电站下多台逆变器：每台设备独立实体、独立 coordinator、独立写入目标。
4. 本地 TCP 由集成自持连接池（每 `host:port` 一条连接），旧 Entry 复用 YAML hub；连接实现统一收敛在 `modbus_connection.ModbusUnit` 契约之后。
5. 继续遵守 `AGENTS.md` 的数据诚实规则：不伪造 0、不陈旧回退、不盲目写入。
6. 为将来固件/型号差异预留可扩展的寄存器档案。

---

## 2. 现状结构与关键插入点

```mermaid
flowchart TB
    subgraph HA["Home Assistant"]
        CFG["Config Flow<br/>auth_mode = login | demo"]
        ENTRY["ConfigEntry<br/>account data"]
        SUB["Subentry: SUBENTRY_PLANT<br/>plant_id / device_sn"]
        RUNTIME["FelicityRuntimeData<br/>client / coordinators / writes"]
        COORD["FelicityDataUpdateCoordinator<br/>one per plant"]
        API["FelicityApiClient / DemoFelicityApiClient"]
        SNAP["FelicitySnapshot"]
        PLAT["sensor / binary_sensor / number / select"]
        DASH["dashboard"]
    end

    CFG --> ENTRY
    ENTRY --> SUB
    SUB --> RUNTIME
    RUNTIME --> COORD
    COORD --> API
    API --> SNAP
    SNAP --> PLAT
    PLAT --> DASH
```

现状中真正稳定的抽象只有两个：

- `FelicitySnapshot`：字段级数据契约。
- `SettingWriteClient`：写入侧需要的最小客户端协议。

需要改造的硬编码点：

| 位置 | 问题 | 本设计处理 |
| --- | --- | --- |
| `custom_components/felicity_energy/api_cloud.py` 的 `create_api_client()` | 只认识 cloud / demo | 新增 `create_provider()` 统一分派 |
| `custom_components/felicity_energy/__init__.py` | `isinstance(client, FelicityApiClient)` 判断时区预热 | 改为按 `ref` 查询 `DeviceCapabilities.needs_time_zone_prime` |
| `custom_components/felicity_energy/coordinator.py` | 错误文案硬编码 “Felicity Cloud”；`_energy_api` 用类型判断 | 改能力标志和通用文案 |
| `custom_components/felicity_energy/config_flow.py` | `AUTH_MODES` 只有 login / demo | 增加 modbus 步骤与子流程 |
| `custom_components/felicity_energy/controls.py` | 写协议是云 API 形状 | Modbus 写适配器实现同一 Protocol |
| `sensor.py` / `binary_sensor.py` / `number.py` / `select.py` | 四个平台都直接遍历 `entry.subentries.values()`，**不按 `subentry_type` 过滤**（`__init__.py` 与 `dashboard.py` 才有 `SUBENTRY_PLANT` 过滤）；配合 `runtime.coordinators` 别名会把 device subentry 当 plant 建实体 | 四个平台全部先按 `subentry_type` 分派：device subentry → `device_coordinators`，plant subentry → `plant_coordinators` |
| `manifest.json` / `hacs.json` | `cloud_polling`；旧 Modbus 路径需 YAML hub | 改 `iot_class=local_polling`、保留 `dependencies=["modbus"]`（仅旧 Entry 需要）与 `modbus-connection` 依赖；`hacs.json` 的 HA 最低版本不变 |

---

## 3. 关键技术决策

### 3.1 传输路线选择（保持原项目基线）

本设计的基线保持不变：

- `hacs.json` 仍为 `"homeassistant": "2025.1.0"`。
- `requirements_test.txt` 仍锁定 `pytest-homeassistant-custom-component==0.13.316`，对应 HA `2026.2.3`。
- 不升级 Python 版本、不升级 HA 测试基线、不改变 CI runner。

在 HA 2026.2.3 中，`homeassistant.components.modbus.async_get_unit()` 与 `async_get_temporary_unit()` **尚不存在**；该版本只提供 `get_hub(hass, hub_name)` 与 YAML 配置的 hub。因此，前一版以 `async_get_unit` 为主线的前提不成立，需重新选型。

| 方案 | 原基线下可行性 | 优点 | 缺点 | 结论 |
| --- | --- | --- | --- | --- |
| HA `get_hub` + HA 自带 pymodbus | 可用 | 复用用户 YAML hub；连接由 HA 串行化；本集成不拥有 socket；无需新增 Modbus 后端依赖；HA 基线不变 | 必须预置 YAML hub；低层 `ModbusPDU \| None`；错误类型弱；hub 改名/重载会影响连接；未来 HA 会弃用 | **旧 `hub_name` Entry 兼容路径** |
| `connect_tcp`（`modbus_connection.pymodbus`），集成自持连接池 | 可用，无需 YAML hub | 控制力强；Config Flow 可自由收集 host/port；连接与重连由 `TcpUnitPool` 拥有；设备模型仍只认 `ModbusUnit` | 自己拥有连接，违反 HA 共享连接原则；多集成各占 socket；需自己实现重连/清理 | **2026-12-14 起的新 Entry 主线**（§0、§11.1） |
| `async_get_unit` + `modbus-connection[tmodbus]` | 基线不可用 | HA 官方未来方向；共享连接；typed `ModbusUnit`；结构化异常；Config Flow 临时 unit | 需要 HA ≥ 2026.9；当前基线无法验证；tmodbus 比 pymodbus 年轻 | **已定为 2027.10 前的切换目标**，当前不作为基线依赖 |
| `get_hub` 传输 + `modbus_connection.model` 设备模型 | 可用；增加 `modbus-connection` 裸包依赖 | 保留共享连接；获得 typed field、批量读、内存 mock backend；设备层与传输层解耦 | 仍需 YAML hub；需写适配器把 `ModbusHub` 包装成完整 `modbus_connection.ModbusUnit` | **推荐总体方案** |

第四项不是新的“传输方式”，而是把第一项的连接接入 `modbus_connection` 的设备模型层：

```text
get_hub(hass, hub_name) -> ModbusHub        # hub 缺失时抛 KeyError
        ↓
ModbusHubUnit（实现 modbus_connection.ModbusUnit 契约）
        ↓ 构造函数注入 unit
FelicityModbusDevice(modbus_connection.model.Component)
        ↓ await device.async_update() / device.write(field, value)
FelicitySnapshot
```

真实 API 约束（按 HA 2026.2.3 与 `modbus-connection` 源码核对）：

- `ModbusHub.async_pb_call(unit, address, value, use_call) -> ModbusPDU | None`；读寄存器时 `value` 参数是 count，写寄存器时是 value/list。
- `async_pb_call` 在 client 为空、pymodbus 异常、`None` 响应和 `result.isError()` 四种情况下都只写日志并返回 `None`。适配器拿不到底层异常对象，**不得**声称产生结构化 Modbus 异常；只能做尽力分类：读/写失败归 `FelicityConnectionError` 或 `FelicityApiError`，有响应但无主值归 `FelicityNoDataError`，日志中保留 hub 名、unit 与地址。
- `get_hub()` 内部是 `hass.data[DATA_MODBUS_HUBS][name]`，hub 不存在时抛 `KeyError`。Config Flow 和运行时都要捕获并映射为 `modbus_hub_missing`，不能等待它返回 `None`。
- `modbus_connection.model.Component` 在构造函数接收 unit：`FelicityModbusDevice(unit=ModbusHubUnit(...))`；随后调用 `await device.async_update()`。**不存在** `Component.async_update(unit)`。
- `Component` 类型上依赖完整的 `modbus_connection.ModbusUnit` Protocol：除 `read_holding_registers` / `read_input_registers` / `write_register` / `write_registers` 外，还包括 `read_coils`、`read_discrete_inputs`、`write_coil`、`write_coils`、`read_exception_status`、`report_server_id`、`mask_write_register`、`read_write_registers`、`read_fifo_queue`、`read_device_identification`、`read_file_record`、`write_file_record`、`diagnostics`、`get_comm_event_counter`、`get_comm_event_log`、`connected`、`set_message_spacing`、`require_timeout`、`require_connect_delay`、`on_connection_lost`、`disconnect`。即使当前 profile 尚未声明写入，适配器也按完整协议实现，不支持的 FC 显式报错；不能只实现四个方法后用 `cast` 声称兼容。
- HA `ModbusHub` 没有公开 `connected` 属性，也没有公开的 `on_connection_lost` 回调。`event_connected.is_set()` **不能**表示当前是否连通：HA 在首次连接成功后 `set()`，但 `async_close()` 里同样 `set()` 且从不清零，所以 hub 关闭后它仍为 `True`。`connected` 只能作为“hub 已完成 setup”的 best-effort 提示；如需更接近实际的值，可附加检查 `hub._client is not None`（私有属性，随 `modbus.reload` 重新解析新 hub 时刷新）。`on_connection_lost()` 返回可调用的 unsubscribe，但当前没有 HA 源事件触发。两者都不得成为读/写主路径的前置条件：**连通性只由 `async_pb_call()` 的返回值判定**；需要可靠断线事件时切换到未来的 `async_get_unit` 分支。
- `modbus.reload` 会替换 `hass.data[DATA_MODBUS_HUBS]` 中的 hub 对象并关闭旧 hub。`ModbusHubUnit` 不得跨 reload 缓存旧 hub：`modbus_link.acquire_unit()` 每轮按 `hub_name` 重新解析，或监听 reload 后清缓存并刷新全部 coordinator。`disconnect()` 仍是 no-op，绝不关闭 HA 持有的 hub。

最终选择：

- **新 Entry 主线**：`TcpUnitPool`（`connect_tcp`，每 `host:port` 一条连接）+ `modbus_connection.model` 设备模型。
- **旧 Entry 兼容**：`get_hub()` + `ModbusHubUnit` 适配器，仅带 `hub_name` 的 Entry 使用。
- **依赖**：生产 `manifest.json` 已增加裸包 **`modbus-connection==4.12.8`**（已冻结）。选择依据：HA 2026.9+ 的 modbus 集成自带 `modbus-connection[tmodbus]==4.12.8`，与之对齐可避免 requirements 冲突；4.12.8 的 `ModbusUnit` / `Component` / `pymodbus.connect_tcp` API 已按源码核对，且要求 Python ≥3.12（项目为 3.13）。内存 mock backend 位于裸包的 `modbus_connection.mock`，测试**无需** `[tmodbus]` extra；`[tmodbus]` 仅在需要真实 tmodbus 后端的场景使用。不安装 tmodbus 作为生产后端。
- **未来分支（已定方案）**：当运行环境实际提供 `async_get_unit()` 时，通过 feature detection 启用 `AsyncGetUnitAdapter` 切到新共享连接 API，须在 HA 2027.10 前完成；不改变当前基线、不重写设备模型、不提升 HA 最低版本。
- **不采用**：直接使用 pymodbus 的裸 `AsyncModbusTcpClient`（绕过 `modbus_connection.ModbusUnit` 契约），也不把 `async_get_unit` 作为当前版本的前置条件。

关于 `get_hub` 弃用与告警：HA 2026.9 起 `get_hub` 已标记 deprecated，注明 `breaks_in_ha_version="2027.10"`，且对 custom integration 使用 `ReportBehavior.LOG`——在 HA ≥ 2026.9 上调用会产生用户可见的弃用告警。**切换路径已定：启用 `AsyncGetUnitAdapter`**，在 HA 2027.10 前实现并默认启用；不采用"提升 HA 最低版本并改主线"的方案。风险通过 `modbus_connection.ModbusUnit` 边界隔离在适配器层：切换时设备模型和 Provider 不变，只替换适配器；当前版本不因弃用而升级 HA 基线。

### 3.2 HA 基线

保持不变：

- `hacs.json` → `"homeassistant": "2025.1.0"`，不改。
- `requirements_test.txt` → `pytest-homeassistant-custom-component==0.13.316`，不改。
- CI、PR 环境和 release runner 不改。

唯一新增的是 Python 包依赖 `modbus-connection`（裸包，不含后端），用于 typed 设备模型、TCP 连接与测试 mock；它不构成 HA 版本升级。CHANGELOG 中应写“新增 Modbus 依赖、本地 TCP 无需 YAML hub”，不得写“最低 HA 版本提升”。

### 3.3 Provider 抽象

新增显式 Provider Protocol，把 cloud/demo 与 Modbus 收敛到同一接口。能力标志替代类型判断，但**能力是设备级的，不是 provider 级的**：一个 hub 下可以同时存在可写与不可写、有日累计寄存器与只能功率积分的设备。

```python
@dataclass(slots=True, frozen=True)
class DeviceCapabilities:
    needs_time_zone_prime: bool
    native_energy: bool | None  # None=需探测；False=只能积分；True=必须成功
    supports_plant_totals: bool
    supports_writes: bool


class FelicityDataProvider(Protocol):
    source: str

    def capabilities_for(self, ref: "DeviceRef") -> DeviceCapabilities: ...
    async def async_get_snapshot(self, ref: "DeviceRef") -> "FelicitySnapshot": ...
    async def async_get_plant_totals(self, plant_id: str) -> "PlantTotals | None": ...
    async def async_get_device_energy(
        self, ref: "DeviceRef"
    ) -> "DeviceEnergy | None": ...
```

`FelicityApiClient` 与 `DemoFelicityApiClient` 保持现有签名不变，不直接实现新协议；由 `CloudProviderAdapter` / `DemoProviderAdapter` 包装：`DeviceRef` 中只取 `device_sn` 与 `plant_id`，其余 Modbus 字段忽略。`FelicityModbusProvider` 直接实现 `FelicityDataProvider`，使用 `hub_name/unit_id/profile`。

`create_provider()` 必须在构造 `FelicityClientConfig` 之前按 `entry.data[CONF_AUTH_MODE]` 分派：Modbus 分支不解析云用户名、token 或 API base；cloud/demo 分支才构造 `FelicityClientConfig` 并包装 adapter。Coordinator 只依赖 `FelicityDataProvider` 和 `DeviceRef`，不判断具体类型。

---

## 4. 总体架构

```mermaid
flowchart TB
    subgraph UI["用户配置"]
        USER["用户"]
        CF["Config Flow<br/>login / demo / modbus"]
        SUBFLOW["Subentry Flows<br/>Add Plant / Add Inverter"]
    end

    subgraph CORE["集成核心"]
        ENTRY["ConfigEntry"]
        FACTORY["create_provider()"]
        CLOUD["FelicityApiClient<br/>/ DemoFelicityApiClient"]
        MB["FelicityModbusProvider"]
        RUNTIME["FelicityRuntimeData"]
        DEVCOORD["Device Coordinators<br/>one per inverter"]
        PLCOORD["Plant Coordinators<br/>one per plant"]
        ENERGY["EnergyTracker<br/>per device"]
        WRITES["DeviceWriteController<br/>cloud or modbus write client"]
    end

    subgraph DEV["Modbus 设备层"]
        UNIT["ModbusHubUnit<br/>from get_hub / ModbusHub"]
        MODEL["FelicityModbusDevice<br/>modbus_connection.model"]
        PROFILE["Modbus Profiles<br/>verified register maps"]
    end

    subgraph ENT["实体层"]
        SENSOR["sensor / binary_sensor"]
        CTRL["number / select"]
        DASH["dashboard"]
    end

    USER --> CF --> ENTRY
    ENTRY --> SUBFLOW
    ENTRY --> FACTORY
    FACTORY --> CLOUD
    FACTORY --> MB
    CLOUD --> RUNTIME
    MB --> RUNTIME
    MB --> UNIT --> MODEL
    PROFILE --> MODEL
    RUNTIME --> DEVCOORD
    RUNTIME --> PLCOORD
    RUNTIME --> WRITES
    DEVCOORD --> ENERGY
    DEVCOORD --> SENSOR
    PLCOORD --> SENSOR
    WRITES --> CTRL
    SENSOR --> DASH
    CTRL --> DASH
```

分层原则：

1. `config_flow.py` 只负责收集与验证连接信息，不生成业务数据。
2. `provider.py` 只负责数据源分派和能力声明。
3. `modbus_device.py` 是纯设备模型，不 import Home Assistant，不打开连接。
4. `modbus_provider.py` 负责 HA 生命周期、错误翻译和 `FelicitySnapshot` 构造。
5. `coordinator.py` 只消费 Provider，不再判断具体类型。
6. 实体层继续只消费快照。

---

## 5. 数据模型

### 5.0 Entry / Subentry / Coordinator 对应规则

现有 cloud 模型可概括为：

```text
一个账号 = 一个 ConfigEntry
一个 plant = 一个 SUBENTRY_PLANT
一个 SUBENTRY_PLANT = 一个 DataUpdateCoordinator
```

Modbus 没有账号、没有 token、没有 email，因此不能直接套用“账号”作为 Entry 身份。本设计把“账号”泛化为**数据主体（data-source owner）**：

- cloud 的数据主体是账号。
- Modbus 的数据主体是**一组连接端点**（`host:port` 列表）以及其下的电站/设备；旧 Entry 的连接主体是 YAML 中的一个 Modbus hub。

因此：

> **一个连接主体 = 一个 ConfigEntry；一个 Entry 下可以有多个 plant（按站名合并）；一个 plant 下可以有多台逆变器。新 TCP Entry 由集成持有连接，旧 Entry 由 YAML hub 持有。**

| 角色 | cloud | Modbus-TCP |
| --- | --- | --- |
| Entry 身份 | `account_fingerprint(auth_mode, data: Mapping)`（内部取 `api_base` / `username` 作 seed） | `modbus\|tcp\|{host}:{port}[#{unit}]\|...`（排序）；旧 Entry 为 modbus\|{hub_name} |
| Entry 保存的内容 | token、用户名、API host | `auth_mode=modbus`；每个 device subentry 保存 `host` / `port` / `unit_id` / `profile` / `device_type` / `device_sub_type` / `plant_id`；旧 Entry 另存 `hub_name` |
| Plant subentry | `SUBENTRY_PLANT`，一个 plant 一个 | 保持不变，一个 plant 一个；`plant_id` = `tcp-<slug>`（旧 Entry 为 `hub_name` 派生） |
| Device subentry | 无；plant subentry 里只有一个 `device_sn` | `SUBENTRY_MODBUS_DEVICE`，一台逆变器一个 |
| Coordinator | 一个 plant subentry 一个 | 每个 device subentry 一个；每个 plant subentry 一个汇总 coordinator |
| 实体 unique_id 锚点 | `plant_subentry_id` | 设备实体用 `device_subentry_id`；plant 汇总实体用 `plant_subentry_id` |
| 失败域 | 一个 plant 一起失败 | 单台设备失败只影响该设备；plant 汇总字段为 `unknown` |

#### 5.0.1 类图（类型、基数与关系）

> 类图把持久化对象、运行时对象和实体按类型与基数摆在一起：空心实线三角是继承，空心虚线三角是接口 / 协议实现，实心菱形是组合，空心菱形是聚合，虚线箭头是依赖。
>
> **类图中的 `SettingWriteClient` 签名、`DeviceWriteController` 的 router 表与 `device_key` 限流键是「拟改造目标态」，不是现状**：当前 `controls.py` 使用 `device_sn` / `plant_id` 参数、单个 `_client`、按 `device_sn` 限流，且多一个 `async_get_device_type_codes()` 方法。按「历史文档与代码冲突时以代码为准」实施时不要误以为 `ref` 已存在。

```mermaid
classDiagram
    direction TB

    class ConfigEntry["ConfigEntry [HA]"] {
        +entry_id
        +data (hub_name / default_profile)
        +options (scan_interval / controls)
        +subentries (plant M + device N)
        +unique_id (modbus + hub_name)
        +runtime_data
    }
    class ConfigSubentry["ConfigSubentry [HA]"] {
        +subentry_id
        +subentry_type (SUBENTRY_PLANT / SUBENTRY_MODBUS_DEVICE)
        +data (plant_id / plant_name)
        +data (unit_id / profile / role_hint)
        +unique_id (hub + plant_id / hub + unit_id)
    }
    class FelicityRuntimeData["FelicityRuntimeData [自研]"] {
        +provider
        +device_coordinators (device_subentry_id → Coordinator)
        +plant_coordinators (plant_subentry_id → Coordinator)
        +coordinators (cloud 兼容别名)
        +writes
        +listener_registered
        +skip_next_reload
    }
    class DeviceCapabilities["DeviceCapabilities [自研 frozen dataclass]"] {
        <<frozen dataclass>>
        +needs_time_zone_prime
        +native_energy
        +supports_plant_totals
        +supports_writes
    }
    class DeviceRef["DeviceRef [自研 frozen dataclass]"] {
        <<frozen dataclass>>
        +device_key (device_subentry_id)
        +hub_name
        +unit_id
        +profile
        +device_sn (optional)
        +plant_id
    }
    class FelicityDataProvider["FelicityDataProvider [自研 Protocol]"] {
        <<interface>>
        +source
        +capabilities_for(ref)
        +async_get_snapshot(ref)
        +async_get_plant_totals(plant_id)
        +async_get_device_energy(ref)
    }
    class FelicityApiClient["FelicityApiClient [自研 cloud]"] {
        +async_get_snapshot(device_sn, plant_id)
        +async_get_plant_totals(plant_id)
        +async_get_device_energy(device_sn, plant_id)
        +async_write_device_setting()
    }
    class DemoFelicityApiClient["DemoFelicityApiClient [自研 demo]"] {
        +deterministic_simulation()
        -_setting_overrides
    }
    class CloudProviderAdapter["CloudProviderAdapter [自研]"] {
        -FelicityApiClient _client
        +capabilities_for(ref)
        +async_get_snapshot(ref)
        +async_get_device_energy(ref)
    }
    class DemoProviderAdapter["DemoProviderAdapter [自研]"] {
        -DemoFelicityApiClient _client
        +capabilities_for(ref)
        +async_get_snapshot(ref)
        +async_get_device_energy(ref)
    }
    class FelicityModbusProvider["FelicityModbusProvider [自研]"] {
        +hass
        +hub_name
        +devices (unit_id → device)
        +profiles
        +async_get_snapshot(ref)
        +async_get_plant_totals(plant_id)
        +async_get_device_energy(ref)
    }
    class SettingWriteClient["SettingWriteClient [自研 Protocol]"] {
        <<interface>>
        +async_get_device_setting(ref)
        +async_write_device_setting(ref, content)
        +async_get_device_role(ref)
        +async_get_device_setting_params(ref)
    }
    class DeviceWriteController["DeviceWriteController [自研]"] {
        -routers_by_source (source → SettingWriteClient)
        -writes_by_device_key (deque)
        -roles_cache (device_key)
        -params_cache (profile)
        +async_write_number(key, value, ref)
        +async_write_mode(key, value, ref)
        +async_write_settings(ref, settings)
    }
    class ModbusWriteRouter["ModbusWriteRouter [自研]"] {
        +hub_name
        +async_read_setting(ref)
        +async_write_register(ref, value)
        +async_write_registers(ref, values)
    }
    class DataUpdateCoordinator["DataUpdateCoordinator [HA]"] {
        <<abstract>>
        +data
        +last_update_success
        +async_update_listeners()
    }
    class FelicityDataUpdateCoordinator["FelicityDataUpdateCoordinator [钩子+自研 device]"] {
        +plant_id
        +device_sn
        +unit_id
        +EnergyTracker energy_tracker
        +async_update_data()
    }
    class FelicityPlantCoordinator["FelicityPlantCoordinator [自研 plant]"] {
        +plant_id
        +grid_source_device
        +home_source_device
        +soc_source_device
        +async_update_data()
    }
    class EnergyTracker["EnergyTracker [自研]"] {
        +EnergyTotals totals
        +did_reset
        +async_load()
        +update(snapshot)
        +update_day(day, values)
        +async_save()
        +async_remove()
    }
    class EnergyTotals["EnergyTotals [自研]"] {
        +solar_kwh
        +grid_import_kwh
        +grid_export_kwh
        +battery_charge_kwh
        +battery_discharge_kwh
        +home_kwh
    }
    class FelicitySnapshot["FelicitySnapshot [自研 frozen dataclass]"] {
        <<frozen dataclass>>
        +source
        +solar_power_w
        +battery_power_w
        +battery_soc
        +grid_power_w
        +work_mode
        +energy_kwh_fields
        +open_diagnostics
        +warnings
    }
    class ModbusUnit["ModbusUnit [modbus_connection Protocol]"] {
        <<interface>>
        +connected
        +read_holding_registers()
        +read_input_registers()
        +write_register()
        +write_registers()
        +read_coils()
        +read_discrete_inputs()
        +write_coil()
        +write_coils()
        +set_message_spacing()
        +require_timeout()
        +require_connect_delay()
        +on_connection_lost()
        +disconnect()
    }
    class ModbusHubUnit["ModbusHubUnit [自研 current]"] {
        -hub_name
        -ModbusHub _hub
        +async_pb_call()
        +read_holding_registers()
        +read_input_registers()
        +write_register()
        +write_registers()
    }
    class AsyncGetUnitAdapter["AsyncGetUnitAdapter [自研 optional]"] {
        <<planned 2027.10>>
        +acquire_unit()
        +release_unit()
    }
    class ModbusHub["ModbusHub [HA]"] {
        +hub_name
        +event_connected
        +async_pb_call()
        +pymodbus client
    }
    class ModbusComponent["Component [modbus_connection 三方]"] {
        <<external>>
        +typed fields
        +async_update()
        +write(field, value)
    }
    class FelicityModbusDevice["FelicityModbusDevice [自研]"] {
        +unit
        +profile
        +readings
        +async_update()
        +write(field, value)
        +to_snapshot()
    }
    class ModbusProfile["ModbusProfile [自研 frozen dataclass]"] {
        <<frozen dataclass>>
        +registers
        +decode_rules
        +ranges
        +role_labels
    }
    class CoordinatorEntity["CoordinatorEntity [HA]"] {
        <<abstract>>
    }
    class SensorEntity["SensorEntity [HA]"] {
        <<abstract>>
    }
    class BinarySensorEntity["BinarySensorEntity [HA]"] {
        <<abstract>>
    }
    class SelectEntity["SelectEntity [HA]"] {
        <<abstract>>
    }
    class NumberEntity["NumberEntity [HA]"] {
        <<abstract>>
    }
    class FelicitySensor["FelicitySensor [钩子]"]
    class FelicityProblemSensor["FelicityProblemSensor [钩子]"]
    class FelicityOperatedModeSelect["FelicityOperatedModeSelect [钩子]"]
    class FelicitySettingNumber["FelicitySettingNumber [钩子]"]

    DataUpdateCoordinator <|-- FelicityDataUpdateCoordinator
    DataUpdateCoordinator <|-- FelicityPlantCoordinator
    CoordinatorEntity <|-- FelicitySensor
    SensorEntity <|-- FelicitySensor
    CoordinatorEntity <|-- FelicityProblemSensor
    BinarySensorEntity <|-- FelicityProblemSensor
    CoordinatorEntity <|-- FelicityOperatedModeSelect
    SelectEntity <|-- FelicityOperatedModeSelect
    CoordinatorEntity <|-- FelicitySettingNumber
    NumberEntity <|-- FelicitySettingNumber

    FelicityDataProvider <|.. CloudProviderAdapter
    FelicityDataProvider <|.. DemoProviderAdapter
    FelicityDataProvider <|.. FelicityModbusProvider
    SettingWriteClient <|.. CloudProviderAdapter
    SettingWriteClient <|.. ModbusWriteRouter
    CloudProviderAdapter "1" --> "1" FelicityApiClient : delegates
    DemoProviderAdapter "1" --> "1" DemoFelicityApiClient : delegates
    ModbusUnit <|.. ModbusHubUnit
    ModbusUnit <|.. AsyncGetUnitAdapter

    ConfigEntry "1" *-- "1" FelicityRuntimeData : runtime_data（每次 setup 重建）
    ConfigEntry "1" *-- "0..*" ConfigSubentry : subentries（plant M + device N）
    FelicityRuntimeData "1" *-- "1" FelicityDataProvider : provider（hub 级共享）
    FelicityRuntimeData "1" *-- "0..*" FelicityDataUpdateCoordinator : device_coordinators[device_subentry_id]
    FelicityRuntimeData "1" *-- "0..*" FelicityPlantCoordinator : plant_coordinators[plant_subentry_id]
    FelicityRuntimeData "1" *-- "1" DeviceWriteController : writes（hub 级共享）
    ConfigSubentry "1" --> "1" FelicityDataUpdateCoordinator : device subentry_id 键
    ConfigSubentry "1" --> "1" FelicityPlantCoordinator : plant subentry_id 键
    FelicityPlantCoordinator "1" o-- "1..*" FelicityDataUpdateCoordinator : 本 plant 的设备（只读）
    FelicityDataUpdateCoordinator "1" *-- "1" EnergyTracker : energy_tracker（每设备，key=device_key）
    FelicityDataUpdateCoordinator "1" --> "1" FelicitySnapshot : self.data（每轮 replace）
    FelicityPlantCoordinator "1" --> "1" FelicitySnapshot : self.data（聚合结果）
    EnergyTracker "1" --> "1" EnergyTotals : totals（.storage）
    DeviceWriteController "1" --> "0..*" SettingWriteClient : routers by source (hub for modbus)
    DeviceWriteController "1" --> "1" ModbusWriteRouter : Modbus 分支
    FelicityDataProvider "1" --> "1" DeviceCapabilities : capabilities_for(ref)
    FelicityDataUpdateCoordinator "1" ..> "1" DeviceRef : builds
    FelicityModbusProvider "1" *-- "0..*" FelicityModbusDevice : unit_id → device
    FelicityModbusProvider "1" *-- "0..*" ModbusProfile : verified profiles
    FelicityModbusProvider "1" --> "1" ModbusUnit : acquire(ref)
    FelicityModbusDevice "1" *-- "1" ModbusUnit : unit（构造函数注入）
    ModbusComponent <|-- FelicityModbusDevice
    FelicityModbusDevice "1" ..> "1" ModbusProfile : decode + range
    ModbusHubUnit "1" --> "1" ModbusHub : get_hub(hass, hub_name)
    ModbusUnit <|.. AsyncGetUnitAdapter : optional feature-detected
    FelicityModbusProvider ..> FelicitySnapshot : build_snapshot(source=modbus)
    FelicitySnapshot ..> FelicitySensor : native_value
    FelicitySnapshot ..> FelicityProblemSensor : is_on
    FelicitySnapshot ..> FelicityOperatedModeSelect : current_option
    FelicitySnapshot ..> FelicitySettingNumber : native_value

    note for ConfigEntry "Modbus 身份是 hub_name；host/port 不是身份字段，profile 也不是身份"
    note for ConfigSubentry "unique_id 用 hub+plant_id / hub+unit_id；device_sn 仅诊断；role 只是提示，不作写授权"
    note for FelicityPlantCoordinator "只读本 plant 的 device coordinators；部分失败字段 unknown；全部失败则 UpdateFailed"
    note for FelicityDataUpdateCoordinator "一台逆变器一个；失败时该设备实体整体 unavailable"
    note for DeviceWriteController "限流键是 device_key（拟改造，现状为 device_sn）；写权限来自 verified profile / 身份寄存器"
    note for ModbusHubUnit "当前主线；连接由 HA hub 持有；reload 后重新解析；不得 disconnect"
    note for AsyncGetUnitAdapter "已定为 2027.10 前的切换目标；当前基线不启用，不引入生产依赖"
    note for ModbusWriteRouter "read-before-write；master/standalone only；2 writes/60s/device_key"
    note for FelicitySnapshot "不可变；None 表示缺失，绝不填 0"
```

`FelicityDataProvider` 是新增窄接口；cloud/demo 由适配器包装现有客户端，Modbus 由 `FelicityModbusProvider` 直接实现；coordinator 与实体继续只消费 `FelicitySnapshot`。能力查询是 `capabilities_for(ref)`，不是 provider 级常量，因为同一 hub 下不同 profile 的写入/能量能力可能不同。Modbus 当前主线由 `ModbusHubUnit` 实现 `modbus_connection.ModbusUnit`，`AsyncGetUnitAdapter` 只在运行时确实提供新 API 时启用，不改变 HA 基线与生产依赖。Entry unique_id 精确为 `modbus|{hub_name}`：`hub_name` 是身份字段，host/port、`profile` 与 `device_sn` 不是身份字段。

`runtime.coordinators` 在 Modbus Entry 中保留为只读兼容别名，指向所有 device + plant coordinators（键均为 subentry_id）；现有平台无需改接口名也能工作，但新代码优先使用 `device_coordinators` / `plant_coordinators`。**注意：仅保留别名不足以让现有平台正确工作**——四个实体平台当前都不过滤 `subentry_type`，必须显式按类型分派，否则 device subentry 会被当成 plant 建出实体（见 §13.2）。

下面的实例图展示 plant subentry 与 device subentry 的绑定（新 TCP Entry 可跨多个端点，旧 Entry 在一个 hub 内）：

```mermaid
flowchart TB
    CE["ConfigEntry<br/>connection owner (TCP endpoints / legacy hub)"]
    PS["Plant Subentry<br/>plant coordinator"]
    DS1["Device Subentry 1<br/>device coordinator"]
    DS2["Device Subentry 2<br/>device coordinator"]
    DS3["Device Subentry 3<br/>device coordinator"]

    CE --> PS
    CE --> DS1
    CE --> DS2
    CE --> DS3
    DS1 --> PS
    DS2 --> PS
    DS3 --> PS
```

“每个 subentry 一个协调器”这条规则仍然成立：

- 每个 device subentry 有一个设备 coordinator，负责读寄存器。
- 每个 plant subentry 有一个 plant coordinator，负责从本 plant 的 device coordinators 聚合。
- plant coordinator 不发额外 Modbus 请求，只读取各设备 coordinator 的最新结果。

这里不采用“一个 plant subentry 内部塞一个 `devices` 列表、只保留一个 coordinator”的方案，因为那会把 `coordinator.data` 从单个 `FelicitySnapshot` 变成复合结构，破坏现有实体契约和失败隔离。

### 5.1 Config Entry / Subentry

```mermaid
flowchart TB
    E["ConfigEntry<br/>auth_mode=modbus<br/>TCP endpoints 或旧 hub_name"]
    P1["Plant Subentry A<br/>plant_id=tcp-plant-a<br/>grid/home/soc source device"]
    P2["Plant Subentry B<br/>plant_id=tcp-plant-b"]
    D1["Device Subentry A-1<br/>host/port/unit + profile"]
    D2["Device Subentry A-2<br/>host/port/unit + profile"]
    D3["Device Subentry B-1<br/>host/port/unit + profile"]

    E --> P1
    E --> P2
    P1 --> D1
    P1 --> D2
    P2 --> D3
```

新 TCP Entry 的 data 只保存来源标记：

```text
auth_mode = "modbus"
```

旧 Entry 另外保存 `hub_name` 与 `default_profile`。连接信息（host/port/unit）保存在 device subentry，因为不同设备可以位于不同端点，电站按站名合并。

Entry unique_id：新 TCP 为 `modbus|tcp|` + 排序后的 `host:port[#unit]` 列表；旧 Entry 为 `modbus|{hub_name}`。不把 `profile` 或 `device_sn` 放进 Entry 身份——profile 是可变配置。

Subentry unique_id 规则：

```text
新 TCP plant  = tcp-<slug>（站名派生，冲突加 -2）
新 TCP device = modbus|{host}|{port}|unit|{unit}
旧 Entry plant  = modbus|{hub_name}|plant|{plant_id}
旧 Entry device = modbus|{hub_name}|unit|{unit_id}
```

`plant_id` 必须在一个 Entry 内唯一；端点必须在一个 Entry 内唯一，重复检查（`endpoint_taken()`）在 reconfigure 时必须排除当前 subentry 自身。`device_sn` 与 `profile` 都不进 subentry unique_id：序列号可能读不到或使用合成 ID，profile 可更换；设备被同地址替换时保留 subentry 身份，但必须重新验证身份寄存器。

Plant subentry：

```text
subentry_type = "plant"
plant_id = "tcp-plant-a"
plant_name = "屋顶电站 A"
grid_source_device = <device subentry id>
home_source_device = <device subentry id>
soc_source_device = <device subentry id>
```

源设备引用必须是同一 Entry、同一 plant 下的 device subentry id。删除源设备时不得静默改指向另一台设备：对应 plant 字段变为 `unknown`，并生成 Repair issue 要求重新选择源设备。

Device subentry：

```text
subentry_type = "modbus_device"
plant_id = "tcp-plant-a"
host = "192.168.1.101"        # 新 TCP Entry
port = 502
unit_id = 1
profile = "trex_ivgm_v1"       # 试读时由型号唯一匹配
device_name = "逆变器 A-1"
device_sn = <real serial or internal synthetic id, diagnostic only>
device_model = "T-REX"
# 旧 Entry 才会有 hub_name；role_hint 已从表单移除
```

写入角色来自 verified profile 与设备身份寄存器；两者不一致时拒绝写入并生成 Repair issue。

设计理由：

- 一个 Connection Entry 对应一组端点（或旧的一个 YAML hub）；同一 plant 下的 device 默认共享同一端点连接池。
- 一个 plant 下可挂多台 device，但 plant coordinator 不跨 Entry 汇总。
- 增删设备不影响其它设备的 unique_id；实体唯一 ID 锚点始终是 device/plant subentry id。
- `TcpUnitPool` 按 `host:port` 共享 socket；同一端点下多个 device subentry 复用该连接。

### 5.2 DeviceRef

```python
@dataclass(frozen=True, slots=True)
class DeviceRef:
    plant_id: str
    device_key: str  # device subentry id
    hub_name: str | None  # 旧 Entry
    unit_id: int | None
    profile: str | None
    device_sn: str | None  # optional, diagnostic only
    host: str | None = None  # 新 TCP Entry：连接端点
    port: int | None = None
```

`device_key` 使用 device subentry id，作为 coordinator、实体 unique_id、限流计数和能量持久化键的稳定锚点。`DeviceRef` 不含角色；角色由 Provider/Profile 解析，避免用户提示值被当作安全授权。

### 5.3 实体 unique_id 与 subentry 归属

| 实体 | unique_id 规则 | `config_subentry_id` |
| --- | --- | --- |
| 设备传感器 | `{device_subentry_id}_{sensor_key}` | device subentry id |
| 设备问题传感器 | `{device_subentry_id}_problem` | device subentry id |
| 设备 number | `{device_subentry_id}_number_{key}` | device subentry id |
| 设备 select | `{device_subentry_id}_select_{key}` | device subentry id |
| Plant 传感器 | `{plant_subentry_id}_{plant_sensor_key}` | plant subentry id |

cloud 模式保持旧规则：`{plant_subentry_id}_{key}`。实体注册时必须传对 `config_subentry_id`，否则 dashboard 与 subentry 删除清理会漏掉实体。

### 5.4 Device Registry 分组

```mermaid
flowchart LR
    HUB["Device: Modbus hub<br/>identifiers=(entry_id, hub_name)"]
    DEV1["Device: 逆变器 A-1<br/>identifiers=(entry_id, device_subentry_id)"]
    DEV2["Device: 逆变器 A-2<br/>identifiers=(entry_id, device_subentry_id)"]
    PL["Device: 屋顶电站 A (plant)<br/>identifiers=(entry_id, plant_subentry_id, plant)"]
    DEV1 -. via_device .-> HUB
    DEV2 -. via_device .-> HUB
    PL -. via_device .-> HUB
```

每台逆变器一个 HA Device，plant 是另一个 HA Device；两者都通过 `via_device` 指向 hub 级 Device。不要再让 plant 设备 `via_device` 指向某个 `${entry_id}:${plant_id}` 逆变器，否则多设备时层级关系会产生歧义。`serial_number` 只填真实寄存器序列号；合成 ID 只用于内部身份，不写入 Device Registry 的 serial 字段。

---

## 6. Config Flow 流程

```mermaid
flowchart TD
    A["async_step_user<br/>connection"] -->|cloud| L0["async_step_cloud_login<br/>server / login_method / username + password"]
    A -->|"local_tcp + verifizierte 档案存在"| T1["async_step_tcp_device<br/>host / port / plant_name / unit_id / name"]
    A -->|"local_tcp + 注册表为空"| M0["errors.base = no_verified_profiles<br/>停留在 async_step_user，不进入设备表单"]
    A -->|demo (PR provisioning)| D1["创建 demo entry"]

    L0 --> L2["async_step_plants<br/>云端选择电站"]
    L2 --> L3["async_step_dashboard"]
    L3 --> L4["创建 account entry + plant subentries"]

    T1 --> M4{"连接 + 逐档案试读<br/>device class + match_profile_id_by_device_class 唯一命中?"}
    M4 -->|否| ME["errors: cannot_connect / no_modbus_data<br/>modbus_profile_unmatched / no_verified_profiles<br/>endpoint_taken / invalid_host / invalid_port"]
    M4 -->|是| M5["暂存一个 device"]
    M5 --> T2["async_step_tcp_add_another"]
    T2 -->|是| T1
    T2 -->|否| T3["async_step_tcp_confirm<br/>合并后的电站预览"]
    T3 --> T4["创建 entry + 每站一个 plant subentry + N 个 device subentries"]

    ME --> T1
```

说明：

- 一个表单只收一台设备：HA 表单不能动态加行，`tcp_device` / `tcp_confirm` 的 description 以文本行列出已添加的端点和合并后的电站（对应 mock-up 的预览区）。
- 重复 `host:port#unit` 不允许保存（`endpoint_taken()`）；reconfigure 时排除当前 subentry 自身。
- 没有可用的 verified 档案时不建 Entry（`no_verified_profiles`），也不建写实体。这个判断在 `async_step_user` 就完成：空注册表时连设备表单都不显示，避免用户填完五个字段才被打回；subentry 的加设备入口直接 `abort(reason="no_verified_profiles")`。
- Modbus Entry 不走 reauth；没有凭证。`async_step_reauth()` 对 Modbus 直接 abort。
- Modbus Entry 不走 reauth；没有凭证。`async_step_reauth()` 对 Modbus 直接 abort。
- `hub_name` 只存在于旧 Entry，新 TCP Entry 不写该字段。
- device subentry 的 `profile` 由试读选定，可在 reconfigure 中改；改动不改 unique_id。
- `role_hint` 已从表单移除：写入角色必须由 verified profile 或身份寄存器确认。
- plant 的 `grid_source_device` / `home_source_device` / `soc_source_device` 必须选择同一 Entry、同一 plant 下的 device subentry；保存时校验，删除源设备时生成 Repair issue，不静默改指向。
- 删除 device subentry 时清理对应实体、Device Registry 项和 `EnergyTracker` 存储；删除 plant subentry 时清理 plant 设备与其 dashboard。

---

## 7. Setup 流程

```mermaid
sequenceDiagram
    participant HA as Home Assistant
    participant INIT as __init__.py
    participant PF as create_provider()
    participant P as FelicityModbusProvider
    participant MB as TcpUnitPool / legacy get_hub
    participant E as EnergyTracker
    participant C as Device Coordinators
    participant PC as Plant Coordinators

    HA->>INIT: async_setup_entry(entry)
    INIT->>PF: create_provider(hass, session, entry)
    PF->>PF: 先按 auth_mode 分派，再构造 FelicityClientConfig
    PF->>P: build FelicityModbusProvider
    INIT->>INIT: build DeviceRef for each device subentry

    loop each device subentry
        P->>MB: acquire(ref)<br/>TCP: pool.async_get_unit(host, port, unit)<br/>旧 Entry: get_hub(hub_name)
        MB-->>P: ModbusUnit (modbus_connection 契约)
        INIT->>E: EnergyTracker(key = entry_id + device_key); async_load()
        INIT->>C: create FelicityDataUpdateCoordinator(ref, provider, tracker)
    end

    loop each device coordinator
        C->>P: async_get_snapshot(ref)
        P-->>C: FelicitySnapshot(source="modbus")
    end

    loop each plant subentry
        INIT->>PC: create FelicityPlantCoordinator(plant devices)
        PC->>PC: first refresh / aggregate
    end

    INIT->>INIT: runtime.coordinators = device + plant 兼容别名
    INIT->>HA: register modbus.reload listener（仅带 hub_name 的旧 Entry）
    INIT->>HA: async_forward_entry_setups(PLATFORMS)
    INIT->>HA: async_create_dashboard()
```

cloud 模式仍只创建一个 coordinator/plant，`plant_coordinators` 为空，实体层通过 `runtime.coordinators` 兼容别名回退到原 coordinator。Modbus 模式下 `runtime.coordinators` 同时包含 device 与 plant coordinators，键均为 subentry id。

`modbus.reload` 监听只为旧 `hub_name` Entry 注册，做三件事：清 `modbus_link` 的 hub 缓存、让每个 device coordinator 重新 acquire、请求一次 refresh。新 TCP Entry 不注册它。不得关闭旧 hub，也不得重建 Entry。HA 没有专门的 reload 事件，`modbus.reload` 只是普通服务调用，因此监听 `call_service` 并按 `domain == "modbus"`、`service == "reload"` 过滤；不要依赖一个不存在的 `modbus_reloaded` 事件。同理，subentry reconfigure 结束用 `async_update_and_abort()`（它会触发 Entry 的 update listener 完成重载）；`async_update_reload_and_abort()` 在有 update listener 时会抛错，本集成正是这种条目。

---

## 8. 轮询流程

### 8.1 设备轮询

```mermaid
sequenceDiagram
    participant C as Device Coordinator
    participant P as Modbus Provider
    participant U as ModbusHubUnit
    participant D as FelicityModbusDevice
    participant E as EnergyTracker

    C->>P: async_get_snapshot(ref)
    P->>D: async_update()
    D->>U: pooled read_holding_registers / read_input_registers
    U-->>D: raw registers
    D->>D: decode scale / endian / sentinel -> None
    D-->>P: typed readings
    P->>P: build_snapshot(..., source="modbus")
    P-->>C: FelicitySnapshot
    C->>E: update(snapshot) or update_day(energy registers)
    C-->>C: attach *_energy_kwh
```

失败路径：

```mermaid
flowchart LR
    A["async_pb_call → None / 超时 / isError"] --> B["适配器尽力分类<br/>Connection / Api / NoData"]
    B --> C["UpdateFailed"]
    C --> D["所有该设备实体 unavailable"]
    E["有响应但无主测量"] --> F["FelicityNoDataError"] --> C
```

HA hub 不向适配器传递原始 pymodbus 异常，因此这里只能做尽力分类；日志必须包含 hub 名、unit、地址与原始返回形态。不得把 `None` 当成“无故障”，也不得从日志文本反推结构化错误码。

禁止：

- Modbus 失败切 cloud。
- Modbus 失败切 demo。
- 用上次值填充。
- 把 sentinel 当 0。

### 8.2 Plant 汇总

```mermaid
flowchart TB
    D1["Device A-1 coordinator<br/>snapshot + last_update_success"]
    D2["Device A-2 coordinator<br/>snapshot + last_update_success"]
    D3["Device A-3 coordinator<br/>snapshot + last_update_success"]
    PC["FelicityPlantCoordinator<br/>scan_interval"]
    S1["plant_solar_power = Σ solar"]
    S2["plant_battery_power = Σ battery"]
    S3["plant_grid_power = grid_source_device only"]
    S4["plant_home_power = home_source_device only"]
    S5["plant_battery_soc = soc_source_device only"]

    D1 --> PC
    D2 --> PC
    D3 --> PC
    PC --> S1
    PC --> S2
    PC --> S3
    PC --> S4
    PC --> S5
```

汇总规则：

plant coordinator 的刷新周期复用现有 `CONF_SCAN_INTERVAL`（默认 60s，用户可配），不引入固定的 300s 硬编码；它只读取本 plant 各 device coordinator 的最新 `snapshot` / `last_update_success`，不发额外 Modbus 请求。

| 指标 | 规则 |
| --- | --- |
| `plant_solar_power_w` | 所有设备 `solar_power_w` 求和 |
| `plant_battery_power_w` | 所有设备 `battery_power_w` 求和 |
| `plant_grid_power_w` | 只用 `grid_source_device`，不求和 |
| `plant_home_power_w` | 只用 `home_source_device`，不求和 |
| `plant_battery_soc` | 只用 `soc_source_device`，通常 master |

本地 TCP 通过配置对话框创建时没有源设备选择项：单设备 plant 的三个源字段缺省时直接使用唯一设备的值（无歧义）；多设备且未配置源字段时保持 `unknown`，绝不猜测或重复求和。

- 任一参与汇总的设备失败或关键字段为 `None`，对应 plant 字段为 `unknown`；不输出部分和。
- 但**所有**参与汇总的设备都失败时，plant coordinator 抛 `UpdateFailed`，plant 实体 `unavailable`，而不是全部显示 `unknown`。这与单设备失败域不矛盾：前者是“没有可用输入”，后者是“部分输入缺失”。
- plant snapshot 的 `source` 固定为 `"modbus"`；设备级字段为 `None`，只填 `plant_*` 与诊断信息。**不要修改** `FelicitySnapshot.has_any_value`：它在 `api_cloud.py` 的 cloud 路径中用于判定“云响应但无数据”并抛 `FelicityNoDataError`，扩大其范围会改变 cloud 行为。改为新增独立的 `has_any_plant_value`，供 plant coordinator 判断纯 `plant_*` 快照是否有数据。
- 源设备引用失效（设备被删除或不属于该 plant）时，对应字段为 `unknown` 并生成 Repair issue；不得静默改指向另一台设备。

---

## 9. 写入流程

```mermaid
sequenceDiagram
    participant U as User
    participant E as number/select entity / service
    participant W as DeviceWriteController
    participant R as verified profile / identity
    participant C as ModbusWriteRouter
    participant S as schedule_read_back

    U->>E: set value / select option / call service
    E->>W: async_write_number/mode(key, value, ref)
    R-->>W: verified role = master/standalone
    W->>W: capabilities_for(ref).supports_writes
    W->>W: range + pair validation
    W->>W: throttle 2 writes / 60s / device_key
    W->>C: router_for(ref.hub_name)
    W->>C: read current setting(ref)
    C-->>W: current value
    alt unchanged
        W-->>E: no write, no slot consumed
    else changed
        W->>C: write only changed register(s)
        C-->>W: write accepted
        E->>S: schedule refresh after 30s on device coordinator
    end
```

写入规则：

1. 先读后写；读不到当前值则中止，不盲写。
2. 同值不写，不消耗限额。
3. 角色来自 verified profile / 身份寄存器，仅 master / standalone 可写；`role_hint` 不是授权依据。
4. 限流键是 `device_key`（device subentry id），每设备每分钟最多两次，跨该 hub 下所有实体共享。
5. 只写变化字段，不做整包更新。
6. 范围来自 verified profile，文档值只做兜底。
7. 不做乐观状态；30 秒后在**目标 device coordinator** 上重新读取。
8. `WriteRejected` / `WriteThrottled` 转成 `HomeAssistantError`。
9. `set_settings` 服务必须能指定设备：新增 `device_key`（等价 `device_subentry_id`）字段；**现有 `plant_id` 是 `vol.Required`（`services.yaml` 与 `__init__.py` schema），必须改为 `vol.Optional`**：cloud 传 `plant_id` 时按旧行为定位、保持兼容；Modbus 必须传 `device_key`，缺少时直接报 `ServiceValidationError`。
10. 只有 `capabilities_for(ref).supports_writes=True` 的设备创建 `number` / `select`；`supports_writes=False` 时不创建且服务调用被拒绝。IVGM8K 档案已声明 `supports_writes=True`（`default_role="standalone"`），生成与云模式相同的可编辑 `custom:felicity-controls-card`；SOC start/stop、范围、角色与限流护栏走同一 `DeviceWriteController`。

`DeviceWriteController` 持有按来源分派的 router 表：cloud/demo 走 `CloudProviderAdapter` / `DemoProviderAdapter`，Modbus 走 `ModbusWriteRouter`。`DeviceWriteController` 自身只负责规则与限流，不直接持有 unit，也不按 `device_sn` 计数。

---

## 10. 字段映射

| `FelicitySnapshot` 字段 | Modbus 来源规则 |
| --- | --- |
| `solar_power_w` | PV 总功率；kW 按 profile scale 转 W |
| `battery_soc` | BMS/EMS SOC；`0` 是否代表无电池由 profile 决定 |
| `battery_power_w` | 有符号总功率优先；否则充/放电通道按 profile 符号相减；正=充电 |
| `grid_power_w` | 有符号电网值；复用 `build_snapshot` 的 `_split_grid_power` / `_apply_grid_sign` |
| `grid_import_power_w` / `grid_export_power_w` | 物理通道拆分，不受显示符号影响 |
| `home_power_w` | 家庭负载/电表寄存器；无则 `None` |
| `last_reported` | 仅 profile 提供设备时间寄存器时填；否则 `None` |
| `work_mode` | 枚举寄存器 + profile 标签；未知码显示原始数字 |
| `device_model` / `firmware_version` / `device_sn` | 身份寄存器 |
| `heat_sink_temp_c` / `ambient_temp_c` | 仅映射存在时填 |
| `warnings` / `warnings_available` | 故障位图可读才填；读不到时 `warnings_available=False` |
| `plant_*` | Plant coordinator 本地汇总 |
| `source` | 固定 `"modbus"` |

能量：

- `EnergyTracker` 是**每设备**一个，存储键为 `entry_id + device_key`，plant coordinator 不持有 tracker。绝不能沿用 cloud 的 `entry_id + plant_id`，否则同一 plant 下多台设备会互相覆盖累计值。
- 默认 `EnergyTracker.update()` 功率积分。
- profile 明确提供日累计寄存器时，Provider 实现 `async_get_device_energy(ref)`，复用 `EnergyTracker.update_day()`。
- lifetime 计数器暂不接入，避免猜测翻转规则。
- `_async_clear_statistics_after_reset()` 遍历 device coordinators，按 `{device_subentry_id}_{energy_key}` 找实体；`async_remove_entry()` 与 device subentry 删除路径都要删除对应 `EnergyTracker` 存储。
- 不全局递增 `DATA_EPOCH`；Modbus 新 Entry 有独立存储。将来若允许同一 device_key 在 cloud/modbus 间切换，才对该设备递增 epoch 并清统计。

---

## 11. 连接抽象与未来 HA API 分支

### 11.1 当前主线：TcpUnitPool（集成自持连接）

新 Entry 由集成自己持有 TCP 连接：`modbus_tcp_link.TcpUnitPool` 每个 `host:port` 建一条 `modbus_connection.pymodbus.connect_tcp()` 连接，按 `unit_id` 复用 handle（`async_get_unit(host, port, unit_id)`），`connected` 为假时重连，`async_close()` 幂等。这样设备模型仍然只依赖 `modbus_connection.ModbusUnit`，不绑定 HA 的旧 hub API，也不需要用户在 YAML 中预置 hub。

```mermaid
flowchart TB
    D["modbus_device.py<br/>只认 ModbusUnit"] --> IF["modbus_connection.ModbusUnit Protocol"]
    IF --> POOL["TcpUnitPool（当前主线）<br/>connect_tcp per host:port"]
    IF --> HUB["ModbusHubUnit（旧 Entry 兼容）<br/>get_hub + async_pb_call"]
    IF --> NEW["AsyncGetUnitAdapter（已定切换目标）<br/>async_get_unit"]
    POOL --> E["pymodbus AsyncModbusTcpClient"]
    HUB --> E
    NEW --> C["modbus_connection 原生 ModbusUnit"]
```

`TcpUnitPool` 的约束：

- 端点键是 `(host, port)`；unit 由 `PymodbusConnection.for_unit(unit_id)` 派生，同一端点上的多个 unit 共享一条 socket。
- 连接由本 Entry 持有，卸载时必须 `async_close()`；关闭失败只记日志，不阻塞卸载。
- 连接失败、超时与 `ModbusConnectionError` 统一映射为 `TcpLinkError(FelicityConnectionError)`。

`ModbusHubUnit` 仅用于带 `hub_name` 的旧 Entry，仍按完整的 `modbus_connection.ModbusUnit` 契约实现，不能只实现四个寄存器方法：

```python
class ModbusUnit(Protocol):  # modbus_connection 原生协议
    @property
    def connected(self) -> bool: ...

    async def read_holding_registers(self, address: int, count: int) -> list[int]: ...
    async def read_input_registers(self, address: int, count: int) -> list[int]: ...
    async def write_register(self, address: int, value: int) -> None: ...
    async def write_registers(self, address: int, values: list[int]) -> None: ...

    # 当前 HA hub 基线仍可桥接的位操作：
    async def read_coils(self, address: int, count: int) -> list[bool]: ...
    async def read_discrete_inputs(self, address: int, count: int) -> list[bool]: ...
    async def write_coil(self, address: int, value: bool) -> None: ...
    async def write_coils(self, address: int, values: list[bool]) -> None: ...

    # 其余 FC 在当前基线显式不支持，不得假装成功：
    # read_exception_status / report_server_id / mask_write_register /
    # read_write_registers / read_fifo_queue / read_device_identification /
    # read_file_record / write_file_record / diagnostics /
    # get_comm_event_counter / get_comm_event_log
    def set_message_spacing(self, seconds: float) -> None: ...
    def require_timeout(self, seconds: float | None) -> None: ...
    def require_connect_delay(self, seconds: float | None) -> None: ...
    def on_connection_lost(self, callback) -> Callable[[], None]: ...
    async def disconnect(self) -> None: ...
```

桥接规则：

- 寄存器与位读写映射到 `async_pb_call(unit, address, value, CALL_TYPE_*)`，并把 `ModbusPDU.registers` / `.bits` 提取为 `list[int]` / `list[bool]`。
- 当前基线不桥接的 FC 抛 `FelicityApiError`，message 明确写“unsupported in HA Modbus hub baseline”；verified profile 不得声明这些寄存器类型。
- `async_pb_call` 在 client 为空、pymodbus 异常、`None` 响应和 `result.isError()` 时都返回 `None`。适配器据此抛 `FelicityConnectionError` / `FelicityApiError` / `FelicityNoDataError`，日志记录 hub 名、unit 与地址；**不能**声称拿到结构化 Modbus 异常。
- `connected` 仅作 best-effort：`event_connected` 在首次连接成功后 `set()`，但 HA 的 `async_close()` 也调用 `set()` 且从不清零，因此它**不能**表示“当前已连接”（关闭后仍为 `True`）；可附加 `hub._client is not None` 作为更接近实际的提示。`on_connection_lost()` 返回可调用的 unsubscribe，但当前 HA hub 没有对应公开事件。两者都不得成为读/写前置条件，连通性只由 `async_pb_call()` 判定。
- `set_message_spacing()` / `require_timeout()` / `require_connect_delay()` 必须实现但记为 no-op（debug 日志），因为 HA hub 的 pacing 与超时由 YAML 配置持有；`on_connection_lost()` 返回 unsubscribe；`disconnect()` no-op，绝不关闭 HA hub。这些成员是 `ModbusUnit` 协议的必需部分，缺少会导致 `isinstance(..., ModbusUnit)` 或类型检查失败，不能用 `cast` 绕过。

`modbus_connection.model.Component` 的 unit 是构造函数参数：

```python
unit = ModbusHubUnit(hub, hub_name=hub_name, unit_id=ref.unit_id)
device = FelicityModbusDevice(unit=unit, profile=profile)
await device.async_update()  # 不存在 Component.async_update(unit)
await device.write(field_name, value)
```

设备模型因此只依赖 `ModbusUnit`，不知道底层是 YAML hub 还是未来的共享连接。`modbus.reload` 会替换 `hass.data[DATA_MODBUS_HUBS]` 中的 hub 并关闭旧 hub，`modbus_link.acquire_unit()` 每轮按 `hub_name` 重新解析；若改为缓存，必须在 reload 后清缓存并刷新所有 device coordinator。

### 11.2 分派逻辑

```mermaid
flowchart TD
    A["Provider.acquire(ref)"] --> T{"ref.host 且 ref.port?"}
    T -->|Yes（新 TCP Entry）| P["TcpUnitPool.async_get_unit(host, port, unit_id)<br/>每条 host:port 一条连接，按 unit 复用"]
    T -->|No（旧 Entry）| B{"modbus component has async_get_unit?"}
    B -->|No| H["get_hub(hass, ref.hub_name)<br/>wrap as ModbusHubUnit"]
    B -->|Yes| N["async_get_unit(hass, entry, params, unit_id)<br/>feature-detected optional path"]
    P --> D["端点由 Entry 持有，卸载时 async_close"]
    H --> C["每轮按 hub_name 重新解析<br/>不做跨 reload 缓存"]
    N --> E["cache by host:port:unit_id<br/>由 HA 管理 release"]
```

- 新 TCP Entry 走 `P` 分支；`modbus_link.acquire_unit()` 的 hub 分派只服务旧 Entry。
- `P` 分支在 `connected` 为假时重建连接，不把“连接曾建立”当成“当前可用”。
- 旧 Entry 的 `Yes` 分支仍只是预留：只在运行环境已提供新 API 时启用，**已决定由 `AsyncGetUnitAdapter` 在 HA 2027.10 前取代 `No` 分支**（见 §3.1 与 §18 风险 3）。
- 所有分支返回同一个 `modbus_connection.ModbusUnit` 契约，Provider 与设备模型无需改动。
- `get_hub()` 抛 `KeyError` 时映射为 `modbus_hub_missing`；`async_pb_call()` 返回 `None` 时由适配器做尽力分类，不把底层异常当结构化异常。

差异：

| 项 | TcpUnitPool（新 Entry） | ModbusHubUnit（旧 Entry） | AsyncGetUnitAdapter（可选未来） |
| --- | --- | --- | --- |
| HA 版本 | 与本文基线无关 | 原基线 2026.2.3 | 运行时提供 `async_get_unit` 即可 |
| Config Flow 试读 | `connect_tcp` + 逐档案试读 | `get_hub` + 一次读 | `async_get_temporary_unit` |
| 连接持有者 | 本 Entry | YAML modbus hub | ConfigEntry |
| 连接关闭 | Entry 卸载时 `async_close()` | 适配器不得关闭 hub；reload 后重新解析 | HA 自动 release |
| 异常 | `TcpLinkError(FelicityConnectionError)` | `None` → 尽力分类；无原始异常对象 | 原生 typed Modbus exceptions |
| pacing | 由 `connect_tcp` 参数持有 | 由 YAML hub 配置，适配器 no-op | 支持 |
| 当前是否实现 | 是 | 是（仅旧 Entry） | 否，仅预留接口；已排期在 HA 2027.10 前实现并默认启用 |

### 11.3 Unique ID

```text
新 TCP Entry      = modbus|tcp|{host}:{port}[#{unit}]|...   （排序后拼接）
旧 Hub Entry      = modbus|{hub_name}
Plant subentry   = modbus|{hub_name}|plant|{plant_id}
Device subentry  = modbus|{hub_name}|unit|{unit_id}
```

新 TCP 的 plant subentry 用 `plant_id()` 生成的 `tcp-<slug>` 作为 `unique_id`，device subentry 用 `modbus|{host}|{port}|unit|{unit}`。端点列表就是 Entry 身份：同一组端点不能重复创建 Entry（`_abort_if_unique_id_configured`），增删设备通过 subentry 完成。

不要在 seed 中放入 `modern` / `legacy`、profile、`device_sn` 或 `role_hint`，否则更换寄存器档案或重新读取身份寄存器时同一台设备会变成新 entity。实体 unique_id 直接以 device/plant subentry id 为锚点；服务的 `device_key` 就是 device subentry id，不另造一套身份。

将来要切换到 `async_get_unit` 时：

- 若 Entry 已记录 host/port，可直接用于构造 `ModbusTcpParams`。
- 若只有 hub_name，生成 Repair issue 要求补录连接信息；HA 2026.2 的 `ModbusHub` 没有可靠的公开 host/port 属性。
- 不因为运行时 API 变化而静默改变 unique_id。

---

## 12. 错误模型

| 情况 | Provider 异常 | HA 结果 |
| --- | --- | --- |
| TCP 端点不可达 / 拒绝连接 / 超时 | `TcpLinkError`（`FelicityConnectionError`） | Config Flow: `cannot_connect`；setup: `ConfigEntryNotReady`；运行时 Poll: `UpdateFailed` |
| 端点连上但读不到数据 | `FelicityNoDataError` | Config Flow: `no_modbus_data`；运行时 `UpdateFailed` |
| 空 verified 注册表 | 不发起连接 | Config Flow: `no_verified_profiles`，在 `async_step_user` 就返回（设备表单不出现）；subentry 加设备入口 `abort(reason="no_verified_profiles")` |
| 型号不匹配或不唯一 | 不猜档案 | Config Flow: `modbus_profile_unmatched` |
| 设备拒绝某个读块（`IllegalDataAddress`/`IllegalFunction` 等，`ModbusExceptionError`） | 读块失败 → 整次更新失败 | Config Flow: `modbus_register_rejected`（端点可达，是寄存器表不符）；运行时 `UpdateFailed` |
| 同一端点重复添加 | `endpoint_taken()` | Config Flow: `endpoint_taken`（reconfigure 排除自身） |
| hub 不存在（`get_hub` 抛 `KeyError`，仅旧 Entry） | `modbus_link` 捕获并映射 | Config Flow: `modbus_hub_missing`；setup: `ConfigEntryNotReady`；运行时 Poll: `UpdateFailed` |
| `modbus.reload` 后旧 hub 失效（仅旧 Entry） | `modbus_link` 重新 acquire 后重试一次 | 成功则无感恢复；失败则 `UpdateFailed` |
| 连接失败 / timeout / `async_pb_call` 返回 `None` | `FelicityConnectionError`（尽力分类） | `UpdateFailed`，设备实体 unavailable |
| 有响应但无主测量 | `FelicityNoDataError` | `UpdateFailed` |
| 非法地址 / 非法值 / 当前基线不支持的 FC | `FelicityApiError` 或单字段 `None` | 单字段 unknown；主值全无则整体失败 |
| plant 全部源设备失败 | `UpdateFailed`（plant coordinator） | plant 实体 unavailable |
| 写参数非法 / 角色未确认 | `WriteRejected` | `HomeAssistantError` |
| 写限额 | `WriteThrottled` | `HomeAssistantError` |
| 服务缺少 `device_key` | `ServiceValidationError` | 不发起任何写 |
| Modbus 写失败 | `FelicityError` | `HomeAssistantError`，不做乐观更新 |

旧 hub 不提供结构化异常对象，`None` 只能做尽力分类；日志必须记录 hub 名、unit、地址与返回形态，不能从日志反推 error code。TCP 分支从 pymodbus 拿到的是 `ModbusConnectionError`，同样只映射为连接失败。

Config Flow / Repair 错误键：

- `cannot_connect`
- `no_modbus_data`
- `unsupported_profile`
- `modbus_unit_mismatch`
- `modbus_hub_missing`（仅旧 Entry）
- `invalid_host`
- `invalid_port`
- `invalid_unit_id`
- `endpoint_taken`
- `modbus_profile_unmatched`
- `no_verified_profiles`
- `modbus_identity_changed`
- `modbus_role_unverified`
- `modbus_source_device_missing`

---

## 13. 文件级改动清单

### 13.1 新增文件

| 文件 | 职责 |
| --- | --- |
| `custom_components/felicity_energy/models.py` | 迁出 `FelicitySnapshot` 与错误层级；从 `api_cloud.py` 重导出兼容旧 import |
| `custom_components/felicity_energy/provider.py` | `FelicityDataProvider`、`DeviceCapabilities`、`CloudProviderAdapter`、`DemoProviderAdapter`、`create_provider()`；按 `auth_mode` 先分派 |
| `custom_components/felicity_energy/device_ref.py` | `DeviceRef`，以 `device_key` 为稳定锚点 |
| `custom_components/felicity_energy/modbus_profiles.py` | verified 寄存器档案、设备级能力、角色与范围 |
| `custom_components/felicity_energy/modbus_device.py` | 纯设备模型，基于 `modbus_connection.model.Component`；unit 由构造函数注入 |
| `custom_components/felicity_energy/modbus_provider.py` | HA 侧 Provider、`capabilities_for(ref)`、错误翻译、快照构造 |
| `custom_components/felicity_energy/modbus_write_router.py` | `ModbusWriteRouter`：`SettingWriteClient` 的 Modbus 分支，按 `ref` 定位 unit；raw 写入由 device 反向换算 |
| `custom_components/felicity_energy/modbus_subentry.py` | 纯规则（无 HA 依赖）：`subentry_field`、`device_subentries`、`endpoint_taken`（`host:port#unit` 重复检查，reconfigure 排除自身）、`endpoint_label`、`plant_groups`（按站名合并）、`plant_id`（`tcp-<slug>`，冲突加后缀） |
| `custom_components/felicity_energy/config_flow.py` | 连接选择 + 云端登录；本地 TCP 步骤 `tcp_device` / `tcp_add_another` / `tcp_confirm`（逐档案试读、站名合并、端点去重）；subentry flows（plant + device）、`async_step_reconfigure` + `async_update_and_abort`；无 verified profile 时在 `async_step_user` 返回 `no_verified_profiles`（subentry 加设备入口 abort 同因） |
| `custom_components/felicity_energy/plant_coordinator.py` | 多设备 plant 汇总 coordinator；全部源失败时 `UpdateFailed` |
| `custom_components/felicity_energy/modbus_tcp_link.py` | `TcpUnitPool`：每 `host:port` 一条 `connect_tcp` 连接、按 unit 复用、断线重连、`async_close()` 幂等；错误 → `TcpLinkError` |
| `custom_components/felicity_energy/modbus_link.py` | 旧 Entry：完整 `ModbusUnit` 桥接、尽力错误分类、`modbus.reload` 后重新 acquire |
| `custom_components/felicity_energy/modbus_hub_adapter.py` | 旧 Entry：`get_hub` → `ModbusHubUnit` 适配器 |
| `docs/MODBUS_REGISTER_MAP.md` | 冻结寄存器映射 |
| `README.md` | 用户文档：云端 / 本地 TCP 两种连接方式、`device_key` 服务参数、空的 verified 注册表（`no_verified_profiles`） |
| `tests/test_modbus_device.py` | 解码、缩放、sentinel、批量读、`Component(unit)` 构造顺序 |
| `tests/test_modbus_provider.py` | 快照映射、错误分类、`capabilities_for(ref)`、能量模式 |
| `tests/test_modbus_multi_device.py` | 多设备、plant 汇总、单设备失败、全部失败、源设备删除 |
| `tests/test_modbus_subentry_rules.py` | 端点重复拒绝且 reconfigure 排除自身、plant 行不计入 device 单元、站名合并、`tcp-<slug>` 冲突后缀 |
| `tests/test_modbus_tcp_link.py` | 每 `host:port` 共享连接、断线重连、`async_close()` 幂等、端口/host 校验、连接错误映射、`match_profile_id` 的 unique/mismatch/ambiguous/none |
| `tests/test_modbus_write_router.py` | 缩放字段只编码一次、raw 写入、角色守卫、profile 范围与标签 |
| `tests/test_modbus_controls.py` | read-before-write、角色来源、范围校验、按 `device_key` 限流、read-back |
| `tests/test_modbus_controls.py` | `set_settings` 必须带 `device_key`、按设备限流、回读失败、卸载关闭 TCP 连接池；`tests/test_services.py` 覆盖 cloud `plant_id` 兼容 |
| `tests/test_modbus_multi_device.py` | 多设备能量存储按 `entry_id + device_key` 分隔与清理（subentry 删除路径） |
| `tests/test_modbus_hub_adapter.py` | `async_pb_call` → `None` 尽力分类、完整 `ModbusUnit` 方法、no-op 生命周期 |

### 13.2 修改文件

| 文件 | 主要改动 |
| --- | --- |
| `custom_components/felicity_energy/manifest.json` | `iot_class=local_polling`（混合数据源的元数据折中）、`dependencies=["modbus"]`、`requirements=["modbus-connection==4.12.8"]`（已冻结）、版本 `0.18.0`；**不改 HA 基线** |
| `custom_components/felicity_energy/const.py` | `AUTH_MODE_MODBUS`、`SUBENTRY_MODBUS_DEVICE`、`CONF_MODBUS_HUB_NAME`、服务字段 `device_key`、连接配置键、版本 |
| `custom_components/felicity_energy/api_cloud.py` | 迁出模型并重新导出；保留 `create_api_client()` 与现有签名，不改 cloud 行为 |
| `custom_components/felicity_energy/__init__.py` | 新 runtime（`device_coordinators` / `plant_coordinators` / `coordinators` 兼容别名）、每设备 `EnergyTracker(entry_id + device_key)`、`modbus.reload` 监听、服务按 `device_key` 定位、subentry 删除清理 |
| `custom_components/felicity_energy/coordinator.py` | `DeviceRef`、`capabilities_for(ref)`、通用错误文案、plant totals 失败清空、全部源失败时 `UpdateFailed` |
| `custom_components/felicity_energy/config_flow.py` | Modbus 配置步骤、reconfigure/reauth 分支、重复 unit 排除自身、`role_hint` 非授权、源设备引用校验 |
| `custom_components/felicity_energy/sensor.py` | **先按 `subentry_type` 过滤**，再按 `plant` 标记选择 device/plant coordinator；传对 `config_subentry_id` |
| `custom_components/felicity_energy/binary_sensor.py` | **显式过滤 `subentry_type`** 并遍历 device subentry、使用 `device_coordinators`，不能只改 sensor |
| `custom_components/felicity_energy/number.py` / `select.py` | **显式过滤 `subentry_type`**，仅 device subentry 建控制实体；`capabilities_for(ref).supports_writes=True` 才创建，`False` 时移除实体；写入传 `ref`；Modbus 范围/标签来自 `settings_for_ref(ref)` |
| `custom_components/felicity_energy/entity.py` | `modbus_device_info_for()`、hub 级 Device、plant `via_device` 指向 hub 而非单台逆变器 |
| `custom_components/felicity_energy/energy.py` | 存储键改为 `entry_id + device_key`；删除路径覆盖 device subentry |
| `custom_components/felicity_energy/dashboard.py` | plant dashboard 聚合其 child device entities；或提供 device 独立视图；不能只过滤 plant subentry |
| `custom_components/felicity_energy/services.yaml` | 新增 `device_key`（Modbus 必填）；**把现有必填 `plant_id` 改为可选**以保留 cloud 兼容；无写能力时明确报错 |
| `custom_components/felicity_energy/controls.py` | `SettingWriteClient` 改为 `ref` 参数；`DeviceWriteController` 持 router 表并按 `device_key` 限流 |
| `custom_components/felicity_energy/strings.json` | 所有新 step/error/abort/entity/service 文案 |
| `custom_components/felicity_energy/translations/en.json` | 与 strings.json 完全一致 |
| `custom_components/felicity_energy/translations/de.json` | 覆盖所有 key |
| `custom_components/felicity_energy/translations/zh-Hans.json` | 同步中文文案 |
| `hacs.json` | **不改**，最低 HA 仍为 `2025.1.0` |
| `requirements_test.txt` | **不改 HA pin**；已追加测试用 `modbus-connection==4.12.8`（`modbus_connection.mock` 在裸包中，无需 `[tmodbus]` extra） |
| `pyproject.toml` | 版本 `0.18.0` |
| `CHANGELOG.md` | `0.18.0` 变更记录；说明混合数据源元数据折中与服务参数变化 |
| `README.md` | 双数据源说明；明确 Modbus 需 YAML hub 与服务需指定设备 |
| `docs/DESIGN.md` | 从非目标移除 Modbus；更新架构图与路线图 |
| `docs/reference/sensors.md` | `source` 属性与可用字段 |
| `docs/reference/errors.md` | 新错误语义与尽力分类边界 |
| `docs/how-to/setup.md` / `docs/de/how-to/setup.md` | Modbus 设置流程与 YAML hub 前置条件 |
| `mkdocs.yml` | 增加 Mermaid 自定义 fence |

---

## 14. 测试计划

| 文件 | 覆盖点 |
| --- | --- |
| `tests/test_modbus_device.py` | u16/s16/u32/f32、scale、word/byte order、sentinel → None、批量读、单块失败隔离、`Component(unit)` 构造顺序 |
| `tests/test_modbus_provider.py` | `source="modbus"`、电网符号、无伪造 0、`capabilities_for(ref)`、混合 profile、能量模式、尽力错误分类 |
| `tests/test_modbus_multi_device.py` | 3 台设备、plant 汇总规则、单设备失败字段 unknown、全部源失败 `UpdateFailed`、源设备删除 |
| `tests/test_modbus_subentry_rules.py` | 重复 unit 拒绝且 reconfigure 排除自身、plant 行不计入、待建行检查、`role_hint` 非授权 |
| `tests/test_modbus_write_router.py` | 缩放字段只编码一次、raw 写入、角色守卫、范围与标签 |
| `tests/test_modbus_controls.py` | HA 集成测试：本地 TCP 创建 select + 6 个 number、`custom:felicity-controls-card`、number/select 写后 30 s 读回、`set_settings` 按 `device_key` 批量只写变化字段、同值跳过、SOC start < stop 拒绝 |
| `tests/test_modbus_services.py`（待补，需 HA 测试环境） | `set_settings` 缺 `device_key` 拒绝；cloud `plant_id` 兼容；写目标与读回目标一致 |
| `tests/test_modbus_lifecycle.py`（待补，需 HA 测试环境） | `modbus.reload` 触发 `call_service` 过滤、device subentry 删除、每设备能量存储清理 |
| `tests/test_modbus_hub_adapter.py` | 完整 `ModbusUnit` 方法；`async_pb_call` → `None` 尽力分类；支持的 FC 与不支持的 FC；no-op 生命周期 |
| `tests/test_modbus_link.py` | `get_hub` 主线、`KeyError` → `modbus_hub_missing`、`async_get_unit` feature detection 不误触发 |
| `tests/test_coordinator.py` | `capabilities_for(ref)` 替代 isinstance、plant totals 失败清空、全部源失败、通用文案 |
| `tests/test_api_cloud.py` | 重导出兼容、`create_api_client` 不变、`create_provider` 先分派、cloud/demo 适配器 |
| `tests/test_config_flow.py` | Modbus 三分支、reconfigure、reauth abort、源设备引用校验；空注册表时 `user` 步骤即报 `no_verified_profiles` |
| `tests/test_binary_sensor.py` / `tests/test_dashboard.py` | device subentry 的问题传感器；plant dashboard 聚合 child device entities |
| `tests/test_energy.py` | 存储键 `entry_id + device_key`；多设备互不覆盖；删除清理 |
| `tests/test_check_repository.py` | 翻译 key 门禁 |

所有测试均不得连接真实 Modbus 设备；使用 `modbus_connection.mock` 的内存 mock backend（裸包自带，不需要 tmodbus 后端）或注入 `modbus_connection.ModbusUnit` 假实现。

---

## 15. 翻译与文档门禁

`strings.json` 是英文源。必须同步：

- `translations/en.json` 与 `strings.json` 完全一致。
- `translations/de.json` 覆盖所有 key。
- `translations/zh-Hans.json` 同步中文文案。

新增 key 至少包括：

```text
config.step.modbus_connection.*
config.step.modbus_connection.data.hub_name
config.step.modbus_plant.*
config.step.modbus_device.*
config.step.modbus_device.data.role_hint
selector.auth_mode.options.modbus
selector.modbus_profile.options.*
error.no_modbus_data
error.unsupported_profile
error.modbus_unit_mismatch
error.modbus_hub_missing
error.modbus_identity_changed
error.modbus_role_unverified
error.modbus_source_device_missing
error.modbus_hub_unavailable
abort.reauth_not_supported  （Modbus 分支复用）
issue.modbus_controls_unsupported
issue.modbus_role_unverified
issue.modbus_source_device_missing
service.set_settings.fields.device_key
```

`scripts/check_repository.py` 现有规则无需修改即可覆盖 en/de；zh-Hans 需人工同步。

---

## 16. 版本与发布

当前基线为 `0.17.0`；本分支从该版本切出，目标版本为 `0.18.0`。四处版本号统一如下：

- `custom_components/felicity_energy/manifest.json` → `version`
- `custom_components/felicity_energy/const.py` → `VERSION`
- `pyproject.toml` → `project.version`
- Git tag → `v0.18.0`
- `CHANGELOG.md` → 新章节

发布说明必须强调：

1. 新增 Modbus-TCP 本地数据源；`iot_class=local_polling` 是混合数据源的元数据折中，cloud 仍可用。
2. HA 最低版本与测试基线保持不变。
3. 新增 Python 依赖 `modbus-connection==4.12.8`（裸包，无后端），版本已冻结。
4. 本地 TCP **不需要** YAML Modbus hub：在 Config Flow 中选择「本地 TCP」并逐台填写 IP / 端口 / 电站名即可，集成自己持有连接。`dependencies: ["modbus"]` 保留只为旧 `hub_name` Entry。
5. cloud 行为保持不变；`set_settings` 服务新增 `device_key`，原必填 `plant_id` 改为可选，cloud 仍可用 `plant_id`。
6. 写入功能需要 verified profile 才能启用；`role_hint` 不作为写授权依据。
7. 旧 `hub_name` Entry 在 `modbus.reload` 后自动重新 acquire hub；新 TCP Entry 不需要该步骤。

---

## 17. 里程碑

| 阶段 | 内容 | 完成标准 |
| --- | --- | --- |
| P0 | 寄存器映射冻结、`modbus-connection` 具体版本锁定（**已完成：4.12.8**）、YAML hub 约定、`ModbusUnit`/`Component` 契约验证、`get_hub` 切换路径确认为 `AsyncGetUnitAdapter` | `docs/MODBUS_REGISTER_MAP.md` 评审通过；manifest 已固定 `modbus-connection==4.12.8`、无 `<pin>`；`get_hub` 切换路径已定为 `AsyncGetUnitAdapter`（2027.10 前启用）；原基线全量测试绿 |
| P1 | Provider 适配器与设备级能力 | `create_provider` 先分派；cloud/demo 行为零变化；`capabilities_for(ref)` 测试通过 |
| P2 | Modbus 只读单设备 | 能生成完整快照；`async_pb_call → None` 尽力分类正确 |
| P3 | 多设备 + plant 汇总 + 每设备能量 | 一个 plant 多台逆变器；汇总规则、全部失败、源设备删除、`entry_id + device_key` 存储全部测试 |
| P4 | Config Flow / 翻译 / 平台覆盖 / 用户文档 | 全流程可配置；binary_sensor 与 dashboard 覆盖 device subentry；翻译门禁绿 |
| P5 | Modbus 写入与服务目标 | 全部写护栏测试通过；`set_settings` 必须能定位 `device_key` |
| P6 | 生命周期与未来 API 预留 | `modbus.reload` 重新 acquire；subentry 删除清理；`async_get_unit` feature detection 不误触发 |
| P7 | 发布 | 版本一致；PR 环境与 release 验证 |

---

## 18. 风险与开放问题

### 风险

1. **寄存器映射缺失**：没有 verified map 时不得生成测量实体，更不得写入。
2. **YAML hub 只剩旧 Entry**：新 TCP Entry 由集成持有连接，无需预置 hub；旧 `hub_name` Entry 仍要求 YAML hub，hub 改名需新建 Entry。旧 Entry 的 reload 场景通过 `modbus.reload` 重新 acquire 处理。
3. **`get_hub` 弃用与告警**：风险通过 `modbus_connection.ModbusUnit` 边界隔离在适配器层；但 HA 2026.9 起 `get_hub` 已 deprecated（`breaks_in_ha_version="2027.10"`，custom integration 走 `ReportBehavior.LOG`），用户升级后会看到弃用告警。**已定处置路径：在 2027.10 前启用 `AsyncGetUnitAdapter`**，不提升 HA 最低版本、不改主线；切换时设备模型与 Provider 不变，只替换适配器。
4. **`modbus-connection` 依赖**：只引入裸包并在 P0 锁定具体版本；生产端不使用 tmodbus 后端，内存 mock backend 在 `modbus_connection.mock`（裸包自带，无需 `[tmodbus]` extra）。`Component` 按构造函数注入 unit，`async_update()` 无参数。
5. **错误语义受限**：HA hub 不提供结构化异常，`async_pb_call → None` 只能尽力分类；不得把分类结果当成精确故障码。
6. **每设备能量**：存储键必须是 `entry_id + device_key`，否则多设备互相覆盖；删除 subentry 时同步清理。
7. **夜间休眠**：逆变器休眠会被判定 unavailable，这是数据诚实要求。
8. **重复计数**：电网/家庭负载必须从指定 source device 读取，不能逐设备求和。
9. **汇总失败域**：部分失败时字段 `unknown`；全部源失败时 plant 实体 `unavailable`。
10. **写入风险**：角色来自 verified profile/身份寄存器，`role_hint` 不是授权；profile 缺角色/范围/模式标签时不创建控制实体。
11. **服务目标**：`set_settings` 缺少 `device_key` 时拒绝，避免写错 multi-device plant 中的设备。
12. **元数据折中**：`iot_class=local_polling` 对混合数据源不完全精确，发布说明需明确 cloud 仍受支持。
13. **文档冲突**：`enable_controls` 默认值在代码与文档间不一致。代码默认开（`number.py:143`、`select.py:60`、`config_flow.py` 选项表单均用 `.get(..., True)`），本设计以代码为准；但陈旧的"默认关"表述不止 `AGENTS.md §10`，还包括 `AGENTS.md:13`、`const.py:30-31` 注释、`controls.py:3`、`CHANGELOG.md:415`、`docs/reference/sensors.md:116`、`docs/reference/api-endpoints.md:232`、`docs/de/reference/sensors.md`、`docs/de/reference/api-endpoints.md`、`docs/OPEN_API_QUESTIONS.md:345`，实施时需一并修正。

### 开放问题

1. 首个支持哪些型号/固件？
2. 是否允许用户输入自定义寄存器 profile？
3. 日累计寄存器是否存在？是否只有 lifetime 计数器？
4. 一个电站下最多支持多少台逆变器？
5. 跨多个 YAML hub 的同一个物理电站是否需要 plant 汇总？当前设计不跨 Entry。
6. master / meter / SOC 来源是否总是同一台设备？
7. 是否需要在 plant 层新增故障汇总传感器？
8. 具体在哪个集成版本启用 `AsyncGetUnitAdapter` 并弃用 `get_hub`？（路径已定为 `AsyncGetUnitAdapter`，须早于 HA 2027.10；启用版本待排期。）

---

## 19. Definition of Done

- [ ] `docs/MODBUS_REGISTER_MAP.md` 已冻结并评审。
- [x] `modbus-connection` 已锁定为 `4.12.8`，`manifest.json` 与 `requirements_test.txt` 均已写入具体版本，没有 `<pin>` 占位符。
- [x] `ModbusHubUnit` 覆盖完整 `modbus_connection.ModbusUnit` 契约；`Component(unit)` + `async_update()` 调用顺序有测试。
- [ ] cloud / demo 全量测试无回归；`create_provider()` 先分派，cloud/demo 适配器通过测试。
- [x] Modbus 只读快照映射无伪造 0、无 stale fallback；`async_pb_call → None` 的尽力分类与日志边界有测试。
- [x] 一个 plant 下多台逆变器配置、汇总、增删设备均测试通过；部分失败 `unknown`、全部失败 `unavailable` 均已覆盖。
- [ ] 每设备 `EnergyTracker(entry_id + device_key)` 互不覆盖，subentry 删除时清理存储。
- [ ] `runtime.coordinators` 兼容别名与 `device_coordinators` / `plant_coordinators` 同时测试；binary_sensor、sensor、number、select、dashboard 均覆盖 device subentry，且**四个平台都按 `subentry_type` 分派，device subentry 不会被当成 plant 建实体**。
- [ ] 写入路径覆盖 read-before-write、verified role、按 `device_key` 限流、范围校验、设备 coordinator read-back。
- [ ] `set_settings` 支持 `device_key`；cloud `plant_id` 兼容；缺少设备参数时拒绝写。
- [ ] `modbus.reload` 后重新 acquire；`async_get_unit` feature detection 不误触发；已按决定启用 `AsyncGetUnitAdapter` 作为 HA 2027.10 前的切换路径（含弃用告警处置）。
- [x] `TcpUnitPool` 每个 `host:port` 共享连接、断线重连、`async_close()` 幂等，均有测试。
- [x] 本地 TCP 配置流程覆盖 `tcp_device` / `tcp_add_another` / `tcp_confirm`；端点去重（reconfigure 排除自身）、站名合并、`no_verified_profiles` / `modbus_profile_unmatched` 均测试。
- [x] 旧 `hub_name` Entry 与新 TCP Entry 两条连接分支都有测试，且新 Entry 不注册 `modbus.reload` 监听。
- [ ] `ruff check`、`ruff format --check`、`pytest`、`scripts/check_repository.py` 全绿。
- [x] 翻译 en/de/zh-Hans 完整，含 `device_key` 服务字段、`connection` / `login_method` 选择器与新错误键。
- [x] README / DESIGN / CHANGELOG 更新；发布说明明确本地 TCP 不需要 YAML hub、依赖 pin 与 `iot_class` 折中。
- [x] 无真实 token、序列号、凭证进入 diff。
- [x] Entry / Subentry / Coordinator 对应关系符合第 5.0 节：一个连接主体一个 Entry，一个电站一个 plant subentry，一台逆变器一个 device subentry，每个 subentry 一个 coordinator。
- [x] HA 最低版本与测试基线 pin 未变；仅新增具体版本 `modbus-connection==4.12.8` 依赖。
- [ ] 版本号四处一致并打 `v0.18.0` tag。
