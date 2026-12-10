// 三個 E30 狀態模型的 SVG 版面定義（座標以 viewBox 0 0 380 196 為準）

export type Tone = 'ok' | 'info' | 'warn' | 'bad' | 'idle'

export interface DNode {
  id: string
  label: string
  sub?: string
  x: number; y: number; w: number; h: number
  group?: boolean
  tone?: Tone
}

export interface DEdge {
  d: string
  label: string
  lx: number; ly: number
  triggers: string[]
  tone?: 'bad'
  anchor?: 'start' | 'middle' | 'end'
}

export interface Diagram { machine: 'Communication' | 'Control' | 'Process'; title: string; nodes: DNode[]; edges: DEdge[] }

export const commDiagram: Diagram = {
  machine: 'Communication',
  title: 'Communication State',
  nodes: [
    { id: 'ENABLED', label: 'ENABLED', x: 112, y: 4, w: 264, h: 188, group: true },
    { id: 'NOT_COMMUNICATING', label: 'NOT COMMUNICATING', x: 122, y: 22, w: 244, h: 84, group: true },
    { id: 'DISABLED', label: 'DISABLED', x: 6, y: 78, w: 80, h: 36, tone: 'idle' },
    { id: 'WAIT_CRA', label: 'WAIT CRA', sub: 'S1F13 sent', x: 132, y: 50, w: 98, h: 40, tone: 'warn' },
    { id: 'WAIT_DELAY', label: 'WAIT DELAY', sub: 'ECID 2001', x: 258, y: 50, w: 98, h: 40, tone: 'warn' },
    { id: 'COMMUNICATING', label: 'COMMUNICATING', sub: 'S1F14 COMMACK=0', x: 166, y: 140, w: 150, h: 40, tone: 'ok' },
  ],
  edges: [
    { d: 'M86 88 H110', label: 'enable', lx: 99, ly: 82, triggers: ['enable'] },
    { d: 'M112 104 H88', label: 'disable', lx: 99, ly: 118, triggers: ['disable'] },
    { d: 'M230 62 H256', label: 'T3', lx: 243, ly: 57, triggers: ['cra_failed'], tone: 'bad' },
    { d: 'M258 80 H232', label: 'delay', lx: 245, ly: 99, triggers: ['delay_expired'] },
    { d: 'M182 90 L200 138', label: 'S1F14', lx: 166, ly: 120, triggers: ['cra_received'] },
    { d: 'M244 106 V138', label: 'Host S1F13', lx: 249, ly: 126, triggers: ['host_cr_accepted'], anchor: 'start' },
    { d: 'M306 140 L312 92', label: 'link down', lx: 318, ly: 122, triggers: ['comm_failure'], tone: 'bad', anchor: 'start' },
  ],
}

export const controlDiagram: Diagram = {
  machine: 'Control',
  title: 'Control State',
  nodes: [
    { id: 'OFFLINE', label: 'OFF-LINE', x: 4, y: 4, w: 184, h: 188, group: true },
    { id: 'ONLINE', label: 'ON-LINE', x: 214, y: 4, w: 162, h: 188, group: true },
    { id: 'EQUIPMENT_OFFLINE', label: 'EQUIPMENT OFF-LINE', x: 16, y: 26, w: 160, h: 36, tone: 'idle' },
    { id: 'ATTEMPT_ONLINE', label: 'ATTEMPT ON-LINE', sub: 'S1F1 sent', x: 16, y: 88, w: 160, h: 38, tone: 'warn' },
    { id: 'HOST_OFFLINE', label: 'HOST OFF-LINE', x: 16, y: 150, w: 160, h: 34, tone: 'warn' },
    { id: 'ONLINE_LOCAL', label: 'LOCAL', sub: 'Host 僅能查詢', x: 228, y: 34, w: 134, h: 40, tone: 'info' },
    { id: 'ONLINE_REMOTE', label: 'REMOTE', sub: 'Host 可遠端控制', x: 228, y: 128, w: 134, h: 40, tone: 'ok' },
  ],
  edges: [
    { d: 'M60 62 V86', label: 'op ON', lx: 56, ly: 78, triggers: ['operator_online'], anchor: 'end' },
    { d: 'M132 88 V64', label: 'S1F0/T3', lx: 136, ly: 78, triggers: ['attempt_failed'], tone: 'bad', anchor: 'start' },
    { d: 'M176 107 H226', label: 'S1F2', lx: 200, ly: 102, triggers: ['s1f2_local', 's1f2_remote'] },
    { d: 'M226 44 H178', label: 'op OFF', lx: 202, ly: 38, triggers: ['operator_offline'] },
    { d: 'M226 160 H178', label: 'S1F15', lx: 202, ly: 155, triggers: ['host_offline'] },
    { d: 'M176 178 H226', label: 'S1F17', lx: 200, ly: 189, triggers: ['host_online_local', 'host_online_remote'] },
    { d: 'M280 74 V126', label: 'remote', lx: 276, ly: 104, triggers: ['operator_remote'], anchor: 'end' },
    { d: 'M312 126 V76', label: 'local', lx: 316, ly: 104, triggers: ['operator_local'], anchor: 'start' },
  ],
}

export const processDiagram: Diagram = {
  machine: 'Process',
  title: 'Process State',
  nodes: [
    { id: 'IDLE', label: 'IDLE', x: 8, y: 28, w: 82, h: 36, tone: 'idle' },
    { id: 'SETUP', label: 'SETUP', sub: 'pump / heat', x: 148, y: 28, w: 84, h: 36, tone: 'info' },
    { id: 'EXECUTING', label: 'EXECUTING', sub: 'wafer in process', x: 288, y: 28, w: 88, h: 36, tone: 'ok' },
    { id: 'PAUSED', label: 'PAUSED', x: 214, y: 96, w: 84, h: 34, tone: 'warn' },
    { id: 'ABORTING', label: 'ABORTING', sub: 'vent', x: 288, y: 154, w: 88, h: 36, tone: 'warn' },
    { id: 'ALARM', label: 'ALARM', sub: 'START locked', x: 8, y: 154, w: 82, h: 36, tone: 'bad' },
  ],
  edges: [
    { d: 'M90 46 H146', label: 'START', lx: 118, ly: 40, triggers: ['start'] },
    { d: 'M232 46 H286', label: 'ready', lx: 259, ly: 40, triggers: ['setup_done'] },
    { d: 'M332 28 C332 4, 49 4, 49 26', label: 'COMPLETE', lx: 190, ly: 12, triggers: ['complete'] },
    { d: 'M200 64 L236 94', label: 'pause', lx: 196, ly: 86, triggers: ['pause', 'resume_setup'], anchor: 'end' },
    { d: 'M318 64 L282 94', label: 'resume', lx: 322, ly: 86, triggers: ['pause_exec', 'resume_exec'], anchor: 'start' },
    { d: 'M150 58 L92 58', label: 'STOP', lx: 120, ly: 72, triggers: ['stop'] },
    { d: 'M354 64 V152', label: 'ABORT', lx: 358, ly: 116, triggers: ['abort'], tone: 'bad', anchor: 'start' },
    { d: 'M288 172 C200 172, 120 120, 76 66', label: 'vented', lx: 200, ly: 160, triggers: ['abort_done'] },
    { d: 'M34 64 V152', label: 'alarm', lx: 30, ly: 112, triggers: ['alarm'], tone: 'bad', anchor: 'end' },
    { d: 'M64 152 V66', label: 'reset', lx: 68, ly: 112, triggers: ['alarm_reset'], anchor: 'start' },
  ],
}
