"""Read numeric upgrade-layout resources; never execute the game's XAML."""
import math
import xml.etree.ElementTree as ET

XAML = '{http://schemas.microsoft.com/winfx/2006/xaml}'


def read_upgrade_ui(shared, kit):
    def parse(data):
        if len(data)>1_000_000 or b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
            raise ValueError('Unsupported UI resource')
        return ET.fromstring(data)
    def tag(node):return node.tag.rsplit('}',1)[-1]
    def keyed(root,key):
        found=[n for n in root.iter() if n.get(XAML+'Key')==key]
        if len(found)!=1:raise ValueError('Missing or ambiguous UI resource: '+key)
        return found[0]
    def numeric(value):
        n=float(value)
        if not math.isfinite(n) or not 0<=n<=1000:raise ValueError('Invalid UI dimension')
        return n
    def margin(value):
        values=[numeric(v) for v in value.split(',')]
        if len(values)==1:values*=4
        if len(values)!=4:raise ValueError('Unsupported UI margin')
        return values
    shared,kit=parse(shared),parse(kit)
    style=keyed(shared,'H_Style_TemplatedElement_Basket')
    block=keyed(style,'H_Template_Basket_Block')
    text=[n for n in block.iter() if tag(n)=='FZTextBlock' and n.get('TextAlignment')=='Right']
    icon=[n for n in block.iter() if n.get('ImageSource')=='{DynamicDataBinding Icon}']
    if len(text)!=1 or len(icon)!=1:raise ValueError('Unsupported basket block')
    setters={n.get('Property'):n.get('Value') for n in style if tag(n)=='Setter' and n.get('Value')}
    controls={n.get(XAML+'Name'):n for n in style.iter() if tag(n)=='ContentControl'}
    credit,count=controls['Credits'],controls['Basket']
    if ('TotalCreditCost' not in credit.get('Content','') or
        'BasketItems.Count' not in count.get('Content','') or
        any(n.get('Rows')!='1' for n in style.iter() if tag(n)=='UniformGrid')):
        raise ValueError('Unsupported basket columns')
    profile={'card_width':numeric((keyed(kit,'H_Width_Upgrades').text or '').strip()),
             'basket_height':numeric(setters['Height']),
             'text_margin':margin(text[0].get('Margin','')),
             'icon_width':numeric(icon[0].get('Width','')),
             'icon_margin':margin(icon[0].get('Margin','')),
             'credit_margin':margin(credit.get('Margin','')),
             'count_margin':margin(count.get('Margin',''))}
    if not (300<=profile['card_width']<=800 and 24<=profile['basket_height']<=80 and
            12<=profile['icon_width']<=64 and
            all(2<=v<=32 for v in profile['text_margin']) and
            all(v<=16 for k in ('credit_margin','count_margin','icon_margin') for v in profile[k])):
        raise ValueError('Unsupported upgrade dimensions')
    return profile


def counter_regions(profile, card, band, size):
    """Project the game's text boxes into measured screen anchors.

    Keep half the actual text margin as context. This retains complete digits
    while excluding icons, divider gaps and reflections outside the tiles.
    """
    width,height=size;x0,x1=card;y0,y1=band
    scale=(x1-x0)/profile['card_width']
    if not .65<((y1-y0)/scale)/profile['basket_height']<1.35:
        return None
    tm,im=profile['text_margin'],profile['icon_margin']
    boxes=[]
    for left,right,key in ((x0,(x0+x1)/2,'credit_margin'),((x0+x1)/2,x1,'count_margin')):
        ml,mt,mr,mb=profile[key]
        a=left+(ml+profile['icon_width']+im[0]+im[2]+tm[0]/2)*scale
        b=right-(mr+tm[2]/2)*scale
        c=y0+(mt+tm[1]/2)*scale;d=y1-(mb+tm[3]/2)*scale
        if not (x0<a<b<x1 and y0<c<d<y1):return None
        boxes.append([a/width,b/width,c/height,d/height])
    return boxes
