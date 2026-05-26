# Pedal to vJoy — 50元线性脚踏板

> 由网安鼠鼠借助 AI 编程助手摸索完成。拼多多两个电瓶车踏板 + 树莓派 Pico，**约 50 元**搞定线性油门/刹车。
> 比蓝牙开关踏板（无线性）和上千元的专业踏板便宜得多。代码粗糙请包涵（不满意去拷打 AI）。

---

## 1. 前置依赖 — 你需要一个方向盘项目

**本项目是踏板扩展，不自带方向盘功能。** 你需要先有鼠标模拟方向盘：

- **MouseSteering 原项目**：https://github.com/usymmij/mouseSteering
- **B站教程**（鼠标当方向盘，必看）：[地平线6 鼠标模拟方向盘](https://b23.tv/eRzgAHB)

原项目原理：鼠标横移 → vJoy X 轴，鼠标左键 → 油门(W)，右键 → 刹车(S)，滚轮 → 转向灯。装好 vJoy + AutoHotkey，跑起 `MouseSteering.ahk`，鼠标就能当方向盘用。

**本包在此基础上新增：**

| 文件 | 作用 |
|------|------|
| `MouseSteering.ahk` | 原版方向盘 + 踏板 relay 补丁（替换原项目同名文件） |
| `pico_main.py` | 烧录到树莓派 Pico，读两个踏板 ADC |
| `pedal_gui.py` | PC 端调试面板，校准参数 + 实时柱状图 |
| `start_steering.bat` | 一键启动方向盘 AHK（需自行改 AHK 路径） |
| `start_pedal_gui.bat` | 一键启动踏板调试 GUI |

**使用方式：** 下载原 MouseSteering 项目 → 用本包的 `MouseSteering.ahk` 替换原文件 → 把本包其他文件也扔进去 → 按第 6 节操作。

---

## 2. 想法起源

玩 Forza Horizon，想要方向盘和线性油门，但一看价格：

- 罗技 G29/G923：1500+
- 图马思特 T300：2500+
- Fanatec 直驱：5000+
- 国产线性踏板：300-800

我只有一个鼠标和两个闲置的电瓶车踏板。鼠标能感知横移 → 能不能当方向盘？电瓶车踏板里有电位器 → 能不能读电压当线性油门？

淘宝/拼多多一搜：树莓派 Pico 开发板 20 元，电瓶车踏板两个 30 元，加上杜邦线几块钱，**总预算不到 50 元**。专业的不太懂，嵌入式也没学过，但有 AI 编程助手帮忙，试试看。

---

## 3. 技术架构

### 整体数据流

```
┌──────────┐    串口(USB)     ┌──────────────┐   relay文件   ┌─────────────────┐
│ Pico     │ ──────────────→ │ pedal_gui.py │ ────────────→ │ MouseSteering   │
│ ADC读数   │   t_raw b_raw   │ 校准/映射     │  t_vjoy b_vjoy│ .ahk            │
│          │                  │ GUI调试界面   │               │ SetAxisByIndex  │
└──────────┘                  └──────────────┘               └────────┬────────┘
                                                                      │
                                                                      ▼
                                                               ┌──────────────┐
                                                               │   vJoy       │
                                                               │ Device 1     │
                                                               │ X/Y/Z 三轴   │
                                                               └──────┬───────┘
                                                                      │
                                                                      ▼
                                                                ┌──────────┐
                                                                │  游戏    │
                                                                └──────────┘
```

1. **Pico** 读两个 ADC 引脚电压，USB 串口每秒发 100 次 `油门值 刹车值`
2. **pedal_gui.py**（PC 端）接收后做死区过滤、行程校准、灵敏度映射，写入 relay 文件
3. **MouseSteering.ahk** 每 15ms 读取 relay 文件，通过 vJoy DLL 设置 Y(油门)/Z(刹车) 轴

方向盘 X 轴由鼠标横移驱动（MouseSteering 原版逻辑，没改动）。

### 为什么用 relay 文件而不是 Python 直接操作 vJoy？

vJoy 限制：**一个设备只能被一个进程占用**（AcquireVJD）。

MouseSteering.ahk 启动时已经占用了 Device 1。如果 Python 也去 AcquireVJD，会把 AHK 挤掉 → 方向盘 X 轴失效。所以 Python 只管写文件，AHK 读完文件后自己调 SetAxisByIndex。

### 校准管线

```
ADC原始值 (0-65535，取决于电位器实际行程)
    │
    ├── 死区过滤: <死区阈值 → 强制为0 (过滤回位底噪)
    ├── 行程映射: (raw-deadzone)/(max-deadzone)*32767 (补偿踏板机械行程不全)
    ├── 反转: 32767-val (踏板接线反了就用)
    ├── 灵敏度: val*倍率 (轻踩就能满输出)
    └── vJoy: 0-32767
```

### 分离轴 vs 合并轴

| 类型 | 代表游戏 | 轴用法 |
|------|---------|--------|
| 分离轴 | Assetto Corsa, Dirt | Y=油门, Z=刹车 |
| 合并轴 | Forza Horizon | Y: 中=松, 上=油门, 下=刹车 |

GUI 里勾选"合并轴"即可切换。

---

## 4. 材料准备

| 物料 | 来源 | 说明 | 价格 |
|---|---|---|---|
| 树莓派 Pico | 拼多多 | 带 Micro-USB **数据线**（充电线不行） | ~20 元 |
| 电瓶车踏板 ×2 | 拼多多 | 油门 + 刹车，每个引出 3 根线：红=VCC、黑=GND、白=信号 | ~30 元 |
| 杜邦线若干 | 拼多多 | 母对母 | ~5 元 |
| 鼠标 | 现成 | 用作方向盘 X 轴 | 0 元 |
| **合计** | | | **~50 元** |

**软件依赖（全免费，需自行安装）：**

- **MouseSteering** — https://github.com/usymmij/mouseSteering （方向盘核心）
- **vJoy** — https://sourceforge.net/projects/vjoystick/ （虚拟手柄驱动）
- **AutoHotkey v1.1** — https://www.autohotkey.com/download/1.1/ （AHK 运行时）
- **Python 3** — https://www.python.org/ （勾选 Add to PATH）
- Python 库：`pip install pyserial pynput`

---

## 5. 接线

踏板自带 3 根线，直接接到 Pico：

```
Raspberry Pi Pico
    GP26 (ADC0) ──── 刹车 信号线（绿）
    GP27 (ADC1) ──── 油门 信号线（绿）
    3V3(OUT)   ──── 两个踏板 VCC 并接（红）
    GND         ──── 两个踏板 GND 并接（黑）
```
（本鼠不懂嵌入式也很讨厌电路，接线之前问一下比较聪明的AI，千万别问豆包！！！）
---

## 6. 操作步骤

### 第一步：下载原项目 + 覆盖本包文件

1. 下载 MouseSteering 原项目（github.com/usymmij/mouseSteering），解压到一个文件夹
2. 用本包的 `MouseSteering.ahk` **替换**原项目的同名文件
3. 把本包其余文件（`pico_main.py`、`pedal_gui.py`、`start_steering.bat`、`start_pedal_gui.bat`）也扔进去

### 第二步：烧录 Pico

1. 下载 MicroPython 固件 (.uf2)：https://micropython.org/download/RPI_PICO/
2. 按住 Pico 的 **BOOTSEL** 按钮，用 USB 连接电脑
3. 松开 BOOTSEL，电脑出现 `RPI-RP2` 磁盘
4. 把 `.uf2` 拖入 `RPI-RP2`，Pico 自动重启
5. 用 [Thonny](https://thonny.org) 打开 Pico，把 `pico_main.py` 保存为 `main.py` 写入 Pico

Pico 使用期间需一直插着 USB。

### 第三步：安装依赖

1. 安装 Python 3，勾选 **Add Python to PATH**
2. 命令行执行：`pip install pyserial pynput`
3. 安装 vJoy，打开 **Configure vJoy**，Device 1 勾选 **X / Y / Z** 轴，按钮至少 1 个
4. 安装 AutoHotkey v1.1，记下安装路径

### 第四步：修改启动脚本

用记事本打开 `start_steering.bat`，把 AHK 路径改成你的：

```bat
start "" "你的AHK路径\AutoHotkeyU64.exe" "MouseSteering.ahk"
```

### 第五步：启动

1. Pico 插上 USB
2. 双击 `start_pedal_gui.bat` → GUI 窗口打开
3. 选对 COM 口（不知道去设备管理器 → 端口查），点 **连接**
4. 选择 **"vJoy Y/Z轴 (中继→AHK)"**
5. 看柱状图：不踩时 ADC 值就是底噪，把 **"vJoy死区"** 调到比底噪稍高
6. 双击 `start_steering.bat` → 桌面底部出现红黑方块指示器，验证过程中不知道去哪里没找到什么bug

### 第六步：验证

- `Win+R` → `joy.cpl` → vJoy Device 1 → 属性
- 踩油门 → **Y 轴** 动；踩刹车 → **Z 轴** 动；鼠标+左键 → **X 轴** 动
- 进游戏控制设置，油门/刹车应为模拟输入（有行程，不是开关）

---

## 7. 使用模式

| 模式 | 油门 | 刹车 | 线性 |
|---|---|---|---|
| **键盘 W/S** ★新手推荐 | 连按 W | 连按 S | 否 |，原教程是将油门映射到w按键，此处为避免争用使用的备用方案，无线性，和按键开关一样
| vJoy Y/Z 轴 (中继→AHK) | vJoy Y | vJoy Z | 是 |

### 键盘 W/S — 零门槛

不需要 vJoy、不需要 AHK。踏板 = 键盘 W/S，即开即用。建议先用这个确认接线正常。

### vJoy Y/Z 轴 — 线性模拟

需要装好 vJoy + AHK。

**合并轴**（GUI 勾选）：油门和刹车合并到 Y 轴（中=松，上=油门，下=刹车），Forza Horizon 用。

**分离轴**（默认）：油门→Y，刹车→Z，Assetto Corsa 等用。

**行程校准**：踩死踏板看 ADC 值，调低"行程上限"让踩满对应 vJoy 满值。

---

## 8. 参数说明

所有参数**自动保存**到 `pedal_config.json`，下次启动无需重新设置。

| 参数 | 默认 | 说明 |
|---|---|---|
| vJoy死区 | 16384 | ADC 低于此值强制输出 0。**⚠ 必须高于踏板底噪，否则不踩时也有输出，倒车无法生效** |
| 油门/刹车行程上限 | 65535 | 踩死时的 ADC，调小=踩不全也能满输出 |
| 反转油门/刹车 | 关 | 不踩柱子在天上→勾选（接线反了不用重焊） |
| 灵敏度 | 1.0x | 0.5x~3.0x，调大=轻踩大输出 |
| 合并轴 | 关 | 油门+刹车合并 Y 轴，Forza 用 |
| 踩下/释放阈值 | 45000/25000 | 键盘模式触发/释放点 |
| COM口 | COM9 | 界面可改 |

---

## 9. 实现细节

### 硬件端 (pico_main.py, 6 行有效代码)

```python
import machine, time
throttle = machine.ADC(26)
brake = machine.ADC(27)

while True:
    print(throttle.read_u16(), brake.read_u16())
    time.sleep_ms(10)
```

Pico 的 ADC 是 16 位 (0-65535)，串口每秒输出 100 行 `油门值 刹车值`。

### PC 端 (pedal_gui.py, ~600 行)

Python 3 + tkinter + pyserial + pynput，六个模块：

1. **串口线程** — 独立线程读串口，解析数据，写入 relay 文件
2. **校准引擎** — 死区 + 行程上限 + 反转 + 灵敏度 四段管线
3. **双模式输出** — 键盘 W/S（数字）或 vJoy Y/Z（线性），合并轴可切换
4. **GUI 调试界面** — 实时柱状图（ADC粗柱 + vJoy细柱）、阈值线、悬浮指示灯
5. **relay 文件** — 原子写入（写 .tmp 再 os.replace），防止 AHK 读到半截数据
6. **配置持久化** — 所有参数自动保存到 `pedal_config.json`，下次启动恢复

---

## 10. MouseSteering 改动说明

本包的 `MouseSteering.ahk` 基于原版只改了 2 处：

1. **+10 行 relay 读取** — 读 `pedal_relay.tmp`，设 Y/Z 轴
2. **鼠标微动死区** — `MOUSE_DEADZONE := 1.0`，过滤传感器噪音减少漂移

其余 530+ 行原封未动。

---

## 11. 功能总览

| 功能 | 说明 |
|------|------|
| 线性油门/刹车 | 踩 30% = 30% 输出 |
| 键盘 W/S 模式 | 零门槛备用方案 |
| 分离轴 / 合并轴 | 适配不同游戏 |
| 死区调节 | 解决踏板回位底噪 |
| 行程校准 | 机械行程不全也能满输出 |
| 灵敏度倍率 | 0.5x ~ 3.0x 动态调节 |
| 反转轴 | 接线反了不用重焊 |
| GUI 实时调试 | 柱状图 + 数值 + 悬浮指示器 |
| relay 松耦合 | 不修改 vJoy DLL，与方向盘零冲突 |
| 配置自动保存 | 所有参数保存至 pedal_config.json，重启恢复 |

---

## 12. 已知限制

**游戏兼容性：**

- **Forza Horizon** — 需勾选"合并轴"，本鼠说其实不用，出问题再说吧
- **Assetto Corsa** — 支持分离轴，游戏内手动绑定 Y/Z，本鼠没试过


**硬件限制：**

- Pico ADC 参考电压 3.3V，5V 电位器需分压
- 总延迟约 20ms，主观无感
- 电瓶车踏板机械行程可能只覆盖 ADC 范围的 40-70%，行程上限校准可补偿

**软件限制：**

- 必须先启动踏板 GUI 再启动方向盘
- Windows 串口偶尔掉，重新插拔 Pico 即可
- Python 需在 PATH 中

**安全：** 仅供模拟赛车游戏使用，别拿去控制真实车辆。AI哥真幽默

---

## 13. 常见问题

**Q: 不踩也有输出？** 调高 "vJoy死区"，必须比底噪值高。**死区不够大还会导致倒车无法生效**（因为刹车轴一直被底噪占据，游戏认为你一直在踩刹车，倒车逻辑被抑制）。

**Q: 踩死油门速度上不去？**
1. 踩死看 ADC 值，把 "油门行程上限" 调到接近该值
2. 勾选 "合并轴"

**Q: joy.cpl 没反应？** vJoy Config 开了 Y/Z 轴 + GUI 选了 vJoy 模式 + `start_steering.bat` 在跑（托盘绿色 H）。

**Q: Pico 没 COM 口？** 换数据线（充电线不行）+ 确认已烧录固件。

**Q: python 命令找不到？** 装 Python 时勾了 Add to PATH？或 bat 里写完整路径。

**Q: 没红黑方块？** `Ctrl+F11` 切换。托盘无 H 图标说明 AHK 没跑起来。

---

## 14. 借助 AI 助手

项目代码量不大、结构清晰。想改 COM 口默认值、调死区曲线、加离合踏板、排查故障——

直接把整个文件夹丢给 AI 编程助手（Claude Code / ChatGPT / Cursor），说：

- "帮我把默认 COM 口改成 COM5"
- "我换了踏板，帮我校准参数"
- "帮我检查为什么没反应，一步步排查"

不需要懂编程。

---

## 15. 致谢 & License

- MouseSteering by Zoom377 / usymmij：[GitHub](https://github.com/usymmij/mouseSteering)
- vJoy：[SourceForge](https://sourceforge.net/projects/vjoystick/)
- CvJoyInterface by evilC：[GitHub](https://github.com/evilC/AHK-CvJoyInterface)
- Gdip by tic / AHKHID by TheGood

## 16. 本鼠要说什么
实际跑起来还挺不错的，偶尔会有bug，方向盘x轴一直输出，不是我的问题，快捷键可复位，有时候油门踩不上去，可能是线性设置不准这个我也没想到怎么调整，刹车长踩不会倒车的话，踩死才会倒车，离合不考虑加因为会很复杂，本人物理常年垫底接线太绝望，希望有嵌入式高手帮帮我，实际玩起来还是可以了，方向盘没力反馈，我买了俩拉力弹簧，还行，自动回正设置0.1够了，至于我在整个项目起了什么作用呢，只能说是让项目有点人情味吧，顺便说一句，千万不要拿豆包搞技术问题，坑飞我了，后续有需要交流的请在上文留下的B站方向盘教程的评论区找到我，欢迎大家一起拷打我的项目（AI的不是我）
只不过忘了买底座，刹车踏板滑动位移，俺也不知道有没有现成的开源项目，只能自己带着AI玩（好吧其实是AI带我玩），40rmb买不了吃亏买不了上当，至于教程有什么不清楚的也别找我，因为我也不懂嵌入式，欢迎大家优化，谢谢。

---

## 17. 免责声明
> 以下由 AI 润色，比我写得好一点。

**这不是一个专业项目。** 作者是计算机方向的学生，但实话说不怎么热爱学习，嵌入式更是零基础。这个项目纯粹是靠着 AI 编程助手摸索出来的，目的就是花最少的钱玩上线性踏板。

**项目现状：** 能跑，但不完善。已知的毛病包括方向盘 X 轴偶尔漂移、油门线性校准不一定精准、刹车需踩死才能触发倒车等。

**这不是纯 AI 项目。** AI 写了大量代码不假，但 debug 还是得自己来——串口数据对不对、ADC 值偏没偏、游戏里到底认不认轴，这些东西 AI 没法替你验证，得自己硬啃。

**AI 确实改变了一些事。** 几个月前连 Pico 怎么烧录都不知道，现在至少能用自己的踏板玩 Forza 了。如果你也是小白，想用最低成本体验软硬件结合的乐趣，希望这个项目能帮到你。

**关于后续：** 不会再维护更新了。有问题可以去 B 站方向盘教程评论区找我交流，欢迎拷打，但别指望我能修好。
MIT
