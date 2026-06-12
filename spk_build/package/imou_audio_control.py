import os
import base64
import hashlib
from datetime import datetime, timezone
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET

def generate_ws_security_header(username, password):
    nonce_bytes = os.urandom(16)
    nonce_b64 = base64.b64encode(nonce_bytes).decode('utf-8')
    created = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'
    
    hasher = hashlib.sha1()
    hasher.update(nonce_bytes + created.encode('utf-8') + password.encode('utf-8'))
    password_digest = base64.b64encode(hasher.digest()).decode('utf-8')
    
    header = f"""
    <Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">
      <UsernameToken>
        <Username>{username}</Username>
        <Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">{password_digest}</Password>
        <Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">{nonce_b64}</Nonce>
        <Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{created}</Created>
      </UsernameToken>
    </Security>
    """
    return header

def send_soap_request(url, username, password, body):
    auth_header = generate_ws_security_header(username, password)
    envelope = f"""<?xml version="1.0" encoding="utf-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" 
            xmlns:tds="http://www.onvif.org/ver10/device/wsdl" 
            xmlns:trt="http://www.onvif.org/ver10/media/wsdl" 
            xmlns:tt="http://www.onvif.org/ver10/schema">
  <s:Header>
    {auth_header}
  </s:Header>
  <s:Body>
    {body}
  </s:Body>
</s:Envelope>"""
    
    data = envelope.encode('utf-8')
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/soap+xml; charset=utf-8"},
        method="POST"
    )
    
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        err_body = e.read().decode('utf-8')
        raise RuntimeError(f"HTTP Error {e.code}: {err_body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error: {e.reason}") from e

def parse_xml_to_dict(xml_str, local_name):
    root = ET.fromstring(xml_str)
    results = []
    for elem in root.iter():
        if elem.tag.endswith('}' + local_name) or elem.tag == local_name:
            results.append(elem)
    return results

def get_device_info(ip, port, username, password):
    url = f"http://{ip}:{port}/onvif/device_service"
    body = "<tds:GetDeviceInformation />"
    response_xml = send_soap_request(url, username, password, body)
    
    manufacturer = parse_xml_to_dict(response_xml, "Manufacturer")
    model = parse_xml_to_dict(response_xml, "Model")
    firmware = parse_xml_to_dict(response_xml, "FirmwareVersion")
    serial = parse_xml_to_dict(response_xml, "SerialNumber")
    
    return {
        "manufacturer": manufacturer[0].text if manufacturer else "Unknown",
        "model": model[0].text if model else "Unknown",
        "firmware": firmware[0].text if firmware else "Unknown",
        "serial": serial[0].text if serial else "Unknown"
    }

def get_media_url(ip, port, username, password):
    url = f"http://{ip}:{port}/onvif/device_service"
    body = """
    <tds:GetCapabilities>
      <tds:Category>Media</tds:Category>
    </tds:GetCapabilities>
    """
    response_xml = send_soap_request(url, username, password, body)
    elements = parse_xml_to_dict(response_xml, "XAddr")
    if elements:
        return elements[0].text
    return f"http://{ip}:{port}/onvif/media_service"

def get_audio_configs(ip, port, username, password):
    media_url = get_media_url(ip, port, username, password)
    body = "<trt:GetAudioEncoderConfigurations />"
    response_xml = send_soap_request(media_url, username, password, body)
    
    configs = parse_xml_to_dict(response_xml, "Configurations")
    parsed_configs = []
    
    for cfg in configs:
        token = cfg.get("token")
        name = ""
        use_count = ""
        encoding = ""
        bitrate = ""
        samplerate = ""
        
        for child in cfg:
            tag = child.tag.split("}")[-1]
            if tag == "Name":
                name = child.text
            elif tag == "UseCount":
                use_count = child.text
            elif tag == "Encoding":
                encoding = child.text
            elif tag == "Bitrate":
                bitrate = child.text
            elif tag == "SampleRate":
                samplerate = child.text
        
        parsed_configs.append({
            "token": token,
            "name": name,
            "use_count": use_count,
            "encoding": encoding,
            "bitrate": bitrate,
            "samplerate": samplerate
        })
    return media_url, parsed_configs

def set_audio_config(ip, port, username, password, token, encoding, bitrate, samplerate):
    media_url, configs = get_audio_configs(ip, port, username, password)
    matched = None
    for cfg in configs:
        if cfg["token"] == token:
            matched = cfg
            break
            
    if not matched:
        raise ValueError(f"Configuration token '{token}' not found on camera.")
        
    cfg_name = matched["name"]
    cfg_use_count = matched["use_count"]
    
    enc = encoding if encoding else matched["encoding"]
    bit = bitrate if bitrate else matched["bitrate"]
    samp = samplerate if samplerate else matched["samplerate"]
    
    body = f"""
    <trt:SetAudioEncoderConfiguration>
      <trt:Configuration token="{token}">
        <tt:Name>{cfg_name}</tt:Name>
        <tt:UseCount>{cfg_use_count}</tt:UseCount>
        <tt:Encoding>{enc}</tt:Encoding>
        <tt:Bitrate>{bit}</tt:Bitrate>
        <tt:SampleRate>{samp}</tt:SampleRate>
      </trt:Configuration>
      <trt:ForcePersistence>true</trt:ForcePersistence>
    </trt:SetAudioEncoderConfiguration>
    """
    send_soap_request(media_url, username, password, body)
    return True
