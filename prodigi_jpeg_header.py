"""Read JPEG dimensions from its bounded header without decoding print pixels."""


def dimensions(data):
    if len(data)<2:return None
    if data[:2]!=b'\xff\xd8':raise ValueError('The supplier original is not a JPEG.')
    offset=2
    while offset<len(data):
        if data[offset]!=255:raise ValueError('The supplier JPEG header is invalid.')
        while offset<len(data) and data[offset]==255:offset+=1
        if offset>=len(data):return None
        marker=data[offset];offset+=1
        if marker in (0xD9,0xDA):raise ValueError('JPEG dimensions are missing before the image scan.')
        if marker==0x01 or 0xD0<=marker<=0xD8:continue
        if offset+2>len(data):return None
        length=int.from_bytes(data[offset:offset+2],'big')
        if length<2:raise ValueError('The supplier JPEG segment is invalid.')
        if marker in (0xC0,0xC1,0xC2,0xC3,0xC5,0xC6,0xC7,0xC9,0xCA,0xCB,0xCD,0xCE,0xCF):
            if length<8:raise ValueError('The supplier JPEG frame is invalid.')
            if offset+7>len(data):return None
            height=int.from_bytes(data[offset+3:offset+5],'big')
            width=int.from_bytes(data[offset+5:offset+7],'big')
            if not width or not height:raise ValueError('The supplier JPEG dimensions are invalid.')
            return [width,height]
        if offset+length>len(data):return None
        offset+=length
    return None
