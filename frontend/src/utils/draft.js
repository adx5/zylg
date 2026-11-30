// 200 + draft 的统一文案：按 reason 渲染，禁止所有 draft 都提示「保存成功」
const REASON_MAP = {
  QUALIFICATION_EXPIRED: {
    title: '资质待完善',
    message: '已暂存草稿，完成企业备案后可上架',
    action: '去完善资质',
    to: '/merchant/verify'
  },
  MAIN_RECORD_NOT_ASSIGNED: {
    title: '等待平台指定主档案',
    message: '已暂存草稿，平台运营指定主发岗档案后即可上架',
    action: null,
    to: null
  },
  CHAIN_MISSING: {
    title: '缺少合同链',
    message: '代发路径需上传红章合同链后才能上架',
    action: '上传合同链',
    to: null
  },
  CHAIN_HASH_MISMATCH: {
    title: '合同材料校验失败',
    message: '合同文件可能已被替换，已暂存草稿，请重新上传',
    action: '重新上传',
    to: null
  },
  CONTENT_BLOCKED: {
    title: '内容需调整',
    message: '内容未通过平台审核，已暂存草稿',
    action: null,
    to: null
  }
}

export function draftReason(reason) {
  return REASON_MAP[reason] || { title: '已暂存草稿', message: '当前无法上架，请稍后重试', action: null, to: null }
}

/** 统一处理上架接口返回：active 直接提示成功；draft 按 reason 提示 */
export function handlePublishResult(res, router) {
  if (!res) return
  if (res.status === 'active') {
    window.$toast && window.$toast(res.message || '已上架')
    return
  }
  const info = draftReason(res.reason)
  const text = res.message || info.message
  window.$toast && window.$toast(`${info.title}：${text}`)
  if (info.action && info.to && router) {
    setTimeout(() => router.push(info.to), 800)
  }
}

export const PATH_LABEL = {
  enterprise_self: '企业直发',
  cert_broker: '持证经纪人代发',
  zero_market: '属地零工市场代发'
}
