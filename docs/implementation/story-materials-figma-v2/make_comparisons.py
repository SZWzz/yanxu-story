from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
base=Path(__file__).parent
font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',24)
for node in ('100-135','100-259'):
    before=Image.open(base/'before'/f'{node}.png').convert('RGB')
    after=Image.open(base/'screenshots'/f'{node}.png').convert('RGB')
    out=Image.new('RGB',(before.width+after.width, max(before.height,after.height)+56),(241,242,243))
    draw=ImageDraw.Draw(out)
    draw.text((24,12),'第一稿',font=font,fill=(31,33,36))
    draw.text((before.width+24,12),'图标导航与精修稿',font=font,fill=(31,33,36))
    out.paste(before,(0,56)); out.paste(after,(before.width,56))
    out.save(base/f'compare-{node}.png')
print('2 same-viewport comparisons saved')
