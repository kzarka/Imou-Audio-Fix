<#
.SYNOPSIS
    Dahua & Imou Camera Audio Manager via ONVIF Protocol.
.DESCRIPTION
    A utility to query and update audio encoder configuration settings (e.g., G711, AAC, PCM) 
    on Imou and Dahua IP cameras using native ONVIF SOAP requests over HTTP Port 80.
    Authenticates securely using ONVIF WS-Security (UsernameToken).
.PARAMETER IP
    The IP address of the camera.
.PARAMETER Username
    The login username (default is "admin").
.PARAMETER Password
    The login password (often printed on the camera label/sticker as "Safety Code").
.PARAMETER Action
    The action to perform: GetInfo, GetConfig, SetConfig, Interactive.
.PARAMETER Token
    The target audio encoder configuration token (e.g., "AudioEncoder000", "AudioEncoder001").
.PARAMETER Encoding
    The target audio format (e.g., "AAC", "G711", "G726", "PCM").
.PARAMETER Bitrate
    The audio bitrate in kbps (e.g., 32, 64).
.PARAMETER SampleRate
    The sampling rate in kHz (e.g., 8, 16, 32, 48).
.EXAMPLE
    .\imou_audio_control.ps1 -IP "192.168.1.19" -Password "L280E065" -Action GetConfig
.EXAMPLE
    .\imou_audio_control.ps1 -IP "192.168.1.19" -Password "L280E065" -Action SetConfig -Token "AudioEncoder000" -Encoding "AAC" -Bitrate 64 -SampleRate 16
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory=$false)]
    [string]$IP,

    [Parameter(Mandatory=$false)]
    [string]$Username = "admin",

    [Parameter(Mandatory=$false)]
    [string]$Password,

    [Parameter(Mandatory=$false)]
    [ValidateSet("GetInfo", "GetConfig", "SetConfig", "Interactive")]
    [string]$Action = "Interactive",

    [Parameter(Mandatory=$false)]
    [string]$Token = "AudioEncoder000",

    [Parameter(Mandatory=$false)]
    [string]$Encoding,

    [Parameter(Mandatory=$false)]
    [int]$Bitrate,

    [Parameter(Mandatory=$false)]
    [int]$SampleRate
)

# Helper function to generate ONVIF WS-Security Header (UsernameToken Digest)
function Get-WSSecurityHeader {
    param($user, $pass)
    $nonceBytes = New-Object Byte[] 16
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($nonceBytes)
    $nonceB64 = [Convert]::ToBase64String($nonceBytes)
    
    $created = [DateTime]::UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.fffZ")
    
    $createdBytes = [System.Text.Encoding]::UTF8.GetBytes($created)
    $passwordBytes = [System.Text.Encoding]::UTF8.GetBytes($pass)
    
    $combinedBytes = New-Object Byte[] ($nonceBytes.Length + $createdBytes.Length + $passwordBytes.Length)
    [Array]::Copy($nonceBytes, 0, $combinedBytes, 0, $nonceBytes.Length)
    [Array]::Copy($createdBytes, 0, $combinedBytes, $nonceBytes.Length, $createdBytes.Length)
    [Array]::Copy($passwordBytes, 0, $combinedBytes, ($nonceBytes.Length + $createdBytes.Length), $passwordBytes.Length)
    
    $sha1 = [System.Security.Cryptography.SHA1]::Create()
    $digestBytes = $sha1.ComputeHash($combinedBytes)
    $passwordDigest = [Convert]::ToBase64String($digestBytes)
    
    return @"
    <Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">
      <UsernameToken>
        <Username>$user</Username>
        <Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">$passwordDigest</Password>
        <Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">$nonceB64</Nonce>
        <Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">$created</Created>
      </UsernameToken>
    </Security>
"@
}

# Helper to send ONVIF SOAP requests
function Send-SOAPRequest {
    param(
        [string]$Url,
        [string]$SoapBody
    )

    $authHeader = Get-WSSecurityHeader -user $global:Username -pass $global:Password
    $soapEnvelope = @"
<?xml version="1.0" encoding="utf-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" 
            xmlns:tds="http://www.onvif.org/ver10/device/wsdl" 
            xmlns:trt="http://www.onvif.org/ver10/media/wsdl" 
            xmlns:tt="http://www.onvif.org/ver10/schema">
  <s:Header>
    $authHeader
  </s:Header>
  <s:Body>
    $SoapBody
  </s:Body>
</s:Envelope>
"@

    try {
        $response = Invoke-RestMethod -Uri $Url -Method Post -Body $soapEnvelope -ContentType "application/soap+xml; charset=utf-8" -TimeoutSec 8
        return $response
    }
    catch {
        Write-Error "Request failed."
        if ($_.Exception.Response) {
            $reader = New-Object System.IO.StreamReader($_.Exception.Response.GetResponseStream())
            $errBody = $reader.ReadToEnd()
            Write-Error $errBody
        } else {
            Write-Error $_.Exception.Message
        }
        return $null
    }
}

# 1. Action: Get Device Information
function Get-DeviceInfo {
    Write-Host "`n[+] Fetching Device Information..." -ForegroundColor Cyan
    $url = "http://$($global:IP)/onvif/device_service"
    $soapBody = "<tds:GetDeviceInformation />"
    $response = Send-SOAPRequest -Url $url -SoapBody $soapBody
    if ($response) {
        $info = $response.Envelope.Body.GetDeviceInformationResponse
        $info | Out-String | Write-Host -ForegroundColor White
    }
}

# 2. Action: Discover Media Service Endpoint URL
function Get-MediaServiceUrl {
    $url = "http://$($global:IP)/onvif/device_service"
    $soapBody = @"
    <tds:GetCapabilities>
      <tds:Category>Media</tds:Category>
    </tds:GetCapabilities>
"@
    $response = Send-SOAPRequest -Url $url -SoapBody $soapBody
    if ($response) {
        return $response.Envelope.Body.GetCapabilitiesResponse.Capabilities.Media.XAddr
    }
    return "http://$($global:IP)/onvif/media_service"
}

# 3. Action: Get Audio Configurations
function Get-AudioConfig {
    Write-Host "`n[+] Fetching Current Audio Encoder Configurations..." -ForegroundColor Cyan
    $mediaUrl = Get-MediaServiceUrl
    $soapBody = "<trt:GetAudioEncoderConfigurations />"
    $response = Send-SOAPRequest -Url $mediaUrl -SoapBody $soapBody
    if ($response) {
        $configs = $response.Envelope.Body.GetAudioEncoderConfigurationsResponse.Configurations
        if ($configs) {
            $configs | Out-String | Write-Host -ForegroundColor White
            return $configs
        } else {
            Write-Host "No audio configurations returned by camera." -ForegroundColor Yellow
        }
    }
    return $null
}

# 4. Action: Set Audio Encoder Configuration
function Set-AudioConfig {
    param(
        [string]$targetToken,
        [string]$targetEncoding,
        [int]$targetBitrate,
        [int]$targetSampleRate
    )

    # First fetch current configs to verify token, Name, and UseCount
    $mediaUrl = Get-MediaServiceUrl
    $soapBody = "<trt:GetAudioEncoderConfigurations />"
    $response = Send-SOAPRequest -Url $mediaUrl -SoapBody $soapBody
    if (-not $response) { return }

    $configs = $response.Envelope.Body.GetAudioEncoderConfigurationsResponse.Configurations
    $matchedConfig = $null
    
    if ($configs -is [array]) {
        foreach ($c in $configs) {
            if ($c.token -eq $targetToken) {
                $matchedConfig = $c
                break
            }
        }
    } else {
        if ($configs.token -eq $targetToken) {
            $matchedConfig = $configs
        }
    }

    if (-not $matchedConfig) {
        Write-Host "Error: Configuration token '$targetToken' was not found on this camera." -ForegroundColor Red
        return
    }

    # Extract required fields or fall back to parameters
    $cfgName = $matchedConfig.Name
    $cfgUseCount = $matchedConfig.UseCount
    
    $enc = if ([string]::IsNullOrEmpty($targetEncoding)) { $matchedConfig.Encoding } else { $targetEncoding }
    $bit = if ($targetBitrate -le 0) { $matchedConfig.Bitrate } else { $targetBitrate }
    $samp = if ($targetSampleRate -le 0) { $matchedConfig.SampleRate } else { $targetSampleRate }

    Write-Host "`n[+] Modifying Configuration '$targetToken'..." -ForegroundColor Cyan
    Write-Host "Name: $cfgName | UseCount: $cfgUseCount" -ForegroundColor Gray
    Write-Host "New Settings -> Encoding: $enc | Bitrate: $bit kbps | SampleRate: $samp kHz" -ForegroundColor White

    $setBody = @"
    <trt:SetAudioEncoderConfiguration>
      <trt:Configuration token="$targetToken">
        <tt:Name>$cfgName</tt:Name>
        <tt:UseCount>$cfgUseCount</tt:UseCount>
        <tt:Encoding>$enc</tt:Encoding>
        <tt:Bitrate>$bit</tt:Bitrate>
        <tt:SampleRate>$samp</tt:SampleRate>
      </trt:Configuration>
      <trt:ForcePersistence>true</trt:ForcePersistence>
    </trt:SetAudioEncoderConfiguration>
"@

    $response2 = Send-SOAPRequest -Url $mediaUrl -SoapBody $setBody
    if ($response2) {
        Write-Host "Configuration updated successfully!" -ForegroundColor Green
    }
}

# Interactive Mode
function Show-InteractiveMenu {
    Write-Host "=========================================" -ForegroundColor Green
    Write-Host "    Imou Camera Audio Config via ONVIF   " -ForegroundColor Green
    Write-Host "=========================================" -ForegroundColor Green
    
    if ([string]::IsNullOrEmpty($global:IP)) {
        $global:IP = Read-Host "Enter Camera IP Address (e.g. 192.168.1.19)"
    }
    
    if ([string]::IsNullOrEmpty($global:Username)) {
        $global:Username = Read-Host "Enter Username [admin]"
        if ([string]::IsNullOrEmpty($global:Username)) { $global:Username = "admin" }
    }
    
    if ([string]::IsNullOrEmpty($global:Password)) {
        $global:Password = Read-Host -AsSecureString "Enter Password / Safety Code"
        $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($global:Password)
        $global:Password = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    }

    $menuLoop = $true
    while ($menuLoop) {
        Write-Host "`n--- Actions Menu ---" -ForegroundColor Yellow
        Write-Host "1. Get Device Info"
        Write-Host "2. Get Current Audio Encoder Configurations"
        Write-Host "3. Change Audio Encoding Format (AAC, G711, PCM)"
        Write-Host "4. Exit"
        
        $choice = Read-Host "Enter choice [1-4]"
        switch ($choice) {
            "1" { Get-DeviceInfo }
            "2" { [void](Get-AudioConfig) }
            "3" {
                $configs = Get-AudioConfig
                if ($configs) {
                    $tToken = Read-Host "Enter token to modify (e.g., AudioEncoder000)"
                    $tEnc = Read-Host "Enter encoding format (AAC / G711 / PCM)"
                    $tBit = Read-Host "Enter bitrate in kbps (e.g., 32, 64)"
                    $tSamp = Read-Host "Enter sampling rate in kHz (e.g., 8, 16, 32)"
                    
                    Set-AudioConfig -targetToken $tToken -targetEncoding $tEnc -targetBitrate [int]$tBit -targetSampleRate [int]$tSamp
                }
            }
            "4" {
                $menuLoop = $false
                Write-Host "Exiting. Thank you!" -ForegroundColor Green
            }
            default { Write-Host "Invalid choice, please select 1-7." -ForegroundColor Red }
        }
    }
}

# Main Script Flow
$global:IP = $IP
$global:Username = $Username
$global:Password = $Password

if ([string]::IsNullOrEmpty($global:IP) -and $Action -ne "Interactive") {
    Write-Host "Error: -IP parameter is required unless running in Interactive mode." -ForegroundColor Red
    Exit 1
}

switch ($Action) {
    "Interactive" {
        Show-InteractiveMenu
    }
    "GetInfo" {
        Get-DeviceInfo
    }
    "GetConfig" {
        [void](Get-AudioConfig)
    }
    "SetConfig" {
        if ([string]::IsNullOrEmpty($Encoding)) {
            Write-Host "Error: -Encoding is required for SetConfig (e.g., -Encoding 'AAC')." -ForegroundColor Red
            Exit 1
        }
        Set-AudioConfig -targetToken $Token -targetEncoding $Encoding -targetBitrate $Bitrate -targetSampleRate $SampleRate
    }
}
