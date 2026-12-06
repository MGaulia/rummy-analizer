"""Actual bundled OCR on explicitly SYNTHETIC tile images, not photo accuracy.

Requires generated reader assets, Playwright/Pillow and system Chromium.
Optionally pass a real image path and zone for local proposal export. That does
not create ground truth or certify recognition; original images are not stored
in the repository or sent anywhere by this script.
"""
import argparse
import base64
import io
import json
import hashlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont
from playwright.sync_api import sync_playwright

from photo_regression import assert_reading, asset_names

parser = argparse.ArgumentParser(description=__doc__)
input_group=parser.add_mutually_exclusive_group()
input_group.add_argument('--image', type=Path)
input_group.add_argument('--report', type=Path, help='Rerun raw local photos from an explicitly saved phone reading report')
parser.add_argument('--zone', choices=['table', 'rack'], default='rack')
parser.add_argument('--output', type=Path)
parser.add_argument('--expectations', type=Path, help='External hash-bound labels; ordered by default, with optional table-meld/rack-multiset comparison')
parser.add_argument('--preview-directory', type=Path, help='Check the exact generated Pages package instead of source assets')
args = parser.parse_args()
if args.expectations and not (args.image or args.report):
    parser.error('--expectations requires --image or --report')
root = args.preview_directory.resolve() if args.preview_directory else Path(__file__).resolve().parents[1] / 'phone/web'
allowed_assets = asset_names(root)
font_path = '/usr/share/fonts/truetype/open-sans/OpenSans-ExtraBold.ttf'
font = ImageFont.truetype(font_path, 70)
colors = {'red': '#e00b20', 'black': '#080808', 'blue': '#078b92', 'orange': '#ff6310'}


def fixture(values, touching=False, joker=False, tile_width=145, face='#f8efdb'):
    image = Image.new('RGB', (1200, 1100), (170, 120, 75))
    draw = ImageDraw.Draw(image)
    for i, (number, color) in enumerate(values):
        x, y = 55+(i % 7)*(tile_width if touching else tile_width+15), 110+(i//7)*370
        draw.rounded_rectangle((x, y, x+tile_width, y+220), radius=8, fill=face)
        draw.text((x+(tile_width+1)//2, y+52), str(number), font=font, fill=colors[color], anchor='mt')
    if joker:
        x, y = 55+3*160, 480
        draw.rounded_rectangle((x, y, x+145, y+220), radius=8, fill='#f8efdb')
        draw.ellipse((x+28, y+34, x+116, y+122), outline='#080808', width=4)
        for dx in [48, 92]:
            draw.ellipse((x+dx-3, y+62, x+dx+3, y+68), fill='#080808')
        draw.arc((x+48, y+70, x+96, y+104), 0, 180, fill='#080808', width=4)
    return image


def payload(image):
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return {'name': 'synthetic.png', 'mimeType': 'image/png', 'buffer': buffer.getvalue()}


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path='/usr/bin/chromium', headless=True, args=['--no-sandbox'])
    context = browser.new_context(offline=True, viewport={'width': 390, 'height': 844})
    requested, errors, console_errors = [], [], []

    def serve(route):
        assert route.request.method == 'GET', 'Unexpected upload/request method'
        url = route.request.url
        assert url.startswith('https://rummy.test/'), 'Unexpected network destination: '+url
        name = url.removeprefix('https://rummy.test/').split('?')[0] or 'index.html'
        assert name in allowed_assets, 'Unexpected app resource: ' + name
        target = root / name
        assert target.resolve().is_relative_to(root)
        requested.append(name)
        route.fulfill(status=200, body=target.read_bytes(), content_type={'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png':'image/png'}.get(target.suffix, 'text/plain'))

    context.route('**/*', serve)
    page = context.new_page()
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda message: console_errors.append(message.text) if message.type == 'error' else None)
    page.goto('https://rummy.test/')
    if not page.evaluate('Boolean(globalThis.TesseractCore && globalThis.RUMMY_READER_MODEL)'):
        page.add_script_tag(url='https://rummy.test/recognition/reader-core.js')
        page.add_script_tag(url='https://rummy.test/recognition/reader-data.js')
    read = '''async input => {
      const {uri,zone='table'}=typeof input==='string'?{uri:input}:input;
      const image=new Image();image.src=uri;await image.decode();
      return RummyReader.read(image,{zone});
    }'''
    if args.image or args.report:
        if args.image:
            data=args.image.read_bytes()
            uri='data:image/'+('png' if args.image.suffix.lower()=='.png' else 'jpeg')+';base64,'+base64.b64encode(data).decode()
            samples={args.image.stem:{'source':hashlib.sha256(data).hexdigest(),'zone':args.zone,'image':uri}}
        else:
            report=json.loads(args.report.read_text())
            assert report['version']==1 and report['kind']=='rummy-photo-reading-report', 'Unknown report format'
            samples=report['photos']
        predictions={}
        for ident,sample in samples.items():
            assert sample['zone'] in ['table','rack']
            uri=sample['image']
            assert uri.startswith('data:image/') and ';base64,' in uri, 'Report must contain local image bytes'
            data=base64.b64decode(uri.split(';base64,',1)[1],validate=True)
            assert hashlib.sha256(data).hexdigest()==sample['source'], 'Photo checksum mismatch'
            result=page.evaluate(read,{'uri':uri,'zone':sample['zone']})
            predictions[ident]={'source':sample['source'],'zone':sample['zone'],**result}
        output = json.dumps(predictions, indent=2)
        if args.output:
            args.output.write_text(output+'\n')
        else:
            print(output)
        if args.expectations:
            expected=json.loads(args.expectations.read_text())
            assert set(predictions)==set(expected), 'Regression photo set changed'
            for ident,result in predictions.items():
                truth=expected[ident]
                assert_reading(result, truth)
            print('External photo regression passed: '+str(len(predictions))+' photos, '+str(sum(len(t['tiles']) for t in expected.values()))+' exact occurrences; configured ordering/meld checks and source hashes matched.')
    else:
        assert page.locator('#edition').input_value() == '4', 'Four-player edition must be the default'
        assert page.locator('#budget, #drawn').count() == 0, 'Search effort and drawn-turn controls must not be exposed'
        assert page.get_by_role('button', name='Confirm tile', exact=True).count() == 0
        values = [(n, ['red', 'black', 'blue', 'orange'][(n-1) % 4]) for n in range(1, 14)]
        for touching in [False, True]:
            # A dim ivory face falls below the former fixed brightness cutoff.
            # Run actual OCR at normal and dim exposures with exact counts/colors.
            # These generated images test the mechanism, not phone accuracy.
            for exposure in [1, .70, .60]:
                image = ImageEnhance.Brightness(fixture(values, touching)).enhance(exposure)
                data = payload(image)['buffer']
                result = page.evaluate(read, 'data:image/png;base64,'+base64.b64encode(data).decode())
                actual = [o['candidates'][0]['tile'] if o['candidates'] else None for o in result['observations']]
                expected = [{'number': n, 'color': c} for n, c in values]
                assert actual == expected, {'touching': touching, 'exposure': exposure, 'expected': expected, 'actual': actual, 'raw': result['observations']}
        # Independently generated mechanism regressions; no private photo pixels.
        # Warm ivory may be yellow under room lighting. Narrow projected faces
        # and a quarter-turn must preserve physical count and complete numerals.
        examples = [(10, 'black'), (11, 'black'), (12, 'black')]
        mechanisms = {
            'warm ivory': fixture(examples, touching=True, face=(220,190,150)),
            'narrow touching faces': fixture(examples, touching=True, tile_width=110),
            'quarter-turn clockwise': fixture(examples, touching=True).transpose(Image.Transpose.ROTATE_270),
            'quarter-turn counterclockwise': fixture(examples, touching=True).transpose(Image.Transpose.ROTATE_90),
        }
        expected = [{'number': number, 'color': color} for number, color in examples]
        for mechanism, image in mechanisms.items():
            data = payload(image)['buffer']
            result = page.evaluate(read, 'data:image/png;base64,'+base64.b64encode(data).decode())
            actual = [o['candidates'][0]['tile'] if o['candidates'] else None for o in result['observations']]
            assert actual == expected, {'mechanism': mechanism, 'expected': expected, 'actual': actual}
        # Spatial suppression must preserve separate physical copies, even when
        # their values/colors match and their faces touch.
        data = payload(fixture([(11, 'red'), (11, 'red'), (10, 'black')], touching=True))['buffer']
        result = page.evaluate(read, 'data:image/png;base64,'+base64.b64encode(data).decode())
        assert [o['candidates'][0]['tile'] for o in result['observations']] == [
            {'number': 11, 'color': 'red'}, {'number': 11, 'color': 'red'}, {'number': 10, 'color': 'black'}], result
        # A tilted tile can let a narrow, dark background streak into the face
        # crop. Reproduce the cross-color contamination seen in a private photo;
        # this generated image is a mechanism regression, not that real photo.
        image = fixture([(11, 'red')])
        ImageDraw.Draw(image).polygon([(68, 130), (71, 130), (68, 245)], fill='#080808')
        data = payload(image)['buffer']
        result = page.evaluate(read, 'data:image/png;base64,'+base64.b64encode(data).decode())
        assert len(result['observations']) == 1, result
        assert [c['tile'] for c in result['observations'][0]['candidates']] == [
            {'number': 11, 'color': 'red'}], ('A dark background streak must not obscure red 11', result)
        # Actual browser import invokes the reader. No injected observations.
        page.evaluate('''()=>{
          window.photoDecodeCount=0;
          const decode=HTMLImageElement.prototype.decode;
          HTMLImageElement.prototype.decode=function(){
            photoDecodeCount++;
            return decode.call(this);
          };
        }''')
        page.locator('#table-file').set_input_files(payload(Image.new('RGB', (300, 160), '#f8efdb')))
        page.wait_for_function('() => sessions.table !== null')
        decodes = page.evaluate('photoDecodeCount')
        assert decodes == 1, {'error':'A browser photo must be decoded once, then reused for display','expected':1,'actual':decodes}
        # An unreadable physical tile is an error, never an empty reading or a
        # value silently accepted from a missing candidate. Edits apply directly.
        unreadable = fixture([])
        ImageDraw.Draw(unreadable).rounded_rectangle((55, 110, 200, 330), radius=8, fill='#f8efdb')
        page.locator('#rack-file').set_input_files(payload(unreadable))
        page.locator('#rack-photo .tile-editor').wait_for()
        assert page.evaluate('photoDecodeCount') == 2, 'Rack import decoded the same image more than once'
        page.get_by_role('button', name='Find move', exact=True).click()
        assert 'rack' in page.locator('#status').inner_text().lower()
        assert 'error' in page.locator('#status').get_attribute('class').split()
        assert page.locator('#result [data-piece-id]').count() == 0
        editor = page.locator('#rack-photo .tile-editor')
        editor.get_by_label('Tile color', exact=True).select_option('red')
        editor.get_by_label('Tile number', exact=True).fill('10')
        assert page.evaluate('positionFromPhotos(sessions.table,sessions.rack).rack[0].tile') == {'color':'red','number':10}
        editor.get_by_role('button', name='Remove tile', exact=True).click()
        assert page.locator('#rack-photo .tile-editor').count() == 0
        rack_file = payload(fixture([(10, 'red'), (10, 'blue'), (10, 'black')]))
        for imported in range(2):
            page.locator('#rack-file').set_input_files(rack_file)
            page.get_by_text('Review 3 tiles', exact=True).wait_for()
            assert page.locator('#rack-photo .tile-editor').count() == 3, 'Reimporting the same photo appended duplicate readings'
            assert page.locator('#rack-photo .tile-editor').first.is_hidden(), 'A readable reimport should start with its review closed'
            assert page.evaluate('photoDecodeCount') == 3 + imported, 'Reimport must reuse its decoded image'
        # The native adapter still decodes incoming image bytes itself. Reuse
        # the actual imported payload here; no recognition values are invented.
        page.evaluate('''async()=>{
          const payload={...rummyObservationReport().table,image:images.table.src};
          await acceptNativePhoto(payload);
        }''')
        assert page.evaluate('photoDecodeCount') == 5, 'The native adapter must decode its incoming image once'
        # Delay one actual OCR result until its replacement has finished. The
        # old file handler must not restore its stale image or observations.
        page.evaluate('''()=>{
          window.originalPhotoRead=RummyReader.read;
          window.originalRackChange=document.querySelector('#rack-file').onchange;
          window.photoHandlers=[];
          window.delayedPhotoReady=false;
          let first=true;
          RummyReader.read=async(...args)=>{
            const result=await originalPhotoRead(...args);
            if(first){
              first=false;
              delayedPhotoReady=true;
              await new Promise(resolve=>window.releasePhoto=resolve);
            }
            return result;
          };
          document.querySelector('#rack-file').onchange=function(event){
            const task=originalRackChange.call(this,event);
            photoHandlers.push(task);
            return task;
          };
        }''')
        try:
            page.locator('#rack-file').set_input_files(payload(fixture([(11, 'red')])))
            page.wait_for_function('()=>delayedPhotoReady')
            page.locator('#rack-file').set_input_files(rack_file)
            page.get_by_text('Review 3 tiles', exact=True).wait_for()
            current_reading = page.evaluate('JSON.stringify(rummyObservationReport().rack)')
            page.evaluate('async()=>{releasePhoto();await Promise.all(photoHandlers);}')
            assert page.evaluate('JSON.stringify(rummyObservationReport().rack)') == current_reading, 'A superseded read replaced the current photo'
            assert page.locator('#rack-photo .tile-editor').count() == 3
        finally:
            page.evaluate('''()=>{
              if(window.releasePhoto)releasePhoto();
              RummyReader.read=originalPhotoRead;
              document.querySelector('#rack-file').onchange=originalRackChange;
            }''')
        page.get_by_role('button', name='Find move', exact=True).click()
        page.wait_for_function("() => document.querySelector('#status').textContent.includes('3 rack tiles')")
        assert page.locator('#result [data-played="true"]').count() == 3
        assert page.get_by_role('button', name='Confirm tile', exact=True).count() == 0
        assert page.get_by_role('button', name='Confirm complete rack reading', exact=True).count() == 0
        session_before = page.evaluate('JSON.stringify(sessions.rack.observations)')
        # Fault-injection regression, NOT an OCR accuracy measurement: a single
        # page-segmentation mode reports a confident partial "1" for visible "12".
        # Other modes still run the actual engine. Image geometry must prevent
        # the partial reading from silently winning because of its score.
        data = payload(fixture([(12, 'orange')]))['buffer']
        result = page.evaluate('''async url => {
          const {api}=await RummyReader.ready();
          const set=api.SetVariable.bind(api),text=api.GetUTF8Text.bind(api),score=api.MeanTextConf.bind(api);
          let mode='';
          api.SetVariable=(name,value)=>{if(name==='tessedit_pageseg_mode')mode=value;return set(name,value)};
          api.GetUTF8Text=()=>mode==='7'?'1\\n':text();
          api.MeanTextConf=()=>mode==='7'?90:score();
          try {const image=new Image();image.src=url;await image.decode();return await RummyReader.read(image);}
          finally {api.SetVariable=set;api.GetUTF8Text=text;api.MeanTextConf=score;}
        }''', 'data:image/png;base64,'+base64.b64encode(data).decode())
        assert result['observations'][0]['candidates'][0]['tile']['number'] == 12, ('A high-scoring partial digit cannot override two visible digits', result)
        # Fault injection, not OCR accuracy: an ambiguous connected wide mark
        # has no supported one/two-digit structure. A confident OCR guess must
        # not silently turn that mark into a numbered tile.
        image = fixture([])
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((55,110,200,330),radius=8,fill='#f8efdb')
        draw.rectangle((85,155,105,235),fill='#080808')
        draw.rectangle((145,155,165,235),fill='#080808')
        draw.rectangle((85,185,165,205),fill='#080808')
        data = payload(image)['buffer']
        result = page.evaluate('''async url => {
          const {api}=await RummyReader.ready();
          const text=api.GetUTF8Text.bind(api),score=api.MeanTextConf.bind(api);
          api.GetUTF8Text=()=> '12\\n';api.MeanTextConf=()=>95;
          try {const image=new Image();image.src=url;await image.decode();return await RummyReader.read(image);}
          finally {api.GetUTF8Text=text;api.MeanTextConf=score;}
        }''', 'data:image/png;base64,'+base64.b64encode(data).decode())
        assert len(result['observations']) == 1 and result['observations'][0]['digitCount'] == 0, result
        assert result['observations'][0]['candidates'] == [], ('Unknown digit structure must reject a confident guess', result)
        # Figure-like joker art remains a raw proposal, isolated from UI edits.
        data = payload(fixture([(8, 'black'), (10, 'black')], joker=True))['buffer']
        result = page.evaluate(read, 'data:image/png;base64,'+base64.b64encode(data).decode())
        assert len(result['observations']) == 3, ('A light region inside a joker face must not become a second tile', result)
        assert any(o['candidates'] and o['candidates'][0]['tile'].get('joker') for o in result['observations']), result
        assert page.evaluate('JSON.stringify(sessions.rack.observations)') == session_before, 'Unexpected state mutation from a separate read'
        page.locator('#reading-help summary').click()
        with page.expect_download() as download:
            page.get_by_role('button', name='Save report', exact=True).click()
        saved=json.loads(Path(download.value.path()).read_text())
        assert saved['kind']=='rummy-photo-reading-report' and saved['version']==1
        assert set(saved['photos'])=={'table','rack'}
        assert saved['state']['settings'] == {'edition':4,'opening_required':True}
        assert saved['state']['last_outcome']['status'] == 'optimal'
        for zone,sample in saved['photos'].items():
            raw=base64.b64decode(sample['image'].split(',',1)[1])
            assert hashlib.sha256(raw).hexdigest()==sample['source']
            assert sample['zone']==zone and 'recognizer' in sample
            assert all('correction' not in observation for observation in sample['observations'])
        assert len(saved['photos']['rack']['observations'])==3
        print('Bundled OCR: all 13 synthetic numbers/colors at normal/dim exposure, touching and identical tiles, cross-color background rejection, nested-joker suppression, unknown-structure/truncation and resource fault guards, single-decode file import, native payload decoding, reimport/superseded reading isolation, automatic readable tiles, unreadable-tile errors/direct edits/removal, and real-engine opening passed.')
        # Resource failures must reject the read, including asynchronous script
        # startup. Fault injection checks rejection/limits, not recognition.
        for fault, message in [('allocation','forced vision allocation failure'), ('faces','Too many tile faces')]:
            page.reload()
            page.evaluate('''fault=>{
              if(fault==='allocation')RummyVisionRuntime=()=>{throw new Error('forced vision allocation failure')};
              else {
                RummyVisionRuntime=()=>({then:callback=>callback()});
                RummyTileGeometry.detect=async()=>({boxes:Array.from({length:161},()=>({}))});
              }
            }''', fault)
            failure=page.evaluate('''async uri=>{
              const image=new Image();image.src=uri;await image.decode();
              return Promise.race([
                RummyReader.read(image).then(()=> 'unexpected success',error=>error.message),
                new Promise(resolve=>setTimeout(()=>resolve('read stayed pending'),1500))
              ]);
            }''', 'data:image/png;base64,'+base64.b64encode(payload(fixture([(8,'black')]))['buffer']).decode())
            assert message in failure, {'fault':fault,'actual':failure}
    assert not errors, errors
    assert not console_errors, console_errors
    assert set(requested) <= allowed_assets, requested
    browser.close()
print('All requests were bundled GET assets; no photo upload, external model fetch, remote solver, or CSP violation. Desktop execution; no general accuracy or physical-iPhone acceptance claim.')
