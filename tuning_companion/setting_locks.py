"""Recognize the tuning row's padlock, independent of car and numeric units."""
def padlock_at(pixels, width, height, row_y, bounds=None):
    # A padlock replaces the numeric value on some layouts and occupies the
    # adjacent badge column on others. Search both, then require the body,
    # keyhole and shackle shape; a blank value alone never means locked.
    x0,x1 = (int(width*bounds[0]),int(width*bounds[1])) if bounds else (int(width*.685),int(width*.758))
    y0, y1 = max(0, int(row_y-height*.027)), min(height, int(row_y+height*.027))
    def gray(x, y):
        if not (0 <= x < width and 0 <= y < height): return False
        offset = (y * width + x) * 4
        color = pixels[offset:offset+3]
        return len(color)==3 and 60 < min(color) and max(color) < 215 and max(color)-min(color)<32
    mask = {(x,y) for y in range(y0,y1) for x in range(x0,x1) if gray(x,y)}
    remaining = set(mask)
    while remaining:
        first = remaining.pop(); component = {first}; pending = [first]
        while pending:
            x,y = pending.pop()
            for point in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if point in remaining:
                    remaining.remove(point); component.add(point); pending.append(point)
        left,right = min(x for x,y in component), max(x for x,y in component)
        top,bottom = min(y for x,y in component), max(y for x,y in component)
        w,h = right-left+1,bottom-top+1
        if not (width*.009 < w < width*.018 and .55 < h/w < 1.1): continue
        if not .60 < len(component)/(w*h) < .98: continue
        def fraction(ax, ay, bx, by):
            pts=[(x,y) for y in range(round(top+ay*h),round(top+by*h))
                 for x in range(round(left+ax*w),round(left+bx*w))]
            return sum(gray(x,y) for x,y in pts)/max(1,len(pts))
        # Solid body edges and top, a hollow keyhole, and a separate arched shackle.
        if (fraction(.08,.1,.28,.85)>.7 and fraction(.75,.1,.92,.85)>.7
                and fraction(.2,0,.8,.2)>.7 and fraction(.45,.35,.58,.65)<.35
                and fraction(.35,-.75,.70,-.10)>.2
                and fraction(.47,-.38,.56,-.10)<.5):
            return True
    return False
