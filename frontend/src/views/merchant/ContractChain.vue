<!-- frontend/src/views/merchant/ContractChain.vue —— 红章合同链上传（代发路径） -->
<template>
  <div class="cc-page">
    <header class="cc-nav">
      <button class="cc-back" @click="$router.back()">‹</button>
      <span class="cc-title">红章合同链</span>
    </header>

    <section class="cc-card">
      <h3>岗位：{{ jobTitle }}</h3>
      <p class="cc-tip">
        代发路径必须上传完整红章合同（≤10 份，单文件 ≤20MB）。平台会重新计算文件哈希并与责任链绑定，
        任何替换都会导致上架失败。
      </p>

      <div class="cc-upload">
        <input ref="fileInput" type="file" accept="image/*" multiple class="cc-file" @change="onFiles" />
        <button class="cc-btn ghost" :disabled="uploading" @click="pick">
          {{ uploading ? '上传中…' : '+ 拍照 / 选择合同' }}
        </button>
      </div>

      <ul class="cc-list" v-if="files.length">
        <li v-for="(f, i) in files" :key="i">
          <span class="cc-name">{{ f.name }}</span>
          <code class="cc-hash">{{ f.sha.slice(0, 8) }}</code>
          <span class="cc-ok">已上传</span>
        </li>
      </ul>

      <button class="cc-btn" :disabled="!files.length || submitting" @click="submit">
        {{ submitting ? '提交中…' : '提交合同链' }}
      </button>
    </section>

    <!-- 提交结果 -->
    <section class="cc-card success" v-if="chainHash">
      <h3>✅ 责任链已提交</h3>
      <p class="cc-tip">平台已按文件内容重新计算哈希并绑定：</p>
      <p class="cc-chain">
        <code>{{ chainHash.slice(0, 8) }}</code>
        <span class="cc-badge">已验证</span>
      </p>
      <p class="cc-tip">当前状态：待平台审核。审核通过后可在岗位管理点「上架」。</p>
      <button class="cc-btn" @click="$router.push('/merchant/job-list')">返回岗位管理</button>
    </section>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import api from '../../api'

const route = useRoute()
const jobId = route.params.jobId

const jobTitle = ref('加载中…')
const pathId = ref(null)
const fileInput = ref(null)
const files = ref([])
const uploading = ref(false)
const submitting = ref(false)
const chainHash = ref('')

const pick = () => fileInput.value && fileInput.value.click()

function sha256Hex(buf) {
  return crypto.subtle.digest('SHA-256', buf).then((h) =>
    Array.from(new Uint8Array(h)).map((b) => b.toString(16).padStart(2, '0')).join('')
  )
}

async function onFiles(e) {
  const picked = Array.from(e.target.files || [])
  e.target.value = ''
  if (!picked.length) return
  if (files.value.length + picked.length > 10) {
    window.$toast && window.$toast('最多 10 份合同')
    return
  }

  uploading.value = true
  try {
    for (const f of picked) {
      const sha = await sha256Hex(await f.arrayBuffer())
      const fd = new FormData()
      fd.append('file', f)
      const up = await api.post('/upload/normal', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      files.value.push({ name: f.name, url: up.data?.url, sha })
    }
  } catch (err) {
    window.$toast && window.$toast(err.response?.data?.detail || '上传失败')
  } finally {
    uploading.value = false
  }
}

async function loadJob() {
  try {
    const res = await api.get('/jobs/my-list')
    const job = (res.data || []).find((j) => String(j.id) === String(jobId))
    if (job) {
      jobTitle.value = job.title
      pathId.value = job.main_path_id
    }
  } catch (err) {}
}

async function submit() {
  if (!pathId.value) {
    window.$toast && window.$toast('该岗位暂无发岗路径，请重新发布')
    return
  }
  submitting.value = true
  try {
    const res = await api.post(`/jobs/${jobId}/responsibility-chain`, {
      publish_path_id: pathId.value,
      nodes: [],
      contract_files: files.value.map((f) => ({
        node_level: 0, type: 'red_seal_contract', url: f.url, sha256: f.sha
      }))
    })
    chainHash.value = res.chain_hash || ''
    window.$toast && window.$toast('合同链已提交')
  } catch (err) {
    window.$toast && window.$toast(err.response?.data?.detail || '提交失败')
  } finally {
    submitting.value = false
  }
}

onMounted(loadJob)
</script>

<style scoped>
.cc-page { min-height: 100vh; background: #f0f2f5; padding-bottom: 30px; }
.cc-nav { position: sticky; top: 0; z-index: 10; height: 52px; background: #fff; display: flex; align-items: center; padding: 0 12px; box-shadow: 0 2px 8px rgba(0,0,0,.04); }
.cc-back { border: none; background: none; font-size: 28px; width: 40px; text-align: left; color: #333; padding-bottom: 4px; }
.cc-title { flex: 1; text-align: center; font-size: 18px; font-weight: 800; color: #111; }
.cc-card { background: #fff; border-radius: 14px; margin: 14px 16px 0; padding: 18px; }
.cc-card h3 { font-size: 16px; color: #1f2937; margin-bottom: 10px; }
.cc-tip { font-size: 13px; color: #6b7280; line-height: 1.7; }
.cc-file { display: none; }
.cc-btn { margin-top: 14px; width: 100%; height: 48px; border: none; border-radius: 10px; background: #2563eb; color: #fff; font-size: 15px; font-weight: 800; }
.cc-btn.ghost { background: #eff6ff; color: #2563eb; }
.cc-btn:disabled { opacity: .55; }
.cc-list { margin: 12px 0 0; padding: 0; list-style: none; }
.cc-list li { display: flex; align-items: center; gap: 8px; padding: 9px 0; border-top: 1px solid #f3f4f6; font-size: 13px; }
.cc-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #374151; }
.cc-hash { background: #f3f4f6; padding: 2px 6px; border-radius: 4px; font-size: 12px; }
.cc-ok { color: #10b981; font-size: 12px; }
.cc-chain { margin: 12px 0; display: flex; align-items: center; gap: 10px; }
.cc-chain code { font-size: 20px; font-weight: 800; color: #2563eb; }
.cc-badge { background: #ecfdf5; color: #10b981; font-size: 12px; font-weight: 700; padding: 3px 8px; border-radius: 6px; }
</style>
