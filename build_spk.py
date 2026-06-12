import os
import tarfile
import gzip
import io
import shutil

build_dir = "spk_build"
output_spk = "ImouAudioControl.spk"

print("=========================================")
print("   Compiling Imou Audio Manager SPK     ")
print("=========================================")

# 1. Enforce Unix line endings (LF) on config and script files
print("[+] Ensuring Unix line endings on configs and scripts...")
text_files = [
    os.path.join(build_dir, "INFO"),
    os.path.join(build_dir, "conf", "privilege"),
    os.path.join(build_dir, "conf", "resource"),
    os.path.join(build_dir, "package", "ui", "config")
]
scripts_dir = os.path.join(build_dir, "scripts")
for f in os.listdir(scripts_dir):
    text_files.append(os.path.join(scripts_dir, f))

for file_path in text_files:
    if os.path.exists(file_path):
        with open(file_path, "rb") as f:
            content = f.read()
        # Replace CRLF with LF
        unix_content = content.replace(b"\r\n", b"\n")
        # Strip UTF-8 BOM if present (EF BB BF)
        if unix_content.startswith(b"\xef\xbb\xbf"):
            unix_content = unix_content[3:]
        with open(file_path, "wb") as f:
            f.write(unix_content)

# 2. Compress package/ folder content into package.tgz
print("[+] Compressing package files into package.tgz...")
package_tgz_path = os.path.join(build_dir, "package.tgz")
if os.path.exists(package_tgz_path):
    os.remove(package_tgz_path)

def make_executable(tarinfo):
    if tarinfo.name.endswith(".cgi") or tarinfo.name.endswith(".sh") or tarinfo.name.endswith(".py"):
        tarinfo.mode = 0o755
    else:
        tarinfo.mode = 0o644
    return tarinfo

with tarfile.open(package_tgz_path, "w:gz") as tar:
    package_dir = os.path.join(build_dir, "package")
    # Add files inside package folder recursively
    for root, dirs, files in os.walk(package_dir):
        for file in files:
            full_path = os.path.join(root, file)
            # Compute arcname relative to package/
            arcname = os.path.relpath(full_path, package_dir)
            tar.add(full_path, arcname=arcname, filter=make_executable)
print("    package.tgz created successfully.")

# 3. Assemble the final SPK archive
print("[+] Assembling final ImouAudioControl.spk...")
if os.path.exists(output_spk):
    os.remove(output_spk)

with tarfile.open(output_spk, "w", format=tarfile.USTAR_FORMAT) as tar:
    # Rule 1: INFO MUST be the first file in the archive
    info_path = os.path.join(build_dir, "INFO")
    info_stat = tar.gettarinfo(info_path, arcname="INFO")
    info_stat.mode = 0o644
    with open(info_path, "rb") as f:
        tar.addfile(info_stat, f)
        
    # Rule 2: Add conf/ privilege and resource
    conf_dir = os.path.join(build_dir, "conf")
    for f in sorted(os.listdir(conf_dir)):
        path = os.path.join(conf_dir, f)
        stat = tar.gettarinfo(path, arcname=f"conf/{f}")
        stat.mode = 0o644
        with open(path, "rb") as file_obj:
            tar.addfile(stat, file_obj)

    # Rule 3: Add scripts/ with executable permissions (0755)
    for f in sorted(os.listdir(scripts_dir)):
        path = os.path.join(scripts_dir, f)
        stat = tar.gettarinfo(path, arcname=f"scripts/{f}")
        stat.mode = 0o755  # FORCE EXECUTABLE!
        with open(path, "rb") as file_obj:
            tar.addfile(stat, file_obj)

    # Rule 4: Add package.tgz
    stat = tar.gettarinfo(package_tgz_path, arcname="package.tgz")
    stat.mode = 0o644
    with open(package_tgz_path, "rb") as f:
        tar.addfile(stat, f)

    # Rule 5: Add icons
    for icon_name in ["PACKAGE_ICON.PNG", "PACKAGE_ICON_256.PNG"]:
        path = os.path.join(build_dir, icon_name)
        if os.path.exists(path):
            stat = tar.gettarinfo(path, arcname=icon_name)
            stat.mode = 0o644
            with open(path, "rb") as f:
                tar.addfile(stat, f)

# Clean up local package.tgz
if os.path.exists(package_tgz_path):
    os.remove(package_tgz_path)

print("=========================================")
print(" SUCCESS: ImouAudioControl.spk created!")
print(" Output file: " + os.path.abspath(output_spk))
print("=========================================")
