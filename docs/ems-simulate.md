# ems_simulate 评估：测点、前端拉取与沛城协议覆盖

`ems_simulate`（600888/ems_simulate，GPL-3.0）是一个能源管理系统设备模拟器：
FastAPI 后端 + Vue 3 前端 + SQLite，支持 Modbus、IEC 101/104、DL/T 645、DL/T 698、
IEC 61850、DNP3、OPC UA，可模拟 PCS、BMS、电表、断路器等设备。

本文记录本地部署、测点模型、前端数据拉取方式，以及实测中发现的问题。结论先行：
**它不包含任何沛城私有协议，也没有 CAN 协议栈。**

## 1. 本地部署

环境：Python 3.12、Node 20+、Windows 10/11。

```bash
git clone https://github.com/600888/ems_simulate.git
cd ems_simulate
uv venv --python 3.12 .venv
```

官方 `uv sync --frozen` 会拉取两个 GitHub git 依赖（`c104` fork、`pydnp3-pure`）。
网络受限时会卡住，可采用下面的替代安装：

```bash
# 1) 安装除 c104 / pydnp3-pure 外的依赖
uv pip install --python .venv \
  pymodbus==3.12.0 pyserial==3.5 blinker==1.9.0 sqlalchemy==2.0.45 pymysql==1.1.2 \
  cryptography==46.0.3 pydantic==2.12.5 loguru==0.7.3 openpyxl==3.1.5 fastapi==0.128.0 \
  "uvicorn[standard]==0.40.0" python-multipart==0.0.21 "dlt645[async]==3.2.0" \
  dlt698==1.0.1 pyiec61850-ng==1.6.1.10 scapy==2.7.0 xmltodict==1.0.4 psutil==7.2.2 \
  asyncua==2.0.1 aiomqtt==2.5.1

# 2) c104：PyPI 没有 fork 的 2.2.2，2.2.1 可运行
uv pip install --python .venv c104==2.2.1

# 3) pydnp3-pure 从源码安装
git clone https://github.com/600888/pydnp3-pure.git
uv pip install --python .venv ./pydnp3-pure
```

启动：

```bash
.venv/Scripts/python.exe start_back_end.py --port 8991
cd front && npm run dev
```

- 后端：`http://127.0.0.1:8991`（配置 `config.ini` 可改端口）
- 前端：`http://127.0.0.1:8080`，Vite 代理 `/api`、`/device`、`/channel` 到 8991
- 数据库：`data/ems.db`，首次启动自动建表

## 2. 测点模型

四张表，`frame_type` 分别为 0/1/2/3：

| 类型 | 表 | 关键字段 |
|---|---|---|
| 遥测 YC | `point_yc` | code, name, rtu_addr, reg_addr, func_code, decode_code, mul_coe, add_coe, max/min |
| 遥信 YX | `point_yx` | 上述 + bit, reverse |
| 遥控 YK | `point_yk` | func_code, bit, command_type（单点/双点）, related_yx_id |
| 遥调 YT | `point_yt` | mul/add, max/min, related_yc_id |

解码码（`decode_code`）决定寄存器宽度与字序，例如 `INT32_ABCD`、`UINT16_AB`。
另有 IEC104 的 ASDU/COT/品质位、IEC61850 的 FC、DNP3 的变体/事件类字段。

仓库自带 `data/point_csv/point_sample_modbus.xlsx` 等点表，可直接导入。Modbus 示例中
BMS 部分点：

| 编码 | 名称 | 地址 | 功能码 | 说明 |
|---|---|---|---|---|
| `BMS_SOC` | 电池 SOC | 0x0000 | 3 | INT32_ABCD，×0.1 |
| `BMS_TEMP` | 电池温度 | 0x0002 | 3 | INT32_ABCD，×0.1 |
| `BMS_RUN` | 运行状态 | 0x0100 bit0 | 1 | 遥信 |
| `BMS_FAULT` | 故障 | 0x0100 bit1 | 1 | 遥信 |
| `BMS_SOC_UP` | SOC 上限 | 0x0300 | 6 | 遥调 |
| `BMS_SOC_LOW` | SOC 下限 | 0x0302 | 6 | 遥调 |

## 3. 前端数据拉取

请求层（`front/src/api/http.ts`）：

- axios，`baseURL = VUE_APP_API_BASE || "/"`；开发态由 Vite 代理到后端
- **全部业务接口使用 POST**，统一返回 `{code, message, data}`
- 响应拦截器：`code !== 200` 直接 reject；`requestApi()` 只返回 `data.data`

轮询周期（`front/src/constants/app.ts`）：

| 内容 | 接口 | 周期 |
|---|---|---|
| 设备测点表格 | `POST /api/devices/table` | 1000 ms |
| 自动读取任务状态 | `POST /api/devices/auto-read-status` | 1000 ms |
| 报文监视 | `POST /api/devices/messages` | 1000 ms |
| 连接监视 | `POST /api/devices/connection-summary` | 1000 ms |
| 服务健康 | `GET /api/health` | 5000 ms |
| OPC UA 值 | OPC UA 相关接口 | 500–1000 ms |
| GOOSE 抓包 | WebSocket | 事件推送 |

**没有 SSE，也没有测点值 WebSocket**；除 GOOSE 外，界面上的实时值全部靠 HTTP 轮询。
表格接口返回 `{total, table_data}`，每行含地址、功能码、解析码、编码、原始 hex、工程值、
系数、类型、状态等。

## 4. 实测记录

1. 创建 Modbus TCP 从站设备（`127.0.0.1:15021`，从站 2）
2. 导入 18 点（遥测 6、遥信 5、遥控 3、遥调 4）
3. 启动 Random 模拟：SOC/温度按秒变化；外部 pymodbus 读 FC3/FC1 正常
4. FC16 写 `0x0300 = [0, 250]`，`BMS_SOC_UP` 变为 25.0
5. 变更追溯记录：`protocol / 协议远程修改 / 1638400.0 → 25.0 / 客户端 127.0.0.1`

## 5. 已知问题

**5.1 导入点表不会创建从站记录**

导入后 `slave` 表为空，Modbus 服务端只响应 `[0, 1]`；而 `/api/devices/add-slave`
又因为 `point_manager.slave_id_list` 已含该地址而报“已存在”。结果是点表里
`rtu_addr=2` 的测点不会被服务。

绕过方式（仅测试环境）：

```sql
INSERT OR IGNORE INTO slave(channel_id, slave_id, name, enable)
VALUES (2, 2, 'BMS', 1);
```

然后**重启整个后端**（只重启设备不会重建 server 的从站上下文）。

**5.2 单寄存器写入 32 位测点会写坏值**

对 `INT32_ABCD` 测点用 FC6 写单个寄存器，只会改高字，得到 `0x00FA0000` 这类值。
应使用 FC16 按字序写满两个寄存器。

**5.3 设备重启不重建协议处理器的从站列表**

`device.stop()` / `start()` 复用旧 handler；修改 `slave` 表后必须重启后端进程。

**5.4 c104 版本差异**

项目 pin 的是 fork 的 `c104==2.2.2`，PyPI 最高 2.2.1。IEC104 功能若出现 API
不兼容，需要单独验证。

**5.5 表格状态列**

服务端模拟设备的测点状态可能一直显示“未知”，该列对纯模拟场景参考意义有限。

## 6. 不覆盖的沛城协议

| 沛城接口 | ems_simulate |
|---|---|
| RS232 PACE ASCII（PbmsTools） | 无 |
| RS485 PACE Modbus V1.3 寄存器表 | 有 Modbus RTU，但无沛城点表 |
| RS485 Pylontech 等私有协议 | 无 |
| CAN（Pylontech/Growatt/Deye/Victron…） | 无 CAN 栈 |

因此它适合 EMS/标准协议联调，不适合直接冒充沛城电池对接逆变器。