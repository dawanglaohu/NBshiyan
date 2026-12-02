"""Check the selected release, archived GIF timeline and current derivative bytes."""

import argparse
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
from PIL import Image, ImageSequence

ROOT = Path(__file__).resolve().parents[3]
STATIC = ROOT / 'docs/brand-media/static'
RUN = ROOT / 'docs/PackJoyU-开发文档/_run'
COMPANY = ROOT / 'docs/brand-content'
SVG = '{http://www.w3.org/2000/svg}'


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked_file(entry, base=ROOT):
    path = base / entry['path']
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    require(digest == entry['sha256'], f'SHA mismatch: {entry["path"]}')
    return path


def decode_gif(path):
    durations = []
    sequence = hashlib.sha256()
    with Image.open(path) as image:
        size, loop = image.size, image.info.get('loop')
        for frame in ImageSequence.Iterator(image):
            durations.append(frame.info['duration'])
            sequence.update(frame.convert('RGB').tobytes())
    return size, loop, durations, sequence.hexdigest()


def check_hero_poster(video, poster):
    capture = cv2.VideoCapture(str(video))
    try:
        require(capture.isOpened(), 'Selected hero is not decodable')
        require(int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) == 735, 'Hero frame count')
        require(capture.get(cv2.CAP_PROP_FPS) == 60, 'Hero FPS')
        require(capture.set(cv2.CAP_PROP_POS_FRAMES, 734), 'Cannot seek final video frame')
        valid, frame = capture.read()
        require(valid, 'Cannot decode final video frame')
        ok, jpg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
        require(ok and jpg.tobytes() == poster.read_bytes(), 'Poster differs from encoded frame 734')
        return {'frameIndex': 734, 'atMs': 734 / 60 * 1000, 'jpegBytesEqual': True}
    finally:
        capture.release()


def check_gifs(selection, animation, originals):
    old = next(item for item in originals if item['path'].endswith('video_1654824102804.gif'))
    _, old_loop, old_durations, _ = decode_gif(old['desktopFile'])
    require(old_loop == 0 and old_durations == animation['originalGif']['durationsMs'], 'Original GIF timeline')
    historical = load(RUN / 'M1-T6.status-confirmation.evidence.json')['mediaIntegrity']['gifs']
    historical = {item['path']: item for item in historical}
    require(animation['output']['durationsMs'] == old_durations, 'Selected GIF timing record')
    starts = [sum(old_durations[:index]) for index in range(len(old_durations))]
    require(starts == animation['frameStartMs'], 'Recorded GIF frame start times')
    results = []
    for item in selection['deliverables']:
        if item['role'] not in ('animated_gif', 'gif_preview'):
            continue
        path = checked_file(item['source'])
        size, loop, durations, sequence = decode_gif(path)
        require(size == (item['width'], item['height']), f'GIF size: {path.name}')
        require(len(durations) == item['frameCount'] == 361, f'GIF frame count: {path.name}')
        require(durations == old_durations and sum(durations) == item['durationMs'] == 30080, f'GIF timeline: {path.name}')
        require(loop == item['loop'] == 0, f'GIF loop: {path.name}')
        require(sequence == historical[item['path']]['allDecodedRgbSequenceSha256'], f'M1 ordered RGB frames: {path.name}')
        results.append({'path': item['source']['path'], 'size': size, 'frames': len(durations),
                        'durationMs': sum(durations), 'loop': loop, 'orderedRgbSha256': sequence})
    pause = checked_file(animation['pauseFrame'])
    with Image.open(pause) as image:
        require(image.size == tuple(results[0]['size']), 'Same-size GIF pause frame')
    return {'gifs': results, 'frameStartMs': starts, 'durationMsByFrame': old_durations,
            'pauseFrame': animation['pauseFrame']}


def logo_paths(element):
    return [(node.attrib['d'], node.attrib['fill']) for node in element.iter(SVG + 'path')]


def check_company(company, release_paths):
    master = checked_file(company['logoMaster'])
    paths = logo_paths(ET.parse(master).getroot())
    require(len(paths) == 8, 'Company master wordmark path count')
    owner = load(checked_file(company['ownerAttestation']))
    require(owner['basisKind'] == 'direct_user_statement', 'Company owner attestation basis')
    claims = load(COMPANY / 'company-fact-map.json')['fields']
    require([field['claim'] for field in claims] == owner['confirmedClaims'], 'Company page facts are not attested')
    trace = load(COMPANY / 'company-page-trace.json')
    require(trace['logoMaster']['sha256'] == company['logoMaster']['sha256'], 'Company page master SHA')
    require(len(company['artworks']) == 1, 'Company selected artwork count')
    for item in company['originalMedia']:
        require(item['sha256'] == release_paths[item['path']], 'Company input release SHA: ' + item['path'])
    asset, = company['artworks']
    require(asset['selectedInput']['path'] == company['logoMaster']['path'], 'Company selected master')
    require(checked_file(asset['selectedInput']) == master, 'Company selected master bytes')
    svg = checked_file(asset['source'])
    web = checked_file(asset['web'])
    with Image.open(web) as image:
        image.load()
        require(image.size == (asset['web']['width'], asset['web']['height']), 'Company master export size')
    receipt = load(ROOT / asset['productionRecord'])
    require(receipt['source'] == asset['source'] and receipt['web'] == asset['web'], 'Company receipt bytes')
    session = company['dot']['sessionId']
    require(company['dot']['reachable'] and receipt['dotSessionId'] == session == company['software']['sessionId'],
            'Company actual Dot session')
    require(receipt['ownerAttestation'] == company['ownerAttestation']['path'], 'Company receipt fact attestation')
    workflow = checked_file({'path': receipt['operationRecord'], 'sha256': receipt['operationRecordSha256']})
    operation = load(workflow)
    software = company['software']
    require(operation['parent_conversation_session_id'] == session, 'Company workflow session')
    require(operation['actual_software'] == f'{software["name"]} {software["version"]}', 'Company software version')
    steps = ' '.join(operation['performed_steps']).lower()
    require(all(action in steps for action in ('open', 'edit', 'und', 'export', 'reopen')), 'Company actual operations')
    require(len(receipt['evidence']) == len(operation['evidence']) == 8, 'Company software evidence count')
    for entry in receipt['evidence']:
        with Image.open(checked_file(entry)) as image:
            image.load()
    require(receipt['reopen']['temporaryEditUndone'] and receipt['reopen']['sourceSha256Unchanged'], 'Company edit/undo evidence')
    require(all(asset['alt'][locale].strip() for locale in ('en', 'ru')), 'Company source alt text')
    root = ET.parse(svg).getroot()
    logo = root.find(f'.//{SVG}g[@id="{asset["logoImportObject"]}"]')
    require(logo is not None and logo_paths(logo) == paths, 'Company eight imported master paths')
    edited = root.find(f'.//*[@id="{asset["editedObject"]}"]')
    require(edited is not None and edited.tag == SVG + 'text', 'Company editable title')
    require(trace['artwork']['sourceSha256'] == asset['source']['sha256'], 'Company trace source SHA')
    require(trace['artwork']['webSha256'] == asset['web']['sha256'], 'Company trace export SHA')
    return {'assets': company['artworks'], 'workflow': workflow.relative_to(ROOT).as_posix(),
            'software': software, 'dotSessionId': session, 'attestedFields': [row['pageField'] for row in claims],
            'softwareEvidenceCount': len(receipt['evidence'])}


def check_production(selection, selected_by_role, animation):
    approved = load(STATIC / 'accepted-industrial-assets.json')
    approved_roles = {item['role']: item for item in approved['assets']}
    for role in ('animated_gif', 'static_image'):
        require(all(approved_roles[role][key] == selected_by_role[role]['source'][key] for key in ('path', 'sha256')),
                'User-approved industrial source: ' + role)
    style = load(STATIC / 'style-generation-record.json')
    render = next(item for item in style['revisions'] if item.get('output', {}).get('sha256') == approved_roles['static_image']['sha256'])
    require(render['result'] == 'succeeded' and style['latestOutputUserAccepted'], 'Image generation and acceptance record')
    for field in ('input', 'wordmarkReference', 'prompt', 'output'):
        checked_file(render[field])
    require(all(animation['approvedImage'][key] == render['output'][key] for key in ('path', 'sha256')),
            'Animation selects the approved image')
    replacement = load(STATIC / 'video-product-replacement.json')
    checked_file(replacement['master'])
    for entry in replacement['codeAndData']:
        checked_file(entry)
    require(replacement['revision'] == 'v3', 'Selected hero video revision')
    for role in ('video_1080p', 'video_720p'):
        require(any(all(entry[key] == selected_by_role[role]['source'][key] for key in ('path', 'sha256'))
                    for entry in replacement['outputs']), 'Video operation output: ' + role)
    require(all(replacement['poster'][key] == selected_by_role['video_poster']['source'][key] for key in ('path', 'sha256')),
            'Video operation poster output')
    require(replacement['master']['sha256'] == selection['staticReview']['master']['sha256'], 'Video current master SHA')
    return {
        'industrialStatic': {key: render[key] for key in ('tool', 'result', 'input', 'prompt', 'output', 'toolResultFileName')},
        'industrialAnimation': {'tool': animation['tool'], 'selectedInput': animation['approvedImage']},
        'heroVideo': {'source': replacement['source'], 'outputs': replacement['outputs'], 'master': replacement['master']},
    }


def verify(originals_dir):
    selection = load(STATIC / 'selected-media-release.json')
    animation = load(STATIC / 'industrial-city-animation-record.json')
    company = load(ROOT / 'docs/brand-content/company-visuals.json')
    checked_file(selection['staticReview']['master'])
    for item in selection['staticReview']['basis']:
        checked_file(item)
    for item in selection['staticReview']['brandLocations']:
        checked_file(item['evidence'])
    selected_by_role = {}
    release_paths = {}
    for item in selection['deliverables']:
        require(item['releaseAllowed'], 'Selected item is held: ' + item['path'])
        require(item['sha256'] == item['source']['sha256'], 'Selection and source disagree')
        checked_file(item['source'])
        if item['role'] in ('animated_gif', 'gif_preview'):
            require(not (ROOT / item['path']).exists(), 'Retired public GIF returned: ' + item['path'])
        else:
            checked_file(item)
        selected_by_role[item['role']] = item
        release_paths[item['path']] = item['sha256']
    originals = []
    for item in company['originalDesktopFiles']:
        name = Path(item['path']).name
        desktop_file = checked_file({'path': name, 'sha256': item['sha256']}, originals_dir)
        originals.append({**item, 'desktopFile': desktop_file})
    runtime = load(Path(__file__).with_name('runtime-media.json'))['files']
    for item in runtime:
        checked_file(item)
    result = check_gifs(selection, animation, originals)
    result.update({
        'selected': selection['deliverables'],
        'originals': [{key: item[key] for key in ('path', 'sha256')} for item in originals],
        'heroPoster': check_hero_poster(ROOT / selected_by_role['video_1080p']['path'],
                                        ROOT / selected_by_role['video_poster']['path']),
        'company': check_company(company, release_paths),
        'production': check_production(selection, selected_by_role, animation),
        'runtimeBytes': runtime,
    })
    return result


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--originals-dir', required=True, type=Path)
    print(json.dumps(verify(cli.parse_args().originals_dir), indent=2, ensure_ascii=False))
