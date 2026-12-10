<script setup lang="ts">
import { computed } from 'vue'
import { operator, useSim } from '../composables/useSim'

const { snapshot } = useSim()
const s = computed(() => snapshot.value)
const commEnabled = computed(() => s.value && s.value.comm.state !== 'DISABLED')
const online = computed(() => s.value && s.value.control.state !== 'EQUIPMENT_OFFLINE')
</script>

<template>
  <div class="panel @container">
    <div class="panel-title justify-between">
      <span>Equipment Operator Panel</span>
      <span class="normal-case tracking-normal text-[10px] text-mute font-normal">設備端操作（非 Host）</span>
    </div>
    <div class="grid grid-cols-2 @lg:grid-cols-4 gap-2 p-3" v-if="s">
      <div class="flex flex-col gap-1.5">
        <span class="lbl">Communication</span>
        <button class="btn" :class="commEnabled ? 'btn-ok' : ''" @click="operator(commEnabled ? 'comm_disable' : 'comm_enable')">
          <span class="lamp" :class="commEnabled && 'lamp-on-g'" />{{ commEnabled ? 'ENABLED' : 'DISABLED' }}
        </button>
      </div>
      <div class="flex flex-col gap-1.5">
        <span class="lbl">ON / OFF-LINE</span>
        <button class="btn" :class="online ? 'btn-ok' : ''" @click="operator(online ? 'offline' : 'online')">
          <span class="lamp" :class="online && 'lamp-on-g'" />{{ online ? 'ON-LINE SW' : 'OFF-LINE SW' }}
        </button>
      </div>
      <div class="flex flex-col gap-1.5">
        <span class="lbl">Local / Remote</span>
        <div class="flex rounded-md border border-edge2 overflow-hidden text-[11px] font-bold">
          <button class="flex-1 py-[7px] transition" :class="!s.control.remoteSwitch ? 'bg-sky-500/25 text-sky-200' : 'text-mute hover:text-ink'"
                  @click="operator('remote', false)">LOCAL</button>
          <button class="flex-1 py-[7px] transition" :class="s.control.remoteSwitch ? 'bg-emerald-500/25 text-emerald-200' : 'text-mute hover:text-ink'"
                  @click="operator('remote', true)">REMOTE</button>
        </div>
      </div>
      <div class="flex flex-col gap-1.5">
        <span class="lbl">Alarm</span>
        <button class="btn btn-danger" @click="operator('alarm_reset')">⟲ Alarm Reset</button>
      </div>
    </div>
    <div v-if="s && s.startInterlocks.length" class="mx-3 mb-3 rounded-md border border-amber-500/25 bg-amber-500/5 px-2.5 py-1.5 text-[11px]">
      <span class="text-warn font-semibold">START Interlock：</span>
      <span class="text-amber-200/80">{{ s.startInterlocks.join('；') }}</span>
    </div>
    <div v-else-if="s" class="mx-3 mb-3 rounded-md border border-emerald-500/25 bg-emerald-500/5 px-2.5 py-1.5 text-[11px] text-emerald-300">
      ✓ START 條件全部滿足，可由 Host 發送 S2F41 START
    </div>
  </div>
</template>
