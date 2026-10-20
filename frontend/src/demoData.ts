import type {
  RCMObjective,
  RCMRootAnalysis,
  TranscriptSegment,
} from "./types";

export const demoObjectives: RCMObjective[] = [
  {
    objective_no: "B1",
    control_objective: "确保银行账户开立、变更及注销经过适当审批",
    key_procedure: "检查银行账户管理及审批流程",
    worksheet_row: 8,
  },
  {
    objective_no: "B2",
    control_objective: "确保资金支付经过适当授权并执行职责分离",
    key_procedure: "检查资金支付审批与网银 UKey 管理",
    worksheet_row: 9,
  },
  {
    objective_no: "B3",
    control_objective: "确保银行存款余额准确并及时完成独立对账",
    key_procedure: "检查银行余额调节表及复核记录",
    worksheet_row: 10,
  },
  {
    objective_no: "B4",
    control_objective: "确保现金收支及时、完整地登记入账",
    key_procedure: "抽查现金日记账与原始凭证",
    worksheet_row: 11,
  },
  {
    objective_no: "B5",
    control_objective: "确保库存现金定期盘点并与账面记录核对",
    key_procedure: "检查现金盘点记录及差异处理",
    worksheet_row: 12,
  },
  {
    objective_no: "B6",
    control_objective: "确保银行账户和支付权限定期复核",
    key_procedure: "检查银行账户清单与网银权限复核记录",
    worksheet_row: 13,
  },
];

export const demoSegments: TranscriptSegment[] = [
  { start: 75, end: 94, speaker_id: "Speaker 0", text: "李经理您好，我们今天按照年度内控审计计划，对贵部门的现金及资金管理模块进行穿行测试。请问目前公司的《资金管理手册》最近一次修订是什么时候？" },
  { start: 102, end: 117, speaker_id: "Speaker 1", text: "主任好。《资金管理手册》我们是每年例行修订一次的，最近一次是在2025年12月份，由财务部牵头完成了版本更新。" },
  { start: 138, end: 151, speaker_id: "Speaker 0", text: "关于银行账户的开立和注销，目前需要经过哪些审批程序？" },
  { start: 166, end: 183, speaker_id: "Speaker 1", text: "账户开立由资金主管申请，财务总监和总经理审批。注销时也要提交申请，网银权限随后由管理员关闭。" },
  { start: 204, end: 218, speaker_id: "Speaker 0", text: "日常资金支付如何发起和审批？不同金额的审批层级是否有区分？" },
  { start: 232, end: 251, speaker_id: "Speaker 1", text: "经办人提交付款申请后按金额逐级审批。网银支付通常由出纳操作，紧急付款时也有先支付、之后补齐审批手续的情况。" },
  { start: 273, end: 289, speaker_id: "Speaker 0", text: "网银 UKey 是如何保管的？付款复核和制单是否由不同人员完成？" },
  { start: 304, end: 325, speaker_id: "Speaker 1", text: "日常 UKey 由出纳保管。有时财务总监会把备用 UKey 交给出纳处理紧急付款，付款后再补签审批单。" },
  { start: 346, end: 361, speaker_id: "Speaker 0", text: "银行对账由谁编制和复核？调节表是否留有复核记录？" },
  { start: 376, end: 394, speaker_id: "Speaker 1", text: "出纳每月编制银行余额调节表，财务经理会看一下余额是否一致，但有时比较忙，没有在表上签字留档。" },
  { start: 415, end: 431, speaker_id: "Speaker 0", text: "现金盘点和银行账户权限复核有固定频率吗？相关记录如何保存？" },
];

export const demoSpeakerNames: Record<string, string> = {
  "Speaker 0": "审计师-张三",
  "Speaker 1": "财务经理-李经理",
};

export const demoAnalysis: RCMRootAnalysis = {
  results: [
    {
      objective_no: "B1",
      current_control_activities: "银行账户开立、变更及注销需由资金主管申请，经财务总监和总经理审批后办理。",
      control_frequency: "按需执行",
      walkthrough_document: "受访者说明账户申请均通过审批流程，账户权限由管理员按申请调整。",
      control_gap: "本次访谈未发现明显控制差异。",
      deficiency: "未识别到明确内控缺陷。",
      is_deficiency: false,
      reference: "00:02:18",
      evidence: [],
    },
    {
      objective_no: "B2",
      current_control_activities: "付款申请按金额逐级审批；网银付款通常由出纳操作，紧急付款后补审批。",
      control_frequency: "每笔资金支付",
      walkthrough_document: "出纳持有财务总监备用 UKey，在紧急情况下可独立完成网银支付，审批单可能在付款后补签。",
      control_gap: "紧急付款存在先执行、后补签情形；网银操作及审批复核未做到有效职责分离。",
      deficiency: "出纳可使用财务总监备用 UKey 单人完成支付，存在绕过事前审批及职责分离控制的风险。",
      is_deficiency: true,
      reference: "00:05:04",
      evidence: [],
    },
    {
      objective_no: "B3",
      current_control_activities: "出纳每月编制银行余额调节表，财务经理进行余额核对。",
      control_frequency: "每月",
      walkthrough_document: "受访者称财务经理会查看调节表，但繁忙时未在表单上签字或留下书面复核记录。",
      control_gap: "银行调节表缺少可追溯的独立复核签字及复核留痕。",
      deficiency: "银行余额调节表的独立复核未形成稳定、可验证的书面记录。",
      is_deficiency: true,
      reference: "00:06:16",
      evidence: [],
    },
    {
      objective_no: "B4",
      current_control_activities: "现金收支根据经审批的原始凭证及时登记现金日记账。",
      control_frequency: "逐笔登记",
      walkthrough_document: "访谈中受访者说明现金收支按凭证登记并定期核对。",
      control_gap: "本次访谈未发现明显控制差异。",
      deficiency: "未识别到明确内控缺陷。",
      is_deficiency: false,
      reference: "访谈摘要",
      evidence: [],
    },
    {
      objective_no: "B5",
      current_control_activities: "现金定期盘点并将盘点结果与账面余额核对。",
      control_frequency: "定期",
      walkthrough_document: "访谈中受访者说明现金盘点记录由财务部门留存。",
      control_gap: "本次访谈未发现明显控制差异。",
      deficiency: "未识别到明确内控缺陷。",
      is_deficiency: false,
      reference: "访谈摘要",
      evidence: [],
    },
    {
      objective_no: "B6",
      current_control_activities: "定期复核银行账户清单和网银用户权限。",
      control_frequency: "定期",
      walkthrough_document: "访谈中受访者说明账户及网银权限由管理人员维护。",
      control_gap: "本次访谈未发现明显控制差异。",
      deficiency: "未识别到明确内控缺陷。",
      is_deficiency: false,
      reference: "访谈摘要",
      evidence: [],
    },
  ],
};
