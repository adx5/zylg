# scripts/seed-dengfeng.ps1
<#
.SYNOPSIS
    登封 410185 单城测试账号播种（幂等，可反复执行）

.DESCRIPTION
    创建/复用 3 个登封测试账号，并完成「完善企业资料 → 提交备案 → 平台审核通过」。
    执行后招聘方企业状态为 active，可直接发岗。

    账号矩阵（登封 410185，仅内部测试约定）:
        13900010001   求职者 worker
        13900020001   招聘方 merchant
        13900030001   服务商 provider

    说明：号段矩阵只存在于本目录的测试脚手架中，不进入业务代码；上线时删除 scripts 目录即可。

.PARAMETER BaseUrl
    后端地址，默认 http://127.0.0.1:8888

.PARAMETER AdminToken
    /api/audit/verify 补上鉴权后，需要传入管理员 Token；当前匿名可调，留空即可。

.EXAMPLE
    pwsh -File scripts/seed-dengfeng.ps1
#>
param(
    [string]$BaseUrl = 'http://127.0.0.1:8888',
    [string]$AdminToken = ''
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '_common.ps1')
Set-BaseUrl -Url $BaseUrl

if (-not (Test-Health)) { exit 1 }

$cityId = '410185'

Write-Section '0. 准备管理端账号'

$venvPython = Join-Path (Split-Path $PSScriptRoot -Parent) 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) {
    Write-Host "  ✗ 未找到 .venv 解释器: $venvPython" -ForegroundColor Red
    exit 1
}
$env:PYTHONIOENCODING = 'utf-8'
& $venvPython (Join-Path $PSScriptRoot 'seed_admin.py')
if ($LASTEXITCODE -ne 0) {
    Write-Host '  ✗ 管理端账号初始化失败' -ForegroundColor Red
    exit 1
}

# 管理端角色已禁止自助注册，这里验证脚本写入的账号确实能登录
$adminLogin = Invoke-Api -Method POST -Path '/api/auth/login' -Body @{ phone = '13900090001'; target_role = 'hq_ops' }
if ($adminLogin.Ok) {
    Write-Host '  ✓ 管理端账号可登录（13900090001 / hq_ops）' -ForegroundColor Green
    # 后续 /api/admin、/api/audit 均需管理端 Token
    if (-not $AdminToken) { $AdminToken = $adminLogin.Body.data.token }
}
else {
    Write-Host ("  ✗ 管理端账号登录失败 [{0}] {1}" -f $adminLogin.Status, $adminLogin.Detail) -ForegroundColor Red
    exit 1
}
$accounts = @(
    [pscustomobject]@{ Phone = '13900010001'; Role = 'worker';   Label = '求职者' },
    [pscustomobject]@{ Phone = '13900020001'; Role = 'merchant'; Label = '招聘方' },
    [pscustomobject]@{ Phone = '13900030001'; Role = 'provider'; Label = '服务商' }
)

Write-Section '1. 登录 / 建号'

$sessions = @{}
foreach ($acc in $accounts) {
    $r = Invoke-Api -Method POST -Path '/api/auth/login' -Body @{ phone = $acc.Phone; target_role = $acc.Role }
    if (-not $r.Ok) {
        Write-Host ("  ✗ {0} {1} 登录失败 [{2}] {3}" -f $acc.Label, $acc.Phone, $r.Status, $r.Detail) -ForegroundColor Red
        exit 1
    }
    $payload = Get-JwtPayload -Token $r.Body.data.token
    $sessions[$acc.Role] = [pscustomobject]@{
        Phone  = $acc.Phone
        Role   = $acc.Role
        Label  = $acc.Label
        Token  = $r.Body.data.token
        UserId = $payload.user_id
        CityId = $r.Body.data.city_id
    }
    $cityText = if ($r.Body.data.city_id) { $r.Body.data.city_id } else { '(空)' }
    Write-Host ("  ✓ {0,-4} {1}  userId={2,-4} city_id={3}" -f $acc.Label, $acc.Phone, $payload.user_id, $cityText) -ForegroundColor Green
}

$merchant = $sessions['merchant']
if (-not $merchant.CityId) {
    Write-Host '  ⚠ 招聘方 city_id 仍为空，发岗后 C 端列表将查不到 → 请确认 auth.py 的默认城市兜底已生效' -ForegroundColor Yellow
}

Write-Section '2. 完善企业资料'

$infoBody = @{
    company_name   = '登封市示例人力资源有限公司'
    industry       = '人力资源服务'
    cover_image    = ''
    intro          = '内部测试企业，用于验证登封单城业务闭环。'
    intro_images   = ''
    province       = '河南省'
    city           = '登封市'
    district       = '嵩阳街道'
    address_detail = '测试路 1 号'
    landmark       = '测试地标'
    contact_phone  = '13900020001'
    phone_time     = '09:00-18:00'
}
$r = Invoke-Api -Method PUT -Path '/api/merchant/info' -Token $merchant.Token -Body $infoBody
if ($r.Ok) {
    Write-Host '  ✓ 企业资料已保存' -ForegroundColor Green
}
else {
    Write-Host ("  ✗ 企业资料保存失败 [{0}] {1}" -f $r.Status, $r.Detail) -ForegroundColor Red
    exit 1
}

Write-Section '3. 提交备案'

$verifyBody = @{
    license_img   = 'https://example.com/test-license.jpg'
    credit_code   = '91410100MA0000000X'
    contact_name  = '测试联系人'
    id_front      = 'https://example.com/test-id-front.jpg'
    id_back       = 'https://example.com/test-id-back.jpg'
    contact_phone = '13900020001'
}
$r = Invoke-Api -Method POST -Path '/api/merchant/verify' -Token $merchant.Token -Body $verifyBody
if ($r.Ok) {
    Write-Host '  ✓ 备案已提交（status=pending）' -ForegroundColor Green
}
else {
    Write-Host ("  ✗ 备案提交失败 [{0}] {1}" -f $r.Status, $r.Detail) -ForegroundColor Red
    exit 1
}

Write-Section '4. 平台审核通过'

$entityId = $null
$r = Invoke-Api -Method GET -Path '/api/admin/companies' -Token $AdminToken
if ($r.Ok) {
    $hit = @($r.Body.data) | Where-Object { $_.user_id -eq $merchant.UserId } | Select-Object -First 1
    if ($hit) { $entityId = $hit.id }
}
if (-not $entityId) {
    Write-Host '  ✗ 未能定位企业档案（/api/admin/companies 不可用或尚未创建）' -ForegroundColor Red
    exit 1
}
Write-Host ("  · 企业档案 entity_id={0}" -f $entityId) -ForegroundColor DarkGray

$r = Invoke-Api -Method POST -Path '/api/audit/verify' -Token $AdminToken -Body @{ entity_id = $entityId; pass_verify = $true; reject_reason = '' }
if ($r.Ok) {
    Write-Host '  ✓ 审核通过（entity.status=active，可发岗）' -ForegroundColor Green
}
else {
    Write-Host ("  ✗ 审核失败 [{0}] {1}" -f $r.Status, $r.Detail) -ForegroundColor Red
    exit 1
}

Write-Section '播种完成'

Write-Host '  可用账号：' -ForegroundColor Cyan
foreach ($role in @('worker', 'merchant', 'provider')) {
    $s = $sessions[$role]
    Write-Host ("    {0,-4}  {1}  userId={2}" -f $s.Label, $s.Phone, $s.UserId)
}
Write-Host ''
Write-Host '  下一步： pwsh -File scripts/smoke-dengfeng.ps1' -ForegroundColor Yellow
exit 0
