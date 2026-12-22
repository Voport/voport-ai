"""Rasterize Chinese on macOS; board only receives 1-bit pages, never fonts."""
from PIL import Image,ImageDraw,ImageFont
from pathlib import Path
from fontTools.ttLib import TTFont
FONT='/System/Library/Fonts/Supplemental/Arial Unicode.ttf'
W,H=208,176
class Renderer:
 def __init__(self):
  self.font=ImageFont.truetype(FONT,16)
  with TTFont(FONT,lazy=True) as font:self.coverage=set(font.getBestCmap())
 def pages(self,text):
  text=''.join(c if c in '\n\r' or ord(c) in self.coverage else f'[U+{ord(c):04X}]' for c in text)
  lines=[]
  for para in text.replace('\r','').split('\n'):
   line=''
   for char in para:
    if self.font.getlength(line+char)>W and line:lines.append(line);line=''
    line+=char
   lines.append(line)
  pages=[]
  for i in range(0,len(lines),7):
   im=Image.new('1',(W,H),0);d=ImageDraw.Draw(im)
   for j,line in enumerate(lines[i:i+7]):d.text((0,j*24-2),line,font=self.font,fill=1)
   pages.append(im.tobytes())
  return pages or [bytes(W*H//8)]
 def preview(self,data,path):Image.frombytes('1',(W,H),data).resize((W*3,H*3)).save(path)
