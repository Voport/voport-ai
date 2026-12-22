from pathlib import Path
from codex_client import Codex
c=Codex(Path(__file__).resolve().parents[1]/'conversation')
try:
 print(c.chat('这是一条 USB 语音终端连通性测试。请只回复：连接成功。'))
finally:c.close()
