"""Windows OCR process lifecycle. Images and recognized text stay local."""
import json
import os
from pathlib import Path
import queue
import subprocess
import threading

from .windows_control import ControlError
from .app_runtime import external_program


class WindowsOCR:
    def __init__(self):
        self.process = None
        self.responses = queue.Queue()
        self.lock = threading.Lock()
        self.last_tuning_raw = None
        self.pixels = self.size = None

    def set_frame(self, pixels, size):
        self.pixels, self.size = pixels, size

    def _read(self, stream, responses):
        try:
            for line in stream:
                responses.put(json.loads(line))
        except (OSError, ValueError):
            pass
        finally:
            responses.put({"error": "Windows OCR stopped unexpectedly."})

    def _response(self):
        try:
            result = self.responses.get(timeout=25)
        except queue.Empty:
            self.close()
            raise ControlError("Windows OCR timed out. Try Scan again.") from None
        if "error" in result:
            self.close()
            raise ControlError(result["error"])
        return result

    def read(self, path, region=None, scale=2, preprocess=None):
        with self.lock:
            if not self.process:
                if os.name != "nt":
                    raise ControlError("Windows OCR requires Windows 10 or 11.")
                shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
                self.responses = queue.Queue()
                with external_program():
                    self.process = subprocess.Popen(
                        [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                         "-File", str(Path(__file__).with_name("windows_ocr.ps1"))],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
                threading.Thread(target=self._read, args=(self.process.stdout, self.responses), daemon=True).start()
                self._response()
            try:
                self.process.stdin.write(json.dumps({"path": str(Path(path).resolve()), "region": region, "scale": scale, 'preprocess':preprocess}) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError):
                self.close()
                raise ControlError("Windows OCR disconnected. Try Scan again.") from None
            return self._response()

    def read_tuning(self, path):
        result = self.read(path)
        self.last_tuning_raw = result
        if getattr(self, 'pixels', None):
            return self._read_measured_tuning(path, result)
        from .screen_reader import lines_in, read_page
        # Retain row labels as OCR context. A digits-only crop is less reliable
        # with Windows OCR. All numeric readings must agree where recognized.
        passes = [lines_in(result, .685, .729, .24, .895)]
        def unit_words(raw):
            return [w for line in raw["lines"] for w in line["words"]
                    if .675 < w["x"] / raw["width"] < .733 and .195 < w["y"] / raw["height"] < .89]
        units = unit_words(result)
        for scale in (1, 1.5):
            table = self.read(path, region=[.270, .19, .463, .70], scale=scale)
            passes.append(lines_in(table, .685, .729, .24, .895))
            units.extend(unit_words(table))
        result["value_passes"] = passes
        result["unit_words"] = units
        # White digits on the selected black row can disappear from whole-table
        # OCR (observed at 11%). Retain the row label as context and retry only
        # missing values at a larger size. Never infer a digit from the target.
        # This is an OCR recovery pass, not the accepted reading. Unit validation
        # follows recovery and padlock detection on the actual captured frame.
        for field in read_page(result, allow_missing_units=True)["fields"]:
            if field["value"] is None:
                row = self.read(path, region=[.270, max(0, round(field["y"] / result["height"] - .03, 2)), .463, .06], scale=2)
                passes.append(lines_in(row, .685, .729, .24, .895))
                units.extend(unit_words(row))
        # Some selected rows still lose their white digits even with the label
        # present. Try the value column alone only for those missing fields.
        # Two enlarged reads must both recover a valid value. Preserve conflicts
        # instead of voting them away; the normal fresh-frame checks still apply.
        for field in read_page(result, allow_missing_units=True)["fields"]:
            if field["value"] is not None:
                continue
            focused, recovered, regions = [], [], []
            result.setdefault("value_recovery", []).append({"field": field["id"], "passes": focused, "regions": regions})
            cy = field["y"] / result["height"]
            # If the broad crop loses a digit, exclude adjacent row borders
            # without cutting into wider values. Require a complete pair; never vote away an
            # earlier conflicting value or use the intended target as evidence.
            for region in ([.67, max(0, cy - .03), .063, .06], [.67, max(0, cy - .02), .063, .04]):
                regions.append(region)
                pair = []
                for enlargement in (2.5, 3):
                    scale = enlargement * max(1, 1440 / result["height"])
                    crop = self.read(path, region=region, scale=scale)
                    reading = lines_in(crop, .685, .729, .24, .895)
                    focused.append(reading)
                    page = read_page({**result, "value_passes": [reading]}, allow_missing_units=True)
                    pair.append(next(f["value"] for f in page["fields"] if f["id"] == field["id"]))
                recovered.extend(pair)
                if len({value for value in recovered if value is not None}) > 1:
                    read_page({**result, "value_passes": passes + focused}, allow_missing_units=True)
                if all(value is not None for value in pair):
                    passes.extend(focused)
                    read_page(result, allow_missing_units=True)
                    break
        return result

    def _read_measured_tuning(self, path, result):
        from .screen_layout import tuning_layout, bounds, region, words
        from .screen_reader import lines_in, read_page
        result['layout'] = tuning_layout(result, self.pixels, self.size)
        layout = result['layout']
        height = result['height']
        text_height = max(8, layout['text_height'])
        vb = bounds(result,'values',None)
        ub = bounds(result,'units',None)
        tb = bounds(result,'table',None)
        result['value_passes'] = [lines_in(result, *vb)]
        result['unit_words'] = []
        result['ocr_crops'] = []

        # Read the small identity strip at a stable text size. The whole-frame
        # pass can turn an adjacent border into an extra letter in a car name.
        identity = self.read(path,region=[.035,.025,.65,.06],scale=32/text_height)
        result['identity_lines'] = identity['lines']
        result['ocr_crops'].append({'purpose':'car header','transform':identity['transform'],'lines':identity['lines']})
        self.recover_header_gaps(path, result, text_height)
        tabs = lines_in(result,*bounds(result,'tabs',None))
        if not all(label in ' '.join(g['text'] for g in tabs).lower() for label in ('tires','gearing','alignment')):
            tab_read = self.read(path,region=region(bounds(result,'tabs',None)),scale=32/text_height)
            result['tab_lines'] = tab_read['lines']
            result['ocr_crops'].append({'purpose':'tabs','transform':tab_read['transform'],'lines':tab_read['lines']})

        def collect_units(raw):
            result['unit_words'].extend(w for w in words(raw)
                if ub[0] < (w['x']+w['w']/2)/raw['width'] < ub[1]
                and ub[2] < w['y']/height < ub[3])

        def crop(box, target_height, purpose, mode=None, numeric=True):
            raw = self.read(path, region=region(box), scale=target_height/text_height, preprocess=mode)
            readings = lines_in(raw,*vb)
            result['ocr_crops'].append({'purpose':purpose, 'bounds':list(box),
                'transform':raw['transform'], 'lines':raw['lines']})
            if numeric: result['value_passes'].append(readings)
            collect_units(raw)
            return readings

        collect_units(result)
        # Preserve row-label context at a readable glyph height, independent of
        # window dimensions or Windows desktop scaling.
        crop(tb, 32, 'table context')
        fields = read_page(result, allow_missing_units=True)['fields']
        from .screen_reader import number
        for field in fields:
            if field['value'] is None: continue
            count = sum(any(abs(r['cy']-field['y'])<height*.012 and number(r['text'],field['unit']=='%')==field['value'] for r in scan)
                        for scan in result['value_passes'])
            if count < 2:
                cy = field['y']/height
                margin = text_height*1.35/height
                crop((vb[0],tb[1],cy-margin,cy+margin),36,field['id']+' corroboration')
        read_page(result,allow_missing_units=True)  # Keep competing digits unresolved.
        repaired_units = set()
        for field in fields:
            if field['unit'] != 'unknown': continue
            headers = lines_in(result,*bounds(result,'headers',None))
            labels = {'tire pressure','springs','ride height','downforce'}
            from .screen_reader import clean
            candidates = [r for r in headers if clean(r['text']) in labels and r['cy'] < field['y']]
            if not candidates: continue
            cy = candidates[-1]['cy']
            if cy in repaired_units: continue
            repaired_units.add(cy)
            margin = text_height*1.1/height
            box = (tb[0],tb[1],max(0,cy/height-margin),min(1,cy/height+margin))
            # Units have their own recovery, even when all numbers are legible.
            for target, mode in ((40,None),(48,'invert')):
                crop(box,target,'unit header',mode,numeric=False)
            # Isolated short units (IN, LB) often disappear beside a long group
            # label. Keep the High/Stiff label as context in a narrower crop.
            narrow = (ub[0],tb[1],max(0,cy/height-text_height*1.7/height),min(1,cy/height+text_height*1.7/height))
            crop(narrow,32,'unit column',numeric=False)

        for field in fields:
            if field['value'] is not None: continue
            cy = field['y']/height
            margin = text_height*1.1/height
            box = (tb[0],tb[1],max(0,cy-margin),min(1,cy+margin))
            for target,mode in ((40,None),(48,'contrast'),(48,'invert')):
                crop(box,target,field['id'],mode)
                # A recovered number remains subject to fresh-frame agreement
                # in the navigation/applier. Any competing pass raises here.
                page = read_page(result,allow_missing_units=True)
                if next(f for f in page['fields'] if f['id']==field['id'])['value'] is not None:
                    break
            else:
                # Narrow column with generous vertical padding. Over-enlarging
                # short white values can make Windows OCR lose them entirely.
                margin = text_height*1.35/height
                box = (vb[0],tb[1],max(0,cy-margin),min(1,cy+margin))
                focused, recovered = [], []
                result.setdefault('value_recovery',[]).append({'field':field['id'],'passes':focused,'readings':recovered})
                # The selection outline sits outside the value column. A larger
                # text pass ending inside that column recovers short white
                # percentages without including the border or assuming digits.
                inside = (vb[0],vb[1],box[2],box[3])
                compact = (vb[0],vb[1],max(0,cy-text_height*1.1/height),min(1,cy+text_height*1.1/height))
                for area,target in ((box,30),(inside,50),(compact,40)):
                    pair=[]
                    for mode in (None,'invert'):
                        reading=crop(area,target,field['id']+' value column',mode,numeric=False)
                        focused.append(reading)
                        page=read_page({**result,'value_passes':[reading]},allow_missing_units=True)
                        value=next(f['value'] for f in page['fields'] if f['id']==field['id'])
                        pair.append(value);recovered.append(value)
                    if len({v for v in recovered if v is not None})>1:
                        read_page({**result,'value_passes':result['value_passes']+focused},allow_missing_units=True)
                    if all(v is not None for v in pair):
                        result['value_passes'].extend(focused)
                        read_page(result,allow_missing_units=True)
                        break
        return result

    def recover_header_gaps(self, path, result, text_height):
        """Read visible text skipped between header words, without a name hint."""
        if not self.pixels or not self.size:
            return
        from .screen_reader import lines_in, clean
        from .screen_layout import region, ScreenUnreadable
        width,height=self.size
        identity_lines=result.get('identity_lines',result['lines'])
        rows=lines_in({**result,'lines':identity_lines},.075,.68,.025,.085)
        rows=[r for r in rows if len(r['words'])>2 and r['words'][0]['text'].isdigit()
              and len(r['words'][0]['text'])==4]
        if len(rows)!=1:return
        words=rows[0]['words']; additions=[];attempts=0
        for index,(left,right) in enumerate(zip(words,words[1:])):
            a,b=left['x']+left['w'],right['x']
            if not text_height*.7 < b-a < text_height*8:continue
            top=min(left['y'],right['y']);bottom=max(left['y']+left['h'],right['y']+right['h'])
            # Empty spacing and transparent header backgrounds are not words.
            ink=0
            for y in range(max(0,int(top)),min(height,int(bottom)+1)):
                for x in range(max(0,int(a)+2),min(width,int(b)-1)):
                    rgb=self.pixels[(y*width+x)*4:(y*width+x)*4+3]
                    ink+=min(rgb)>190 and max(rgb)-min(rgb)<28
            if ink<text_height*2:continue
            if attempts==3:break
            attempts+=1
            first=words[max(0,index-1)]
            box=(max(.075,(first['x']-text_height*.4)/width),
                 min(.68,(right['x']+right['w']+text_height*.4)/width),
                 max(.025,(top-text_height*.6)/height),min(.085,(bottom+text_height*.6)/height))
            recovered=[]
            for target in (50,60,32):
                raw=self.read(path,region=region(box),scale=target/text_height)
                result.setdefault('ocr_crops', []).append({'purpose':'car header gap','bounds':list(box),
                    'transform':raw['transform'],'lines':raw['lines']})
                candidates=[w for line in raw['lines'] for w in line['words']
                            if a+1<w['x']+w['w']/2<b-1
                            and abs(w['y']+w['h']/2-rows[0]['cy'])<text_height*.8]
                recovered.append(sorted(candidates,key=lambda w:w['x']))
                labels=[' '.join(clean(w['text']) for w in group) for group in recovered]
                if len({label for label in labels if label})>1:
                    raise ScreenUnreadable('Car header gap readings disagree. Keep the header visible.','car name',result)
                if sum(bool(label) for label in labels)>=2:
                    additions.extend(next(group for group in recovered if group))
                    break
        if additions:
            combined=sorted(words+additions,key=lambda w:w['x'])
            # Preserve PI words in their own lines and retain the original OCR
            # passes in diagnostics. Only newly observed gap words are added.
            other=[line for line in identity_lines if not any(w in words for w in line['words'])]
            result['identity_lines']=other+[{'text':' '.join(w['text'] for w in combined),'words':combined}]

    def close(self):
        process, self.process = self.process, None
        if process:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            for stream in (process.stdin, process.stdout):
                if stream:
                    stream.close()
