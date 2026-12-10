<script setup lang="ts">
import { computed } from 'vue'
import { fault, operator, send, useSim } from '../composables/useSim'

const { snapshot, scenarios } = useSim()
const s = computed(() => snapshot.value)
const running = computed(() => s.value?.scenario.running)
const activeAlarms = computed(() => s.value?.alarms.filter(a => a.active) ?? [])

const toggles = computed(() => s.value ? [
  { name: 'pump_failure', label: '真空泵浦故障', hint: 'SETUP 逾時 → ALID 1002', on: s.value.faults.pumpFailure },
  { name: 'emo', label: 'EMO 緊急停止', hint: '全致動器斷電 → ALID 1003', on: s.value.faults.emo },
  { name: 'hsms_disconnect', label: 'HSMS 斷線', hint: 'NOT COMMUNICATING → 週期 S1F13', on: s.value.faults.hsmsDisconnect },
  { name: 'host_mute', label: 'Host 無回應', hint: 'T3 逾時 → S9F9', on: s.value.faults.hostMute },
] : [])
</script>

<template>
  <div class="panel">
    <div class="panel-title">Quick Scenarios · 一鍵演示</div>
    <div class="p-3 flex flex-col gap-1.5">
      <button v-for="(sc, i) in scenarios" :key="sc.id" :disabled="!!running && running !== sc.id"
              class="group text-left rounded-lg border px-2.5 py-2 transition"
              :class="running === sc.id ? 'border-accent bg-accent/10' : 'border-edge bg-[#0a1120]/60 hover:border-accent/60'"
              @click="send({ type: 'scenario.start', name: sc.id })">
        <div class="flex items-center gap-2">
          <span class="mono text-[10px] text-accent">0{{ i + 1 }}</span>
          <span class="text-[12px] font-semibold">{{ sc.title }}</span>
          <span v-if="running === sc.id" class="ml-auto lamp lamp-on-c" />
        </div>
        <div class="text-[10.5px] text-mute mt-0.5 leading-snug">{{ sc.desc }}</div>
      </button>
      <div v-if="running" class="rounded-md bg-accent/5 border border-accent/30 px-2.5 py-1.5 text-[11px] flex items-start gap-2">
        <span class="text-accent mono shrink-0">STEP</span>
        <span class="text-cyan-100/90 flex-1">{{ s?.scenario.step }}</span>
        <button class="btn !py-0.5 !px-1.5 !text-[10px]" @click="send({ type: 'scenario.cancel' })">中止</button>
      </div>
    </div>
  </div>

  <div class="panel">
    <div class="panel-title">Fault Injection · 故障注入</div>
    <div class="p-3 flex flex-col gap-2" v-if="s">
      <button class="btn btn-danger w-full !justify-start !py-2" @click="fault('over_temp', true)">
        <span class="text-base leading-none">🔥</span>
        <span class="flex flex-col items-start gap-0.5"><span>模擬腔體過溫 (Over-Temp)</span>
          <span class="text-[10px] font-normal text-red-300/60">加熱器 SSR 失控 → 突破 MaxTempAlarmLimit → S5F1 ALID 1001</span></span>
      </button>
      <div class="grid grid-cols-2 gap-1.5">
        <button v-for="t in toggles" :key="t.name" class="btn !flex-col !items-start !gap-0.5 !py-1.5"
                :class="t.on ? 'btn-on' : 'btn-danger'" @click="fault(t.name, !t.on)">
          <span class="flex items-center gap-1.5"><span class="lamp" :class="t.on && 'lamp-on-r'" />{{ t.label }}</span>
          <span class="text-[9.5px] font-normal opacity-60">{{ t.hint }}</span>
        </button>
      </div>
      <div class="rounded-lg border p-2.5 flex flex-col gap-1.5"
           :class="activeAlarms.length ? 'border-red-500/40 bg-red-500/5' : 'border-edge bg-[#0a1120]/60'">
        <div class="flex items-center justify-between">
          <span class="lbl">Alarm Recovery</span>
          <button class="btn btn-ok !py-1" @click="operator('alarm_reset')">⟲ Alarm Reset</button>
        </div>
        <div v-if="!activeAlarms.length" class="text-[11px] text-mute">無 Active Alarm</div>
        <div v-for="a in activeAlarms" :key="a.alid" class="text-[11px] leading-snug">
          <div class="text-alarm font-semibold"><span class="mono">ALID {{ a.alid }}</span> {{ a.altx }}</div>
          <div :class="a.blocker ? 'text-warn' : 'text-eh'">
            {{ a.blocker ? '⛔ 復歸攔截：' + a.blocker : '✓ 條件已排除，可 Reset' }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
