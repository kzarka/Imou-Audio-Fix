# Imou Audio Manager (Synology DSM 7 Package)

A native Synology DSM 7 compatible application designed to manage, configure, and force Dahua and Imou IP cameras to use standard **AAC** audio format programmatically via the ONVIF protocol. This resolves compatibility issues with Synology Surveillance Station (which requires AAC format to play or record camera audio).

---

## 🚀 Key Features

* **Real-Time Codec Display:** Identifies active audio codecs on camera dashboard cards (badges color-coded: green for `AAC`, orange for formats like `G711` or `PCM`).
* **24h Cached Snapshot Previews:** Automatically queries camera viewport snapshot images using ONVIF / CGI with 24-hour caching to optimize performance.
* **Add/Edit Modal Flow:** Manage camera registries (IP, name, credentials) inside clean, modern modal dialogs.
* **Mass Audio Configuration:** Force all registered online cameras to update their configuration profiles to AAC (64 kbps, 16 kHz) with a single click.
* **CSV Bulk Import/Export:** Import and export your entire camera fleet database as a CSV, matching records by `ip` as the key.
* **DSM Task Scheduler Integration:** Supports automated periodic corrections using native Synology task scripts.

---

## 📦 Installation on Synology NAS

1. **Build or Download the SPK:**
   Locate the compiled package file: `ImouAudioControl.spk`.
2. **Manual Install in DSM:**
   - Open **Package Center** in Synology DSM (version 7.0 or higher).
   - Click **Manual Install** in the top-right corner.
   - Click **Browse** and select the `ImouAudioControl.spk` archive, then click **Next**.
3. **Accept Unknown Publisher Warning:**
   - Click **Agree** or **Install Anyway** when prompted (the package is built locally and is unsigned).
4. **Complete Installation:**
   - Ensure the check box **"Run after installation"** is checked.
   - Click **Done**. The application runs on port `8088` as package user `sc-ImouAudioControl`.

---

## 🖥️ Usage Guide

### 1. Opening the Dashboard
- In DSM, open the **Main Menu** (top-left drawer) and click the **Imou Audio Manager** icon.
- Alternatively, open a browser tab and navigate directly to:
  `http://<YOUR_NAS_IP>:8088/`

### 2. Registering Cameras
- Click **Add Camera** in the top header.
- Enter your camera details:
  - **Nickname (optional):** A label like `Front Gate` or `Living Room`.
  - **IP Address:** Camera's local network IP.
  - **Port:** HTTP connection port (default is `80`).
  - **Username:** Login username (default is `admin`).
  - **Password:** Login password (on Imou cameras, this is printed on the sticker label as the **Safety Code**).
- Click **Save**. The camera card will appear in the grid. If online, its manufacturer, firmware, serial number, and active codecs will load alongside a snapshot preview.

### 3. Editing Camera Configurations
- Click the **Edit** button (pencil icon) in the footer of any camera card.
- Modify credentials, port, or IP and click **Save**. The backend updates the matching registry using the camera's original IP as a merge key without duplicating.

### 4. Fixing Camera Audio to AAC
- **Single Camera:** Click the **Fix Audio** button on a camera card.
- **Mass Configuration:** Click **Mass Fix All to AAC** in the header.
- **Result:** The package configures the camera's audio profiles to **AAC** format (Bitrate: `64 kbps`, Sample Rate: `16 kHz`) and triggers a soft reboot of the camera's audio subsystem to apply the change.

---

## 📄 Bulk Actions via CSV Import/Export

For larger setups, you can manage your camera database using a spreadsheet editor:

### Exporting Cameras
- Click **Export CSV** in the header.
- A file named `cameras.csv` will download.
- Unnamed cameras will be pre-filled as `Camera {index}` (e.g. `Camera 1`, `Camera 2`).

### CSV Template Format
Ensure your CSV uses the following column headers:
```csv
ip,name,username,password,port
192.168.1.20,Garage View,admin,SafetyCode222,80
```

### Importing Cameras
- Click **Import CSV** in the header and select your CSV file.
- The server will process the rows:
  - **If the IP already exists:** The camera's custom name, credentials, and port are updated.
  - **If the IP is new:** The camera is added to the database.
- Once finished, the dashboard updates and begins checking online statuses.

---

## ⏰ Automated Task Scheduling (Synology Control Panel)

Imou cameras sometimes revert their configuration parameters after a hard reboot or firmware update. You can configure Synology to periodically force all cameras back to AAC:

1. Open **Control Panel** in DSM and navigate to **Task Scheduler**.
2. Click **Create** -> **Scheduled Task** -> **User-defined script**.
3. Under **General Settings**, name the task (e.g., `Imou Auto-Fix`) and select user `root` or `sc-ImouAudioControl`.
4. Under **Schedule**, configure it to repeat at your preferred frequency (e.g., every 1 hour, or daily at midnight).
5. Under **Task Settings** -> **User-defined script**, paste the following script:
   ```bash
   curl -X POST http://localhost:8088/api/cameras/mass-fix
   ```
6. Click **OK** and save. The NAS will now trigger the auto-fix sweep automatically in the background.
