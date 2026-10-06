from pathlib import Path
import json
from PIL import Image, ImageDraw, ImageFont
base=Path(__file__).parent
data=json.loads((base/'inventory.json').read_text(encoding='utf-8'))
font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',14)
screens=data['screens']
for part in range((len(screens)+14)//15):
    rows=(len(screens[part*15:part*15+15])+4)//5
    sheet=Image.new('RGB',(1600,rows*270),(237,239,242))
    draw=ImageDraw.Draw(sheet)
    for j,item in enumerate(screens[part*15:part*15+15]):
        img=Image.open(base/item['screenshot']).convert('RGB')
        img.thumbnail((304,232))
        left=(j%5)*320+8+(304-img.width)//2
        top=(j//5)*270+8
        sheet.paste(img,(left,top))
        draw.text(((j%5)*320+8,(j//5)*270+244),f"{part*15+j+1:02} {item['role']} · {item['id']}",font=font,fill=(31,33,36))
    sheet.save(base/f'contact-{part+1:02}.png')
print(f'{len(screens)} screenshot files; {(len(screens)+14)//15} contact sheets')
