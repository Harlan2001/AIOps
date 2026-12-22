import type { Experience } from '@/stores/experience'
import type { DiagnosisResult, InvestigationWorkflowResult } from './contract'

// 仅描述浏览器中的会话状态，与后端返回的诊断数据分开维护。
export type ReportPart = 'path' | 'steps' | 'impact' | 'orders' | 'recovery'

export interface InspectionFlow { stage:string; steps:string[]; can_retry:boolean }

export interface Turn {
  input: string
  result: DiagnosisResult
  flow?: InvestigationWorkflowResult
  revision: number
  inspection?: { feedback?:{id:string; revision:number; verdict:string; adopted:string; effect:string}; event:string; metric:string; contextId?:string; workflow?:InspectionFlow; candidate?:Experience; source?:'mock'|'snapshot'; token?:string; outcome?:string }
  stopped?: boolean
  replies: { question: string; reply: string; part: ReportPart }[]
}
