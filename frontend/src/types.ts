// 與後端 GemEquipment.snapshot() / SimulatedHsmsLink 紀錄格式對應的型別

export interface TreeNode {
  fmt: string
  value?: string
  count?: number
  children?: TreeNode[]
  label?: string
  desc?: string
}

export interface Packet {
  id: number
  ts: number
  dir: 'H->E' | 'E->H'
  kind: 'data' | 'control' | 'event'
  sf: string
  stream: number | null
  function: number | null
  wbit: boolean
  name: string
  sb: string
  replyTo: number | null
  rtt: number | null
  sml: string
  tree: TreeNode | null
  headerHex: string
  bodyHex: string
  length: number
  category: 'normal' | 'alarm' | 'error' | 'control'
  note: string | null
}

export interface LogEntry {
  ts: number
  level: 'info' | 'warn' | 'error' | 'interlock' | 'state' | 'alarm' | 'event' | 'scenario'
  source: string
  message: string
}

export interface TransitionEvt {
  machine: 'Communication' | 'Control' | 'Process'
  from: string
  to: string
  trigger: string
  ts: number
}

export interface VarRow {
  id: number
  name: string
  value: unknown
  units: string
  fmt: string
  desc: string
  min?: number
  max?: number
  default?: number
}

export interface AlarmRow {
  alid: number
  name: string
  altx: string
  category: number
  active: boolean
  enabled: boolean
  since: number | null
  clearHint: string
  blocker: string | null
}

export interface Snapshot {
  mdln: string
  softrev: string
  hsms: { state: string; t3: number; t5: number; linktest: number; faultDisconnect: boolean }
  comm: { state: string; path: string[] }
  control: { state: string; path: string[]; remoteSwitch: boolean }
  process: {
    state: string; recipe: string; progress: number; remaining: number; total: number
    setupElapsed: number; waferCount: number; targetPressure: number | null
  }
  chamber: {
    temp: number; pressure: number; heaterOn: boolean; pumpOn: boolean
    heaterSetpoint: number; pressureSetpoint: number; heaterInterlock: boolean
  }
  svids: VarRow[]
  ecids: VarRow[]
  ceids: { id: number; name: string; desc: string; enabled: boolean; rptids: number[] }[]
  reports: { rptid: number; vids: number[] }[]
  alarms: AlarmRow[]
  recipes: { ppid: string; desc: string; pressure: number; duration: number }[]
  faults: { heaterRunaway: boolean; pumpFailure: boolean; emo: boolean; hsmsDisconnect: boolean; hostMute: boolean }
  startInterlocks: string[]
  scenario: { running: string | null; step: string }
  serverTime: number
}

export interface Scenario { id: string; title: string; desc: string }

export interface Hello {
  dictionary: { svids: { id: number; name: string }[]; ecids: { id: number; name: string }[]; ceids: { id: number; name: string }[] }
  scenarios: Scenario[]
  stateModels: Record<string, { from: string; trigger: string; to: string }[]>
  packets: Packet[]
  logs: LogEntry[]
}

export interface CmdResult { id: number; ok: boolean; message: string; reply?: unknown }
