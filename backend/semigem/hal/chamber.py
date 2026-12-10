"""
硬體抽象層 (HAL)：製程腔體物理模擬
==================================
GEM 層只透過這個介面讀取感測值、下達致動命令 (heater_on / pump_on / setpoint)，
完全不知道底下是模擬器或真實 PLC / IO 卡，未來可替換為 Modbus / EtherCAT 驅動。

物理模型（一階系統近似）：
    溫度：加熱器開啟時以 τ=1.5s 趨近設定值；關閉時以 τ=90s 自然冷卻到室溫
    壓力：泵浦運轉時以 τ=0.8s 指數趨近製程壓力；停止時以 τ=1.2s 破真空回 760 Torr
故障注入：
    heater_runaway  加熱器 SSR 短路失控，溫度以 40°C/s 飆升（被 Interlock 切斷電源後才停止）
    pump_failure    真空泵浦故障，腔體緩慢漏氣
    emo             緊急停止，所有致動器斷電
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass
class ChamberHAL:
    AMBIENT = 25.0
    ATM = 760.0

    temp: float = 25.0
    pressure: float = 760.0
    # 致動命令（由 GEM 層設定）
    heater_on: bool = False
    pump_on: bool = False
    heater_setpoint: float = 350.0
    pressure_setpoint: float = 0.5
    # 安全迴路：Interlock 開路時，無論命令為何，加熱器主電源都被切斷
    heater_interlock: bool = False
    # 故障注入
    heater_runaway: bool = False
    pump_failure: bool = False
    emo: bool = False
    # 對外提供的量測值（含雜訊）
    temp_reading: float = 25.0
    pressure_reading: float = 760.0

    @property
    def heater_powered(self) -> bool:
        return not (self.heater_interlock or self.emo)

    @property
    def pump_running(self) -> bool:
        return self.pump_on and not self.emo

    def step(self, dt: float) -> None:
        # ---- 溫度 ----
        if self.heater_runaway and self.heater_powered:
            self.temp += 40.0 * dt
        elif self.heater_on and self.heater_powered:
            self.temp += (self.heater_setpoint - self.temp) * (1 - math.exp(-dt / 1.5))
        else:
            self.temp += (self.AMBIENT - self.temp) * (1 - math.exp(-dt / 90.0))
        self.temp = min(self.temp, 700.0)

        # ---- 壓力 ----
        if self.pump_running and not self.pump_failure:
            target = self.pressure_setpoint
            self.pressure = target + (self.pressure - target) * math.exp(-dt / 0.8)
        elif self.pump_running and self.pump_failure:
            self.pressure += (self.ATM - self.pressure) * (1 - math.exp(-dt / 25.0))
        else:
            self.pressure += (self.ATM - self.pressure) * (1 - math.exp(-dt / 1.2))

        self.temp_reading = self.temp + random.gauss(0, 0.15)
        self.pressure_reading = max(1e-4, self.pressure * (1 + random.gauss(0, 0.004)))

    def at_setpoint(self) -> tuple[bool, bool]:
        temp_ok = abs(self.temp - self.heater_setpoint) <= 3.0
        pressure_ok = self.pressure <= self.pressure_setpoint * 1.2
        return temp_ok, pressure_ok

    def snapshot(self) -> dict:
        return {
            "temp": round(self.temp_reading, 2), "pressure": float(f"{self.pressure_reading:.4g}"),
            "heaterOn": self.heater_on and self.heater_powered, "pumpOn": self.pump_running,
            "heaterSetpoint": self.heater_setpoint, "pressureSetpoint": self.pressure_setpoint,
            "heaterInterlock": self.heater_interlock,
        }
