# scripts/smoke-dengfeng.ps1
<#
.SYNOPSIS
    登封 410185 单城业务闭环冒烟测试（每次运行新建一个岗位，可反复回归）

.DESCRIPTION
    覆盖「建号 → 完善资料 → 备案 → 发岗(草稿) → 审核 → 上架 → 投递 → 邀面试 → 录用 → 完工 → 确认结单 → 积分 → 评价 → 通知 → 时间线」全链路，
    并附带 5 条安全探针（越权 / 匿名访问 / 城市越界 / 重复投递）。

    A 段（主链路）失败会导致退出码 1。
    B 段（安全探针）只报告当前状态，不影响退出码 —— 用于固化红绿基线，修复后再看是否转绿。

.PARAMETER BaseUrl
    后端地址，默认 http://127.0.0.1:8888

.PARAMETER AdminToken
    /api/audit/verify 补上鉴权后，需要传入管理员 Token。

.EXAMPLE
    pwsh -File scripts/smoke-dengfeng.ps1
#>
param(
    [string]$BaseUrl = 'http://127.0.0.1:8888',
    [string]$AdminToken = ''
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '_common.ps1')
Set-BaseUrl -Url $BaseUrl

if (-not (Test-Health)) { exit 1 }

# 自动重置测试账号（未实名号 + 管理端账号），保证冒烟可反复执行
$venvPython = Join-Path (Split-Path $PSScriptRoot -Parent) 'backend\.venv\Scripts\python.exe'
if (Test-Path $venvPython) {
    $env:PYTHONIOENCODING = 'utf-8'
    & $venvPython (Join-Path $PSScriptRoot 'seed_admin.py') | Out-Null
}
else {
    Write-Host '  ⚠ 未找到 .venv，跳过测试账号重置（未实名用例可能失败）' -ForegroundColor Yellow
}

$script:Idx = 0
$script:Fail = 0
$script:ProbeFail = 0
$script:ProbeTotal = 0

function Check {
    param([string]$Name, [string]$Expect, [string]$Actual, [bool]$Pass, [string]$Note = '')
    $script:Idx++
    if (-not $Pass -and $script:LastError) {
        $err = ($script:LastError -replace '\s+', ' ')
        if ($err.Length -gt 110) { $err = $err.Substring(0, 110) + '...' }
        $Note = ("$Note | $err").Trim(' ', '|')
    }
    Write-Row -Id ('[{0:D2}]' -f $script:Idx) -Name $Name -Expect $Expect -Actual $Actual -Pass $Pass -Note $Note
    if (-not $Pass) { $script:Fail++ }
}

function Probe {
    param([string]$Id, [string]$Name, [int[]]$Expect, $Result, [string]$Note = '')
    $script:ProbeTotal++
    $pass = $Expect -contains $Result.Status
    Write-Row -Id $Id -Name $Name -Expect ($Expect -join '/') -Actual "$($Result.Status)" -Pass $pass -Note $Note
    if (-not $pass) { $script:ProbeFail++ }
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$jobTitle = "冒烟岗位-运营助理-$stamp"
$merchantPhone = '13900020001'
$workerPhone = '13900010001'
$providerPhone = '13900030001'
$adminPhone = '13900090001'
$merchant2Phone = '13900020002'
$cityId = '410185'

Write-Section "登封 410185 全链路冒烟  ($stamp)"

# ── A 段：主链路 ─────────────────────────────────────────────

$r = Invoke-Api -Method POST -Path '/api/auth/login' -Body @{ phone = $merchantPhone; target_role = 'merchant' }
Check '登录·招聘方' '200' "$($r.Status)" ($r.Ok)
if (-not $r.Ok) { Write-Host '  登录失败，终止冒烟：' -ForegroundColor Red; Write-Host "  $($r.Detail)" -ForegroundColor DarkGray; exit 1 }
$mToken = $r.Body.data.token
$mCityId = $r.Body.data.city_id

$r = Invoke-Api -Method POST -Path '/api/auth/login' -Body @{ phone = $workerPhone; target_role = 'worker' }
Check '登录·求职者' '200' "$($r.Status)" ($r.Ok)
if (-not $r.Ok) { Write-Host '  登录失败，终止冒烟' -ForegroundColor Red; exit 1 }
$wToken = $r.Body.data.token

$r = Invoke-Api -Method POST -Path '/api/auth/login' -Body @{ phone = $providerPhone; target_role = 'provider' }
Check '登录·服务商' '200' "$($r.Status)" ($r.Ok)
$pToken = ''
if ($r.Ok) { $pToken = $r.Body.data.token }

# 管理端账号由 scripts/seed_admin.py 写入（管理角色已禁止自助注册）
$r = Invoke-Api -Method POST -Path '/api/auth/login' -Body @{ phone = $adminPhone; target_role = 'hq_ops' }
Check '登录·管理端 hq_ops' '200' "$($r.Status)" ($r.Ok) '审核接口需要管理端身份'
if ($r.Ok -and -not $AdminToken) { $AdminToken = $r.Body.data.token }

# 城市落库是本轮修复的关键断言
Check '招聘方 city_id 已落库' $cityId "$mCityId" ($mCityId -eq $cityId) '登录返回的 city_id'

$r = Invoke-Api -Method PUT -Path '/api/merchant/info' -Token $mToken -Body @{
    company_name = '登封市示例人力资源有限公司'; industry = '人力资源服务'; cover_image = ''
    intro = '内部测试企业'; intro_images = ''; province = '河南省'; city = '登封市'
    district = '嵩阳街道'; address_detail = '测试路 1 号'; landmark = '测试地标'
    contact_phone = $merchantPhone; phone_time = '09:00-18:00'
}
Check '完善企业资料' '200' "$($r.Status)" ($r.Ok)

$r = Invoke-Api -Method POST -Path '/api/merchant/verify' -Token $mToken -Body @{
    license_img = 'https://example.com/test-license.jpg'; credit_code = '91410100MA0000000X'
    contact_name = '测试联系人'; id_front = 'https://example.com/f.jpg'
    id_back = 'https://example.com/b.jpg'; contact_phone = $merchantPhone
}
Check '提交备案' '200' "$($r.Status)" ($r.Ok)

$r = Invoke-Api -Method POST -Path '/api/jobs/create' -Token $mToken -Body @{
    title = $jobTitle; salary = '4000-6000元/月'; location = '登封市嵩阳街道'
    job_type = 'long_term'; filter_tag = '日结'; tags = '五险一金'
    description = '冒烟测试岗位'; requirement = '无'
    promotion_points = 20
}
$createdStatus = ''
if ($r.Ok) { $createdStatus = $r.Body.status }
Check '发岗（未认证应落 draft）' 'draft' "$createdStatus" ($createdStatus -eq 'draft') '验证未认证企业只能存草稿'

# 定位企业档案并审核
$entityId = $null
$c = Invoke-Api -Method GET -Path '/api/admin/companies' -Token $AdminToken
if ($c.Ok) {
    $payload = Get-JwtPayload -Token $mToken
    $hit = @($c.Body.data) | Where-Object { $_.user_id -eq $payload.user_id } | Select-Object -First 1
    if ($hit) { $entityId = $hit.id }
}
Check '定位企业档案' '有' $(if ($entityId) { $entityId } else { '无' }) ([bool]$entityId)

$r = Invoke-Api -Method POST -Path '/api/audit/verify' -Token $AdminToken -Body @{ entity_id = $entityId; pass_verify = $true; reject_reason = '' }
Check '平台审核通过' '200' "$($r.Status)" ($r.Ok)

# 取回岗位 id
$jobId = $null
$r = Invoke-Api -Method GET -Path '/api/jobs/my-list' -Token $mToken
if ($r.Ok) {
    $hit = @($r.Body.data) | Where-Object { $_.title -eq $jobTitle } | Select-Object -First 1
    if ($hit) { $jobId = $hit.id }
}
Check '草稿岗位可见' '有' $(if ($jobId) { $jobId } else { '无' }) ([bool]$jobId)

$r = Invoke-Api -Method PUT -Path "/api/jobs/$jobId/publish" -Token $mToken
Check '草稿上架' '200' "$($r.Status)" ($r.Ok)

# ── 推广归属：服务商推广该岗位 ──────────────────────────────
$providerUid = (Get-JwtPayload -Token $pToken).user_id
$r = Invoke-Api -Method POST -Path "/api/jobs/$jobId/promote" -Token $pToken
Check '服务商推广岗位' '200' "$($r.Status)" ($r.Ok)

$promoPointsBefore = 0
$prBefore = Invoke-Api -Method GET -Path '/api/user/points' -Token $pToken
if ($prBefore.Ok) { $promoPointsBefore = [int]$prBefore.Body.data.points }

$kw = [System.Uri]::EscapeDataString($jobTitle)
$r = Invoke-Api -Method GET -Path "/api/jobs/list?keyword=$kw" -Token $wToken -ExtraHeaders @{ 'X-City-Id' = $cityId }
$visible = $false
if ($r.Ok) {
    $visible = @($r.Body.data | Where-Object { $_.title -eq $jobTitle }).Count -gt 0
}
Check 'C端列表可见' 'True' "$visible" $visible '城市隔离 + 上架状态'

$r = Invoke-Api -Method POST -Path '/api/user/verify' -Token $wToken -Body @{
    real_name = '测试求职者'; id_card = '410185199001011234'
    id_front_img = 'https://example.com/f.jpg'; id_back_img = 'https://example.com/b.jpg'
}
Check '求职者实名' '200' "$($r.Status)" ($r.Ok) '仅提交信息，状态应为 pending'

$r = Invoke-Api -Method POST -Path '/api/user/verify/liveness' -Token $wToken -Body @{
    face_image = 'mock_face_capture'; scene = 'register'
}
$liveStatus = ''
if ($r.Ok -and $r.Body.data) { $liveStatus = $r.Body.data.status }
Check '人脸活体核验' 'verified' "$liveStatus" ($liveStatus -eq 'verified')

$r = Invoke-Api -Method PUT -Path '/api/user/resume' -Token $wToken -Body @{
    basic = @{ name = '测试求职者'; phone = $workerPhone; email = 't@example.com'; skills = '客服'; education = '大专' }
    jobs  = @()
}
Check '简历保存' '200' "$($r.Status)" ($r.Ok)

$r = Invoke-Api -Method GET -Path '/api/user/points' -Token $wToken
$pointsBefore = 0
if ($r.Ok) { $pointsBefore = [int]$r.Body.data.points }

$r = Invoke-Api -Method POST -Path "/api/jobs/apply/${jobId}?promoter=$providerUid" -Token $wToken -Body @{ resume_id = 'smoke-resume' }
Check '投递岗位' '200' "$($r.Status)" ($r.Ok) $r.Detail

$appId = $null
$r = Invoke-Api -Method GET -Path '/api/jobs/received' -Token $mToken
if ($r.Ok) {
    $hit = @($r.Body.data) | Where-Object { $_.job_title -eq $jobTitle } | Select-Object -First 1
    if ($hit) { $appId = $hit.id }
}
Check '招聘方收到投递' '有' $(if ($appId) { $appId } else { '无' }) ([bool]$appId)

$r = Invoke-Api -Method POST -Path '/api/jobs/interview/invite' -Token $mToken -Body @{
    application_id = $appId; time = (Get-Date).AddDays(1).ToString('yyyy-MM-dd HH:mm'); address = '登封测试地址'; method = '线下'
}
Check '邀面试' '200' "$($r.Status)" ($r.Ok)

$r = Invoke-Api -Method PUT -Path "/api/jobs/interview/$appId/reply?accept=true" -Token $wToken
Check '求职者同意面试' '200' "$($r.Status)" ($r.Ok)

$r = Invoke-Api -Method PUT -Path "/api/jobs/application/${appId}?status=5" -Token $mToken
Check '确认录用' '200' "$($r.Status)" ($r.Ok)

$photo = [System.Uri]::EscapeDataString('https://example.com/evidence.jpg')
$r = Invoke-Api -Method PUT -Path "/api/jobs/application/$appId/finish?photo_url=$photo" -Token $wToken
Check '求职者申请完工' '200' "$($r.Status)" ($r.Ok)

$r = Invoke-Api -Method PUT -Path "/api/jobs/application/$appId/confirm-finish" -Token $mToken
Check '确认完工结单' '200' "$($r.Status)" ($r.Ok)

$r = Invoke-Api -Method GET -Path '/api/user/points' -Token $wToken
$pointsAfter = $pointsBefore
if ($r.Ok) { $pointsAfter = [int]$r.Body.data.points }
$delta = $pointsAfter - $pointsBefore
Check '积分到账 +50' '50' "$delta" ($delta -eq 50) "结单前 $pointsBefore → 结单后 $pointsAfter"

# 推广人应同时拿到推广奖励
$prAfter = Invoke-Api -Method GET -Path '/api/user/points' -Token $pToken
$promoDelta = 0
if ($prAfter.Ok) { $promoDelta = [int]$prAfter.Body.data.points - $promoPointsBefore }
Check '推广奖励到账 +20' '20' "$promoDelta" ($promoDelta -eq 20) 'C 端结单时确认归属'

$ts = Invoke-Api -Method GET -Path '/api/tasks/promotion' -Token $pToken
$tsOk = $false
if ($ts.Ok -and $ts.Body.data.settled -ge 1) { $tsOk = $true }
Check '任务中心推广数据' 'True' "$tsOk" $tsOk

$r = Invoke-Api -Method POST -Path '/api/jobs/review' -Token $mToken -Body @{ application_id = $appId; rating = 5; comment = '冒烟评价' }
Check '提交评价' '200' "$($r.Status)" ($r.Ok)

$r = Invoke-Api -Method GET -Path '/api/notifications/list' -Token $mToken
$notiCount = 0
if ($r.Ok) { $notiCount = @($r.Body.data).Count }
Check '通知已生成' '>0' "$notiCount" ($notiCount -gt 0)

$r = Invoke-Api -Method GET -Path "/api/jobs/timeline/$appId" -Token $wToken
$logCount = 0
if ($r.Ok) { $logCount = @($r.Body.data).Count }
Check '时间线有记录' '>0' "$logCount" ($logCount -gt 0)

# ── 公共接口 & 人才库留痕 ──────────────────────────────────
Write-Section '公共接口与人才库'

$r = Invoke-Api -Method GET -Path '/api/meta/cities'
$cityOk = $false
if ($r.Ok) { $cityOk = (@($r.Body.data.list) | Where-Object { $_.id -eq '410185' }) -ne $null }
Check '城市字典可读' '200' "$($r.Status)" ($r.Ok)
Check '登封在开放城市内' 'True' "$([bool]$cityOk)" ([bool]$cityOk)

$r = Invoke-Api -Method GET -Path '/api/auth/captcha'
$hasCap = $false
if ($r.Ok -and $r.Body.data.captcha_id) { $hasCap = $true }
Check '图形验证码可获取' 'True' "$hasCap" $hasCap 'ENABLE_CAPTCHA 默认关闭，仅验证框架可用'

$r = Invoke-Api -Method GET -Path '/api/user/talents' -Token $mToken
$masked = $true
$firstTalent = $null
if ($r.Ok) {
    $list = @($r.Body.data)
    foreach ($t in $list) { if ($t.phone -and ($t.phone -notmatch '\*')) { $masked = $false; break } }
    $firstTalent = $list | Select-Object -First 1
}
Check '人才库手机号已脱敏' 'True' "$masked" $masked

if ($firstTalent) {
    $r = Invoke-Api -Method POST -Path "/api/user/talents/$($firstTalent.id)/contact" -Token $mToken -Body @{ reason = '冒烟验证' }
    $fullPhone = ''
    if ($r.Ok -and $r.Body.data) { $fullPhone = $r.Body.data.phone }
    $fullOk = [bool]($fullPhone -and ($fullPhone -notmatch '\*'))
    Check '按需获取完整号码' 'True' "$fullOk" $fullOk '写审计日志'
}
else {
    Check '人才库有数据' '有' '无' $false
}

# ── 风控第一层（确定性规则）──────────────────────────────────
Write-Section '风控规则引擎'

$badTitle = "高薪诚聘KTV陪酒人员-$stamp"
$r = Invoke-Api -Method POST -Path '/api/jobs/create' -Token $mToken -Body @{
    title = $badTitle; salary = '日结3000元'; location = '登封市'
    job_type = 'short_term'; filter_tag = '日结'; tags = '日结'
    description = '详情加微信abc12345私聊'; requirement = '无'
}
$riskDecision = ''
if ($r.Ok -and $r.Body.risk) { $riskDecision = $r.Body.risk.decision }
Check '违规岗位被判拦截' 'blocked' "$riskDecision" ($riskDecision -eq 'blocked') '敏感词 + 联系方式 + 薪资异常'

$ml2 = Invoke-Api -Method GET -Path '/api/jobs/my-list' -Token $mToken
$badJob = @($ml2.Body.data | Where-Object { $_.title -eq $badTitle }) | Select-Object -First 1
Check '拦截岗位落库为草稿' 'draft' "$($badJob.publish_status)" ($badJob.publish_status -eq 'draft')

if ($badJob) {
    $r = Invoke-Api -Method PUT -Path "/api/jobs/$($badJob.id)/publish" -Token $mToken
    Check '被拦截岗位柔性退回草稿' '200+draft' "$($r.Status)/$($r.Body.status)" ($r.Ok -and $r.Body.status -eq 'draft')

    $r = Invoke-Api -Method POST -Path "/api/admin/risk/jobs/$($badJob.id)/review" -Token $AdminToken -Body @{
        pass_risk = $true; reason = '冒烟：人工复核放行'
    }
    Check '平台人工复核放行' '200' "$($r.Status)" ($r.Ok)

    $r = Invoke-Api -Method PUT -Path "/api/jobs/$($badJob.id)/publish" -Token $mToken
    Check '放行后可正常上架' '200' "$($r.Status)" ($r.Ok)
}
else {
    Check '定位拦截岗位' '有' '无' $false
}

# ── 实名闸门 + 实名认证新流程（未实名号由 seed 每轮重置）──────
Write-Section '实名认证流程'

$w2 = Invoke-Api -Method POST -Path '/api/auth/login' -Body @{ phone = '13900010002'; target_role = 'worker' }
$w2Token = ''
if ($w2.Ok) { $w2Token = $w2.Body.data.token }

$r = Invoke-Api -Method POST -Path "/api/jobs/apply/$jobId" -Token $w2Token -Body @{ resume_id = 'x' }
Check '未实名用户投递被拒' '403' "$($r.Status)" ($r.Status -eq 403) '首次接单前强制实名'

$r = Invoke-Api -Method POST -Path '/api/user/verify' -Token $w2Token -Body @{
    real_name = '未实名测试'; id_card = '410185199202021234'
    id_front_img = 'https://example.com/f.jpg'; id_back_img = 'https://example.com/b.jpg'
}
$st = ''
if ($r.Ok -and $r.Body.data) { $st = $r.Body.data.status }
Check '提交身份信息后置为 pending' 'pending' "$st" ($st -eq 'pending') '不再直接 verified'

$r = Invoke-Api -Method POST -Path '/api/user/verify/liveness' -Token $w2Token -Body @{
    face_image = 'mock_blur_face'; scene = 'register'
}
$st = ''
if ($r.Ok -and $r.Body.data) { $st = $r.Body.data.status }
Check '证件模糊转人工复核' 'manual_review' "$st" ($st -eq 'manual_review')

$r = Invoke-Api -Method GET -Path '/api/admin/verifications?status=manual_review' -Token $AdminToken
$pendingCount = 0
if ($r.Ok) { $pendingCount = @($r.Body.data).Count }
Check '人工复核队列有记录' '>0' "$pendingCount" ($pendingCount -gt 0)

$vid = $null
if ($r.Ok -and @($r.Body.data).Count -gt 0) { $vid = @($r.Body.data)[0].id }
if ($vid) {
    $r = Invoke-Api -Method POST -Path "/api/admin/verifications/$vid/review" -Token $AdminToken -Body @{
        pass_verify = $true; reason = '冒烟：人工放行'
    }
    Check '人工复核通过' '200' "$($r.Status)" ($r.Ok)
}

$r = Invoke-Api -Method POST -Path "/api/jobs/apply/$jobId" -Token $w2Token -Body @{ resume_id = 'x' }
Check '实名后投递成功' '200' "$($r.Status)" ($r.Ok) '闸门解除'

# ── 同城服务域 ────────────────────────────────────────────
Write-Section '同城服务'

$r = Invoke-Api -Method GET -Path '/api/services/categories' -ExtraHeaders @{ 'X-City-Id' = $cityId }
$catCount = 0
if ($r.Ok) { $catCount = @($r.Body.data).Count }
Check '服务类目可读' '>0' "$catCount" ($catCount -gt 0)

$r = Invoke-Api -Method GET -Path '/api/services/providers' -ExtraHeaders @{ 'X-City-Id' = $cityId }
$provCount = 0
$firstProvider = $null
if ($r.Ok) {
    $rows = @($r.Body.data)
    $provCount = $rows.Count
    $firstProvider = $rows | Select-Object -First 1
}
Check '师傅列表可读' '200' "$($r.Status)" ($r.Status -eq 200) "共 $provCount 位师傅（演示数据清空时为 0，属正常）"

if ($firstProvider) {
    $r = Invoke-Api -Method GET -Path "/api/services/providers/$($firstProvider.id)"
    $detailOk = $false
    if ($r.Ok -and $r.Body.data.profile) { $detailOk = $true }
    Check '师傅详情可读' 'True' "$detailOk" $detailOk

    $r = Invoke-Api -Method GET -Path "/api/services/providers/$($firstProvider.id)/reviews"
    Check '服务评价可读' '200' "$($r.Status)" ($r.Ok)
}

# ── 意图驱动鉴权（登错角色必须被后端拦住）────────────────────
Write-Section '意图驱动鉴权'

$r = Invoke-Api -Method POST -Path '/api/jobs/create' -Token $wToken -Body @{ title = '越权发岗'; salary = '1'; location = 'x' }
$msg = [string]$r.Detail
Check '求职者发岗被拒' '403' "$($r.Status)" ($r.Status -eq 403)
Check '提示需完成商家认证' 'True' "$([bool]($msg -match '商家认证'))" ($msg -match '商家认证')

$r = Invoke-Api -Method POST -Path '/api/auth/switch-role' -Token $wToken -Body @{ target_role = 'merchant' }
Check '无商家身份不可切换' '403' "$($r.Status)" ($r.Status -eq 403) 'switch-role 校验 available_roles'

# ── B 段：安全探针（只报告，不影响退出码）────────────────────

Write-Section '安全探针（当前基线，修复后应转绿）'

$r = Invoke-Api -Method GET -Path '/api/admin/stats'
Probe 'S1' '匿名访问 /admin/stats' @(401, 403) $r '无鉴权则返回 200'

$r = Invoke-Api -Method POST -Path '/api/audit/verify' -Body @{ entity_id = 99999999; pass_verify = $true; reject_reason = '' }
Probe 'S2' '匿名调用 /audit/verify' @(401, 403) $r '返回 404 说明只是查不到数据，鉴权仍缺失'

$r = Invoke-Api -Method POST -Path '/api/jobs/create' -Token $wToken -Body @{ title = 'x'; salary = 'x'; location = 'x' }
Probe 'S3' '求职者调招聘方接口' @(403) $r '角色越权'

$r = Invoke-Api -Method GET -Path '/api/jobs/list' -Token $wToken -ExtraHeaders @{ 'X-City-Id' = '999999' }
Probe 'S4' '城市代码越界' @(400) $r '未开放城市拦截'

$r = Invoke-Api -Method POST -Path "/api/jobs/apply/$jobId" -Token $wToken -Body @{ resume_id = 'again' }
Probe 'S5' '重复投递同一岗位' @(400) $r '幂等保护'

$r = Invoke-Api -Method GET -Path '/api/admin/stats' -Token $wToken
Probe 'S6' '求职者 Token 访问管理端' @(403) $r '角色越权（已补 require_roles）'

# ── 跨租户越权：同城另一家招聘方（B2 归属校验）────────────────
$m2 = Invoke-Api -Method POST -Path '/api/auth/login' -Body @{ phone = $merchant2Phone; target_role = 'merchant' }
$m2Token = ''
if ($m2.Ok) { $m2Token = $m2.Body.data.token }

$r = Invoke-Api -Method PUT -Path "/api/jobs/application/${appId}?status=6&reason=test" -Token $m2Token
Probe 'S7' '他店改我店工单状态' @(403) $r '跨租户越权（B2 归属校验）'

$r = Invoke-Api -Method POST -Path '/api/jobs/interview/invite' -Token $m2Token -Body @{
    application_id = $appId; time = '2026-11-21 10:00'; address = '越权测试地址'; method = '线下'
}
Probe 'S8' '他店给我店投递发面试' @(403) $r '跨租户越权（B2 归属校验）'

$r = Invoke-Api -Method POST -Path '/api/jobs/review' -Token $m2Token -Body @{
    application_id = $appId; rating = 1; comment = '越权评价'
}
Probe 'S9' '他店给我店单据评价' @(403) $r '跨租户越权（B2 归属校验）'

$r = Invoke-Api -Method POST -Path '/api/ads/watch-ad' -Token $wToken -Body @{ ad_token = 'fallback_999999' }
Probe 'S10' '伪造 fallback 广告凭证' @(400) $r '降级模式防刷（只认本人 token）'



# ── 清理：把本轮创建的测试岗位下架，避免污染线上列表（含 KTV 违规用例）──
Write-Section '测试数据清理'
$cleanupIds = @($jobId)
if ($badJob) { $cleanupIds += $badJob.id }
foreach ($tid in $cleanupIds) {
    if (-not $tid) { continue }
    $r = Invoke-Api -Method PUT -Path "/api/jobs/$tid/offline" -Token $mToken
    Check "测试岗位下架 #$tid" '200' "$($r.Status)" ($r.Ok -or $r.Status -eq 400)
}

# ── 汇总 ───────────────────────────────────────────────────

Write-Section '结果汇总'
$chainTotal = $script:Idx
$chainPass = $chainTotal - $script:Fail
if ($script:Fail -eq 0) {
    Write-Host ("  主链路  {0}/{1} 全部通过" -f $chainPass, $chainTotal) -ForegroundColor Green
}
else {
    Write-Host ("  主链路  {0}/{1} 通过，{2} 项失败" -f $chainPass, $chainTotal, $script:Fail) -ForegroundColor Red
}

if ($script:ProbeFail -eq 0) {
    Write-Host ("  安全探针 {0}/{0} 符合预期（安全基线已达标）" -f $script:ProbeTotal) -ForegroundColor Green
}
else {
    Write-Host ("  安全探针 {0}/{1} 符合预期，{2} 项为已知缺口" -f ($script:ProbeTotal - $script:ProbeFail), $script:ProbeTotal, $script:ProbeFail) -ForegroundColor Yellow
}
Write-Host ''

if ($script:Fail -gt 0) { exit 1 }
exit 0
