"""Restore the verified full-flash backup only when explicitly invoked."""
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
from serial.tools import list_ports
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--restore-original',action='store_true');a=p.parse_args()
m=json.loads((ROOT/'backups/manifest.json').read_text());image=ROOT/'backups'/m['file']
if not m['device_md5_verified'] or image.stat().st_size!=0x800000 or hashlib.sha256(image.read_bytes()).hexdigest()!=m['sha256']:raise SystemExit('Backup verification failed')
ports=[p for p in list_ports.comports() if p.vid==0x303a and (p.serial_number or '').lower()==m['usb_serial'].lower()]
if len(ports)!=1:raise SystemExit('Original device not uniquely identified')
print('Verified backup:',image,'\nTarget:',ports[0].device,'\nRestores all 8 MB, replacing current firmware and stored data.')
if not a.restore_original:raise SystemExit('Inspection only. Pass --restore-original to write this exact backup.')
subprocess.run([sys.executable,'-m','esptool','--chip','esp32c3','--port',ports[0].device,'--baud','460800','write_flash','0',str(image)],check=True)
