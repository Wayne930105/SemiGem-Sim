<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { clearPackets, useSim } from '../composables/useSim'
import type { Packet } from '../types'
import SmlTree from './SmlTree.vue'

const { packets, logs } = useSim()

const view = ref<'packets' | 'logs'>('packets')
const filter = ref<'all' | 'he' | 'eh' | 'alarm'>('all')
const showControl = ref(true)
const query = ref('')
const follow = ref(true)
const selectedId = ref<number | null>(null)
const detailTab = ref<'sml' | 'tree' | 'hex'>('tree')
const listEl = ref<HTMLDivElement>()
const logEl = ref<HTMLDivElement>()
const RENDER_LIMIT = 600

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  const out = packets.value.filter(p => {
    if (!showControl.value && p.kind === 'control') return false
    if (filter.value === 'he' && p.dir !== 'H->E') return false
    if (filter.value === 'eh' && p.dir !== 'E->H') return false
    if (filter.value === 'alarm' && !(p.category === 'alarm' || p.category === 'error')) return false
    if (q && !(`${p.sf} ${p.name} ${p.note ?? ''} ${p.sb}`.toLowerCase().includes(q) || p.sml.toLowerCase().includes(q))) return false
    return true
  })
  return out.slice(-RENDER_LIMIT)
})

const selected = computed(() => packets.value.find(p => p.id === selectedId.value) ?? null)
const partner = computed(() => {
  const p = selected.value
  if (!p) return null
  if (p.replyTo) return packets.value.find(x => x.id === p.replyTo) ?? null
  return packets.value.find(x => x.replyTo === p.id) ?? null
})

watch(() => packets.value.length, async () => {
  if (!follow.value) return
  await nextTick()
  listEl.value?.scrollTo({ top: listEl.value.scrollHeight })
})
watch(() => logs.value.length, async () => {
  await nextTick()
  logEl.value?.scrollTo({ top: logEl.value.scrollHeight })
})

function onScroll() {
  const el = listEl.value
  if (!el) return
  follow.value = el.scrollHeight - el.scrollTop - el.clientHeight < 40
}

const time = (ts: number) => {
  const d = new Date(ts)
  return d.toLocaleTimeString('en-GB', { hour12: false }) + '.' + String(d.getMilliseconds()).padStart(3, '0')
}

function rowClass(p: Packet) {
  if (p.category === 'alarm') return 'text-red-300 bg-red-500/[.07]'
  if (p.category === 'error') return 'text-red-300'
  if (p.kind === 'control') return 'text-violet-300/80'
  return p.dir === 'H->E' ? 'text-sky-300' : 'text-emerald-300'
}

function download(name: string, content: string) {
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}
const stamp = () => new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)

function exportSml() {
  const body = packets.value.filter(p => p.kind === 'data').map(p =>
    `// ${new Date(p.ts).toISOString()}  ${p.dir}  SB=${p.sb}${p.rtt != null ? `  RTT=${p.rtt}ms` : ''}${p.note ? `  ${p.note}` : ''}\n${p.sml}\n`,
  ).join('\n')
  download(`semigem-${stamp()}.sml`, body)
}
function exportLog() {
  const lines = packets.value.map(p =>
    [new Date(p.ts).toISOString(), p.dir, p.kind.toUpperCase(), p.sf + (p.wbit ? ' W' : ''), p.sb, p.name, p.note ?? '', p.headerHex].join('\t'))
  const sys = logs.value.map(l => [new Date(l.ts).toISOString(), l.level.toUpperCase(), l.source, l.message].join('\t'))
  download(`semigem-${stamp()}.log`, `# HSMS / SECS-II Packet Trace\n${lines.join('\n')}\n\n# System / Interlock Log\n${sys.join('\n')}\n`)
}

const logColor: Record<string, string> = {
  info: 'text-dim', state: 'text-cyan-300/80', warn: 'text-warn', error: 'text-alarm', alarm: 'text-alarm font-semibold',
  interlock: 'text-amber-300', event: 'text-emerald-300', scenario: 'text-violet-300',
}
const logIcon: Record<string, string> = {
  info: '·', state: '⇄', warn: '!', error: '✖', alarm: '⚠', interlock: '⛔', event: '◆', scenario: '▶',
}
const stats = computed(() => {
  const p = packets.value
  return { total: p.length, he: p.filter(x => x.dir === 'H->E' && x.kind === 'data').length,
    eh: p.filter(x => x.dir === 'E->H' && x.kind === 'data').length,
    err: p.filter(x => x.category === 'error' || x.category === 'alarm').length }
})
</script>

<template>
  <div class="panel flex flex-col min-h-0 h-full">
    <div class="flex items-center border-b border-edge px-2 shrink-0">
      <button class="px-3 py-2 text-[11px] font-bold tracking-wider border-b-2 -mb-px"
              :class="view === 'packets' ? 'border-accent text-accent' : 'border-transparent text-mute'" @click="view = 'packets'">
        HSMS / SML ANALYZER
      </button>
      <button class="px-3 py-2 text-[11px] font-bold tracking-wider border-b-2 -mb-px"
              :class="view === 'logs' ? 'border-accent text-accent' : 'border-transparent text-mute'" @click="view = 'logs'">
        EVENT & INTERLOCK LOG
      </button>
      <div class="ml-auto flex gap-1">
        <button class="btn !py-1 !px-2 !text-[10px]" @click="exportSml">⤓ .sml</button>
        <button class="btn !py-1 !px-2 !text-[10px]" @click="exportLog">⤓ .log</button>
      </div>
    </div>

    <template v-if="view === 'packets'">
      <div class="flex items-center gap-1.5 px-2 py-1.5 border-b border-edge shrink-0 text-[11px]">
        <button v-for="f in ([['all', 'ALL'], ['he', 'H→E'], ['eh', 'E→H'], ['alarm', 'ALARM/ERR']] as const)" :key="f[0]"
                class="px-2 py-0.5 rounded border mono transition"
                :class="filter === f[0] ? 'border-accent text-accent bg-accent/10' : 'border-edge2 text-mute'"
                @click="filter = f[0]">{{ f[1] }}</button>
        <label class="flex items-center gap-1 text-mute ml-1 cursor-pointer select-none">
          <input type="checkbox" v-model="showControl" class="accent-violet-400" />HSMS Ctrl
        </label>
        <input v-model="query" class="field !py-0.5 !w-auto flex-1 min-w-0" placeholder="搜尋 SxFy / 名稱 / 內容…" />
        <button class="btn !py-0.5 !px-1.5 !text-[10px]" title="清除" @click="clearPackets(); selectedId = null">✕</button>
      </div>

      <div class="grid grid-cols-[86px_40px_74px_minmax(0,1fr)_86px] gap-x-2 px-2 py-1 text-[9.5px] font-bold tracking-wider text-mute border-b border-edge shrink-0">
        <span>TIME</span><span>DIR</span><span>SxFy</span><span>NAME / NOTE</span><span class="text-right">SYSTEM BYTES</span>
      </div>
      <div ref="listEl" class="scroll flex-1 min-h-0 mono text-[11.5px]" @scroll="onScroll">
        <div v-for="p in filtered" :key="p.id"
             class="grid grid-cols-[86px_40px_74px_minmax(0,1fr)_86px] gap-x-2 px-2 py-[3px] cursor-pointer border-b border-edge/30 hover:bg-white/[.03]"
             :class="[rowClass(p), selectedId === p.id && '!bg-cyan-400/10 outline outline-1 outline-cyan-400/40',
                      partner?.id === p.id && 'bg-cyan-400/[.04]']"
             @click="selectedId = selectedId === p.id ? null : p.id">
          <span class="text-mute">{{ time(p.ts) }}</span>
          <span class="font-bold">{{ p.dir === 'H->E' ? 'H→E' : 'E→H' }}</span>
          <span class="font-bold truncate">{{ p.sf }}<span v-if="p.wbit" class="text-warn ml-0.5">W</span></span>
          <span class="truncate font-sans text-[11px]">
            <span :class="p.category === 'normal' ? 'text-ink/80' : ''">{{ p.name }}</span>
            <span v-if="p.note" class="text-mute"> · {{ p.note }}</span>
          </span>
          <span class="text-right text-mute text-[10.5px]">{{ p.sb }}</span>
        </div>
        <div v-if="!filtered.length" class="text-center text-mute text-[11px] py-6 font-sans">沒有符合條件的封包</div>
      </div>

      <div v-if="!follow" class="shrink-0 text-center border-t border-edge">
        <button class="text-[10px] text-accent py-0.5" @click="follow = true; listEl?.scrollTo({ top: listEl.scrollHeight })">⇣ 自動捲動已暫停，點此跟隨最新封包</button>
      </div>

      <!-- 封包細節 -->
      <div v-if="selected" class="shrink-0 h-[46%] border-t-2 border-accent/40 flex flex-col min-h-0 bg-[#0a1120]">
        <div class="flex items-center gap-2 px-3 py-1.5 border-b border-edge">
          <span class="mono font-bold" :class="rowClass(selected)">{{ selected.sf }}{{ selected.wbit ? ' W' : '' }}</span>
          <span class="text-[12px] font-semibold truncate">{{ selected.name }}</span>
          <div class="ml-auto flex">
            <button v-for="t in (['tree', 'sml', 'hex'] as const)" :key="t" class="px-2 py-0.5 text-[10px] font-bold uppercase rounded"
                    :class="detailTab === t ? 'bg-accent/15 text-accent' : 'text-mute'" @click="detailTab = t">
              {{ t === 'tree' ? '欄位解析' : t === 'sml' ? 'SML' : 'HEX' }}</button>
            <button class="px-1.5 text-mute hover:text-ink" @click="selectedId = null">✕</button>
          </div>
        </div>
        <div class="grid grid-cols-4 gap-x-3 gap-y-0.5 px-3 py-1.5 text-[10.5px] border-b border-edge">
          <div><span class="lbl">DIR </span><span class="mono">{{ selected.dir }}</span></div>
          <div><span class="lbl">SB </span><span class="mono">{{ selected.sb || '—' }}</span></div>
          <div><span class="lbl">LEN </span><span class="mono">{{ selected.length }} B</span></div>
          <div><span class="lbl">RTT </span><span class="mono">{{ selected.rtt != null ? selected.rtt + ' ms' : '—' }}</span></div>
          <div class="col-span-4 text-dim" v-if="selected.note">📝 {{ selected.note }}</div>
          <div class="col-span-4" v-if="partner">
            <span class="lbl">TRANSACTION </span>
            <button class="mono text-accent hover:underline" @click="selectedId = partner.id">
              {{ selected.replyTo ? '← Primary' : '→ Reply' }} #{{ partner.id }} {{ partner.sf }}
            </button>
          </div>
        </div>
        <div class="scroll flex-1 min-h-0 px-3 py-2">
          <template v-if="detailTab === 'tree'">
            <SmlTree v-if="selected.tree" :node="selected.tree" />
            <div v-else class="text-mute text-[11px]">（Header-only 訊息，無 Message Text）</div>
          </template>
          <pre v-else-if="detailTab === 'sml'" class="mono text-[11.5px] text-cyan-100/90 whitespace-pre-wrap">{{ selected.sml }}</pre>
          <div v-else class="mono text-[11px] leading-relaxed">
            <div class="lbl mb-0.5">HSMS Header (10 bytes) — SessionID · Byte2(W|Stream) · Byte3(Func) · PType · SType · SystemBytes</div>
            <div class="text-warn break-all mb-2">{{ selected.headerHex || '—' }}</div>
            <div class="lbl mb-0.5">SECS-II Message Text</div>
            <div class="text-emerald-300/90 break-all">{{ selected.bodyHex || '(empty)' }}</div>
          </div>
        </div>
      </div>

      <div class="shrink-0 flex gap-3 px-3 py-1 border-t border-edge text-[10px] mono text-mute">
        <span>TOTAL {{ stats.total }}</span><span class="text-sky-300/80">H→E {{ stats.he }}</span>
        <span class="text-emerald-300/80">E→H {{ stats.eh }}</span><span class="text-red-300/80">ALM/ERR {{ stats.err }}</span>
        <span class="ml-auto">{{ follow ? '● LIVE' : '❚❚ PAUSED' }}</span>
      </div>
    </template>

    <div v-else ref="logEl" class="scroll flex-1 min-h-0 p-2 text-[11.5px] flex flex-col gap-px">
      <div v-for="(l, i) in logs" :key="i" class="flex gap-2 px-1.5 py-[2px] rounded"
           :class="[logColor[l.level] ?? 'text-dim', l.level === 'interlock' && 'bg-amber-500/[.07]', l.level === 'alarm' && 'bg-red-500/10']">
        <span class="mono text-mute shrink-0">{{ time(l.ts) }}</span>
        <span class="w-3 text-center shrink-0">{{ logIcon[l.level] ?? '·' }}</span>
        <span class="mono text-[10px] uppercase text-mute shrink-0 w-[62px] pt-px">{{ l.source }}</span>
        <span class="break-words min-w-0">{{ l.message }}</span>
      </div>
    </div>
  </div>
</template>
