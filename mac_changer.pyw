import tkinter as tk
from tkinter import ttk, messagebox
import winreg
import subprocess
import re
import random
import time
import threading
import ctypes
import sys

# ========== 核心功能函数 ==========
def get_network_adapters():
    """获取所有可修改MAC的网卡信息（包含当前注册表MAC）"""
    adapters = []
    base_path = r"SYSTEM\CurrentControlSet\Control\Class\{4D36E972-E325-11CE-BFC1-08002BE10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base_path) as base_key:
            index = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(base_key, index)
                    with winreg.OpenKey(base_key, subkey_name) as subkey:
                        driver_desc = winreg.QueryValueEx(subkey, "DriverDesc")[0]
                        net_cfg_id = winreg.QueryValueEx(subkey, "NetCfgInstanceId")[0]
                        # 尝试读取已设置的 NetworkAddress，若不存在则返回空字符串
                        try:
                            current_mac = winreg.QueryValueEx(subkey, "NetworkAddress")[0]
                        except FileNotFoundError:
                            current_mac = ""
                        adapters.append({
                            "index": subkey_name,
                            "name": driver_desc,
                            "guid": net_cfg_id,
                            "current_mac": current_mac.strip() if current_mac else "硬件原始MAC"
                        })
                    index += 1
                except OSError:
                    break
    except Exception as e:
        print(f"读取注册表失败: {e}")
    return adapters

def random_mac():
    """生成随机单播、本地管理的MAC地址"""
    mac = [random.randint(0x00, 0xff) for _ in range(6)]
    mac[0] = (mac[0] & 0xFC) | 0x02  # 本地管理位 + 单播位
    return f"{mac[0]:02X}{mac[1]:02X}{mac[2]:02X}{mac[3]:02X}{mac[4]:02X}{mac[5]:02X}"

def set_mac_registry(subkey_index, mac):
    """写入或更新 NetworkAddress 值"""
    key_path = f"SYSTEM\\CurrentControlSet\\Control\\Class\\{{4D36E972-E325-11CE-BFC1-08002BE10318}}\\{subkey_index}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "NetworkAddress", 0, winreg.REG_SZ, mac)
        return True, ""
    except PermissionError:
        return False, "权限不足，请以管理员身份运行！"
    except Exception as e:
        return False, str(e)

def remove_network_address(subkey_index):
    """删除 NetworkAddress 值，恢复硬件原始MAC"""
    key_path = f"SYSTEM\\CurrentControlSet\\Control\\Class\\{{4D36E972-E325-11CE-BFC1-08002BE10318}}\\{subkey_index}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, "NetworkAddress")
        return True, ""
    except FileNotFoundError:
        return True, "没有需要删除的值"  # 本来就没有，也算成功
    except PermissionError:
        return False, "权限不足，请以管理员身份运行！"
    except Exception as e:
        return False, str(e)

def restart_adapter(net_cfg_instance_id):
    """通过 netsh 禁用并启用网卡"""
    try:
        subprocess.run(f'netsh interface set interface "{net_cfg_instance_id}" disable',
                       shell=True, capture_output=True, check=True)
        time.sleep(2)
        subprocess.run(f'netsh interface set interface "{net_cfg_instance_id}" enable',
                       shell=True, capture_output=True, check=True)
        return True, ""
    except subprocess.CalledProcessError as e:
        return False, f"重启网卡失败: {e.stderr.decode()}"
    except Exception as e:
        return False, str(e)

def apply_mac_change(subkey_index, guid, mac):
    """组合操作：写注册表 + 重启网卡"""
    success, msg = set_mac_registry(subkey_index, mac)
    if not success:
        return False, msg
    success, msg = restart_adapter(guid)
    if not success:
        return False, msg
    return True, "MAC地址修改成功并已生效！"

def restore_hardware_mac(subkey_index, guid):
    """删除注册表值并重启，恢复硬件MAC"""
    success, msg = remove_network_address(subkey_index)
    if not success:
        return False, msg
    success, msg = restart_adapter(guid)
    if not success:
        return False, msg
    return True, "已恢复硬件原始MAC地址！"

# ========== GUI 界面 ==========
class MacChangerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("MAC地址修改工具 - 仅供学习")
        self.root.geometry("550x400")
        self.root.resizable(False, False)

        # 管理员权限检查
        if not ctypes.windll.shell32.IsUserAnAdmin():
            messagebox.showwarning("权限不足", "请以管理员身份运行本程序，否则无法修改MAC地址。\n程序将以只读模式启动。")
            self.is_admin = False
        else:
            self.is_admin = True

        self.adapters = []
        self.selected_adapter = None

        self.create_widgets()
        self.refresh_adapters()

    def create_widgets(self):
        # 网卡选择区域
        ttk.Label(self.root, text="选择网卡：").grid(row=0, column=0, padx=10, pady=10, sticky="w")
        self.adapter_combo = ttk.Combobox(self.root, state="readonly", width=50)
        self.adapter_combo.grid(row=0, column=1, padx=10, pady=10, columnspan=2)
        self.adapter_combo.bind("<<ComboboxSelected>>", self.on_adapter_selected)

        # 当前MAC显示
        ttk.Label(self.root, text="当前MAC：").grid(row=1, column=0, padx=10, pady=5, sticky="w")
        self.current_mac_var = tk.StringVar(value="")
        ttk.Label(self.root, textvariable=self.current_mac_var, foreground="gray").grid(
            row=1, column=1, padx=10, pady=5, sticky="w")

        # 新MAC输入区域
        ttk.Label(self.root, text="新MAC地址：").grid(row=2, column=0, padx=10, pady=10, sticky="w")
        self.new_mac_var = tk.StringVar()
        self.mac_entry = ttk.Entry(self.root, textvariable=self.new_mac_var, width=25)
        self.mac_entry.grid(row=2, column=1, padx=10, pady=10, sticky="w")

        # 随机生成按钮
        self.random_btn = ttk.Button(self.root, text="随机生成", command=self.generate_random)
        self.random_btn.grid(row=2, column=2, padx=5, pady=10)

        # 操作按钮
        self.apply_btn = ttk.Button(self.root, text="修改MAC", command=self.start_apply_change)
        self.apply_btn.grid(row=3, column=1, padx=10, pady=10, sticky="w")

        self.restore_btn = ttk.Button(self.root, text="恢复原始MAC", command=self.start_restore_mac)
        self.restore_btn.grid(row=3, column=2, padx=10, pady=10)

        # 刷新按钮
        self.refresh_btn = ttk.Button(self.root, text="刷新列表", command=self.refresh_adapters)
        self.refresh_btn.grid(row=3, column=0, padx=10, pady=10)

        # 状态提示
        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(self.root, textvariable=self.status_var, relief="sunken", anchor="w").grid(
            row=4, column=0, columnspan=3, padx=10, pady=10, sticky="ew", ipady=2)

        # 如果非管理员，禁用修改相关按钮
        if not self.is_admin:
            self.random_btn.config(state="disabled")
            self.apply_btn.config(state="disabled")
            self.restore_btn.config(state="disabled")
            self.mac_entry.config(state="disabled")
            self.status_var.set("无管理员权限，仅可浏览")

    def refresh_adapters(self):
        """刷新网卡列表"""
        self.status_var.set("正在获取网卡列表...")
        self.root.update()
        self.adapters = get_network_adapters()
        if not self.adapters:
            self.adapter_combo['values'] = []
            self.status_var.set("未找到可修改的网卡")
            return
        adapter_names = [f"{adp['name']} ({adp['guid'][:8]}...)" for adp in self.adapters]
        self.adapter_combo['values'] = adapter_names
        if adapter_names:
            self.adapter_combo.current(0)
            self.on_adapter_selected()
        self.status_var.set("列表已刷新")

    def on_adapter_selected(self, event=None):
        """网卡选择变化时更新当前MAC显示"""
        idx = self.adapter_combo.current()
        if idx < 0 or idx >= len(self.adapters):
            return
        self.selected_adapter = self.adapters[idx]
        self.current_mac_var.set(f"当前MAC: {self.selected_adapter['current_mac']}")

    def generate_random(self):
        """生成随机MAC并填入输入框"""
        self.new_mac_var.set(random_mac())

    def validate_mac(self, mac_str):
        """简单验证MAC格式（12位十六进制，可选分隔符）"""
        mac_str = mac_str.strip().upper().replace(":", "").replace("-", "").replace(" ", "")
        if len(mac_str) != 12 or not all(c in "0123456789ABCDEF" for c in mac_str):
            return False, "MAC地址必须为12位十六进制字符（可带分隔符）"
        return True, mac_str

    def set_ui_state(self, busy):
        """在操作期间禁用/启用控件"""
        state = "disabled" if busy else "normal"
        self.adapter_combo.config(state=state)
        self.random_btn.config(state=state)
        self.apply_btn.config(state=state)
        self.restore_btn.config(state=state)
        self.refresh_btn.config(state=state)
        self.mac_entry.config(state=state)

    def start_apply_change(self):
        """启动修改MAC线程，避免界面卡死"""
        if not self.selected_adapter:
            messagebox.showwarning("提示", "请先选择一个网卡")
            return
        mac_input = self.new_mac_var.get().strip()
        valid, processed_mac = self.validate_mac(mac_input)
        if not valid:
            messagebox.showerror("格式错误", processed_mac)
            return
        # 确认操作
        if not messagebox.askyesno("确认", f"即将把网卡 {self.selected_adapter['name']} 的MAC修改为:\n{processed_mac}\n\n确定继续吗？"):
            return
        self.set_ui_state(True)
        self.status_var.set("正在修改MAC，请稍候...")
        threading.Thread(target=self._apply_thread, args=(processed_mac,), daemon=True).start()

    def _apply_thread(self, new_mac):
        """在子线程执行修改操作"""
        success, msg = apply_mac_change(
            self.selected_adapter["index"],
            self.selected_adapter["guid"],
            new_mac
        )
        self.root.after(0, self._on_operation_finished, success, msg, "apply")

    def start_restore_mac(self):
        """启动恢复原始MAC线程"""
        if not self.selected_adapter:
            messagebox.showwarning("提示", "请先选择一个网卡")
            return
        if not messagebox.askyesno("确认", f"即将恢复网卡 {self.selected_adapter['name']} 的原始硬件MAC地址。\n确定继续吗？"):
            return
        self.set_ui_state(True)
        self.status_var.set("正在恢复原始MAC，请稍候...")
        threading.Thread(target=self._restore_thread, daemon=True).start()

    def _restore_thread(self):
        """在子线程执行恢复操作"""
        success, msg = restore_hardware_mac(
            self.selected_adapter["index"],
            self.selected_adapter["guid"]
        )
        self.root.after(0, self._on_operation_finished, success, msg, "restore")

    def _on_operation_finished(self, success, msg, op_type):
        """操作完成后更新UI"""
        self.set_ui_state(False)
        if success:
            self.status_var.set(msg)
            # 刷新当前MAC显示和列表
            self.refresh_adapters()
        else:
            messagebox.showerror("操作失败", msg)
            self.status_var.set("操作失败: " + msg)

# ========== 主入口 ==========
if __name__ == "__main__":
    root = tk.Tk()
    app = MacChangerApp(root)
    root.mainloop()
