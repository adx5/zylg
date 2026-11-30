<!-- (资质审核中心：恢复三个Tab，带驳回原因) -->
<template>
  <div class="audit-page">
    <div class="header">
      <h2>资质审核中心</h2>
      <p>合规准入 · 严守底线</p>
    </div>

    <div class="tabs">
      <div class="tab" :class="{ active: currentTab === 'company' }" @click="switchTab('company')">企业审核</div>
      <div class="tab" :class="{ active: currentTab === 'agent' }" @click="switchTab('agent')">经纪人审核</div>
      <div class="tab" :class="{ active: currentTab === 'provider' }" @click="switchTab('provider')">服务商审核</div>
      <div class="tab" :class="{ active: currentTab === 'cert' }" @click="switchTab('cert')">技能证书</div>
      <div class="tab" :class="{ active: currentTab === 'verify' }" @click="switchTab('verify')">实名复核</div>
      <div class="tab" :class="{ active: currentTab === 'content' }" @click="switchTab('content')">内容审核</div>
      <div class="tab" :class="{ active: currentTab === 'paths' }" @click="switchTab('paths')">发岗档案</div>
      <div class="tab" :class="{ active: currentTab === 'invite' }" @click="switchTab('invite')">邀请码</div>
    </div>

    <div class="list-content">
      <!-- 企业 / 经纪人 / 服务商备案 -->
      <template v-if="isEntityTab">
        <div class="card" v-for="item in filteredList" :key="item.id" @click="openDetail(item)">
          <div class="header-row">
            <h3>{{ item.name }}</h3>
            <span class="status" :class="item.status === 'active' ? 'pass' : (item.status === 'rejected' ? 'danger' : 'pending')">
              {{ item.status === 'active' ? '已通过' : (item.status === 'rejected' ? '已驳回' : '待审核') }}
            </span>
          </div>
          <div class="info-row"><span>档案号:</span> {{ item.file_no }}</div>
          <div class="info-row"><span>信用代码:</span> {{ item.ext_info?.credit_code || '未填写' }}</div>
          <div class="arrow-hint">点击调阅详细档案比对 ></div>
        </div>
        <div v-if="filteredList.length === 0" class="empty">当前分类暂无数据</div>
      </template>

      <!-- 技能证书 -->
      <template v-else-if="currentTab === 'cert'">
        <div class="card" v-for="c in certList" :key="c.id">
          <div class="header-row">
            <h3>{{ c.title }}</h3>
            <span class="status pending">待审核</span>
          </div>
          <div class="info-row"><span>服务商:</span> {{ c.provider_name }}（{{ c.phone }}）</div>
          <div class="info-row"><span>提交时间:</span> {{ c.created_at }}</div>
          <img v-if="c.image_url" :src="c.image_url" class="cert-img" alt="证书" />
          <div class="op-row">
            <button class="btn-reject" @click="reviewCert(c, false)">驳回</button>
            <button class="btn-pass" @click="reviewCert(c, true)">通过</button>
          </div>
        </div>
        <div v-if="!certList.length" class="empty">暂无待审核证书</div>
      </template>

      <!-- 内容审核（AI 语义拦截） -->
      <template v-else-if="currentTab === 'content'">
        <div class="card" v-for="a in contentList" :key="a.id">
          <div class="header-row">
            <h3>{{ a.title }}</h3>
            <span class="status danger">已拦截</span>
          </div>
          <div class="info-row"><span>类型:</span> {{ a.biz_type === 'job' ? '招聘岗位' : '同城服务' }} #{{ a.biz_id }}</div>
          <div class="info-row"><span>拦截原因:</span> {{ a.reason || '—' }}</div>
          <div class="info-row"><span>审核来源:</span> {{ a.source === 'ai' ? ('AI 语义模型' + (a.model ? ' / ' + a.model : '')) : '规则引擎' }}</div>
          <div class="info-row"><span>时间:</span> {{ a.created_at }}</div>
          <div class="op-row">
            <button class="btn-reject" @click="reviewContent(a, false)">维持拦截</button>
            <button class="btn-pass" @click="reviewContent(a, true)">人工放行</button>
          </div>
        </div>
        <div v-if="!contentList.length" class="empty">暂无被拦截的内容</div>
      </template>

      <!-- 发岗档案（三轨制：指定主档案） -->
      <template v-else-if="currentTab === 'paths'">
        <div class="card" v-for="p in pathsList" :key="p.id">
          <div class="header-row">
            <h3>{{ p.job_title }}</h3>
            <span class="status" :class="p.is_main_record ? 'pass' : 'pending'">
              {{ p.is_main_record ? '主档案' : '副档案' }}
            </span>
          </div>
          <div class="info-row"><span>路径:</span> {{ pathLabel(p.path_type) }}</div>
          <div class="info-row"><span>状态:</span> {{ p.status }}</div>
          <div class="op-row" v-if="!p.is_main_record">
            <button class="btn-pass" @click="setMain(p)">指定为主档案</button>
          </div>
        </div>
        <div v-if="!pathsList.length" class="empty">暂无待处理的发岗档案</div>
      </template>

      <!-- 邀请码：渠道统计 + 禁用/延期 -->
      <template v-else-if="currentTab === 'invite'">
        <div class="stat-block">
          <table class="stat-table">
            <thead>
              <tr><th>渠道</th><th>生成</th><th>核销</th><th>核销率</th><th>平均核销天数</th></tr>
            </thead>
            <tbody>
              <tr v-for="s in inviteStats" :key="s.channel">
                <td>{{ s.channel }}</td>
                <td>{{ s.generated }}</td>
                <td>{{ s.used }}</td>
                <td>{{ s.activation_rate }}%</td>
                <td>{{ s.avg_use_days === null ? '—' : s.avg_use_days }}</td>
              </tr>
              <tr v-if="!inviteStats.length"><td colspan="5">暂无数据</td></tr>
            </tbody>
          </table>
        </div>

        <div class="card" v-for="c in inviteList" :key="c.id">
          <div class="header-row">
            <h3>{{ c.code }}</h3>
            <span class="status" :class="c.status === 'active' ? 'pass' : 'danger'">
              {{ c.status === 'active' ? '可用' : '已禁用' }}
            </span>
          </div>
          <div class="info-row"><span>渠道:</span> {{ c.channel }} · <span>配额:</span> {{ c.used_count }}/{{ c.quota }}</div>
          <div class="info-row"><span>到期:</span> {{ c.expires_at || '长期' }}</div>
          <div class="op-row">
            <button class="btn-reject" v-if="c.status === 'active'" @click="disableCode(c)">禁用</button>
            <button class="btn-pass" @click="extendCode(c)">延期 30 天</button>
          </div>
        </div>
        <div v-if="!inviteList.length" class="empty">暂无邀请码</div>
      </template>

      <!-- 实名复核 -->
      <template v-else>
        <div class="card" v-for="v in verifyList" :key="v.id">
          <div class="header-row">
            <h3>{{ v.real_name || v.phone }}</h3>
            <span class="status pending">人工复核</span>
          </div>
          <div class="info-row"><span>手机号:</span> {{ v.phone }}</div>
          <div class="info-row">
            <span>活体分:</span> {{ v.liveness_score ?? '-' }} · <span>相似度:</span> {{ v.similarity_score ?? '-' }}
          </div>
          <div class="info-row"><span>送审原因:</span> {{ v.reject_reason || '—' }}</div>
          <div class="op-row">
            <button class="btn-reject" @click="reviewVerify(v, false)">驳回</button>
            <button class="btn-pass" @click="reviewVerify(v, true)">通过</button>
          </div>
        </div>
        <div v-if="!verifyList.length" class="empty">暂无待复核实名</div>
      </template>
    </div>

    <!-- 详情弹窗 -->
    <div v-if="showModal" class="modal-overlay" @click.self="showModal = false">
      <div class="modal-content archive-modal">
        <div class="modal-header">
          <h3>{{ currentItem.name }}</h3>
          <span class="file-no">档案号：{{ currentItem.file_no }}</span>
        </div>
        <div class="modal-body">
          <div class="section-block bg-gray">
            <h4 class="section-title">私密资质备案</h4>
            <div class="img-placeholder">📄 营业执照 / 身份证 大图预览区</div>
            <div class="private-info">
              <p><span>联系人：</span>{{ currentItem.ext_info?.contact_name || '未填写' }}</p>
              <p><span>电话：</span>{{ currentItem.ext_info?.contact_phone || '未填写' }}</p>
              <p><span>信用代码：</span>{{ currentItem.ext_info?.credit_code || '未填写' }}</p>
              <p v-if="currentItem.status === 'rejected'" style="color:#ef4444;"><span>驳回原因：</span>{{ currentItem.reject_reason }}</p>
            </div>
          </div>
        </div>
        <div class="modal-footer" v-if="currentItem.status === 'pending'">
          <button class="btn-reject" @click="handleAudit(false)">驳回资质</button>
          <button class="btn-pass" @click="handleAudit(true)">比对无误，通过</button>
        </div>
        <div class="modal-footer" v-else>
          <button class="btn-close" @click="showModal = false">关闭档案</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, computed } from 'vue'
import api from '../../api'

const currentTab = ref('company')
const allList = ref([])
const certList = ref([])
const verifyList = ref([])
const contentList = ref([])
const pathsList = ref([])
const inviteStats = ref([])
const inviteList = ref([])
const showModal = ref(false)
const currentItem = ref({})

const ENTITY_TABS = ['company', 'agent', 'provider']
const isEntityTab = computed(() => ENTITY_TABS.includes(currentTab.value))

const loadCompanies = async () => {
  try {
    const res = await api.get('/admin/companies')
    allList.value = res.data
  } catch (err) { window.$toast('获取审核列表失败') }
}

const loadCerts = async () => {
  try {
    const res = await api.get('/admin/certificates', { params: { status: 'pending' } })
    certList.value = res.data || []
  } catch (err) {
    certList.value = []
    window.$toast('获取证书列表失败')
  }
}

const loadVerifications = async () => {
  try {
    const res = await api.get('/admin/verifications', { params: { status: 'manual_review' } })
    verifyList.value = res.data || []
  } catch (err) {
    verifyList.value = []
    window.$toast('获取实名复核列表失败')
  }
}

function switchTab(tab) {
  currentTab.value = tab
  if (tab === 'cert') loadCerts()
  else if (tab === 'verify') loadVerifications()
  else if (tab === 'content') loadContentAudits()
  else if (tab === 'paths') loadPaths()
  else if (tab === 'invite') loadInvites()
}

const PATH_LABEL = {
  enterprise_self: '企业直发',
  cert_broker: '持证经纪人代发',
  zero_market: '属地零工市场代发'
}
const pathLabel = (v) => PATH_LABEL[v] || v

const loadPaths = async () => {
  try {
    const res = await api.get('/admin/publish-paths', { params: { status: 'all' } })
    pathsList.value = res.data || []
  } catch (err) {
    pathsList.value = []
  }
}

async function setMain(p) {
  if (!window.confirm(`确认把【${p.job_title}】的「${pathLabel(p.path_type)}」设为唯一对外主档案？`)) return
  try {
    await api.post(`/admin/publish-paths/${p.id}/set-main`)
    window.$toast('已指定为主档案')
    loadPaths()
  } catch (err) {
    window.$toast(err.response?.data?.detail || '操作失败')
  }
}

const loadInvites = async () => {
  try {
    const [s, l] = await Promise.all([
      api.get('/admin/invitation-codes/stats'),
      api.get('/admin/invitation-codes')
    ])
    inviteStats.value = s.data || []
    inviteList.value = l.data || []
  } catch (err) {
    inviteStats.value = []
    inviteList.value = []
  }
}

async function disableCode(c) {
  const reason = window.prompt('禁用原因：', '渠道暂停')
  if (reason === null) return
  try {
    await api.post(`/admin/invitation-codes/${c.id}/disable`, { reason })
    window.$toast('已禁用')
    loadInvites()
  } catch (err) {
    window.$toast(err.response?.data?.detail || '操作失败')
  }
}

async function extendCode(c) {
  try {
    await api.post(`/admin/invitation-codes/${c.id}/extend`, { days: 30, reason: '运营延期' })
    window.$toast('已延期 30 天')
    loadInvites()
  } catch (err) {
    window.$toast(err.response?.data?.detail || '操作失败')
  }
}

const loadContentAudits = async () => {
  try {
    const res = await api.get('/admin/content-audits', { params: { status: 'blocked' } })
    contentList.value = res.data || []
  } catch (err) {
    contentList.value = []
    window.$toast('获取内容审核列表失败')
  }
}

async function reviewContent(item, pass) {
  let reason = ''
  if (!pass) {
    reason = window.prompt('请填写维持拦截的原因：', item.reason || '') || ''
  }
  try {
    await api.post(`/admin/content-audits/${item.id}/resolve`, { pass_verify: pass, reason })
    window.$toast(pass ? '已人工放行' : '已维持拦截')
    loadContentAudits()
  } catch (err) {
    window.$toast(err.response?.data?.detail || '操作失败')
  }
}

async function reviewCert(cert, pass) {
  let reason = ''
  if (!pass) {
    reason = window.prompt('请填写驳回原因：', '证书不清晰，请重新上传')
    if (reason === null) return
  }
  try {
    await api.post(`/admin/certificates/${cert.id}/review`, { pass_verify: pass, reason })
    window.$toast(pass ? '证书已通过' : '证书已驳回')
    loadCerts()
  } catch (err) {
    window.$toast(err.response?.data?.detail || '操作失败')
  }
}

async function reviewVerify(item, pass) {
  let reason = ''
  if (!pass) {
    reason = window.prompt('请填写驳回原因：', '人脸核验未通过，请重新认证')
    if (reason === null) return
  }
  try {
    await api.post(`/admin/verifications/${item.id}/review`, { pass_verify: pass, reason })
    window.$toast(pass ? '实名已通过' : '已驳回')
    loadVerifications()
  } catch (err) {
    window.$toast(err.response?.data?.detail || '操作失败')
  }
}

const filteredList = computed(() => {
  return allList.value.filter(item => {
    if (currentTab.value === 'company') return item.type === 'company' || !item.type
    if (currentTab.value === 'agent') return item.type === 'agent'
    if (currentTab.value === 'provider') return item.type === 'provider'
    return true
  })
})

const openDetail = (item) => {
  currentItem.value = item
  showModal.value = true
}

const handleAudit = async (pass) => {
  let rejectReason = ""
  if (!pass) {
    rejectReason = window.prompt('请填写驳回原因，将发送至 B 端：', '')
    if (rejectReason === null) return
    if (!rejectReason.trim()) return window.$toast('必须填写驳回原因')
  } else {
    const confirmName = window.prompt(`经核查比对无误。请输入企业名称【${currentItem.value.name}】确认录入：`, '')
    if (confirmName !== currentItem.value.name) return window.$toast('企业名称输入不一致，无法通过')
  }

  try {
    await api.post('/audit/verify', {
      entity_id: currentItem.value.id,
      pass_verify: pass,
      reject_reason: rejectReason
    })
    window.$toast('操作成功')
    showModal.value = false
    loadCompanies()
  } catch (err) { window.$toast('审核操作失败') }
}

onMounted(() => { loadCompanies() })
</script>

<style scoped>
.tabs { overflow-x: auto; white-space: nowrap; }
.tab { display: inline-block; }
.stat-block { padding: 0 16px; }
.stat-table { width: 100%; border-collapse: collapse; background: #fff; border-radius: 10px; overflow: hidden; font-size: 13px; }
.stat-table th, .stat-table td { padding: 10px 8px; text-align: center; border-bottom: 1px solid #f3f4f6; }
.stat-table th { background: #f8fafc; color: #64748b; font-weight: 700; }
.op-row { display: flex; gap: 10px; margin-top: 12px; }
.op-row .btn-reject, .op-row .btn-pass { flex: 1; }
.cert-img { width: 100%; max-height: 220px; object-fit: contain; margin-top: 12px; border-radius: 8px; background: #f5f7fa; }
.audit-page { min-height: 100vh; background: #f0f4f8; padding-bottom: 80px; }
.header { background: #0052d9; padding: 30px 20px 20px; color: #ffffff; }
.header h2 { font-size: 20px; margin-bottom: 4px; }
.header p { font-size: 13px; opacity: 0.8; }
.tabs { display: flex; background: #ffffff; border-bottom: 1px solid #e5e7eb; position: sticky; top: 0; z-index: 99; }
.tab { flex: 1; text-align: center; padding: 14px 0; font-size: 14px; color: #6b7280; cursor: pointer; font-weight: bold; }
.tab.active { color: #0052d9; border-bottom: 2px solid #0052d9; }
.list-content { padding: 16px; }
.card { background: #ffffff; border-radius: 12px; padding: 16px; margin-bottom: 12px; box-shadow: 0 2px 8px rgba(0,0,0,0.02); cursor: pointer; }
.header-row { display: flex; justify-content: space-between; margin-bottom: 10px; }
.header-row h3 { font-size: 16px; color: #333333; }
.status { font-size: 12px; padding: 2px 6px; border-radius: 4px; font-weight: bold; }
.status.pending { background: #fffbeb; color: #f59e0b; }
.status.pass { background: #ecfdf5; color: #10b981; }
.status.danger { background: #fef2f2; color: #ef4444; }
.info-row { font-size: 13px; color: #4b5563; margin-bottom: 6px; }
.info-row span { color: #9ca3af; }
.arrow-hint { text-align: right; font-size: 12px; color: #0052d9; margin-top: 8px; }
.empty { text-align: center; color: #9ca3af; padding: 40px; }
.modal-overlay { position: fixed; top: 0; left: 0; right: 0; bottom: 0; background: rgba(0,0,0,0.6); z-index: 999; display: flex; justify-content: center; align-items: center; }
.archive-modal { background: #f8fafc; width: 92%; border-radius: 12px; display: flex; flex-direction: column; max-height: 85vh; }
.modal-header { padding: 16px 20px; background: #ffffff; border-bottom: 1px solid #e5e7eb; border-radius: 12px 12px 0 0; display: flex; justify-content: space-between; align-items: flex-end; }
.modal-header h3 { font-size: 18px; color: #1f2937; }
.file-no { font-size: 12px; color: #6b7280; }
.modal-body { padding: 16px; overflow-y: auto; flex: 1; }
.section-block { background: #ffffff; border-radius: 8px; padding: 12px; margin-bottom: 12px; border: 1px solid #e5e7eb; }
.section-block.bg-gray { background: #f1f5f9; border-color: #cbd5e1; }
.section-title { font-size: 14px; color: #0052d9; margin-bottom: 10px; border-left: 3px solid #0052d9; padding-left: 8px; font-weight: bold; }
.private-info p { font-size: 13px; color: #374151; margin-bottom: 6px; }
.private-info span { color: #6b7280; }
.img-placeholder { height: 120px; background: #e2e8f0; display: flex; justify-content: center; align-items: center; color: #64748b; font-size: 13px; border-radius: 6px; border: 1px dashed #94a3b8; margin-bottom: 10px; }
.modal-footer { padding: 16px 20px; background: #ffffff; border-top: 1px solid #e5e7eb; border-radius: 0 0 12px 12px; display: flex; gap: 12px; }
.modal-footer button { flex: 1; padding: 12px; border-radius: 6px; font-weight: bold; border: none; cursor: pointer; font-size: 15px; }
.btn-reject { background: #fef2f2; color: #ef4444; border: 1px solid #fecaca; }
.btn-pass { background: #0052d9; color: #ffffff; }
.btn-close { background: #f3f4f6; color: #4b5563; border: 1px solid #e5e7eb; }
</style>