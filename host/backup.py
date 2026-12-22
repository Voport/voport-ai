"""Back up via esptool's CLI, keeping the original app stopped until verification."""
import argparse,hashlib,json,os,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
from serial.tools import list_ports
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--serial-number',required=True);p.add_argument('--output',required=True,type=Path);a=p.parse_args()
ports=[p for p in list_ports.comports() if p.vid==0x303a and (p.serial_number or '').lower()==a.serial_number.lower()]
if len(ports)!=1:raise SystemExit('Target device not uniquely identified')
if a.output.exists():raise SystemExit('Refusing to overwrite an existing backup')
os.umask(0o077);a.output.parent.mkdir(parents=True,exist_ok=True)
base=[sys.executable,'-m','esptool','--chip','esp32c3','--port',ports[0].device,'--baud','460800']
subprocess.run(base+['--after','no_reset','read_flash','0','0x800000',str(a.output)],check=True)
subprocess.run(base+['--before','no_reset','--after','hard_reset','verify_flash','0',str(a.output)],check=True)
data=a.output.read_bytes()
if len(data)!=0x800000:raise SystemExit('Unexpected backup size')
m={'created_at':datetime.now(timezone.utc).isoformat(),'chip':'ESP32-C3','usb_serial':a.serial_number,'bytes':len(data),'flash_offset':0,'sha256':hashlib.sha256(data).hexdigest(),'md5':hashlib.md5(data).hexdigest(),'device_md5_verified':True,'file':a.output.name,'restore_scope':'Entire 8 MB Flash; firmware and stored data. eFuses excluded.'}
a.output.with_suffix('.manifest.json').write_text(json.dumps(m,indent=2)+'\n')
print('Backup and device digest verified:',m['sha256'])
