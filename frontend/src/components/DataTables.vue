<script setup lang="ts">
import { computed, ref } from 'vue'
import { operator, useSim } from '../composables/useSim'

const { snapshot } = useSim()
const s = computed(() => snapshot.value)
const tab = ref<'sv' | 'ec' | 'ev' | 'al'>('sv')
const edits = ref<Record<number, string>>({})

const varName = computed(() => {
  const m = new Map<number, string>()
  s.value?.svids.forEach(v => m.set(v.id, v.name))
  s.value?.ecids.forEach(v => m.set(v.id, v.name))
  return m
})

function fmtVal(v: unknown) {
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v < 10 ? v.toPrecision(4) : v.toFixed(2)
  if (v === '') return '""'
  return String(v)
}

async function applyEc(id: number) {
  const raw = edits.value[id]
  if (raw === undefined || raw === '') return
  const r = await operator('set_ec', { ecid: id, value: Number(raw) })
  if (r.ok) delete edits.value[id]
}

const tabs = [
  { id: 'sv', label: 'SVID' }, { id: 'ec', label: 'ECID' }, { id: 'ev', label: 'CEID / RPTID' }, { id: 'al', label: 'ALID' },
] as const
</script>

<template>
  <div class="panel flex flex-col min-h-0">
    <div class="flex items-center border-b border-edge px-2">
      <button v-for="t in tabs" :key="t.id" class="px-3 py-2 text-[11px] font-bold tracking-wider border-b-2 -mb-px transition"
              :class="tab === t.id ? 'border-accent text-accent' : 'border-transparent text-mute hover:text-dim'"
              @click="tab = t.id">{{ t.label }}</button>
      <span class="ml-auto text-[10px] text-mute pr-2">GEM Data Dictionary</span>
    </div>
    <div class="scroll flex-1 min-h-0" v-if="s">
      <table v-if="tab === 'sv'" class="grid-table">
        <thead><tr><th>SVID</th><th>Name</th><th>Value</th><th>Fmt</th><th>Description</th></tr></thead>
        <tbody>
          <tr v-for="v in s.svids" :key="v.id">
            <td class="mono text-accent">{{ v.id }}</td>
            <td class="font-semibold">{{ v.name }}</td>
            <td class="mono text-emerald-300 whitespace-nowrap">{{ fmtVal(v.value) }} <span class="text-mute">{{ v.units }}</span></td>
            <td class="mono text-mute">{{ v.fmt }}</td>
            <td class="text-dim text-[11px]">{{ v.desc }}</td>
          </tr>
        </tbody>
      </table>

      <table v-else-if="tab === 'ec'" class="grid-table">
        <thead><tr><th>ECID</th><th>Name</th><th>Value</th><th>Range</th><th>Set (Operator)</th></tr></thead>
        <tbody>
          <tr v-for="v in s.ecids" :key="v.id" :title="v.desc">
            <td class="mono text-accent">{{ v.id }}</td>
            <td><div class="font-semibold">{{ v.name }}</div><div class="text-[10px] text-mute">{{ v.desc }}</div></td>
            <td class="mono text-emerald-300 whitespace-nowrap">{{ fmtVal(v.value) }} <span class="text-mute">{{ v.units }}</span></td>
            <td class="mono text-mute whitespace-nowrap">{{ v.min }}–{{ v.max }}</td>
            <td>
              <div class="flex gap-1">
                <input class="field !w-20 !py-1" :placeholder="String(v.value)" v-model="edits[v.id]" @keyup.enter="applyEc(v.id)" />
                <button class="btn !py-1" @click="applyEc(v.id)">Set</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <div v-else-if="tab === 'ev'" class="grid grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <table class="grid-table">
          <thead><tr><th>CEID</th><th>Name</th><th>En</th><th>RPTID</th></tr></thead>
          <tbody>
            <tr v-for="c in s.ceids" :key="c.id" :title="c.desc">
              <td class="mono text-accent">{{ c.id }}</td>
              <td class="font-semibold">{{ c.name }}</td>
              <td><span class="lamp" :class="c.enabled && 'lamp-on-g'" /></td>
              <td class="mono text-ctrl">{{ c.rptids.length ? c.rptids.join(', ') : '—' }}</td>
            </tr>
          </tbody>
        </table>
        <div class="border-l border-edge">
          <table class="grid-table">
            <thead><tr><th>RPTID</th><th>VID 清單 (S2F33)</th></tr></thead>
            <tbody>
              <tr v-for="r in s.reports" :key="r.rptid">
                <td class="mono text-ctrl align-top">{{ r.rptid }}</td>
                <td class="text-[11px]"><div v-for="v in r.vids" :key="v" class="mono"><span class="text-accent">{{ v }}</span> <span class="text-dim">{{ varName.get(v) }}</span></div></td>
              </tr>
              <tr v-if="!s.reports.length"><td colspan="2" class="text-mute text-[11px] py-3">尚未定義任何報告 — 由 Host 端 S2F33 動態定義</td></tr>
            </tbody>
          </table>
        </div>
      </div>

      <table v-else class="grid-table">
        <thead><tr><th>ALID</th><th>ALTX</th><th>Cat</th><th>En</th><th>State</th><th>復歸條件</th></tr></thead>
        <tbody>
          <tr v-for="a in s.alarms" :key="a.alid" :class="a.active && 'bg-red-500/10'">
            <td class="mono text-accent">{{ a.alid }}</td>
            <td class="font-semibold">{{ a.altx }}</td>
            <td class="mono text-mute">{{ a.category }}</td>
            <td><span class="lamp" :class="a.enabled && 'lamp-on-g'" /></td>
            <td><span v-if="a.active" class="text-alarm font-bold text-[11px]">● SET</span><span v-else class="text-mute text-[11px]">clear</span></td>
            <td class="text-[11px]" :class="a.blocker ? 'text-warn' : 'text-dim'">{{ a.blocker ?? a.clearHint }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
