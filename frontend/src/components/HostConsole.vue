<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { hostSend, send, useSim } from '../composables/useSim'

const { snapshot, dictionary } = useSim()
const s = computed(() => snapshot.value)

// ---- S2F41
const ppid = ref('ETCH_OXIDE_01')
const rcmds = [
  { cmd: 'START', cls: 'btn-ok' }, { cmd: 'PAUSE', cls: '' }, { cmd: 'RESUME', cls: '' },
  { cmd: 'STOP', cls: '' }, { cmd: 'ABORT', cls: 'btn-danger' },
]
const rcmd = (cmd: string, params: Record<string, string> = {}) => hostSend('S2F41', { rcmd: cmd, params })

// ---- S2F15
const ecid = ref(2002)
const ecv = ref('320')

// ---- 動態報告
const rptid = ref(1)
const selVids = ref<number[]>([1001, 1004, 1005])
const linkCeid = ref(3003)
const linkRpts = ref('1')
const ceSel = ref<number | 'ALL'>('ALL')
const toggleVid = (id: number) => {
  selVids.value = selVids.value.includes(id) ? selVids.value.filter(v => v !== id) : [...selVids.value, id]
}
const defineReport = () => hostSend('S2F33', { dataid: Date.now() % 100000, reports: [{ rptid: rptid.value, vids: selVids.value }] })
const linkReport = (unlink = false) =>
  hostSend('S2F35', { dataid: Date.now() % 100000, links: [{ ceid: linkCeid.value, rptids: unlink ? [] : linkRpts.value }] })
const enableEvent = (ceed: boolean) => hostSend('S2F37', { ceed, ceids: ceSel.value === 'ALL' ? [] : [ceSel.value] })

// ---- 自訂 SML
const presets: Record<string, string> = {
  'S1F3 指定 SVID': 'S1F3 W\n<L [3]\n  <U4 1004>\n  <U4 1005>\n  <U4 1006>\n>.',
  'S2F41 PP-SELECT': 'S2F41 W\n<L [2]\n  <A "PP-SELECT">\n  <L [1]\n    <L [2]\n      <A "PPID">\n      <A "CVD_SIN_02">\n    >\n  >\n>.',
  'S2F15 改 Target 超限 (EAC=3)': 'S2F15 W\n<L [1]\n  <L [2]\n    <U4 2002>\n    <F4 445.0>\n  >\n>.',
  'S2F41 參數格式錯 (CPACK=3)': 'S2F41 W\n<L [2]\n  <A "PP-SELECT">\n  <L [1] <L [2] <A "PPID"> <U4 7>>>\n>.',
  'S1F99 未知 Function (S9F5)': 'S1F99 W.',
  'S7F1 未知 Stream (S9F3)': 'S7F1 W <L [0]>.',
  'S2F33 格式錯誤 (S9F7)': 'S2F33 W <A "not a list">.',
}
const presetKey = ref(Object.keys(presets)[0])
const sml = ref(presets[presetKey.value])
watch(presetKey, k => { sml.value = presets[k] })
const sendSml = () => send({ type: 'host.sml', text: sml.value })

const allowed = computed(() => s.value?.comm.state === 'COMMUNICATING')
</script>

<template>
  <div class="panel">
    <div class="panel-title justify-between">
      <span>Virtual Host (EAP/MES) Console</span>
      <span class="normal-case tracking-normal text-[10px] font-normal" :class="allowed ? 'text-eh' : 'text-warn'">
        {{ allowed ? '● COMMUNICATING' : '○ NOT COMMUNICATING' }}
      </span>
    </div>
    <div class="p-3 flex flex-col gap-3 text-[12px]" v-if="s">
      <!-- Stream 1 -->
      <section>
        <div class="lbl mb-1.5">S1 · 連線 / 狀態</div>
        <div class="grid grid-cols-3 gap-1.5">
          <button class="btn btn-sf" title="Are You There" @click="hostSend('S1F1')">S1F1</button>
          <button class="btn btn-sf" title="Establish Communications" @click="hostSend('S1F13')">S1F13</button>
          <button class="btn btn-sf" title="Selected Equipment Status (全部 SV)" @click="hostSend('S1F3')">S1F3</button>
          <button class="btn btn-sf" title="Request OFF-LINE" @click="hostSend('S1F15')">S1F15 OFF</button>
          <button class="btn btn-sf" title="Request ON-LINE" @click="hostSend('S1F17')">S1F17 ON</button>
          <button class="btn btn-sf" title="SV Namelist" @click="hostSend('S1F11')">S1F11</button>
        </div>
      </section>

      <!-- S2F41 -->
      <section>
        <div class="lbl mb-1.5">S2F41 · Remote Command</div>
        <div class="flex gap-1.5 mb-1.5">
          <select class="field" v-model="ppid">
            <option v-for="r in s.recipes" :key="r.ppid" :value="r.ppid">{{ r.ppid }} — {{ r.desc }}</option>
            <option value="NOT_EXIST">NOT_EXIST (測試 HCACK=3)</option>
          </select>
          <button class="btn btn-sf shrink-0" @click="rcmd('PP-SELECT', { PPID: ppid })">PP-SELECT</button>
        </div>
        <div class="grid grid-cols-5 gap-1.5">
          <button v-for="r in rcmds" :key="r.cmd" class="btn !px-1 !text-[11px]" :class="r.cls" @click="rcmd(r.cmd)">{{ r.cmd }}</button>
        </div>
      </section>

      <!-- EC -->
      <section>
        <div class="lbl mb-1.5">S2 · Equipment Constant</div>
        <div class="flex gap-1.5">
          <button class="btn btn-sf" @click="hostSend('S2F13')">S2F13</button>
          <button class="btn btn-sf" @click="hostSend('S2F29')">S2F29</button>
          <select class="field !w-auto min-w-0 flex-1" v-model.number="ecid">
            <option v-for="e in dictionary?.ecids" :key="e.id" :value="e.id">{{ e.id }} {{ e.name }}</option>
          </select>
          <input class="field !w-16" v-model="ecv" />
          <button class="btn btn-sf" @click="hostSend('S2F15', { ecid, value: Number(ecv) })">S2F15</button>
        </div>
      </section>

      <!-- Dynamic Event Report -->
      <section class="rounded-lg border border-edge bg-[#0a1120]/60 p-2.5 flex flex-col gap-2">
        <div class="lbl">動態事件報告 · S2F33 / S2F35 / S2F37</div>
        <div class="flex items-center gap-1.5">
          <span class="text-[11px] text-dim shrink-0">RPTID</span>
          <input class="field !w-14" type="number" v-model.number="rptid" />
          <button class="btn btn-sf ml-auto" @click="defineReport">S2F33 Define</button>
          <button class="btn btn-sf" title="L,0 刪除全部報告" @click="hostSend('S2F33', { dataid: 0, reports: [] })">Del All</button>
        </div>
        <div class="flex flex-wrap gap-1">
          <button v-for="v in dictionary?.svids" :key="v.id"
                  class="px-1.5 py-0.5 rounded border text-[10px] mono transition"
                  :class="selVids.includes(v.id) ? 'border-accent bg-accent/15 text-cyan-200' : 'border-edge2 text-mute hover:text-dim'"
                  @click="toggleVid(v.id)">{{ v.id }} {{ v.name }}</button>
        </div>
        <div class="flex items-center gap-1.5">
          <select class="field !w-auto flex-1 min-w-0" v-model.number="linkCeid">
            <option v-for="c in dictionary?.ceids" :key="c.id" :value="c.id">{{ c.id }} {{ c.name }}</option>
          </select>
          <input class="field !w-14" v-model="linkRpts" placeholder="RPTIDs" title="以逗號分隔的 RPTID" />
          <button class="btn btn-sf" @click="linkReport()">S2F35</button>
          <button class="btn btn-sf" title="RPTID 清單為空 = 解除連結" @click="linkReport(true)">Unlink</button>
        </div>
        <div class="flex items-center gap-1.5">
          <select class="field !w-auto flex-1 min-w-0" v-model="ceSel">
            <option value="ALL">全部 CEID (L,0)</option>
            <option v-for="c in dictionary?.ceids" :key="c.id" :value="c.id">{{ c.id }} {{ c.name }}</option>
          </select>
          <button class="btn btn-sf" @click="enableEvent(true)">S2F37 Enable</button>
          <button class="btn btn-sf" @click="enableEvent(false)">Disable</button>
        </div>
      </section>

      <!-- S5 -->
      <section>
        <div class="lbl mb-1.5">S5 · Alarm</div>
        <div class="grid grid-cols-3 gap-1.5">
          <button class="btn btn-sf" @click="hostSend('S5F5')">S5F5 List</button>
          <button class="btn btn-sf" @click="hostSend('S5F3', { enable: true })">S5F3 En</button>
          <button class="btn btn-sf" @click="hostSend('S5F3', { enable: false })">S5F3 Dis</button>
        </div>
      </section>

      <!-- SML -->
      <section>
        <div class="flex items-center gap-1.5 mb-1.5">
          <span class="lbl shrink-0">Custom SML</span>
          <select class="field !py-1 !text-[11px]" v-model="presetKey">
            <option v-for="(_, k) in presets" :key="k" :value="k">{{ k }}</option>
          </select>
        </div>
        <textarea class="field h-28 resize-y leading-snug !text-[11px]" spellcheck="false" v-model="sml" />
        <button class="btn btn-sf w-full mt-1.5" @click="sendSml">▶ Send SML</button>
      </section>
    </div>
  </div>
</template>
