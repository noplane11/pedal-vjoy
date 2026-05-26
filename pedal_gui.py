import serial
import time
import threading
import os
import json
from pynput.keyboard import Key, Controller
import tkinter as tk
from tkinter import ttk

# --- 文件路径 ---
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RELAY_FILE = os.path.join(SCRIPT_DIR, "pedal_relay.tmp")
RELAY_TEMP = RELAY_FILE + ".tmp"
CONFIG_FILE = os.path.join(SCRIPT_DIR, "pedal_config.json")

# --- 阈值 (默认) ---
PRESS_THRESHOLD = 45000
RELEASE_THRESHOLD = 25000
VJOY_DEADZONE = 16384  # vJoy模式死区: ADC低于此值强制输出0
VJOY_MAX_T = 65535     # 油门行程上限 (踩死时的ADC值)
VJOY_MAX_B = 65535     # 刹车行程上限 (踩死时的ADC值)
VJOY_SENSITIVITY = 1.0 # vJoy输出灵敏度倍率 (1.0=正常, 2.0=加倍)
VJOY_INVERT_T = False  # 反转入油门 (如果踩下ADC反而变小)
VJOY_INVERT_B = False  # 反转刹车
VJOY_COMBINED = False  # 合并轴模式: 油门+刹车合并到一个Y轴 (for Forza等游戏)
TAP_INTERVAL = 0.05

# --- 配置持久化 ---
DEFAULT_CONFIG = {
    "mode": "keyboard",
    "combined": False,
    "com_port": "COM9",
    "press_threshold": 45000,
    "release_threshold": 25000,
    "deadzone": 16384,
    "max_t": 65535,
    "max_b": 65535,
    "sensitivity": 1.0,
    "invert_t": False,
    "invert_b": False,
}

def load_config():
    try:
        with open(CONFIG_FILE, 'r') as f:
            cfg = json.load(f)
        for k in DEFAULT_CONFIG:
            if k not in cfg:
                cfg[k] = DEFAULT_CONFIG[k]
        return cfg
    except Exception:
        return dict(DEFAULT_CONFIG)

def save_config(cfg):
    try:
        with open(CONFIG_FILE, 'w') as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass

def apply_cal(raw, deadzone, max_val):
    """踏板校准: 死区→0, 最大值→32767, 中间线性映射"""
    if raw <= deadzone:
        return 0
    if raw >= max_val:
        return 32767
    if max_val <= deadzone:
        return 0
    return int((raw - deadzone) / (max_val - deadzone) * 32767)

# --- 状态 ---
class PedalState:
    def __init__(self):
        self.t_raw = 0
        self.b_raw = 0
        self.t_vjoy = 0
        self.b_vjoy = 0
        self.w_pressed = False
        self.s_pressed = False
        self.connected = False
        self.board_alive = False
        self.last_data_time = 0
        self.packet_count = 0
        self.running = True
        self.relay_ok = False
        self.vjoy_mode = False
        self.combined = False

state = PedalState()
keyboard = Controller()

# --- 串口线程 ---
def serial_thread(port, baud):
    global state
    w_press_cnt = 0
    w_release_cnt = 0
    w_last_tap = 0
    s_press_cnt = 0
    s_release_cnt = 0
    s_last_tap = 0

    while state.running:
        try:
            ser = serial.Serial(port, baud, timeout=0.01)
            time.sleep(2)
            ser.reset_input_buffer()
            state.connected = True
            while state.running:
                try:
                    line = ser.readline().decode('utf-8').strip()
                    if not line:
                        continue
                    parts = line.split()
                    if len(parts) < 2:
                        continue
                    b_raw = int(parts[0])  # GP26 = 刹车
                    t_raw = int(parts[1])  # GP27 = 油门
                    state.t_raw = t_raw
                    state.b_raw = b_raw
                    state.last_data_time = time.time()
                    state.packet_count += 1
                    now = state.last_data_time

                    # --- vJoy 中继模式: 写入 relay 文件, AHK 读取后设轴 ---
                    if state.vjoy_mode:
                        t_v = apply_cal(t_raw, VJOY_DEADZONE, VJOY_MAX_T)
                        b_v = apply_cal(b_raw, VJOY_DEADZONE, VJOY_MAX_B)
                        if VJOY_INVERT_T:
                            t_v = 32767 - t_v
                        if VJOY_INVERT_B:
                            b_v = 32767 - b_v
                        t_v = min(32767, int(t_v * VJOY_SENSITIVITY))
                        b_v = min(32767, int(b_v * VJOY_SENSITIVITY))
                        state.t_vjoy = t_v
                        state.b_vjoy = b_v

                        if state.combined:
                            # 合并轴: 油门+刹车合并到Y轴, 中心=16384, Z轴保持中立
                            t_norm = t_v / 32767.0
                            b_norm = b_v / 32767.0
                            combined = int(16384 + (t_norm - b_norm) * 16383)
                            combined = max(0, min(32767, combined))
                            out_y = combined
                            out_z = 16384
                            state.t_vjoy = combined
                        else:
                            out_y = t_v
                            out_z = b_v

                        try:
                            with open(RELAY_TEMP, 'w') as f:
                                f.write(f"{out_y} {out_z}")
                            os.replace(RELAY_TEMP, RELAY_FILE)
                            state.relay_ok = True
                        except Exception:
                            state.relay_ok = False
                    else:
                        state.t_vjoy = 0
                        state.b_vjoy = 0
                        state.relay_ok = False

                    # --- 键盘 W/S 模式 ---
                    if not state.vjoy_mode:
                        if t_raw > PRESS_THRESHOLD:
                            w_press_cnt += 1; w_release_cnt = 0
                            if w_press_cnt > 3 and not state.w_pressed:
                                state.w_pressed = True; w_last_tap = 0
                        elif t_raw < RELEASE_THRESHOLD:
                            w_release_cnt += 1; w_press_cnt = 0
                            if w_release_cnt > 3 and state.w_pressed:
                                state.w_pressed = False
                        else:
                            w_press_cnt = 0; w_release_cnt = 0

                        if state.w_pressed and now - w_last_tap >= TAP_INTERVAL:
                            keyboard.tap('w')
                            w_last_tap = now

                        if b_raw > PRESS_THRESHOLD:
                            s_press_cnt += 1; s_release_cnt = 0
                            if s_press_cnt > 3 and not state.s_pressed:
                                state.s_pressed = True; s_last_tap = 0
                        elif b_raw < RELEASE_THRESHOLD:
                            s_release_cnt += 1; s_press_cnt = 0
                            if s_release_cnt > 3 and state.s_pressed:
                                state.s_pressed = False
                        else:
                            s_press_cnt = 0; s_release_cnt = 0

                        if state.s_pressed and now - s_last_tap >= TAP_INTERVAL:
                            keyboard.tap('s')
                            s_last_tap = now
                    else:
                        state.w_pressed = False
                        state.s_pressed = False

                except Exception:
                    pass
        except Exception as e:
            state.connected = False
            time.sleep(2)

# --- GUI ---
class PedalGUI:
    def __init__(self):
        # 加载配置
        cfg = load_config()

        # 应用全局变量
        global PRESS_THRESHOLD, RELEASE_THRESHOLD, VJOY_DEADZONE
        global VJOY_MAX_T, VJOY_MAX_B, VJOY_SENSITIVITY
        global VJOY_INVERT_T, VJOY_INVERT_B, VJOY_COMBINED
        PRESS_THRESHOLD = cfg["press_threshold"]
        RELEASE_THRESHOLD = cfg["release_threshold"]
        VJOY_DEADZONE = cfg["deadzone"]
        VJOY_MAX_T = cfg["max_t"]
        VJOY_MAX_B = cfg["max_b"]
        VJOY_SENSITIVITY = cfg["sensitivity"]
        VJOY_INVERT_T = cfg["invert_t"]
        VJOY_INVERT_B = cfg["invert_b"]
        VJOY_COMBINED = cfg["combined"]
        state.combined = cfg["combined"]
        state.vjoy_mode = (cfg["mode"] == "vjoy")

        self._cfg = cfg

        self.root = tk.Tk()
        self.root.title("踏板调试 & 键盘/vJoy输出")
        self.root.geometry("820x540")
        self.root.minsize(700, 500)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        style = ttk.Style()
        style.theme_use('clam')

        # --- 顶部状态栏 ---
        top = ttk.Frame(self.root)
        top.pack(fill=tk.X, padx=10, pady=(10, 0))

        self.conn_label = ttk.Label(top, text="串口: 检测中", foreground="orange", font=("", 9, "bold"))
        self.conn_label.pack(side=tk.LEFT, padx=(0, 10))

        self.board_label = ttk.Label(top, text="板子: 等待数据", foreground="orange", font=("", 9, "bold"))
        self.board_label.pack(side=tk.LEFT, padx=(0, 10))

        self.relay_label = ttk.Label(top, text="中继: 等待", foreground="orange", font=("", 9, "bold"))
        self.relay_label.pack(side=tk.LEFT, padx=(0, 10))

        self.pkt_label = ttk.Label(top, text="包: 0", foreground="#888", font=("Consolas", 9))
        self.pkt_label.pack(side=tk.LEFT)

        self.w_indicator = tk.Canvas(top, width=20, height=20)
        self.w_indicator.pack(side=tk.RIGHT, padx=(10, 2))
        ttk.Label(top, text="W").pack(side=tk.RIGHT)

        self.s_indicator = tk.Canvas(top, width=20, height=20)
        self.s_indicator.pack(side=tk.RIGHT, padx=(10, 2))
        ttk.Label(top, text="S").pack(side=tk.RIGHT)

        ttk.Label(top, text="输出:").pack(side=tk.RIGHT, padx=(20, 5))

        self.w_led = self.w_indicator.create_oval(2, 2, 18, 18, fill="#555", outline="#333")
        self.s_led = self.s_indicator.create_oval(2, 2, 18, 18, fill="#555", outline="#333")

        # --- 主显示区 ---
        main = ttk.Frame(self.root)
        main.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # 刹车 (左)
        self.b_label = ttk.Label(main, text="GP26 刹车", font=("", 10, "bold"))
        self.b_label.grid(row=0, column=0, pady=(0, 5))
        self.b_canvas = tk.Canvas(main, width=220, height=180, bg="#1a1a1a", highlightthickness=0)
        self.b_canvas.grid(row=1, column=0, padx=(0, 10))

        # 油门 (右)
        self.t_label = ttk.Label(main, text="GP27 油门", font=("", 10, "bold"))
        self.t_label.grid(row=0, column=1, pady=(0, 5))
        self.t_canvas = tk.Canvas(main, width=220, height=180, bg="#1a1a1a", highlightthickness=0)
        self.t_canvas.grid(row=1, column=1, padx=(10, 0))

        # 数值标签
        info = ttk.Frame(self.root)
        info.pack(fill=tk.X, padx=10, pady=(0, 5))

        self.b_val_label = ttk.Label(info, text="ADC: ---", font=("Consolas", 10))
        self.b_val_label.pack(side=tk.LEFT, padx=(0, 10))
        self.b_vjoy_label = ttk.Label(info, text="轴: ---", font=("Consolas", 10), foreground="#888")
        self.b_vjoy_label.pack(side=tk.LEFT, padx=(0, 10))
        self.b_status_label = ttk.Label(info, text="[松]", font=("Consolas", 10))
        self.b_status_label.pack(side=tk.LEFT, padx=(0, 50))

        self.t_val_label = ttk.Label(info, text="ADC: ---", font=("Consolas", 10))
        self.t_val_label.pack(side=tk.LEFT, padx=(0, 10))
        self.t_vjoy_label = ttk.Label(info, text="轴: ---", font=("Consolas", 10), foreground="#888")
        self.t_vjoy_label.pack(side=tk.LEFT, padx=(0, 10))
        self.t_status_label = ttk.Label(info, text="[松]", font=("Consolas", 10))
        self.t_status_label.pack(side=tk.LEFT)

        # --- 控制区1: 输出模式 & 连接 ---
        c1 = ttk.LabelFrame(self.root, text="输出模式 & 连接", padding=5)
        c1.pack(fill=tk.X, padx=10, pady=(0, 5))

        self.mode_var = tk.StringVar(value=cfg["mode"])
        self.mode_kb = ttk.Radiobutton(c1, text="键盘W/S", variable=self.mode_var,
                                        value="keyboard", command=self.on_mode_change)
        self.mode_kb.pack(side=tk.LEFT, padx=(5, 2))
        self.mode_vjoy = ttk.Radiobutton(c1, text="vJoy Y/Z轴 (中继→AHK)", variable=self.mode_var,
                                          value="vjoy", command=self.on_mode_change)
        self.mode_vjoy.pack(side=tk.LEFT, padx=2)

        ttk.Separator(c1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=10, pady=2)

        self.combined_var = tk.BooleanVar(value=VJOY_COMBINED)
        self.combined_cb = ttk.Checkbutton(c1, text="合并轴 (油门+刹车→Y轴)",
                                           variable=self.combined_var, command=self.on_combined_change)
        self.combined_cb.pack(side=tk.LEFT, padx=5)

        ttk.Separator(c1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=10, pady=2)

        ttk.Label(c1, text="COM口").pack(side=tk.LEFT, padx=(5, 2))
        self.com_port = tk.StringVar(value=cfg["com_port"])
        ttk.Entry(c1, textvariable=self.com_port, width=8).pack(side=tk.LEFT, padx=2)
        self.connect_btn = ttk.Button(c1, text="连接", command=self.start_serial)
        self.connect_btn.pack(side=tk.LEFT, padx=5)

        # 辅助函数: 快速创建标签+滑块+数值的一行
        def slider_row(parent, label, var, from_val, to_val, cmd):
            row = ttk.Frame(parent)
            row.pack(fill=tk.X, padx=5, pady=1)
            ttk.Label(row, text=label, width=12).pack(side=tk.LEFT)
            s = ttk.Scale(row, from_=from_val, to=to_val, variable=var,
                          orient=tk.HORIZONTAL, command=cmd)
            s.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
            lbl = ttk.Label(row, width=7, anchor="e")
            lbl.pack(side=tk.RIGHT, padx=(5, 0))
            return s, lbl

        # --- 控制区2: 键盘模式 ---
        c2 = ttk.LabelFrame(self.root, text="键盘W/S 模式设置", padding=5)
        c2.pack(fill=tk.X, padx=10, pady=(0, 5))

        self.press_var = tk.IntVar(value=PRESS_THRESHOLD)
        self.press_scale, self.press_label = slider_row(c2, "踩下阈值", self.press_var, 0, 65535, self.on_threshold_change)
        self.press_label.config(text=str(PRESS_THRESHOLD))

        self.release_var = tk.IntVar(value=RELEASE_THRESHOLD)
        self.release_scale, self.release_label = slider_row(c2, "释放阈值", self.release_var, 0, 65535, self.on_threshold_change)
        self.release_label.config(text=str(RELEASE_THRESHOLD))

        # --- 控制区3: vJoy 设置 ---
        c3 = ttk.LabelFrame(self.root, text="vJoy 轴设置", padding=5)
        c3.pack(fill=tk.X, padx=10, pady=(0, 10))

        self.deadzone_var = tk.IntVar(value=VJOY_DEADZONE)
        self.deadzone_scale, self.deadzone_label = slider_row(c3, "死区", self.deadzone_var, 0, 30000, self.on_deadzone_change)
        self.deadzone_label.config(text=str(VJOY_DEADZONE))

        self.maxt_var = tk.IntVar(value=VJOY_MAX_T)
        self.maxt_scale, self.maxt_label = slider_row(c3, "油门行程上限", self.maxt_var, 5000, 65535, self.on_max_change)
        self.maxt_label.config(text=str(VJOY_MAX_T))

        self.maxb_var = tk.IntVar(value=VJOY_MAX_B)
        self.maxb_scale, self.maxb_label = slider_row(c3, "刹车行程上限", self.maxb_var, 5000, 65535, self.on_max_change)
        self.maxb_label.config(text=str(VJOY_MAX_B))

        self.sens_var = tk.DoubleVar(value=VJOY_SENSITIVITY)
        self.sens_scale, self.sens_label = slider_row(c3, "灵敏度", self.sens_var, 0.5, 3.0, self.on_sens_change)
        self.sens_label.config(text=f"{VJOY_SENSITIVITY:.1f}x")

        # 反转勾选框 (单独一行)
        inv_row = ttk.Frame(c3)
        inv_row.pack(fill=tk.X, padx=5, pady=(3, 0))
        self.inv_t_var = tk.BooleanVar(value=VJOY_INVERT_T)
        self.inv_t_cb = ttk.Checkbutton(inv_row, text="反转入油门", variable=self.inv_t_var, command=self.on_invert_change)
        self.inv_t_cb.pack(side=tk.LEFT, padx=(0, 20))
        self.inv_b_var = tk.BooleanVar(value=VJOY_INVERT_B)
        self.inv_b_cb = ttk.Checkbutton(inv_row, text="反转刹车", variable=self.inv_b_var, command=self.on_invert_change)
        self.inv_b_cb.pack(side=tk.LEFT)

        # --- 右下角悬浮踏板指示器 ---
        self.overlay = tk.Toplevel(self.root)
        self.overlay.title("")
        self.overlay.geometry("72x36+%d+%d" % (self.root.winfo_screenwidth() - 100,
                                                self.root.winfo_screenheight() - 60))
        self.overlay.overrideredirect(True)
        self.overlay.attributes("-topmost", True)
        self.overlay.attributes("-alpha", 0.85)
        self.overlay.config(bg="#111111")
        self.overlay.wm_attributes("-transparentcolor", "#111111")

        self.ov_canvas = tk.Canvas(self.overlay, width=72, height=36,
                                   bg="#111111", highlightthickness=1,
                                   highlightbackground="#333333")
        self.ov_canvas.pack()

        # 刹车圆 (左, 红色)
        self.ov_b = self.ov_canvas.create_oval(8, 6, 30, 28, fill="#1a1a1a", outline="#333", width=1)
        self.ov_b_label = self.ov_canvas.create_text(19, 17, text="刹", fill="#444", font=("", 7))
        # 油门圆 (右, 绿色)
        self.ov_t = self.ov_canvas.create_oval(42, 6, 64, 28, fill="#1a1a1a", outline="#333", width=1)
        self.ov_t_label = self.ov_canvas.create_text(53, 17, text="油", fill="#444", font=("", 7))

        # --- 底部 relay 状态 ---
        bottom = ttk.Frame(self.root)
        bottom.pack(fill=tk.X, padx=10, pady=(0, 10))
        self.relay_detail = ttk.Label(bottom, text=f"中继文件: {RELAY_FILE}", foreground="#888", font=("", 8))
        self.relay_detail.pack(side=tk.LEFT)

        # 启动串口
        self.serial_thr = None
        self.start_serial()

        # 开始刷新GUI
        self.update_gui()

    def start_serial(self):
        if self.serial_thr and self.serial_thr.is_alive():
            return
        self._cfg["com_port"] = self.com_port.get()
        save_config(self._cfg)
        port = self.com_port.get()
        self.serial_thr = threading.Thread(target=serial_thread, args=(port, 115200), daemon=True)
        self.serial_thr.start()

    def _save(self):
        """保存当前所有设置到配置文件"""
        self._cfg["mode"] = self.mode_var.get()
        self._cfg["combined"] = self.combined_var.get()
        self._cfg["com_port"] = self.com_port.get()
        self._cfg["press_threshold"] = self.press_var.get()
        self._cfg["release_threshold"] = self.release_var.get()
        self._cfg["deadzone"] = self.deadzone_var.get()
        self._cfg["max_t"] = self.maxt_var.get()
        self._cfg["max_b"] = self.maxb_var.get()
        self._cfg["sensitivity"] = self.sens_var.get()
        self._cfg["invert_t"] = self.inv_t_var.get()
        self._cfg["invert_b"] = self.inv_b_var.get()
        save_config(self._cfg)

    def on_mode_change(self):
        state.vjoy_mode = (self.mode_var.get() == "vjoy")
        if not state.vjoy_mode:
            try:
                with open(RELAY_TEMP, 'w') as f:
                    f.write("0 0")
                os.replace(RELAY_TEMP, RELAY_FILE)
            except Exception:
                pass
        self._save()

    def on_threshold_change(self, *args):
        global PRESS_THRESHOLD, RELEASE_THRESHOLD
        PRESS_THRESHOLD = self.press_var.get()
        RELEASE_THRESHOLD = self.release_var.get()
        self.press_label.config(text=str(PRESS_THRESHOLD))
        self.release_label.config(text=str(RELEASE_THRESHOLD))
        self._save()

    def on_deadzone_change(self, *args):
        global VJOY_DEADZONE
        VJOY_DEADZONE = self.deadzone_var.get()
        self.deadzone_label.config(text=str(VJOY_DEADZONE))
        self._save()

    def on_max_change(self, *args):
        global VJOY_MAX_T, VJOY_MAX_B
        VJOY_MAX_T = self.maxt_var.get()
        VJOY_MAX_B = self.maxb_var.get()
        self.maxt_label.config(text=str(VJOY_MAX_T))
        self.maxb_label.config(text=str(VJOY_MAX_B))
        self._save()

    def on_combined_change(self):
        state.combined = self.combined_var.get()
        self._save()

    def on_invert_change(self):
        global VJOY_INVERT_T, VJOY_INVERT_B
        VJOY_INVERT_T = self.inv_t_var.get()
        VJOY_INVERT_B = self.inv_b_var.get()
        self._save()

    def on_sens_change(self, *args):
        global VJOY_SENSITIVITY
        VJOY_SENSITIVITY = self.sens_var.get()
        self.sens_label.config(text=f"{VJOY_SENSITIVITY:.1f}x")
        self._save()

    def draw_bar(self, canvas, value, vjoy_val, vjoy_mode, cal_max=65535):
        canvas.delete("all")
        w, h = 220, 180
        bar_w = 40
        bar_max_h = h - 40

        # 背景网格
        for i in range(0, 65536, 16384):
            y = 10 + bar_max_h - int(i / 65535 * bar_max_h)
            canvas.create_line(bar_w + 30, y, w - 30, y, fill="#333")
            canvas.create_text(bar_w + 20, y, text=str(i), fill="#666", font=("", 7), anchor="e")

        if not vjoy_mode:
            # 键盘模式: 显示阈值线
            press_y = 10 + bar_max_h - int(PRESS_THRESHOLD / 65535 * bar_max_h)
            canvas.create_line(bar_w + 30, press_y, w - 30, press_y, fill="#ff4444", dash=(4, 2))
            canvas.create_text(w - 35, press_y, text=f"踩{PRESS_THRESHOLD}", fill="#ff4444", font=("", 7), anchor="se")

            release_y = 10 + bar_max_h - int(RELEASE_THRESHOLD / 65535 * bar_max_h)
            canvas.create_line(bar_w + 30, release_y, w - 30, release_y, fill="#44aaff", dash=(4, 2))
            canvas.create_text(w - 35, release_y, text=f"松{RELEASE_THRESHOLD}", fill="#44aaff", font=("", 7), anchor="ne")
        else:
            # vJoy模式: 显示死区线和行程上限
            dz_y = 10 + bar_max_h - int(VJOY_DEADZONE / 65535 * bar_max_h)
            canvas.create_line(bar_w + 30, dz_y, w - 30, dz_y, fill="#ffaa00", dash=(4, 2))
            canvas.create_text(w - 35, dz_y, text=f"死区{VJOY_DEADZONE}", fill="#ffaa00", font=("", 7), anchor="se")

            if cal_max < 65535:
                max_y = 10 + bar_max_h - int(cal_max / 65535 * bar_max_h)
                canvas.create_line(bar_w + 30, max_y, w - 30, max_y, fill="#00ccff", dash=(4, 2))
                canvas.create_text(w - 35, max_y, text=f"上限{cal_max}", fill="#00ccff", font=("", 7), anchor="sw")

        # 条形柱 (ADC原始值)
        bar_top_y = 10 + bar_max_h - int(value / 65535 * bar_max_h)
        if vjoy_mode:
            color = "#ff8800"
        elif value > PRESS_THRESHOLD:
            color = "#00ff44"
        elif value < RELEASE_THRESHOLD:
            color = "#4488ff"
        else:
            color = "#888888"
        canvas.create_rectangle(bar_w + 35, bar_top_y, bar_w + 65, 10 + bar_max_h, fill=color, outline="")

        # vJoy输出值覆盖显示
        if vjoy_mode:
            vjoy_bar_y = 10 + bar_max_h - int(vjoy_val / 32767 * bar_max_h)
            canvas.create_rectangle(bar_w + 70, vjoy_bar_y, bar_w + 80, 10 + bar_max_h, fill="#ff8800", outline="")

        # ADC值
        canvas.create_text(w / 2, h - 10, text=f"ADC:{value}", fill="#fff", font=("Consolas", 12, "bold"))
        # vJoy值
        if vjoy_mode:
            canvas.create_text(w / 2, h - 28, text=f"vJoy:{vjoy_val}", fill="#ff8800", font=("Consolas", 9, "bold"))

    def update_gui(self):
        if not state.running:
            return

        # 串口连接状态
        if state.connected:
            self.conn_label.config(text="串口: 已连接", foreground="green")
        else:
            self.conn_label.config(text="串口: 未连接", foreground="red")

        # 板子数据心跳
        now = time.time()
        if state.connected and now - state.last_data_time < 1.5:
            state.board_alive = True
            self.board_label.config(text="板子: 正常运行", foreground="green")
        elif state.connected and now - state.last_data_time >= 1.5:
            state.board_alive = False
            self.board_label.config(text="板子: 无数据!", foreground="red")
        else:
            self.board_label.config(text="板子: 等待数据", foreground="orange")

        # 中继状态
        if state.vjoy_mode and state.relay_ok:
            self.relay_label.config(text="中继: 写入中", foreground="green")
        elif state.vjoy_mode and not state.relay_ok:
            self.relay_label.config(text="中继: 写入失败!", foreground="red")
        else:
            self.relay_label.config(text="中继: 关闭", foreground="#888")

        # 数据包计数
        self.pkt_label.config(text=f"包: {state.packet_count}")

        vmode = state.vjoy_mode

        # 刹车 (左)
        if vmode and state.combined:
            self.b_label.config(text="GP26 刹车 → 合并轴Y")
        elif vmode:
            self.b_label.config(text="GP26 刹车 → vJoy Z轴")
        else:
            self.b_label.config(text="GP26 刹车 → S")

        self.draw_bar(self.b_canvas, state.b_raw, state.b_vjoy, vmode, VJOY_MAX_B)
        self.b_val_label.config(text=f"ADC: {state.b_raw:5d}")
        if vmode and state.combined:
            self.b_vjoy_label.config(text=f"合并: {state.b_vjoy:5d}")
            self.b_status_label.config(text="[合并轴刹车]", foreground="#ff8800")
        elif vmode:
            self.b_vjoy_label.config(text=f"vJoy: {state.b_vjoy:5d}")
            self.b_status_label.config(text="[线性轴]", foreground="#ff8800")
        else:
            self.b_vjoy_label.config(text="")
            if state.b_raw > PRESS_THRESHOLD:
                self.b_status_label.config(text="[踩] S按下", foreground="#00ff44")
            elif state.b_raw < RELEASE_THRESHOLD:
                self.b_status_label.config(text="[松] S释放", foreground="#4488ff")
            else:
                self.b_status_label.config(text="[中] S--", foreground="#888888")

        # 油门 (右)
        if vmode and state.combined:
            self.t_label.config(text="GP27 油门 → 合并轴Y")
        elif vmode:
            self.t_label.config(text="GP27 油门 → vJoy Y轴")
        else:
            self.t_label.config(text="GP27 油门 → W")

        self.draw_bar(self.t_canvas, state.t_raw, state.t_vjoy, vmode, VJOY_MAX_T)
        self.t_val_label.config(text=f"ADC: {state.t_raw:5d}")
        if vmode and state.combined:
            self.t_vjoy_label.config(text=f"合并: {state.t_vjoy:5d}")
            self.t_status_label.config(text="[合并轴油门]", foreground="#ff8800")
        elif vmode:
            self.t_vjoy_label.config(text=f"vJoy: {state.t_vjoy:5d}")
            self.t_status_label.config(text="[线性轴]", foreground="#ff8800")
        else:
            self.t_vjoy_label.config(text="")
            if state.t_raw > PRESS_THRESHOLD:
                self.t_status_label.config(text="[踩] W按下", foreground="#00ff44")
            elif state.t_raw < RELEASE_THRESHOLD:
                self.t_status_label.config(text="[松] W释放", foreground="#4488ff")
            else:
                self.t_status_label.config(text="[中] W--", foreground="#888888")

        # LED 指示
        w_color = "#00ff44" if state.w_pressed else "#555"
        s_color = "#00ff44" if state.s_pressed else "#555"
        self.w_indicator.itemconfig(self.w_led, fill=w_color)
        self.s_indicator.itemconfig(self.s_led, fill=s_color)

        # 悬浮指示器 (右下角) -- 用校准后的有效百分比
        if vmode:
            t_norm = state.t_vjoy / 32767.0
            b_norm = state.b_vjoy / 32767.0
            t_pct = t_norm
            b_pct = b_norm
        else:
            t_pct = state.t_raw / 65535.0
            b_pct = state.b_raw / 65535.0
        self._ov_brightness(self.ov_t, self.ov_t_label, t_pct, "#00ff44")
        self._ov_brightness(self.ov_b, self.ov_b_label, b_pct, "#ff3333")

        self.root.after(50, self.update_gui)

    def _ov_brightness(self, oval_id, text_id, pct, hex_color):
        """pct: 0.0~1.0, 越亮越接近纯色"""
        pct = max(0.0, min(1.0, pct))
        r = int(int(hex_color[1:3], 16) * pct)
        g = int(int(hex_color[3:5], 16) * pct)
        b = int(int(hex_color[5:7], 16) * pct)
        fill = f"#{r:02x}{g:02x}{b:02x}"
        self.ov_canvas.itemconfig(oval_id, fill=fill)
        tf = "#fff" if pct > 0.5 else "#666"
        self.ov_canvas.itemconfig(text_id, fill=tf)

    def on_close(self):
        state.running = False
        try:
            with open(RELAY_TEMP, 'w') as f:
                f.write("0 0")
            os.replace(RELAY_TEMP, RELAY_FILE)
        except Exception:
            pass
        self.overlay.destroy()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    PedalGUI().run()
