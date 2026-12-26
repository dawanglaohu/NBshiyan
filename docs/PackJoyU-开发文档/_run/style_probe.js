/* unattended-run · style_probe.js —— 浏览器样式探针（只提醒不拦合并）
 *
 * 浏览器里：定义 styleProbe(opts)，读取页面可见元素计算样式（color、backgroundColor、
 * fontSize、borderTopLeftRadius），对照 _run/style-ledger.json 的 token 集合。
 * 规则：
 *   1) 不在 token 集合里的值 -> notice（提醒）
 *   2) 同一页面出现 >= 3 个相近值（色距<=32、字号/圆角差<=2px） -> warn（警告）
 *   3) 命中豁免（waivers / --waive） -> waived（附理由）
 *   4) 全程只提醒不拦（blocking: false，CLI 测量正常结束永远退出码 0）。
 *
 * 命令行：
 *   node style_probe.js <URL> [--tokens _run/style-ledger.json] [--page <键>]
 *        [--waive color:#ffffff --reason "图表配色"] [--main <选择器>] [--wait <选择器>]
 *        [--settle 600] [--init <脚本>] [--out <文件>]
 */
var styleProbe = (function () {
  'use strict';

  var LIMIT = 40;
  var NAMED = {
    black: [0, 0, 0], white: [255, 255, 255], red: [255, 0, 0], green: [0, 128, 0],
    blue: [0, 0, 255], gray: [128, 128, 128], grey: [128, 128, 128], transparent: null
  };

  function parseColor(value) {
    if (!value) return null;
    var s = String(value).trim().toLowerCase();
    if (!s || s === 'none' || s === 'inherit' || s === 'initial' || s === 'unset' || s === 'transparent') return null;
    if (Object.prototype.hasOwnProperty.call(NAMED, s)) return NAMED[s];
    var hex = /^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/.exec(s);
    if (hex) {
      var h = hex[1];
      if (h.length === 3) return [parseInt(h[0] + h[0], 16), parseInt(h[1] + h[1], 16), parseInt(h[2] + h[2], 16)];
      if (h.length === 8 && parseInt(h.slice(6, 8), 16) === 0) return null;
      return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
    }
    var rgb = /^rgba?\(\s*([\d.]+)\s*[,\s]\s*([\d.]+)\s*[,\s]\s*([\d.]+)(?:\s*[,/]\s*([\d.]+))?\s*\)$/.exec(s);
    if (rgb) {
      if (rgb[4] !== undefined && Number(rgb[4]) === 0) return null;
      return [Math.round(Number(rgb[1])), Math.round(Number(rgb[2])), Math.round(Number(rgb[3]))];
    }
    return null;
  }

  function normalizeColor(value) {
    var rgb = parseColor(value);
    if (!rgb) return null;
    return '#' + rgb.map(function (n) {
      var clamped = Math.max(0, Math.min(255, Math.round(n)));
      var hx = clamped.toString(16);
      return hx.length === 1 ? '0' + hx : hx;
    }).join('');
  }

  function colorDistance(a, b) {
    var ra = Array.isArray(a) ? a : parseColor(a);
    var rb = Array.isArray(b) ? b : parseColor(b);
    if (!ra || !rb) return Infinity;
    var dr = ra[0] - rb[0], dg = ra[1] - rb[1], db = ra[2] - rb[2];
    return Math.sqrt(dr * dr + dg * dg + db * db);
  }

  function normalizePx(value) {
    if (value == null) return null;
    var s = String(value).trim().toLowerCase();
    var m = /^(\d+(?:\.\d+)?)px$/.exec(s);
    if (m) return String(Math.round(Number(m[1]) * 10) / 10) + 'px';
    var rem = /^(\d+(?:\.\d+)?)rem$/.exec(s);
    if (rem) return String(Math.round(Number(rem[1]) * 160) / 10) + 'px';
    return null;
  }

  function pxNum(value) {
    var n = normalizePx(value);
    return n ? Number(n.slice(0, -2)) : NaN;
  }

  function loadTokens(spec) {
    var colors = new Set(), fontSizes = new Set(), radii = new Set(), waivers = [];
    if (!spec || typeof spec !== 'object') {
      return {colors: colors, fontSizes: fontSizes, radii: radii, waivers: waivers};
    }
    if (Array.isArray(spec.colors)) spec.colors.forEach(function (v) { var c = normalizeColor(v); if (c) colors.add(c); });
    if (Array.isArray(spec.fontSizes)) spec.fontSizes.forEach(function (v) { var n = normalizePx(v); if (n) fontSizes.add(n); });
    if (Array.isArray(spec.radii)) spec.radii.forEach(function (v) { var n = normalizePx(v); if (n) radii.add(n); });
    (spec.tokens || []).forEach(function (tok) {
      if (!tok || typeof tok !== 'object') return;
      var cat = String(tok.category || tok.type || '').toLowerCase();
      var name = String(tok.name || '').toLowerCase();
      var val = tok.value;
      var hex = normalizeColor(val);
      if (hex && (cat.indexOf('color') >= 0 || !cat)) colors.add(hex);
      var px = normalizePx(val);
      if (px) {
        if (cat.indexOf('font') >= 0 || name.indexOf('fs') >= 0 || name.indexOf('text') >= 0 || name.indexOf('font') >= 0) fontSizes.add(px);
        if (cat.indexOf('radi') >= 0 || name.indexOf('rad') >= 0 || name.indexOf('round') >= 0) radii.add(px);
      }
    });
    if (Array.isArray(spec.waivers)) waivers = spec.waivers.slice();
    return {colors: colors, fontSizes: fontSizes, radii: radii, waivers: waivers};
  }

  function matchWaiver(waivers, kind, val, pageKey) {
    var normVal = kind === 'color' ? (normalizeColor(val) || String(val)) : (normalizePx(val) || String(val));
    for (var i = 0; i < (waivers || []).length; i++) {
      var w = waivers[i];
      if (!w) continue;
      if (w.page && pageKey && w.page !== '*' && w.page !== pageKey) continue;
      if (w.rule && w.rule !== '*' && w.rule !== kind) continue;
      var wv = kind === 'color' ? (normalizeColor(w.value) || String(w.value || '')) : (normalizePx(w.value) || String(w.value || ''));
      if (!w.value || wv === normVal) return w;
    }
    return null;
  }

  function nearClusters(values, distFn, threshold) {
    var arr = Array.from(new Set(values)), out = [];
    for (var i = 0; i < arr.length; i++) {
      var group = [arr[i]];
      for (var j = 0; j < arr.length; j++) {
        if (i !== j && distFn(arr[i], arr[j]) <= threshold) group.push(arr[j]);
      }
      if (group.length >= 3) {
        group.sort();
        var key = group.join('|');
        if (!out.some(function (x) { return x.key === key; })) out.push({key: key, values: group});
      }
    }
    return out.map(function (x) { return x.values; });
  }

  function evaluateStyles(samples, tokenSpec, extraWaivers, pageKey) {
    var parsed = loadTokens(tokenSpec);
    var waivers = parsed.waivers.concat(extraWaivers || []);
    var counts = {color: {}, fontSize: {}, radius: {}};
    var firstSample = {color: {}, fontSize: {}, radius: {}};
    (samples || []).forEach(function (s) {
      if (!s) return;
      [s.color, s.backgroundColor, s.borderColor].forEach(function (raw) {
        var c = normalizeColor(raw);
        if (c) {
          counts.color[c] = (counts.color[c] || 0) + 1;
          if (!firstSample.color[c] && s.path) firstSample.color[c] = s.path;
        }
      });
      var fs = normalizePx(s.fontSize);
      if (fs) {
        counts.fontSize[fs] = (counts.fontSize[fs] || 0) + 1;
        if (!firstSample.fontSize[fs] && s.path) firstSample.fontSize[fs] = s.path;
      }
      var rad = normalizePx(s.borderRadius);
      if (rad && rad !== '0px') {
        counts.radius[rad] = (counts.radius[rad] || 0) + 1;
        if (!firstSample.radius[rad] && s.path) firstSample.radius[rad] = s.path;
      }
    });

    var notices = [], waived = [], warnings = [];
    function checkKind(kind, allowed, map) {
      Object.keys(map).sort().forEach(function (val) {
        if (allowed.size && allowed.has(val)) return;
        if (!allowed.size) return;
        var hit = matchWaiver(waivers, kind, val, pageKey);
        if (hit) {
          waived.push({level: 'waived', kind: kind, value: val, count: map[val], reason: hit.reason || 'waived'});
        } else {
          notices.push({level: 'notice', kind: kind, value: val, count: map[val], sample: firstSample[kind][val] || null});
        }
      });
    }
    checkKind('color', parsed.colors, counts.color);
    checkKind('fontSize', parsed.fontSizes, counts.fontSize);
    checkKind('radius', parsed.radii, counts.radius);

    nearClusters(Object.keys(counts.color), colorDistance, 32).forEach(function (vals) {
      warnings.push({level: 'warn', kind: 'color', reason: 'cluster>=3', values: vals});
    });
    nearClusters(Object.keys(counts.fontSize), function (a, b) { return Math.abs(pxNum(a) - pxNum(b)); }, 2).forEach(function (vals) {
      warnings.push({level: 'warn', kind: 'fontSize', reason: 'cluster>=3', values: vals});
    });
    nearClusters(Object.keys(counts.radius), function (a, b) { return Math.abs(pxNum(a) - pxNum(b)); }, 2).forEach(function (vals) {
      warnings.push({level: 'warn', kind: 'radius', reason: 'cluster>=3', values: vals});
    });

    return {
      probe: 'style',
      version: 1,
      blocking: false,
      pass: true,
      page: pageKey || null,
      tokensConfigured: {colors: parsed.colors.size, fontSizes: parsed.fontSizes.size, radii: parsed.radii.size},
      observed: {colors: Object.keys(counts.color).length, fontSizes: Object.keys(counts.fontSize).length, radii: Object.keys(counts.radius).length},
      notices: notices.slice(0, LIMIT),
      warnings: warnings.slice(0, LIMIT),
      waived: waived.slice(0, LIMIT),
      summary: {notices: notices.length, warnings: warnings.length, waived: waived.length}
    };
  }

  function probe(opts) {
    opts = opts || {};
    var doc = opts.document || (typeof document !== 'undefined' ? document : null);
    var win = opts.window || (typeof window !== 'undefined' ? window : null);
    if (!doc || !win) throw new Error('styleProbe 必须在浏览器文档上下文里运行');
    var root = opts.main ? doc.querySelector(opts.main) : (doc.querySelector('main,[role="main"]') || doc.body);
    if (!root) throw new Error('找不到主区域：' + (opts.main || 'body'));
    function path(el) {
      var parts = [];
      for (var cur = el; cur && cur.nodeType === 1 && parts.length < 4; cur = cur.parentElement) {
        var s = cur.tagName.toLowerCase();
        if (cur.id) { parts.unshift(s + '#' + cur.id); break; }
        parts.unshift(s);
      }
      return parts.join(' > ');
    }
    var samples = [];
    root.querySelectorAll('*').forEach(function (el) {
      if (samples.length >= 800) return;
      var cs = win.getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden') return;
      var r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return;
      samples.push({
        path: path(el),
        color: cs.color,
        backgroundColor: cs.backgroundColor,
        borderColor: cs.borderTopColor,
        fontSize: cs.fontSize,
        borderRadius: cs.borderTopLeftRadius
      });
    });
    var res = evaluateStyles(samples, opts.tokens || {}, opts.waivers || [], opts.page || null);
    res.url = String(win.location && win.location.href || '');
    return res;
  }

  probe.parseColor = parseColor;
  probe.normalizeColor = normalizeColor;
  probe.colorDistance = colorDistance;
  probe.normalizePx = normalizePx;
  probe.loadTokens = loadTokens;
  probe.nearClusters = nearClusters;
  probe.evaluateStyles = evaluateStyles;
  return probe;
})();

if (typeof module !== 'undefined' && module.exports) {
  module.exports = styleProbe;
  if (typeof require === 'function' && require.main === module) {
    (function cli(argv) {
      var fs = require('fs');
      var USAGE = '用法：node style_probe.js <URL> [--tokens <style-ledger.json>] [--page <页面键>] ' +
        '[--waive color:#fff --reason <原因>] [--main <选择器>] [--wait <选择器>] [--settle 600] [--init <脚本>] [--out <文件>]';
      var args = {settle: '600'}, waives = [], url = null;
      for (var i = 0; i < argv.length; i++) {
        var a = argv[i];
        if (a === '--waive') {
          var val = argv[i + 1];
          if (!val || val.slice(0, 2) === '--') { console.error(USAGE); process.exit(2); }
          waives.push(val);
          i++;
        } else if (a.slice(0, 2) === '--') {
          var v = argv[i + 1];
          if (v === undefined || v.slice(0, 2) === '--') { console.error(USAGE); process.exit(2); }
          args[a.slice(2)] = v;
          i++;
        } else if (!url) url = a;
      }
      if (!url) { console.error(USAGE); process.exit(2); }
      var cliWaivers = [];
      if (waives.length) {
        if (!args.reason) { console.error('--waive 必须同时提供 --reason'); process.exit(2); }
        cliWaivers = waives.map(function (item) {
          var idx = item.indexOf(':');
          if (idx <= 0) { console.error('--waive 格式：<rule>:<value>，例如 color:#ffffff'); process.exit(2); }
          return {rule: item.slice(0, idx), value: item.slice(idx + 1), page: args.page || '*', reason: args.reason};
        });
      }
      var tokenSpec = {};
      if (args.tokens) {
        try { tokenSpec = JSON.parse(fs.readFileSync(args.tokens, 'utf8')); } catch (e) {
          console.error('读不到 --tokens 文件：' + args.tokens); process.exit(2);
        }
      }
      var init = null;
      if (args.init) {
        try { init = fs.readFileSync(args.init, 'utf8'); } catch (e) {
          console.error('读不到 --init 脚本：' + args.init); process.exit(2);
        }
      }
      var moduleName = process.env.STYLE_PROBE_PLAYWRIGHT || process.env.DENSITY_PROBE_PLAYWRIGHT || 'playwright';
      var pw;
      try {
        pw = require(require.resolve(moduleName, {paths: [process.cwd(), __dirname]}));
      } catch (e) {
        console.error('找不到 playwright：在项目里装上，或使用 evaluateStyles 纯函数对比样式快照。');
        process.exit(2);
      }
      var src = fs.readFileSync(__filename, 'utf8');
      (async function () {
        var browser = await pw.chromium.launch();
        var result;
        try {
          var ctx = await browser.newContext({viewport: {width: 1440, height: 900}, bypassCSP: true});
          if (init) await ctx.addInitScript({content: init});
          var page = await ctx.newPage();
          await page.goto(url, {waitUntil: 'load'});
          if (args.wait) await page.waitForSelector(args.wait, {timeout: 15000});
          await page.waitForTimeout(Number(args.settle) || 0);
          result = await page.evaluate(function (input) {
            (0, eval)(input.src);
            return styleProbe(input.opts);
          }, {src: src, opts: {main: args.main, tokens: tokenSpec, waivers: cliWaivers, page: args.page || null}});
          await ctx.close();
        } finally {
          await browser.close();
        }
        var text = JSON.stringify(result, null, 2) + '\n';
        if (args.out) fs.writeFileSync(args.out, text); else process.stdout.write(text);
        process.exit(0);
      })().catch(function (e) {
        console.error(String((e && e.stack) || e));
        process.exit(2);
      });
    })(process.argv.slice(2));
  }
}
