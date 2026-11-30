# scripts/_common.ps1
# 登封 410185 测试脚本公共函数（由 seed / smoke 脚本 dot-source 引入）
# 兼容 Windows PowerShell 5.1（本机无 pwsh）
# 本目录仅为内部测试脚手架，号段矩阵是测试操作默契，上线时整体删除即可。

$script:BaseUrl = 'http://127.0.0.1:8888'

function Set-BaseUrl {
    param([string]$Url)
    $script:BaseUrl = $Url.TrimEnd('/')
}

# 说明：FastAPI 返回的 application/json 不带 charset，PS 5.1 会按 ISO-8859-1 解码，
# 导致中文变成 å... 乱码，进而使标题比对全部失败。这里改为取原始字节按 UTF-8 手工解码。
function ConvertFrom-Utf8Bytes {
    param($StreamOrString)
    if ($null -eq $StreamOrString) { return '' }
    if ($StreamOrString -is [string]) { return $StreamOrString }
    try {
        $ms = $StreamOrString
        $ms.Position = 0
        $reader = New-Object System.IO.StreamReader($ms, [System.Text.Encoding]::UTF8)
        $text = $reader.ReadToEnd()
        $reader.Close()
        return $text
    }
    catch {
        return [System.Text.Encoding]::UTF8.GetString($StreamOrString.ToArray())
    }
}

function Invoke-Api {
    param(
        [Parameter(Mandatory)][string]$Method,
        [Parameter(Mandatory)][string]$Path,
        $Body = $null,
        [string]$Token = '',
        [hashtable]$ExtraHeaders = @{}
    )

    $headers = @{}
    if ($Token) { $headers['Authorization'] = "Bearer $Token" }
    foreach ($k in $ExtraHeaders.Keys) { $headers[$k] = $ExtraHeaders[$k] }
    # 禁用压缩：PS5.1 读错误流时会把已压缩/已消费的内容读成空串
    if (-not $headers.ContainsKey('Accept-Encoding')) { $headers['Accept-Encoding'] = 'identity' }

    $params = @{
        Uri             = "$script:BaseUrl$Path"
        Method          = $Method
        Headers         = $headers
        UseBasicParsing = $true
        ErrorAction     = 'Stop'
    }
    if ($null -ne $Body) {
        # 显式 UTF-8 字节，规避 PS5.1 按 ISO-8859-1 编码中文
        $json = $Body | ConvertTo-Json -Depth 10 -Compress
        $params['Body'] = [System.Text.Encoding]::UTF8.GetBytes($json)
        $params['ContentType'] = 'application/json; charset=utf-8'
    }

    try {
        $resp = Invoke-WebRequest @params
        $text = ConvertFrom-Utf8Bytes -StreamOrString $resp.RawContentStream
        if (-not $text) { $text = $resp.Content }
        $obj = $null
        if ($text) { $obj = $text | ConvertFrom-Json }
        $script:LastError = ''
        return [pscustomobject]@{ Ok = $true; Status = [int]$resp.StatusCode; Body = $obj; Detail = '' }
    }
    catch {
        $status = 0
        $text = $_.Exception.Message
        # PS5.1 的 ErrorDetails.Message 通常就是响应正文，优先使用
        try { if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $text = $_.ErrorDetails.Message } } catch { }
        $webResp = $null
        try { $webResp = $_.Exception.Response } catch { }

        if ($null -ne $webResp) {
            try { $status = [int]$webResp.StatusCode } catch { }
            try {
                $stream = $webResp.GetResponseStream()
                if ($null -ne $stream) {
                    $reader = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::UTF8)
                    $body = $reader.ReadToEnd()
                    $reader.Close()
                    # 🚨 只有读到内容才覆盖，否则会把 Exception.Message 冲成空串
                    if ($body) { $text = $body }
                }
            }
            catch { }
        }
        $script:LastError = $text
        return [pscustomobject]@{ Ok = $false; Status = $status; Body = $null; Detail = $text }
    }
}

function Get-JwtPayload {
    param([Parameter(Mandatory)][string]$Token)
    $parts = $Token.Split('.')
    if ($parts.Count -lt 2) { throw 'Token 格式非法' }
    $p = $parts[1].Replace('-', '+').Replace('_', '/')
    switch ($p.Length % 4) {
        2 { $p += '==' }
        3 { $p += '=' }
    }
    $json = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($p))
    return ($json | ConvertFrom-Json)
}

function Write-Row {
    param(
        [string]$Id,
        [string]$Name,
        [string]$Expect,
        [string]$Actual,
        [bool]$Pass,
        [string]$Note = ''
    )
    $tag = 'FAIL'
    $color = 'Red'
    if ($Pass) { $tag = 'PASS'; $color = 'Green' }
    $line = '{0,-5} {1,-34} 预期:{2,-12} 实际:{3,-14} {4,-5} {5}' -f $Id, $Name, $Expect, $Actual, $tag, $Note
    Write-Host $line -ForegroundColor $color
}

function Write-Section {
    param([string]$Title)
    Write-Host ''
    Write-Host "---- $Title ----" -ForegroundColor Cyan
}

function Test-Health {
    $r = Invoke-Api -Method GET -Path '/health'
    if (-not $r.Ok) {
        Write-Host "无法连接后端 $($script:BaseUrl)" -ForegroundColor Red
        Write-Host '  请先在 backend 目录启动后端（注意需 Selector 事件循环 + UTF-8 输出）' -ForegroundColor Yellow
        Write-Host "  错误: $($r.Detail)" -ForegroundColor DarkGray
        return $false
    }
    Write-Host "后端在线: $($script:BaseUrl)   env=$($r.Body.env)" -ForegroundColor Green
    return $true
}
