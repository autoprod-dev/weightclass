#!/usr/bin/env python3
"""Frame-by-frame load check for Autoprod programs (built for WeightClass HQ, works on other URLs).

Captures a Chrome screencast (one image per painted frame) of:
  cold   - first open in a fresh browser profile
  reload - the same page reloaded
  myapp  - Admin page -> "My app" (WeightClass HQ coach only, when the button is shown)
at phone widths 375, 390 and 430, for each role in the config.

Every captured frame is compared with the settled screen (the last frame). A frame FAILS when its
layout differs: a different bottom navigation, missing or extra sections, a blank flash, or a
noticeable shift of content. The loading screen itself and plain fades are ignored.

Usage:
  python3 tools/flicker-check.py                      # WeightClass HQ live, all roles
  python3 tools/flicker-check.py --base http://127.0.0.1:18793
  python3 tools/flicker-check.py --config other.json --roles coach --widths 390
  python3 tools/flicker-check.py --url https://example.com/ --name landing   # any single page

Config (JSON), default tools/flicker-check.wchq.json:
  {"base": "https://www.weightclassonline.com.au",
   "roles": {"coach": {"path": "/app/index.html", "seed_state": "...json", "myapp": true},
             "solo":  {"path": "/app/client.html?solo=1&c=<token>", "seed_state": "...json"},
             "client":{"url_file": "...txt"}}}
seed_state is a Playwright storage_state file; its localStorage is copied in before the first load.
Exit code 0 = pass, 1 = flicker found, 2 = could not run.
"""
import argparse, base64, io, json, os, sys, time

SETTLE_WINDOW = 2500  # ms after the app first appears
DEFAULT_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'flicker-check.wchq.json')


def load_role(base, role, cfg):
    r = cfg['roles'][role]
    if 'url_file' in r:
        url = open(r['url_file']).read().strip()
        url = url.replace('https://www.weightclassonline.com.au', base)
    elif r.get('path', '').startswith('http'):
        url = r['path']
    else:
        url = base + r.get('path', '/')
    ls = []
    if r.get('seed_state'):
        st = json.load(open(r['seed_state']))
        ls = [k for o in st.get('origins', []) for k in o['localStorage'] if k['name'] != 'wc.seeded']
    return url, ls, bool(r.get('myapp'))


def capture(pg, cdp, frames, action, settle_ms, stamps=None):
    frames.clear()
    if stamps is not None: stamps.clear()
    cdp.send('Page.startScreencast', {'format': 'png', 'everyNthFrame': 1})
    action()
    pg.wait_for_timeout(settle_ms)
    cdp.send('Page.stopScreencast')
    pg.wait_for_timeout(200)


def signature(png_bytes, rows=64, cols=24):
    """Coarse layout signature: edge map of the frame, so colour fades don't count but shapes do."""
    from PIL import Image, ImageFilter
    im = Image.open(io.BytesIO(png_bytes)).convert('L')
    w, h = im.size
    # ignore the very top status/loader ring area? keep all.
    e = im.filter(ImageFilter.FIND_EDGES).resize((cols, rows))
    px = list(e.get_flattened_data())
    return px, im.resize((cols, rows))


def is_blank(png_bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(png_bytes)).convert('L').resize((32, 64))
    px = list(im.get_flattened_data())
    return (max(px) - min(px)) < 12


def is_loader(png_bytes):
    """Loading screen: mostly one flat dark/light background with a small mark in the middle."""
    from PIL import Image
    im = Image.open(io.BytesIO(png_bytes)).convert('L')
    w, h = im.size
    px = list(im.resize((40, 80)).get_flattened_data())
    px.sort()
    med = px[len(px) // 2]
    close = sum(1 for v in px if abs(v - med) < 14) / len(px)
    # content in the bottom strip (nav) means the app is showing
    nav = list(im.crop((0, int(h * 0.92), w, h)).resize((40, 6)).get_flattened_data())
    nav_var = max(nav) - min(nav)
    return close > 0.86 and nav_var < 40


def compare(frames, times):
    """Return list of problems. frames: png bytes in paint order; times: ms timestamps.
    The settled screen is the last frame within SETTLE_WINDOW ms after the app first appears, so later
    prompts (rating, what's new) do not count as the settled layout. Frames before the first loading
    screen (the previous page on a reload) are ignored."""
    problems = []
    if len(frames) < 2:
        return problems
    first_loader = next((i for i, f in enumerate(frames) if is_loader(f)), None)
    start = first_loader if first_loader is not None else 0
    app_idx = None
    for i in range(start, len(frames)):
        f = frames[i]
        if not is_loader(f) and not is_blank(f):
            app_idx = i
            break
    if app_idx is None:
        return problems
    t_app = times[app_idx] if times[app_idx] is not None else 0
    window = [i for i in range(app_idx, len(frames)) if times[i] is None or times[i] - t_app <= SETTLE_WINDOW]
    settled_i = window[-1] if window else len(frames) - 1
    settled = frames[settled_i]
    s_edges, _ = signature(settled)
    seen_app = False
    for i in range(start, settled_i):
        f = frames[i]
        if is_loader(f):
            if seen_app:
                problems.append((i, 'loading screen reappeared after the app was shown'))
            continue
        if is_blank(f):
            problems.append((i, 'blank flash'))
            continue
        seen_app = True
        e, _ = signature(f)
        diff = sum(1 for a, b in zip(e, s_edges) if (a > 28) != (b > 28)) / len(e)
        if diff > 0.06:
            problems.append((i, 'layout differs from settled screen (%.0f%% of edges)' % (diff * 100)))
    return problems


ADMIN_STATE = '/workspace/pp389b/admin.state.json'


def refresh_admin(base):
    """Log the Autoprod admin test account in again and save its session, so Admin -> My app is always checked.
    Password comes from the WC_ADMIN_PASSWORD environment variable and is never printed."""
    import os
    pw = os.environ.get('WC_ADMIN_PASSWORD')
    if not pw:
        print('admin login refresh: WC_ADMIN_PASSWORD not set')
        return False
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)
            ctx = b.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
            pg = ctx.new_page()
            pg.goto(base.rstrip('/') + '/app/login.html')
            pg.wait_for_timeout(1500)
            pg.fill('#em', 'autoprod.help@gmail.com')
            pg.fill('#pw', pw)
            pg.click('#go')
            pg.wait_for_timeout(6000)
            pg.goto(base.rstrip('/') + '/app/admin.html')
            pg.wait_for_timeout(4000)
            btn = pg.locator('#myapp')
            ok = bool(btn.count() and btn.is_visible())
            if ok:
                os.makedirs(os.path.dirname(ADMIN_STATE), exist_ok=True)
                ctx.storage_state(path=ADMIN_STATE)
                os.chmod(ADMIN_STATE, 0o600)
            b.close()
        print('admin login refresh:', 'ok' if ok else 'My app button not shown after login')
        return ok
    except Exception as e:
        print('admin login refresh failed:', type(e).__name__)
        return False


def run(args):
    from playwright.sync_api import sync_playwright
    cfg = json.load(open(args.config)) if not args.url else {'base': '', 'roles': {'page': {'path': args.url}}}
    if getattr(args, 'refresh_admin', False) and not args.url:
        refresh_admin(args.base or cfg.get('base') or '')
        if 'coach' in cfg.get('roles', {}):
            cfg['roles']['coach']['seed_state'] = ADMIN_STATE
            cfg['roles']['coach']['myapp'] = True
    base = (args.base or cfg.get('base') or '').rstrip('/')
    roles = args.roles.split(',') if args.roles else list(cfg['roles'].keys())
    widths = [int(w) for w in args.widths.split(',')]
    outdir = args.out or '/workspace/flicker-check-out'
    os.makedirs(outdir, exist_ok=True)
    results = []
    failed = False
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=args.chrome, headless=True)
        for role in roles:
            url, ls, myapp = load_role(base, role, cfg)
            for W in widths:
                ctx = b.new_context(viewport={'width': W, 'height': 844}, device_scale_factor=1, is_mobile=True, has_touch=True)
                if ls:
                    ctx.add_init_script("(function(){try{if(!localStorage.getItem('wc.seeded')){var L=%s;L.forEach(function(k){localStorage.setItem(k.name,k.value)});localStorage.setItem('wc.seeded','1')}}catch(e){}})()" % json.dumps(ls))
                if args.android:
                    ctx.add_init_script("window.Capacitor={isNativePlatform:()=>true,getPlatform:()=>'android',registerPlugin:()=>undefined,Plugins:{}};")
                pg = ctx.new_page()
                cdp = ctx.new_cdp_session(pg)
                frames = []
                stamps = []
                def onf(e):
                    frames.append(base64.b64decode(e['data'])); stamps.append((e.get('metadata') or {}).get('timestamp'))
                    try:
                        cdp.send('Page.screencastFrameAck', {'sessionId': e['sessionId']})
                    except Exception:
                        pass
                cdp.on('Page.screencastFrame', onf)
                modes = ['cold', 'reload'] + (['myapp'] if myapp else [])
                for mode in modes:
                    if mode == 'cold':
                        capture(pg, cdp, frames, lambda: pg.goto(url, wait_until='load'), args.settle, stamps)
                    elif mode == 'reload':
                        capture(pg, cdp, frames, lambda: pg.reload(wait_until='load'), args.settle, stamps)
                    else:
                        pg.goto(base + '/app/admin.html', wait_until='load')
                        pg.wait_for_timeout(4000)
                        btn = pg.locator('#myapp')
                        if not (btn.count() and btn.is_visible()):
                            # v1.23.145: a skipped My app step counts as a failure, so it can never pass silently
                            results.append((role, W, mode, 'FAIL', 'My app button not shown (admin test login missing or expired?)'))
                            failed = True
                            continue
                        capture(pg, cdp, frames, lambda: btn.click(), args.settle, stamps)
                    tl = [None if x is None else x * 1000 for x in stamps]
                    probs = compare(list(frames), tl)
                    tag = '%s-%d-%s' % (role, W, mode)
                    status = 'FAIL' if probs else 'pass'
                    if probs:
                        failed = True
                        d = os.path.join(outdir, tag)
                        os.makedirs(d, exist_ok=True)
                        for i, f in enumerate(frames):
                            open(os.path.join(d, '%03d.png' % i), 'wb').write(f)
                    results.append((role, W, mode, status, '; '.join('frame %d: %s' % x for x in probs[:6]) + (' (%d frames)' % len(frames))))
                ctx.close()
        b.close()
    for r in results:
        print('%-7s %4s %-6s %-7s %s' % r)
    print('FLICKER CHECK', 'FAILED' if failed else 'PASSED', '| frames saved for failures in', outdir)
    return 1 if failed else 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', default=DEFAULT_CONFIG)
    ap.add_argument('--base')
    ap.add_argument('--roles')
    ap.add_argument('--widths', default='375,390,430')
    ap.add_argument('--url', help='check one arbitrary page instead of the config roles')
    ap.add_argument('--name', default='page')
    ap.add_argument('--settle', type=int, default=7000)
    ap.add_argument('--out')
    ap.add_argument('--android', action='store_true', help='pretend to be the Android app wrapper')
    ap.add_argument('--chrome', default='/usr/bin/google-chrome')
    ap.add_argument('--refresh-admin', action='store_true', help='log the Autoprod admin test account in again first (password from WC_ADMIN_PASSWORD) and use it for the coach / My app checks')
    a = ap.parse_args()
    try:
        sys.exit(run(a))
    except Exception as e:
        print('FLICKER CHECK could not run:', e)
        sys.exit(2)
