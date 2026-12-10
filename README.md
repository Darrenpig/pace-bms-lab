# pace-bms-lab

沛城（PACE）低压储能 BMS 的协议研究、帧编解码工具和一个可运行的 BMS 模拟器。

**English:** a community toolkit for PACE (Peicheng) low-voltage BMS — an ASCII frame codec,
a PTY-based battery simulator, and a field report on protocol coverage of `ems_simulate`.
No vendor code or firmware is included.

> 本项目是社区逆向与联调实践的整理，**非沛城官方项目**。协议细节来自公开的开源工具与实机抓包，
> 上线前请用真实电池复核；所有写参数操作都有风险。

## 为什么有这个仓库

户用光储联调时经常遇到两个问题：

1. 没有真电池，逆变器/EMS 无法进入正常通信状态；
2. 沛城的协议文档不公开，不同代际（v20 / v25）和不同接口（RS232 / RS485 / CAN）行为不一致。

本仓库把已经验证过的部分沉淀下来：

- **可复用的 PACE ASCII 帧编解码**（纯标准库，无依赖）
- **PTY 虚拟串口 BMS 模拟器**，可直接对 `pbmstool` 等上位机/采集程序提供应答
- **测点与状态位清单**，包含单体电压、温度、电流、容量、9 字节状态位
- **对 `ems_simulate` 的评估报告**：它支持哪些协议、前端如何拉取、哪些沛城协议没有覆盖

## 快速开始

要求 Python 3.10+，运行时零第三方依赖。

```bash
python -m pip install -e .
pace-lab selftest
```

不用安装也可以直接跑：

```bash
PYTHONPATH=src python -m pace_lab selftest
```

### 启动虚拟 BMS

```bash
# Linux / macOS / WSL：创建 PTY 并持续应答
PYTHONPATH=src python -m pace_lab sim --pack 1 --cells 16

# 启动后直接把 pbmstool 指到打印出来的 /dev/pts/N
pbmstool --port /dev/pts/N analog
```

也可以让模拟器启动后自动执行一条命令（适合 CI 冒烟测试）：

```bash
PYTHONPATH=src python -m pace_lab sim \
  --exec "/path/to/pbmstool --port {pty} --timeout 1500 analog"
```

实测输出（`pbmstool` 解析本模拟器）：

```text
cell_count=16
cell_1_mv=3300
...
temp_1_c=25.1
current_a=10.00
total_voltage_mv=52920
remain_cap_mah=100000
cycle=12
```

### 帧工具

```bash
# 解码一帧
PYTHONPATH=src python -m pace_lab decode "7E 00 01 46 42 ... 0D"

# 生成一帧（读 1 号包的 analog）
PYTHONPATH=src python -m pace_lab encode --adr 1 --code 0x42
```

## 协议速览

```text
0x7E | "00" | ADR | "46" | CODE | LEN | DATA(hex) | CHK | 0x0D
```

- `ADR`：包地址 1–15；参数写操作使用 0 广播
- `CODE`：读命令为奇数、写命令为偶数；应答把命令 +1 作为返回码
- `LEN`：12 位数据长度（ASCII 字符数）+ 4 位半字节校验
- `CHK`：对 `0x7E` 与 `CHK` 之间的 ASCII 字节求和后取补码
- 所有多字节数值为大端；电压/电流 ×1000，温度 Kelvin×10，容量 ×10 mAh

完整字段、偏移和状态位定义见 [docs/pace-protocol.md](docs/pace-protocol.md)。

## 目录

```text
src/pace_lab/protocol.py    帧编解码、analog/alarm 解析
src/pace_lab/simulator.py   PTY 模拟器与默认电池模型
src/pace_lab/__main__.py    CLI：sim / encode / decode / selftest
tests/test_protocol.py      帧与载荷的单元测试
docs/pace-protocol.md       物理层、帧格式、命令、测点、参数组
docs/ems-simulate.md        ems_simulate 的部署、测点模型、前端拉取与已知问题
docs/gap-analysis.md        沛城各接口与通用模拟器的覆盖矩阵、后续路线
```

## 与 ems_simulate 的关系

`ems_simulate` 适合模拟 **Modbus / IEC 101/104 / DL/T 645 / IEC 61850 / DNP3 / OPC UA** 这类
EMS 侧标准协议，但**不包含**沛城私有 ASCII、沛城 Modbus 点表，也没有 CAN 协议栈。
评估结论与实测记录见 [docs/ems-simulate.md](docs/ems-simulate.md) 和
[docs/gap-analysis.md](docs/gap-analysis.md)。

## 免责声明

- 本项目与沛城电子无隶属关系，不包含厂商固件或厂商代码。
- 协议来自公开资料与抓包，可能随型号、固件、协议代际变化。
- 模拟器仅用于台架联调，不能替代真实 BMS 的保护逻辑；对真实设备执行 `params set`
  前请确认保护阈值与硬件条件。

## License

MIT，见 [LICENSE](LICENSE)。