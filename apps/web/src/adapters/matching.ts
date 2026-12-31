// 绑定匹配、预检、试算和人工确认到当前同源项目及版本。
// 只发送各动作白名单字段，预检载荷不进入确认，任务不接受外部项目。
import { z } from 'zod'

import type { DecisionInput, MatchPort, Version } from '../domain/matching.ts'
import { sheetMime } from '../domain/priceInput.ts'
import type { Receipt } from '../domain/viewState.ts'
import { checked, transport } from './http.ts'
import { ID, JOB, RECEIPT, WRITE } from './jobs.ts'
import {
  EVIDENCE,
  HASH,
  LABEL,
  MATCH,
  MATERIAL,
  OFFER,
  PREVIEW,
  REVIEW,
  RISK,
  TOTALS,
  TRIAL,
  VERSION,
} from './matchSchemas.ts'
import { encode } from './uploads.ts'

const ACCEPTED = 202
const LONG_REQUEST = 60_000
const JOB_RECEIPT = RECEIPT.extend({ job: ID })
const DECIDED = RECEIPT.extend({ risk: RISK, reviewStage: REVIEW })
const ADVANCED = RECEIPT.extend({ stage: z.literal(3) })
const PRICED = RECEIPT.extend({ totals: TOTALS })
const IMPORT = z.enum(['prices', 'parameters'])
type Read = ReturnType<typeof transport>
function path(ref: Receipt) {
  return '/api/projects/' + checked(ID, ref.id)
}
function write(ref: Version, requestId: string) {
  return {
    ...checked(WRITE, { requestId, revision: checked(ID, ref.revision) }),
    ruleVersion: checked(VERSION, ref.ruleVersion),
  }
}
function next(ref: Receipt) {
  return (row: Receipt) => row.id === ref.id && row.revision === ref.revision + 1
}
function post(body: object, status = 200) {
  return { method: 'POST' as const, body, status, timeout: LONG_REQUEST }
}
function decision(input: DecisionInput) {
  const { action } = input
  switch (action) {
    case 'added_asset':
      return { action, material: checked(MATERIAL, input.material) }
    case 'referenced_history':
      return { action, source: checked(EVIDENCE.extend({ kind: z.literal('history') }), input.source) }
    case 'deferred':
    case 'manual_note':
      return { action, reason: checked(LABEL, input.reason) }
  }
}
function pricing(read: Read): Pick<MatchPort, 'preview' | 'save' | 'trial'> {
  return {
    async preview(ref, key) {
      const file = await encode(ref.file, sheetMime(ref.file))
      const body = { ...write(ref, key), kind: checked(IMPORT, ref.kind), file }
      return read(
        path(ref) + '/price-imports',
        PREVIEW.refine((row) => row.revision === ref.revision && row.ruleVersion === ref.ruleVersion),
        post(body),
      )
    },
    async save(ref, key) {
      const { rows, parameters, omittedWan, roundingAccepted } = ref
      const body = {
        ...write(ref, key),
        ...checked(OFFER, { rows, parameters, omittedWan, roundingAccepted }),
        confirmed: true,
        ...(ref.previewHash === undefined ? {} : { previewHash: checked(HASH, ref.previewHash) }),
      }
      return read(path(ref) + '/prices', PRICED.refine(next(ref)), { ...post(body), method: 'PUT' })
    },
    async trial(ref, key) {
      const entries = ref.validBidsWan
        ? { validBidsWan: ref.validBidsWan }
        : { benchmarkWan: ref.benchmarkWan }
      return read(path(ref) + '/price-trials', TRIAL, post({ ...write(ref, key), ...entries }))
    },
  }
}

/** 输入失效回调和传输，返回匹配端口。越权、错版和无法核实的回执转为可重试的中文错误。 */
export function createMatchPort(expired: () => void, send: typeof fetch = fetch): MatchPort {
  const read = transport(send, expired)
  return {
    ...pricing(read),
    async read(ref) {
      return read(
        path(ref) + '/matches?revision=' + checked(ID, ref.revision),
        MATCH.refine((value) => value.id === ref.id && value.revision === ref.revision),
      )
    },
    async job(id, owner) {
      return read(
        '/api/jobs/' + checked(ID, id),
        JOB.refine((job) => job.kind === 'match_recalculate' && job.project === owner && job.id === id),
      )
    },
    async calculate(ref, key) {
      const selection = ref.materials
        ? { confirmed: true, materials: checked(z.array(MATERIAL), ref.materials) }
        : {}
      return read(
        path(ref) + '/match-recalculations',
        JOB_RECEIPT.refine(next(ref)),
        post({ ...write(ref, key), ...selection }, ACCEPTED),
      )
    },
    async decide(ref, key) {
      const body = {
        ...write(ref, key),
        finding: checked(LABEL, ref.finding),
        ...decision(ref),
        confirmed: true,
      }
      return read(
        path(ref) + '/decisions',
        DECIDED.refine(next(ref)).refine((row) => row.reviewStage === (ref.action === 'deferred' ? 6 : 0)),
        post(body),
      )
    },
    async advance(ref, requestId) {
      const body = { ...checked(WRITE, { requestId, revision: ref.revision }), confirmed: true }
      return read(path(ref) + '/stages/2/confirmations', ADVANCED.refine(next(ref)), post(body))
    },
  }
}
