"""APV1 bounded, checksummed binary transport (shared with firmware)."""
import struct
MAGIC=b'APV1'
MAX=512
AGENT_CODEX,AGENT_ANTIGRAVITY=0,1
HELLO,START,AUDIO,END,QUOTA_REQUEST,PAGE,SELECT_AGENT,SUBMIT=range(1,9)
STATUS,QUOTA,IMAGE_BEGIN,IMAGE_CHUNK,IMAGE_END,ACK,PING,READY,TELEMETRY=range(128,137)
def checksum(data):
 h=2166136261
 for b in data:h=((h^b)*16777619)&0xffffffff
 return h
def encode(kind,seq=0,data=b''):
 if len(data)>MAX:raise ValueError('oversized frame')
 meta=struct.pack('<BIH',kind,seq,len(data))
 return MAGIC+meta+struct.pack('<I',checksum(meta+data))+data
class Parser:
 def __init__(self):self.buffer=bytearray()
 def feed(self,data):
  self.buffer.extend(data);out=[]
  while True:
   pos=self.buffer.find(MAGIC)
   if pos<0:
    self.buffer=self.buffer[-3:];break
   if pos:del self.buffer[:pos]
   if len(self.buffer)<15:break
   kind,seq,n=struct.unpack_from('<BIH',self.buffer,4)
   if n>MAX:del self.buffer[0];continue
   if len(self.buffer)<15+n:break
   body=bytes(self.buffer[15:15+n]);h=struct.unpack_from('<I',self.buffer,11)[0]
   if checksum(self.buffer[4:11]+body)!=h:del self.buffer[0];continue
   out.append((kind,seq,body));del self.buffer[:15+n]
  return out
