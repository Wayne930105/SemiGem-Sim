/**
 * 單例 WebSocket Store
 * --------------------
 * - 連線後後端會為此分頁建立一台獨立的模擬設備 (Session)
 * - state：每 250ms 的完整快照；packet / log / transition：即時事件 (以 batch 傳送)
 * - send()：送出指令並以 id 配對 result，回傳 Promise
 */
import { ref, shallowRef, triggerRef } from 'vue'
import type { CmdResult, Hello, LogEntry, Packet, Scenario, Snapshot, TransitionEvt } from '../types'

const MAX_PACKETS = 3000
const MAX_LOGS = 1000
const MAX_TREND = 600 // 4 Hz × 150 s

export interface TrendPoint { t: number; temp: number; pressure: number }
export interface Toast { id: number; ok: boolean; message: string }

const connected = ref(false)
const snapshot = shallowRef<Snapshot | null>(null)
const packets = shallowRef<Packet[]>([])
const logs = shallowRef<LogEntry[]>([])
const trend = shallowRef<TrendPoint[]>([])
const scenarios = shallowRef<Scenario[]>([])
const dictionary = shallowRef<Hello['dictionary'] | null>(null)
const lastTransition = ref<Record<string, TransitionEvt | undefined>>({})
const toasts = ref<Toast[]>([])
const now = ref(Date.now())

let ws: WebSocket | null = null
let seq = 0
const pending = new Map<number, (r: CmdResult) => void>()
let started = false

function wsUrl(): string {
  const override = import.meta.env.VITE_WS_URL as string | undefined
  if (override) return override
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${location.host}/ws`
}

function pushToast(ok: boolean, message: string) {
  const id = ++seq
  toasts.value = [...toasts.value.slice(-4), { id, ok, message }]
  setTimeout(() => { toasts.value = toasts.value.filter(t => t.id !== id) }, ok ? 3200 : 6000)
}

function handleEvent(type: string, data: any) {
  switch (type) {
    case 'packet': {
      const arr = packets.value
      arr.push(data as Packet)
      if (arr.length > MAX_PACKETS) arr.splice(0, arr.length - MAX_PACKETS)
      triggerRef(packets)
      break
    }
    case 'log': {
      const arr = logs.value
      arr.push(data as LogEntry)
      if (arr.length > MAX_LOGS) arr.splice(0, arr.length - MAX_LOGS)
      triggerRef(logs)
      break
    }
    case 'transition': {
      const t = data as TransitionEvt
      lastTransition.value = { ...lastTransition.value, [t.machine]: { ...t, ts: Date.now() } }
      break
    }
    case 'result': {
      const r = data as CmdResult
      const resolve = pending.get(r.id)
      if (resolve) { pending.delete(r.id); resolve(r) }
      break
    }
  }
}

function onMessage(ev: MessageEvent) {
  const msg = JSON.parse(ev.data)
  if (msg.type === 'hello') {
    const h = msg.data as Hello
    packets.value = h.packets
    logs.value = h.logs
    scenarios.value = h.scenarios
    dictionary.value = h.dictionary
    trend.value = []
  } else if (msg.type === 'state') {
    const s = msg.data as Snapshot
    snapshot.value = s
    const arr = trend.value
    arr.push({ t: s.serverTime, temp: s.chamber.temp, pressure: s.chamber.pressure })
    if (arr.length > MAX_TREND) arr.splice(0, arr.length - MAX_TREND)
    triggerRef(trend)
  } else if (msg.type === 'batch') {
    for (const e of msg.data) handleEvent(e.type, e.data)
  } else if (msg.type === 'error') {
    pushToast(false, msg.data.message)
  }
}

function connect() {
  ws = new WebSocket(wsUrl())
  ws.onopen = () => { connected.value = true }
  ws.onmessage = onMessage
  ws.onclose = () => {
    connected.value = false
    for (const [id, resolve] of pending) resolve({ id, ok: false, message: 'WebSocket 已斷線' })
    pending.clear()
    setTimeout(connect, 2000)
  }
}

export function send(cmd: Record<string, unknown>, opts: { silent?: boolean } = {}): Promise<CmdResult> {
  return new Promise(resolve => {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      pushToast(false, '尚未連線到模擬引擎')
      return resolve({ id: -1, ok: false, message: 'not connected' })
    }
    const id = ++seq
    pending.set(id, (r) => {
      if (!opts.silent || !r.ok) pushToast(r.ok, r.message)
      resolve(r)
    })
    ws.send(JSON.stringify({ id, ...cmd }))
  })
}

export const hostSend = (name: string, params: Record<string, unknown> = {}) =>
  send({ type: 'host.send', name, params })
export const operator = (action: string, value?: unknown) => send({ type: 'operator', action, value })
export const fault = (name: string, active: boolean) => send({ type: 'fault', name, active })

export function clearPackets() { packets.value = []; }

export function useSim() {
  if (!started) {
    started = true
    connect()
    setInterval(() => { now.value = Date.now() }, 250)
  }
  return { connected, snapshot, packets, logs, trend, scenarios, dictionary, lastTransition, toasts, now }
}
