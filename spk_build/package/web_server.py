import os
import json
import urllib.parse
import urllib.request
import http.server
import socketserver
import threading
import socket
import time
from imou_audio_control import (
    get_device_info, get_audio_configs, set_audio_config,
    send_soap_request, parse_xml_to_dict, get_media_url
)

PORT = 8088

# Try to find a writable persistent directory (for Synology DSM 7)
pkg_var = '/var/packages/ImouAudioControl/var'
if os.path.exists(pkg_var):
    DATA_FILE = os.path.join(pkg_var, 'cameras.json')
    SNAPSHOTS_DIR = os.path.join(pkg_var, 'snapshots')
else:
    DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cameras.json')
    SNAPSHOTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'snapshots')

if not os.path.exists(SNAPSHOTS_DIR):
    try:
        os.makedirs(SNAPSHOTS_DIR, exist_ok=True)
    except Exception as e:
        print("Error creating snapshots directory:", e)

# Lock for file writing and registry access
lock = threading.Lock()

def read_cameras():
    with lock:
        if not os.path.exists(DATA_FILE):
            return []
        try:
            with open(DATA_FILE, 'r') as f:
                return json.load(f)
        except Exception:
            return []

def write_cameras(cameras):
    with lock:
        try:
            with open(DATA_FILE, 'w') as f:
                json.dump(cameras, f, indent=2)
        except Exception as e:
            print("Error writing cameras registry:", e)

# Helper to check if a camera TCP port is open (extremely fast status check)
def check_tcp_port(ip, port, timeout=1.5):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((ip, int(port)))
        s.close()
        return True
    except Exception:
        return False

# Helper to fetch camera snapshot (direct CGI or ONVIF fallback)
def get_snapshot_uri_via_onvif(ip, port, username, password):
    media_url = get_media_url(ip, port, username, password)
    profiles_body = "<trt:GetProfiles />"
    profiles_xml = send_soap_request(media_url, username, password, profiles_body)
    
    profiles = parse_xml_to_dict(profiles_xml, "Profiles")
    if not profiles:
        raise RuntimeError("No media profiles found.")
        
    profile_token = profiles[0].get("token")
    if not profile_token:
        profile_token = parse_xml_to_dict(profiles_xml, "token")[0].text
        
    snapshot_body = f"""
    <trt:GetSnapshotUri>
      <trt:ProfileToken>{profile_token}</trt:ProfileToken>
    </trt:GetSnapshotUri>
    """
    snapshot_xml = send_soap_request(media_url, username, password, snapshot_body)
    uris = parse_xml_to_dict(snapshot_xml, "Uri")
    if uris:
        return uris[0].text
    raise RuntimeError("No snapshot URI found in ONVIF response.")

def fetch_camera_snapshot(ip, port, username, password, output_path):
    direct_url = f"http://{ip}:{port}/cgi-bin/snapshot.cgi?channel=1"
    
    passman = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    passman.add_password(None, direct_url, username, password)
    basic_handler = urllib.request.HTTPBasicAuthHandler(passman)
    digest_handler = urllib.request.HTTPDigestAuthHandler(passman)
    opener = urllib.request.build_opener(basic_handler, digest_handler)
    opener.addheaders = [('User-Agent', 'Mozilla/5.0')]
    
    try:
        with opener.open(direct_url, timeout=4) as response:
            with open(output_path, 'wb') as f:
                f.write(response.read())
            return True
    except Exception:
        pass
        
    try:
        snapshot_uri = get_snapshot_uri_via_onvif(ip, port, username, password)
        if "localhost" in snapshot_uri or "127.0.0.1" in snapshot_uri:
            snapshot_uri = snapshot_uri.replace("localhost", ip).replace("127.0.0.1", ip)
            
        passman.add_password(None, snapshot_uri, username, password)
        opener = urllib.request.build_opener(
            urllib.request.HTTPBasicAuthHandler(passman),
            urllib.request.HTTPDigestAuthHandler(passman)
        )
        opener.addheaders = [('User-Agent', 'Mozilla/5.0')]
        with opener.open(snapshot_uri, timeout=6) as response:
            with open(output_path, 'wb') as f:
                f.write(response.read())
            return True
    except Exception as e:
        print(f"Failed to fetch snapshot via ONVIF for {ip}: {e}")
        return False

# Enriches camera data with online status and system info
def check_camera_status(cam):
    ip = cam["ip"]
    port = int(cam.get("port", 80))
    username = cam["username"]
    password = cam["password"]
    
    is_open = check_tcp_port(ip, port)
    cam["online"] = is_open
    cam["encodings"] = []
    cam["lastSnapshot"] = 0
    
    snapshot_filename = f"{ip}.jpg"
    snapshot_path = os.path.join(SNAPSHOTS_DIR, snapshot_filename)
    
    if os.path.exists(snapshot_path):
        try:
            cam["lastSnapshot"] = int(os.path.getmtime(snapshot_path))
        except Exception:
            cam["lastSnapshot"] = 0
            
    if is_open:
        try:
            info = get_device_info(ip, port, username, password)
            cam["model"] = info.get("model", "Unknown")
            cam["manufacturer"] = info.get("manufacturer", "Unknown")
            cam["firmware"] = info.get("firmware", "Unknown")
            cam["serial"] = info.get("serial", "Unknown")
            
            try:
                _, configs = get_audio_configs(ip, port, username, password)
                cam["encodings"] = [cfg.get("encoding", "Unknown") for cfg in configs]
            except Exception:
                cam["encodings"] = []
                
            # Check if cache is expired (24h) or missing
            now = time.time()
            is_expired = (now - cam["lastSnapshot"]) > (24 * 3600)
            if not os.path.exists(snapshot_path) or is_expired:
                if fetch_camera_snapshot(ip, port, username, password, snapshot_path):
                    try:
                        cam["lastSnapshot"] = int(os.path.getmtime(snapshot_path))
                    except Exception:
                        cam["lastSnapshot"] = int(now)
        except Exception as e:
            cam["online"] = False
            cam["error"] = str(e)
    else:
        cam["model"] = cam.get("model", "Offline")
        cam["manufacturer"] = cam.get("manufacturer", "Offline")
        
    return cam

class CameraHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        # Allow CORS for local development
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        # Prevent caching for the web interface and API calls
        self.send_header('Cache-Control', 'no-store, no-cache, must-revalidate, max-age=0')
        self.send_header('Pragma', 'no-cache')
        self.send_header('Expires', '0')
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200, "OK")
        self.end_headers()

    def do_GET(self):
        parsed_path = urllib.parse.urlparse(self.path)
        
        if parsed_path.path == '/api/cameras':
            cameras = read_cameras()
            # Fetch statuses in parallel threads
            threads = []
            enriched_cameras = [None] * len(cameras)
            
            def worker(index, cam):
                enriched_cameras[index] = check_camera_status(cam.copy())
                
            for i, cam in enumerate(cameras):
                t = threading.Thread(target=worker, args=(i, cam))
                threads.append(t)
                t.start()
                
            for t in threads:
                t.join()
                
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(enriched_cameras).encode('utf-8'))
            
        elif parsed_path.path == '/api/cameras/config':
            # Get config details for a single camera
            query = urllib.parse.parse_qs(parsed_path.query)
            ip = query.get('ip', [None])[0]
            if not ip:
                self.send_error(400, "IP parameter required")
                return
                
            cameras = read_cameras()
            cam = next((c for c in cameras if c["ip"] == ip), None)
            if not cam:
                self.send_error(404, "Camera not found")
                return
                
            try:
                _, configs = get_audio_configs(cam["ip"], int(cam.get("port", 80)), cam["username"], cam["password"])
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": True, "configs": configs}).encode('utf-8'))
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode('utf-8'))
                
        elif parsed_path.path == '/api/cameras/snapshot':
            query = urllib.parse.parse_qs(parsed_path.query)
            ip = query.get('ip', [None])[0]
            if not ip:
                self.send_error(400, "IP parameter required")
                return
                
            snapshot_path = os.path.join(SNAPSHOTS_DIR, f"{ip}.jpg")
            if os.path.exists(snapshot_path):
                try:
                    with open(snapshot_path, 'rb') as f:
                        content = f.read()
                    self.send_response(200)
                    self.send_header('Content-type', 'image/jpeg')
                    self.send_header('Cache-Control', 'public, max-age=86400')
                    self.end_headers()
                    self.wfile.write(content)
                    return
                except Exception as e:
                    self.send_error(500, f"Error reading snapshot: {str(e)}")
                    return
            else:
                self.send_error(404, "Snapshot not found")
                return

        elif parsed_path.path == '/api/cameras/export':
            cameras = read_cameras()
            
            import csv
            import io
            
            f = io.StringIO()
            writer = csv.writer(f)
            writer.writerow(['ip', 'name', 'username', 'password', 'port'])
            
            for idx, cam in enumerate(cameras, 1):
                name = cam.get('name', '')
                if not name:
                    name = f"Camera {idx}"
                writer.writerow([
                    cam.get('ip', ''),
                    name,
                    cam.get('username', 'admin'),
                    cam.get('password', ''),
                    cam.get('port', 80)
                ])
                
            csv_data = f.getvalue()
            
            self.send_response(200)
            self.send_header('Content-type', 'text/csv')
            self.send_header('Content-Disposition', 'attachment; filename=cameras.csv')
            self.end_headers()
            self.wfile.write(csv_data.encode('utf-8'))
            
        else:
            # Serve static files (index.html, styles.css)
            super().do_GET()

    def do_POST(self):
        parsed_path = urllib.parse.urlparse(self.path)
        
        if parsed_path.path == '/api/cameras':
            # Add or Edit camera
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            try:
                data = json.loads(post_data.decode('utf-8'))
                ip = data.get('ip')
                name = data.get('name', '').strip()
                port = int(data.get('port', 80))
                username = data.get('username', 'admin')
                password = data.get('password')
                original_ip = data.get('originalIp')
                
                if not ip or not password:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b"Missing parameters")
                    return
                
                # Test connection first
                if not check_tcp_port(ip, port):
                    self.send_response(400)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": False, "error": "Cannot connect to camera IP/Port. Please check if camera is online."}).encode('utf-8'))
                    return
                
                # Fetch details to verify auth
                try:
                    info = get_device_info(ip, port, username, password)
                except Exception as e:
                    self.send_response(400)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": False, "error": f"Failed to authenticate/connect: {str(e)}"}).encode('utf-8'))
                    return
                
                cameras = read_cameras()
                
                if original_ip:
                    # Editing: find the record by its original IP
                    existing = next((c for c in cameras if c["ip"] == original_ip), None)
                    if existing:
                        existing["ip"] = ip
                        existing["name"] = name
                        existing["port"] = port
                        existing["username"] = username
                        existing["password"] = password
                        existing["model"] = info.get("model", "Unknown")
                    else:
                        # Fallback if original IP not found, update by IP or append
                        existing_by_ip = next((c for c in cameras if c["ip"] == ip), None)
                        if existing_by_ip:
                            existing_by_ip["name"] = name
                            existing_by_ip["port"] = port
                            existing_by_ip["username"] = username
                            existing_by_ip["password"] = password
                            existing_by_ip["model"] = info.get("model", "Unknown")
                        else:
                            cameras.append({
                                "ip": ip,
                                "name": name,
                                "port": port,
                                "username": username,
                                "password": password,
                                "model": info.get("model", "Unknown")
                            })
                else:
                    # Adding: check if already exists by IP, update if yes, else add
                    existing = next((c for c in cameras if c["ip"] == ip), None)
                    if existing:
                        existing["name"] = name
                        existing["port"] = port
                        existing["username"] = username
                        existing["password"] = password
                        existing["model"] = info.get("model", "Unknown")
                    else:
                        cameras.append({
                            "ip": ip,
                            "name": name,
                            "port": port,
                            "username": username,
                            "password": password,
                            "model": info.get("model", "Unknown")
                        })
                
                write_cameras(cameras)
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": True}).encode('utf-8'))
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode('utf-8'))
                
        elif parsed_path.path == '/api/cameras/fix':
            # Fix single camera to AAC
            query = urllib.parse.parse_qs(parsed_path.query)
            ip = query.get('ip', [None])[0]
            if not ip:
                self.send_error(400, "IP parameter required")
                return
                
            cameras = read_cameras()
            cam = next((c for c in cameras if c["ip"] == ip), None)
            if not cam:
                self.send_error(404, "Camera not found")
                return
                
            try:
                # Get encoder tokens
                _, configs = get_audio_configs(cam["ip"], int(cam.get("port", 80)), cam["username"], cam["password"])
                # Apply AAC updates to each configuration profile
                for cfg in configs:
                    set_audio_config(
                        cam["ip"], int(cam.get("port", 80)), cam["username"], cam["password"],
                        token=cfg["token"], encoding="AAC", bitrate=64, samplerate=16
                    )
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": True}).encode('utf-8'))
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode('utf-8'))

        elif parsed_path.path == '/api/cameras/mass-fix':
            # Fix all cameras in registry
            cameras = read_cameras()
            results = []
            
            def fix_worker(cam):
                ip = cam["ip"]
                try:
                    _, configs = get_audio_configs(ip, int(cam.get("port", 80)), cam["username"], cam["password"])
                    for cfg in configs:
                        set_audio_config(
                            ip, int(cam.get("port", 80)), cam["username"], cam["password"],
                            token=cfg["token"], encoding="AAC", bitrate=64, samplerate=16
                        )
                    results.append({"ip": ip, "success": True})
                except Exception as e:
                    results.append({"ip": ip, "success": False, "error": str(e)})
                    
            threads = []
            for cam in cameras:
                t = threading.Thread(target=fix_worker, args=(cam,))
                threads.append(t)
                t.start()
                
            for t in threads:
                t.join()
                
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True, "results": results}).encode('utf-8'))
            
        elif parsed_path.path == '/api/cameras/import':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length).decode('utf-8')
            
            import csv
            import io
            
            try:
                f = io.StringIO(post_data)
                reader = csv.DictReader(f)
                
                cameras = read_cameras()
                imported_count = 0
                
                for row in reader:
                    cleaned_row = {k.strip().lower() if k else '': v.strip() if v else '' for k, v in row.items()}
                    
                    ip = cleaned_row.get('ip')
                    name = cleaned_row.get('name', '').strip()
                    username = cleaned_row.get('username', 'admin')
                    password = cleaned_row.get('password')
                    port_str = cleaned_row.get('port', '80')
                    
                    if not ip or not password:
                        continue
                        
                    try:
                        port = int(port_str)
                    except ValueError:
                        port = 80
                        
                    existing = next((c for c in cameras if c["ip"] == ip), None)
                    if existing:
                        existing["name"] = name
                        existing["port"] = port
                        existing["username"] = username
                        existing["password"] = password
                    else:
                        cameras.append({
                            "ip": ip,
                            "name": name,
                            "port": port,
                            "username": username,
                            "password": password
                        })
                    imported_count += 1
                    
                write_cameras(cameras)
                
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": True, "imported_count": imported_count}).encode('utf-8'))
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode('utf-8'))
                
        else:
            self.send_response(404)
            self.end_headers()

    def do_DELETE(self):
        parsed_path = urllib.parse.urlparse(self.path)
        if parsed_path.path == '/api/cameras':
            query = urllib.parse.parse_qs(parsed_path.query)
            ip = query.get('ip', [None])[0]
            if not ip:
                self.send_error(400, "IP parameter required")
                return
                
            cameras = read_cameras()
            updated_cameras = [c for c in cameras if c["ip"] != ip]
            write_cameras(updated_cameras)
            
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True}).encode('utf-8'))
        else:
            self.send_response(404)
            self.end_headers()

# Set current working directory to package root to serve files correctly
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# Run Server
with socketserver.TCPServer(("", PORT), CameraHandler) as httpd:
    print(f"Serving Imou Camera Config Manager on port {PORT}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
