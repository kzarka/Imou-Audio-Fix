import os
import sys
import argparse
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
    
    with urllib.request.urlopen(req, timeout=5) as response:
        return response.read().decode('utf-8')

def parse_xml_to_dict(xml_str, local_name):
    root = ET.fromstring(xml_str)
    results = []
    for elem in root.iter():
        if elem.tag.endswith('}' + local_name) or elem.tag == local_name:
            results.append(elem)
    return results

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

def get_snapshot_uri_via_onvif(ip, port, username, password):
    print("[+] Querying media service capabilities...")
    media_url = get_media_url(ip, port, username, password)
    print(f"    Media service endpoint: {media_url}")
    
    print("[+] Retrieving media profiles...")
    profiles_body = "<trt:GetProfiles />"
    profiles_xml = send_soap_request(media_url, username, password, profiles_body)
    
    # Parse profiles
    profiles = parse_xml_to_dict(profiles_xml, "Profiles")
    if not profiles:
        raise RuntimeError("No media profiles found on the camera.")
        
    # Get first profile token attribute
    profile_token = profiles[0].get("token")
    if not profile_token:
        # Fallback to tag contents if attribute is not there
        profile_token = parse_xml_to_dict(profiles_xml, "token")[0].text
        
    print(f"    Selected profile token: {profile_token}")
    
    print("[+] Querying snapshot URI...")
    snapshot_body = f"""
    <trt:GetSnapshotUri>
      <trt:ProfileToken>{profile_token}</trt:ProfileToken>
    </trt:GetSnapshotUri>
    """
    snapshot_xml = send_soap_request(media_url, username, password, snapshot_body)
    uris = parse_xml_to_dict(snapshot_xml, "Uri")
    if uris:
        return uris[0].text
    raise RuntimeError("Failed to retrieve snapshot URI from SOAP response.")

def download_image(url, username, password, output_path):
    print(f"[+] Downloading snapshot image from: {url}")
    
    # Configure Digest and Basic Authentication password manager
    passman = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    passman.add_password(None, url, username, password)
    
    basic_handler = urllib.request.HTTPBasicAuthHandler(passman)
    digest_handler = urllib.request.HTTPDigestAuthHandler(passman)
    opener = urllib.request.build_opener(basic_handler, digest_handler)
    opener.addheaders = [('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)')]
    
    try:
        with opener.open(url, timeout=10) as response:
            img_data = response.read()
            with open(output_path, 'wb') as f:
                f.write(img_data)
        print(f"[+] Success! Image saved to {os.path.abspath(output_path)} ({len(img_data)} bytes)")
        return True
    except Exception as e:
        print(f"[-] Failed to download snapshot from URI: {e}")
        return False

def main():
    parser = argparse.ArgumentParser(description="Capture snapshot image from an ONVIF / Dahua / Imou IP Camera.")
    parser.add_argument("-ip", "--ip", required=True, help="IP address of the camera.")
    parser.add_argument("-port", "--port", type=int, default=80, help="HTTP/ONVIF port of the camera (default: 80).")
    parser.add_argument("-u", "--username", default="admin", help="Login username (default: admin).")
    parser.add_argument("-p", "--password", required=True, help="Safety code / login password of the camera.")
    parser.add_argument("-o", "--output", default="snapshot.jpg", help="Output filepath for the JPEG image (default: snapshot.jpg).")
    
    args = parser.parse_args()
    
    # Option 1: Direct Dahua/Imou snapshot URL
    direct_snapshot_url = f"http://{args.ip}:{args.port}/cgi-bin/snapshot.cgi?channel=1"
    print(f"[+] Trying direct snapshot CGI first...")
    if download_image(direct_snapshot_url, args.username, args.password, args.output):
        return
        
    # Option 2: Fallback to ONVIF protocol query
    print("[-] Direct CGI failed. Querying camera via ONVIF...")
    try:
        snapshot_uri = get_snapshot_uri_via_onvif(args.ip, args.port, args.username, args.password)
        # Fix cases where URL might return localhost/local hostname inside the camera
        if "localhost" in snapshot_uri or "127.0.0.1" in snapshot_uri:
            snapshot_uri = snapshot_uri.replace("localhost", args.ip).replace("127.0.0.1", args.ip)
        
        if download_image(snapshot_uri, args.username, args.password, args.output):
            return
    except Exception as e:
        print(f"[-] ONVIF query failed: {e}")
        
    print("[-] Error: Unable to capture snapshot from camera.")
    sys.exit(1)

if __name__ == "__main__":
    main()
