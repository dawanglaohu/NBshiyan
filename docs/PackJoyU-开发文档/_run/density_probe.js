/* unattended-run · density_probe.js —— 桌面密度与内部排版几何探针（references/density.md 第 4 节）
 *
 * 浏览器里：定义 densityProbe(opts)，量主区域的填充率、横向空带、空网格轨、断点放大的间距、
 * 超契约的块间距与卡片内边距，以及 8 项确定性内部排版几何与反作弊检查，返回一段 JSON。不改页面，不依赖框架。
 *   Playwright MCP browser_evaluate：() => { <本文件全文>; return densityProbe({type: 'work', density: 8}); }
 *   Playwright 脚本：page.evaluate(({src, opts}) => { (0, eval)(src); return densityProbe(opts); }, {src, opts})
 * 命令行（项目里装了 playwright 才能用）：
 *   node density_probe.js <URL> --type work|form|card|editorial|commerce-grid|brand|landing [--density 8] [--gutter 16 --gap 12 --pad 14]
 *        [--main <选择器>] [--rail <选择器>] [--wait <选择器>] [--settle 600] [--init <脚本>]
 *        [--viewports 1440x900,1280x800,1024x768,390x844] [--screenshots-dir <目录>] [--out <文件>]
 *        [--waive D2,D6 --reason <原因>]
 *   --type 取 editorial|commerce-grid|brand|landing 时尊重非后台语域的叙事留白（D1/D2/D4/D5/D6 记 n/a），仍严格检查横向溢出与内部排版几何项。
 *   --waive 点名的底线照量照报，但不算这一页不过（横向溢出与物理穿模不能豁免）；必须带 --reason。
 *   页面没有任何 Tailwind 式的间距类时 D1 记 n/a：它靠类名判断，无从量起。
 *   --init 的脚本在每个视口的页面脚本之前执行，用来带上登录态（比如把令牌写进 sessionStorage）。
 *   任一视口 verdict.pass 为 false 时退出码 1；用法错误、找不到 playwright、页面打不开、
 *   打开后停在别的地址（多半被登录守卫转走，这时不量）退出码 2。
 */
var densityProbe = (function () {
  'use strict';

  // DENSITY -> [页边距, 块间距, 卡片内边距]，取 density.md 第 1 节每档的上沿
  var SCALE = {9: [12, 8, 12], 8: [16, 12, 14], 7: [20, 16, 16], 6: [24, 16, 18], 5: [28, 20, 22], 4: [28, 20, 22]};
  var MOBILE_BELOW = 768;
  var SPACING = /^(?:(sm|md|lg|xl|2xl):)?(-?)(px|py|pt|pr|pb|pl|p|mx|my|mt|mr|mb|ml|m|gap-x|gap-y|gap|space-x|space-y)-(.+)$/;
  var FAMILY = {px: 'p', py: 'p', pt: 'p', pr: 'p', pb: 'p', pl: 'p',
                mx: 'm', my: 'm', mt: 'm', mr: 'm', mb: 'm', ml: 'm', 'gap-x': 'gap', 'gap-y': 'gap'};
  var REPLACED = /^(IMG|SVG|CANVAS|VIDEO|INPUT|SELECT|TEXTAREA|BUTTON|PROGRESS|METER|IFRAME)$/;
  var LIMIT = 30;

  function num(v, dflt) {
    var n = Number(v);
    return isFinite(n) && n > 0 ? n : dflt;
  }

  function contract(opts) {
    opts = opts || {};
    var d = Math.max(4, Math.min(9, Math.round(Number(opts.density) || 8)));
    var row = SCALE[d];
    return {density: d, gutter: num(opts.gutter, row[0]), gap: num(opts.gap, row[1]), pad: num(opts.pad, row[2])};
  }

  // 'p-6' -> 24；'p-[18px]' -> 18；'p-[var(--sp-4)]' -> 按 CSS 变量解析；'px' -> 1；认不出 -> null
  function spacingPx(value, resolveVar) {
    value = String(value);
    if (value === 'px') return 1;
    if (/^\d+(\.\d+)?$/.test(value)) return Number(value) * 4;
    var m = /^\[(.+)\]$/.exec(value);
    if (!m) return null;
    var inner = m[1];
    var v = /^var\((--[\w-]+)\)$/.exec(inner);
    if (v) inner = resolveVar ? String(resolveVar(v[1]) || '').trim() : '';
    var px = /^(\d+(?:\.\d+)?)px$/.exec(inner);
    if (px) return Number(px[1]);
    var rem = /^(\d+(?:\.\d+)?)rem$/.exec(inner);
    if (rem) return Number(rem[1]) * 16;
    return null;
  }

  // 一个元素的类名 -> 断点前缀把间距调大的条目（D1）。负值是叠压效果，不算留白
  function growthOf(classes, resolveVar) {
    var base = {}, pref = [];
    (classes || []).forEach(function (c) {
      var m = SPACING.exec(c);
      if (!m || m[2] === '-') return;
      var px = spacingPx(m[4], resolveVar);
      if (!m[1]) base[m[3]] = px;          // 认不出的基准值记 null：无从比较，不判
      else if (px !== null) pref.push({prop: m[3], px: px, cls: c});
    });
    var out = [];
    pref.forEach(function (p) {
      var key = p.prop in base ? p.prop : (FAMILY[p.prop] && FAMILY[p.prop] in base ? FAMILY[p.prop] : null);
      var b = key === null ? 0 : base[key];
      if (b === null) return;
      if (p.px > b) out.push({cls: p.cls, from: b, to: p.px});
    });
    return out;
  }

  // 横向区间合并；相距不超过 tol 的并成一段
  function merge(intervals, tol) {
    var xs = (intervals || []).filter(function (i) { return i[1] - i[0] > 0; })
      .map(function (i) { return [i[0], i[1]]; })
      .sort(function (a, b) { return a[0] - b[0]; });
    var out = [];
    xs.forEach(function (i) {
      var last = out[out.length - 1];
      if (last && i[0] <= last[1] + (tol || 0)) last[1] = Math.max(last[1], i[1]);
      else out.push(i);
    });
    return out;
  }

  var WAIVABLE_RE = /^(?:D[1-6]|PRIMARY_TABLE_HSCROLL|MID_VIEWPORT_SQUEEZE|ROW_WRAP_OVERLOAD|DL_KV_MISALIGNED)$/;
  var CLIP_TARGETS = 'td, th, dd, button, [role="button"], .badge, [class*="badge"], [class*="status-pill"], [class*="tag"]';
  var BLANKET_TRUNC_TARGETS = 'button, [role="button"], dd';
  var NON_VISUAL_TAGS = /^(?:COLGROUP|COL|TEMPLATE|SCRIPT|STYLE|NOSCRIPT|HEAD|META|LINK)$/;
  var NON_PRODUCT_TYPES = {editorial: 1, 'commerce-grid': 1, brand: 1, landing: 1};
  var ALLOWED_TYPES = {work: 1, form: 1, card: 1, editorial: 1, 'commerce-grid': 1, brand: 1, landing: 1};

  // 六条密度底线 + 八项内部排版几何与反作弊检查的判定。m 是量出来的数；type 取 work / form / card / editorial / commerce-grid / brand / landing
  function verdict(m, type, c, mobile, waive) {
    var v = {};
    var nonProduct = !!NON_PRODUCT_TYPES[type];
    // D1 reads utility class names (sm:p-6 and the like). A page without any gives it nothing to judge; non-product pages allow responsive breathing room.
    v.D1 = (mobile || nonProduct || m.spacingClasses === 0) ? 'n/a' : (m.growth.length ? 'fail' : 'pass');   // 断点类只在宽屏生效，桌面那两趟已经判过
    v.tailwindDetected = m.spacingClasses > 0;
    v.d1Reason = mobile ? 'mobile-na' : (nonProduct ? 'non-product-na' : (m.spacingClasses === 0 ? 'non-tailwind-na' : null));
    if (mobile || type === 'card' || nonProduct) v.D2 = 'n/a';
    else if (type === 'form') v.D2 = (m.fill >= 0.55 && m.leftGap <= c.gutter + 24) ? 'pass' : 'fail';
    else v.D2 = m.fill >= 0.85 ? 'pass' : 'fail';
    v.D3 = m.emptyTracks.length ? 'fail' : 'pass';
    v.D4 = (mobile || nonProduct) ? 'n/a' : ((m.gapOffenders.length || m.padOffenders.length) ? 'fail' : 'pass');
    v.D5 = (mobile || nonProduct) ? 'n/a' : (m.sparseBlocks.length ? 'fail' : 'pass');
    if (mobile || type === 'card' || nonProduct) v.D6 = 'n/a';
    else {
      var limit = 0.15 * m.avail.width;
      var edges = type === 'work' ? Math.max(m.leftGap - c.gutter, m.rightGap - c.gutter) : 0;
      v.D6 = (m.interiorBand.px <= limit && edges <= limit) ? 'pass' : 'fail';
    }
    if (!m.contentFound) { v.D2 = (mobile || type === 'card' || nonProduct) ? v.D2 : 'fail'; v.note = '主区域第一屏没有可见内容：页面没加载完，或 main 选择器不对'; }
    v.overflow = (m.overflowX || 0) > 1 ? 'fail' : 'pass';   // 任何宽度都不许横向溢出；手机对照主要看它
    var vw = m.viewport && m.viewport.width ? m.viewport.width : (mobile ? 390 : 1440);
    v.TEXT_OVERFLOW_CLIP_RISK = (m.textOverflowClipRisks || []).length ? 'fail' : 'pass';
    v.PRIMARY_TABLE_HSCROLL = (mobile || vw < 1440 || type === 'card') ? 'n/a' : ((m.primaryTableHscroll || []).length ? 'fail' : 'pass');
    v.MOBILE_STICKY_EXCESS = mobile ? ((m.mobileStickyExcess || []).length ? 'fail' : 'pass') : 'n/a';
    v.DL_KV_MISALIGNED = (m.dlKvMisaligned || []).length ? 'fail' : 'pass';
    v.SIBLING_OVERLAP = (m.siblingOverlaps || []).length ? 'fail' : 'pass';
    v.MID_VIEWPORT_SQUEEZE = (!mobile && vw >= 1024 && vw <= 1439 && type !== 'card') ? ((m.midViewportSqueeze || []).length ? 'fail' : 'pass') : 'n/a';
    v.ROW_WRAP_OVERLOAD = (m.rowWrapOverload || []).length ? 'fail' : 'pass';
    v.ROOT_OVERFLOW_MASKED = (m.rootOverflowMasked || []).length ? 'fail' : 'pass';
    v.BLANKET_TEXT_TRUNCATION = (m.blanketTextTruncation || []).length ? 'fail' : 'pass';
    // A waived line is still measured and reported; it does not fail the page. Horizontal overflow, root masking, blanket truncation, and physical overlaps cannot be waived.
    v.waived = (waive || []).filter(function (k) { return WAIVABLE_RE.test(k) && v[k] === 'fail'; });
    v.waived.forEach(function (k) { v[k] = 'waived'; });
    var layoutKeys = ['TEXT_OVERFLOW_CLIP_RISK', 'PRIMARY_TABLE_HSCROLL', 'MOBILE_STICKY_EXCESS',
                      'DL_KV_MISALIGNED', 'SIBLING_OVERLAP', 'MID_VIEWPORT_SQUEEZE', 'ROW_WRAP_OVERLOAD',
                      'ROOT_OVERFLOW_MASKED', 'BLANKET_TEXT_TRUNCATION'];
    v.layoutPass = layoutKeys.every(function (k) { return v[k] !== 'fail'; });
    v.pass = ['D1', 'D2', 'D3', 'D4', 'D5', 'D6', 'overflow'].every(function (k) { return v[k] !== 'fail'; }) && v.layoutPass;
    return v;
  }

  function round(x, n) { var p = Math.pow(10, n); return Math.round(x * p) / p; }

  function isNonVisualTag(el) {
    return !!(el && el.tagName && NON_VISUAL_TAGS.test(String(el.tagName).toUpperCase()));
  }

  function splitSelectors(selText) {
    var out = [], cur = '', depth = 0, s = String(selText || '');
    for (var i = 0; i < s.length; i++) {
      var ch = s.charAt(i);
      if (ch === '(' || ch === '[') depth++;
      else if ((ch === ')' || ch === ']') && depth > 0) depth--;
      if (ch === ',' && depth === 0) {
        if (cur.trim()) out.push(cur.trim());
        cur = '';
      } else cur += ch;
    }
    if (cur.trim()) out.push(cur.trim());
    return out;
  }

  function expandTopSelectors(selText) {
    var raw = splitSelectors(selText), out = [];
    for (var i = 0; i < raw.length; i++) {
      var s = raw[i];
      var m = /^:(?:is|where)\((.+)\)$/i.exec(s);
      if (m) {
        var inner = splitSelectors(m[1]);
        for (var j = 0; j < inner.length; j++) out.push(inner[j]);
      } else out.push(s);
    }
    return out;
  }

  function ruleProp(rule, camel, kebab) {
    var st = rule && rule.style;
    var v = '';
    if (st) {
      if (typeof st.getPropertyValue === 'function') v = String(st.getPropertyValue(kebab) || '');
      if (!v && st[camel] != null) v = String(st[camel]);
      if (!v && st[kebab] != null) v = String(st[kebab]);
    }
    if (!v) {
      var raw = String((rule && rule.cssText) || (st && st.cssText) || '');
      if (raw) {
        var re = new RegExp('(?:^|[{;\\s])' + kebab + '\\s*:\\s*([^;!}]+)', 'i');
        var m = re.exec(raw);
        if (m) v = m[1];
      }
    }
    return v.replace(/!important/ig, '').trim().toLowerCase();
  }

  function walkStyleRules(doc, win, cb) {
    var sheets = doc && doc.styleSheets;
    if (!sheets || !sheets.length) return;
    function visitList(rules) {
      if (!rules || !rules.length) return;
      for (var i = 0; i < rules.length; i++) {
        var r = rules[i];
        if (!r) continue;
        if (r.media && r.media.mediaText && win && typeof win.matchMedia === 'function') {
          try { if (!win.matchMedia(r.media.mediaText).matches) continue; } catch (e) {}
        }
        if (r.selectorText) cb(r);
        var sub = null;
        try { sub = r.cssRules || r.rules || null; } catch (e2) { sub = null; }
        if (sub && sub.length) visitList(sub);
      }
    }
    for (var s = 0; s < sheets.length; s++) {
      var sheet = sheets[s];
      if (!sheet || sheet.disabled) continue;
      var list = null;
      try { list = sheet.cssRules || sheet.rules || null; } catch (e) { list = null; }
      if (list) visitList(list);
    }
  }

  function bareTruncationTarget(sel) {
    var s = String(sel || '').trim();
    if (!s || s.indexOf('::') >= 0 || s.indexOf(':before') >= 0 || s.indexOf(':after') >= 0) return null;
    if (s.indexOf('.') >= 0 || s.indexOf('#') >= 0) return null;
    if (/^\[role\s*=\s*['"]?button['"]?\]$/i.test(s)) return 'button';
    if (s.indexOf('[') >= 0 || s.indexOf(':') >= 0) return null;
    if (/^(?:(?:html|body|main|dl|div|section|article|aside|header|footer|form)\s*(?:>\s*)?)*button$/i.test(s)) return 'button';
    if (/^(?:(?:html|body|main|dl|div|section|article|aside)\s*(?:>\s*)?)*dd$/i.test(s)) return 'dd';
    return null;
  }

  function probe(opts) {
    opts = opts || {};
    var rawType = opts.type ? String(opts.type) : '';
    var type = ALLOWED_TYPES[rawType] ? rawType : 'work';
    var c = contract(opts);
    var doc = document, win = window;
    var vw = doc.documentElement.clientWidth || win.innerWidth, vh = win.innerHeight;
    var mobile = vw < MOBILE_BELOW;
    var rootStyle = win.getComputedStyle(doc.documentElement);
    var resolveVar = function (name) { return rootStyle.getPropertyValue(name); };

    function pick(sel) { try { return sel ? doc.querySelector(sel) : null; } catch (e) { return null; } }
    function style(el) { return win.getComputedStyle(el); }
    function shown(el, cs) {
      cs = cs || style(el);
      if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return false;
      var r = el.getBoundingClientRect();
      return r.width >= 1 && r.height >= 1;
    }
    function path(el) {
      var parts = [];
      for (var n = el, i = 0; n && n.nodeType === 1 && i < 4; n = n.parentElement, i++) {
        var s = n.tagName.toLowerCase();
        if (n.id) { parts.unshift(s + '#' + n.id); break; }
        var cls = String(n.getAttribute('class') || '').trim().split(/\s+/).filter(Boolean).slice(0, 3);
        if (cls.length) s += '.' + cls.join('.').replace(/:/g, '\\:');
        parts.unshift(s);
      }
      return parts.join(' > ');
    }
    function px(v) { var n = parseFloat(v); return isFinite(n) ? n : 0; }
    function alpha(color) {
      if (!color || color === 'transparent') return 0;
      var m = /rgba?\(([^)]+)\)/.exec(color);
      if (!m) return 1;
      var parts = m[1].split(/[\s,\/]+/).filter(Boolean);
      return parts.length >= 4 ? Number(parts[3]) : 1;
    }
    function surface(cs) {
      if (alpha(cs.backgroundColor) > 0.02 || (cs.backgroundImage && cs.backgroundImage !== 'none')) return true;
      return ['Top', 'Right', 'Bottom', 'Left'].some(function (s) {
        return px(cs['border' + s + 'Width']) > 0 && cs['border' + s + 'Style'] !== 'none' && alpha(cs['border' + s + 'Color']) > 0.02;
      });
    }
    function inflowChildren(el) {
      var out = [];
      for (var i = 0; i < el.children.length; i++) {
        var ch = el.children[i];
        if (isNonVisualTag(ch)) continue;
        var cs = style(ch);
        if (cs.position === 'absolute' || cs.position === 'fixed' || !shown(ch, cs)) continue;
        out.push(ch);
      }
      return out;
    }

    var main = pick(opts.main) || doc.querySelector('main') || doc.querySelector('[role=main]') || doc.body;
    var everything = Array.prototype.slice.call(doc.querySelectorAll('body *')).filter(function (el) {
      return !isNonVisualTag(el);
    });
    // 左栏：贴左边、高 >= 60% 视口、宽 <= 35% 视口；先认语义标签，认不到再按几何找，且不能是 main 的祖先
    function railLike(el) {
      if (el === main || el.contains(main)) return false;
      var rr = el.getBoundingClientRect();
      return rr.left <= 8 && rr.height >= 0.6 * vh && rr.width > 40 && rr.width <= 0.35 * vw && shown(el);
    }
    var rail = opts.rail ? pick(opts.rail) : null;
    if (!opts.rail) {
      var semantic = everything.filter(function (el) { return el.matches('aside, nav, [role=navigation], [role=complementary]'); });
      rail = semantic.filter(railLike)[0] || null;
      if (!rail) {
        rail = everything.filter(function (el) {
          var parent = el.parentElement;
          if (!parent || !railLike(el)) return false;
          var ps = style(parent);
          return (ps.display.indexOf('flex') >= 0 && ps.flexDirection.indexOf('row') === 0) || ps.display.indexOf('grid') >= 0;
        })[0] || null;
      }
    }
    var railRect = rail && shown(rail) ? rail.getBoundingClientRect() : null;
    var availLeft = railRect && railRect.left <= 8 ? Math.max(0, railRect.right) : 0;
    var avail = {left: availLeft, right: vw, width: Math.max(1, vw - availLeft)};

    var fixed = everything.filter(function (el) { return style(el).position === 'fixed'; });
    // 通栏：贴着视口顶部或底部、横跨可用宽度、高 <= 72 的条（顶栏、工具栏、面包屑、底栏）。
    // 它们两端都有字，算进内容跨度会把填充率抬到 1；里面的间距照常量
    var bars = everything.filter(function (el) {
      var br = el.getBoundingClientRect();
      return br.width >= 0.9 * avail.width && br.height >= 16 && br.height <= 72 &&
        (br.top <= 0.2 * vh || br.bottom >= 0.9 * vh) && !el.contains(main) && shown(el);
    });
    function excluded(el) {
      if (rail && rail.contains(el)) return true;
      for (var k = 0; k < fixed.length; k++) if (fixed[k].contains(el)) return true;
      return false;
    }
    function inBar(el) {
      for (var k = 0; k < bars.length; k++) if (bars[k].contains(el)) return true;
      return false;
    }

    var intervals = [], gapOffenders = [], padOffenders = [], sparseBlocks = [], emptyTracks = [], centeredCaps = [];
    var textOverflowClipRisks = [], primaryTableHscroll = [], mobileStickyExcess = [];
    var dlKvMisaligned = [], siblingOverlaps = [], midViewportSqueeze = [], rowWrapOverload = [];
    var rootOverflowMasked = [], blanketTextTruncation = [];
    var range = doc.createRange();
    var nodes = [main].concat(Array.prototype.slice.call(main.querySelectorAll('*')));
    nodes.forEach(function (el) {
      if (isNonVisualTag(el) || excluded(el)) return;
      var cs = style(el);
      if (!shown(el, cs)) return;
      var r = el.getBoundingClientRect();
      var onScreen = r.bottom > 0 && r.top < vh;
      var isSvg = el.tagName && (el.tagName.toLowerCase() === 'svg' || (el.namespaceURI && el.namespaceURI.indexOf('svg') >= 0));
      var tagUpper = el.tagName ? String(el.tagName).toUpperCase() : '';

      // TEXT_OVERFLOW_CLIP_RISK：td/th/dd/button/badge 出现 scrollWidth > clientWidth + 1 且 overflowX === 'visible'
      // 注：table-layout:fixed 的 td/th 合法配套 ellipsis；dd 应正常换行（overflow-wrap:anywhere），button 应留足尺寸预算，严禁对 button/dd 套全局 nowrap+ellipsis
      if (!isSvg && el.matches && el.matches(CLIP_TARGETS) && textOverflowClipRisks.length < LIMIT) {
        var cw = el.clientWidth, sw = el.scrollWidth;
        if (cw > 0 && sw > cw + 1 && cs.overflowX === 'visible') {
          var isBtnTarget = tagUpper === 'BUTTON' || (el.getAttribute && el.getAttribute('role') === 'button');
          textOverflowClipRisks.push({
            code: 'TEXT_OVERFLOW_CLIP_RISK',
            selector: path(el),
            scrollWidth: Math.round(sw),
            clientWidth: Math.round(cw),
            overflowX: cs.overflowX,
            text: (el.textContent || '').trim().slice(0, 40),
            remedy: isBtnTarget ? 'expand-button-or-layout-budget' : (tagUpper === 'DD' ? 'allow-wrap-with-overflow-wrap-anywhere' : 'fixed-cell-ellipsis-or-widen-column')
          });
        }
      }

      // BLANKET_TEXT_TRUNCATION（DOM 级）：可见 button / [role="button"] / dd 被施加 overflow-x:hidden|clip + ellipsis + nowrap 且内容实际发生截断
      if (!isSvg && el.matches && el.matches(BLANKET_TRUNC_TARGETS) && blanketTextTruncation.length < LIMIT) {
        var bcw = el.clientWidth, bsw = el.scrollWidth;
        if (bcw > 0 && bsw > bcw + 1 &&
            (cs.overflowX === 'hidden' || cs.overflowX === 'clip') &&
            cs.textOverflow === 'ellipsis' && cs.whiteSpace === 'nowrap') {
          blanketTextTruncation.push({
            code: 'BLANKET_TEXT_TRUNCATION',
            reason: 'element-text-truncated',
            selector: path(el),
            scrollWidth: Math.round(bsw),
            clientWidth: Math.round(bcw),
            text: (el.textContent || '').trim().slice(0, 40)
          });
        }
      }

      // 内容的横向跨度：文字按字形量，替换元素与控件按盒子量，有底色或描边的面按盒子量（通栏的面不算，它只是背景）
      if (onScreen && !inBar(el)) {
        for (var t = 0; t < el.childNodes.length; t++) {
          var node = el.childNodes[t];
          if (node.nodeType === 3 && node.nodeValue.trim()) {
            range.selectNodeContents(node);
            var tr = range.getBoundingClientRect();
            if (tr.width > 0) intervals.push([tr.left, tr.right]);
          }
        }
        if (REPLACED.test(el.tagName.toUpperCase())) intervals.push([r.left, r.right]);
        // 通宽的面：矮的是整行（表格行、列表行），算内容；高的是页面底板，不算
        else if (el !== main && surface(cs) && (r.width < 0.97 * avail.width || r.height <= 120)) intervals.push([r.left, r.right]);
      }

      var pads = [px(cs.paddingTop), px(cs.paddingRight), px(cs.paddingBottom), px(cs.paddingLeft)];
      var pad = Math.max.apply(null, pads);
      var isControl = REPLACED.test(el.tagName.toUpperCase()) || el.getAttribute('role') === 'button';

      // D4：卡片内边距
      if (!isControl && el !== main && surface(cs) && px(cs.borderTopLeftRadius) >= 4 &&
          r.width >= 160 && r.height >= 40 && r.width < 0.97 * avail.width && pad > c.pad + 4) {
        padOffenders.push({path: path(el), pad: pad, limit: c.pad + 4});
      }
      // D5：大内边距、少内容的块
      var text = (el.textContent || '').trim();
      if (pad >= 32 && r.height >= 80 && text.length < 120 && el.children.length <= 4) {
        sparseBlocks.push({path: path(el), pad: pad, text: text.slice(0, 40)});
      }
      // D2：居中限宽
      var ml = px(cs.marginLeft), mr = px(cs.marginRight);
      if (el !== main && cs.maxWidth !== 'none' && ml > 16 && Math.abs(ml - mr) <= 2 &&
          r.width >= 240 && r.width < 0.8 * avail.width) {
        centeredCaps.push({path: path(el), maxWidth: cs.maxWidth, width: round(r.width, 1)});
      }

      var kids = inflowChildren(el);
      // SIBLING_OVERLAP：同级非定位可见兄弟元素 getBoundingClientRect() 发生实质相交，或未裁剪单元格内容穿模伸入相邻兄弟
      if (!isSvg && kids.length >= 2 && siblingOverlaps.length < LIMIT) {
        var kRects = kids.map(function (k) { return k.getBoundingClientRect(); });
        for (var aIdx = 0; aIdx < kids.length && siblingOverlaps.length < LIMIT; aIdx++) {
          var ra = kRects[aIdx];
          for (var bIdx = aIdx + 1; bIdx < kids.length && siblingOverlaps.length < LIMIT; bIdx++) {
            var rb = kRects[bIdx];
            var ix = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
            var iy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
            if (ix > 2 && iy > 2) {
              siblingOverlaps.push({
                code: 'SIBLING_OVERLAP',
                selector: path(kids[aIdx]),
                otherSelector: path(kids[bIdx]),
                overlapWidth: round(ix, 1),
                overlapHeight: round(iy, 1)
              });
            }
          }
          if (aIdx + 1 < kids.length && siblingOverlaps.length < LIMIT) {
            var kcs = style(kids[aIdx]), nextR = kRects[aIdx + 1];
            if (kcs.overflowX === 'visible' && Math.min(ra.bottom, nextR.bottom) - Math.max(ra.top, nextR.top) > 2 && nextR.left >= ra.right - 2) {
              range.selectNodeContents(kids[aIdx]);
              var cr = range.getBoundingClientRect();
              if (cr.width > 0 && cr.right > nextR.left + 2) {
                siblingOverlaps.push({
                  code: 'SIBLING_OVERLAP',
                  selector: path(kids[aIdx]),
                  otherSelector: path(kids[aIdx + 1]),
                  reason: 'unclipped-content-bleed',
                  overlapWidth: round(cr.right - nextR.left, 1),
                  overlapHeight: round(Math.min(cr.bottom, nextR.bottom) - Math.max(cr.top, nextR.top), 1)
                });
              }
            }
          }
        }
      }
      // ROW_WRAP_OVERLOAD：列表/任务/控件行内 flex-wrap 折出 >= 3 个视觉行
      if (!isSvg && kids.length >= 3 && rowWrapOverload.length < LIMIT &&
          cs.display.indexOf('flex') >= 0 && cs.flexDirection.indexOf('row') === 0 &&
          (cs.flexWrap === 'wrap' || cs.flexWrap === 'wrap-reverse')) {
        var maxKidH = 0;
        var lineTops = [];
        kids.forEach(function (k) {
          var kr = k.getBoundingClientRect();
          if (kr.height > maxKidH) maxKidH = kr.height;
          if (!lineTops.some(function (t0) { return Math.abs(t0 - kr.top) <= 8; })) lineTops.push(kr.top);
        });
        var isRowLike = maxKidH <= 48 ||
          (el.matches && el.matches('li, [role="listitem"], [role="row"], [class*="row"], [class*="item"], [class*="task"], [class*="line"], [class*="toolbar"], [class*="strip"], [class*="meta"], [class*="actions"]')) ||
          (el.parentElement && el.parentElement.matches && el.parentElement.matches('ul, ol, [role="list"]'));
        if (isRowLike && lineTops.length >= 3) {
          rowWrapOverload.push({
            code: 'ROW_WRAP_OVERLOAD',
            selector: path(el),
            wrappedLines: lineTops.length,
            itemCount: kids.length
          });
        }
      }
      if (kids.length < 2 && !(cs.display.indexOf('grid') >= 0 && kids.length >= 1)) return;
      var spaced = /space-(between|around|evenly)/.test(cs.justifyContent);

      // D4：相邻块间距（竖向堆叠的兄弟之间的净间距）。超过四分之一屏高的是 mt-auto 一类的推挤，不算间距
      var worst = 0;
      if (!spaced) {
        for (var j = 1; j < kids.length; j++) {
          var a = kids[j - 1].getBoundingClientRect(), b = kids[j].getBoundingClientRect();
          var between = b.top - a.bottom;
          if (b.top >= a.bottom - 1 && b.left < a.right && a.left < b.right && between < 0.25 * vh) worst = Math.max(worst, between);
        }
        var colGap = px(cs.columnGap);
        if (cs.display.indexOf('flex') >= 0 && cs.flexDirection.indexOf('row') === 0) worst = Math.max(worst, colGap);
        if (cs.display.indexOf('grid') >= 0) worst = Math.max(worst, colGap, px(cs.rowGap));
      }
      if (worst > c.gap * 1.5 + 0.5) gapOffenders.push({path: path(el), gap: round(worst, 1), limit: c.gap * 1.5});

      // D3：多列网格里没被占用的宽度
      if (cs.display.indexOf('grid') >= 0) {
        var tracks = String(cs.gridTemplateColumns || '').split(/\s+/).map(px).filter(function (w) { return w > 0; });
        if (tracks.length >= 2) {
          var left = r.left + px(cs.paddingLeft) + px(cs.borderLeftWidth);
          var right = r.right - px(cs.paddingRight) - px(cs.borderRightWidth);
          var used = merge(kids.map(function (k) { var kr = k.getBoundingClientRect(); return [kr.left, kr.right]; }), px(cs.columnGap) + 2);
          if (used.length) {
            var wasted = Math.max(0, used[0][0] - left) + Math.max(0, right - used[used.length - 1][1]);
            for (var u = 1; u < used.length; u++) wasted += used[u][0] - used[u - 1][1];
            if (wasted >= 120 && wasted >= 0.1 * (right - left)) {
              emptyTracks.push({path: path(el), tracks: tracks.length, items: kids.length, wasted: round(wasted, 1)});
            }
          }
        }
      }
    });

    // 表格级几何检查：PRIMARY_TABLE_HSCROLL、MOBILE_STICKY_EXCESS、MID_VIEWPORT_SQUEEZE
    Array.prototype.slice.call(main.querySelectorAll('table')).forEach(function (tbl) {
      if (excluded(tbl) || !shown(tbl)) return;
      var tr = tbl.getBoundingClientRect();
      var wrap = null;
      for (var p = tbl.parentElement; p && p !== main && p !== doc.body; p = p.parentElement) {
        var pcs = style(p);
        if (pcs.overflowX === 'auto' || pcs.overflowX === 'scroll' || pcs.overflowX === 'hidden' || p.scrollWidth > p.clientWidth + 1) {
          wrap = p;
          break;
        }
      }
      if (!mobile && vw >= 1440 && type !== 'card' && primaryTableHscroll.length < LIMIT) {
        var host = wrap || tbl.parentElement || main;
        var hostCw = host.clientWidth || Math.round(host.getBoundingClientRect().width);
        var hostSw = wrap ? Math.max(wrap.scrollWidth, Math.round(tr.width)) : Math.round(tr.width);
        if (hostCw > 0 && hostSw > hostCw + 1) {
          primaryTableHscroll.push({
            code: 'PRIMARY_TABLE_HSCROLL',
            selector: path(wrap || tbl),
            tableSelector: path(tbl),
            scrollWidth: Math.round(hostSw),
            clientWidth: Math.round(hostCw)
          });
        }
      }
      if (mobile && mobileStickyExcess.length < LIMIT) {
        var maxStickyW = 0, worstCells = [];
        Array.prototype.slice.call(tbl.querySelectorAll('tr')).forEach(function (rowEl) {
          if (!shown(rowEl)) return;
          var sumW = 0, sCells = [];
          for (var ci = 0; ci < rowEl.children.length; ci++) {
            var cell = rowEl.children[ci], ccs = style(cell);
            if (!shown(cell, ccs)) continue;
            if (ccs.position === 'sticky' && (ccs.left !== 'auto' || ccs.right !== 'auto')) {
              sumW += cell.getBoundingClientRect().width;
              sCells.push(path(cell));
            }
          }
          if (sumW > maxStickyW) { maxStickyW = sumW; worstCells = sCells; }
        });
        if (vw > 0 && maxStickyW > 0.35 * vw + 0.5) {
          mobileStickyExcess.push({
            code: 'MOBILE_STICKY_EXCESS',
            selector: path(tbl),
            stickySelectors: worstCells.slice(0, 6),
            stickyWidth: round(maxStickyW, 1),
            viewportWidth: vw,
            ratio: round(maxStickyW / vw, 3),
            limitRatio: 0.35
          });
        }
      }
      if (!mobile && vw >= 1024 && vw <= 1439 && type !== 'card' && midViewportSqueeze.length < LIMIT) {
        var firstRow = tbl.querySelector('tr');
        var colCount = firstRow ? firstRow.children.length : 0;
        var isWideTable = colCount >= 5 || tbl.scrollWidth >= 520 || tr.width >= 520;
        if (isWideTable) {
          var splitCol = null;
          for (var anc = tbl.parentElement; anc && anc !== doc.body; anc = anc.parentElement) {
            var par = anc.parentElement;
            if (!par) break;
            var parCs = style(par);
            var isMulti = parCs.display.indexOf('grid') >= 0 || (parCs.display.indexOf('flex') >= 0 && parCs.flexDirection.indexOf('row') === 0);
            if (isMulti) {
              var sibs = inflowChildren(par), ancRect = anc.getBoundingClientRect();
              var hasSideSibling = sibs.some(function (s) {
                if (s === anc) return false;
                var sr = s.getBoundingClientRect();
                return Math.abs(sr.top - ancRect.top) < Math.max(ancRect.height, sr.height) * 0.8 &&
                  (sr.right <= ancRect.left + 4 || sr.left >= ancRect.right - 4);
              });
              if (hasSideSibling) { splitCol = anc; break; }
            }
            if (anc === main) break;
          }
          if (splitCol) {
            var colW = splitCol.getBoundingClientRect().width;
            var ratio = avail.width > 0 ? colW / avail.width : 1;
            if (ratio < 0.55) {
              midViewportSqueeze.push({
                code: 'MID_VIEWPORT_SQUEEZE',
                selector: path(splitCol),
                tableSelector: path(tbl),
                columnWidth: round(colW, 1),
                availWidth: round(avail.width, 1),
                ratio: round(ratio, 3),
                minRatio: 0.55
              });
            }
          }
        }
      }
    });

    // DL_KV_MISALIGNED：<dl> 裸 <dt> 与紧邻 <dd> 不在同一视觉行或被拆成奇数网格列
    Array.prototype.slice.call(main.querySelectorAll('dl')).forEach(function (dl) {
      if (excluded(dl) || !shown(dl) || dlKvMisaligned.length >= LIMIT) return;
      var dlCs = style(dl);
      var dlKids = inflowChildren(dl);
      var hasBare = dlKids.some(function (k) { return k.tagName === 'DT' || k.tagName === 'DD'; });
      if (!hasBare) return;
      var dlTracks = dlCs.display.indexOf('grid') >= 0
        ? String(dlCs.gridTemplateColumns || '').split(/\s+/).map(px).filter(function (w) { return w > 0; })
        : [];
      if (dlTracks.length >= 3 && dlTracks.length % 2 === 1) {
        dlKvMisaligned.push({
          code: 'DL_KV_MISALIGNED',
          selector: path(dl),
          reason: 'odd-grid-tracks',
          tracks: dlTracks.length
        });
        return;
      }
      var pairs = [];
      for (var di = 0; di < dlKids.length - 1; di++) {
        if (dlKids[di].tagName === 'DT' && dlKids[di + 1].tagName === 'DD') {
          pairs.push([dlKids[di], dlKids[di + 1]]);
        }
      }
      if (!pairs.length) return;
      var anySameRow = pairs.some(function (pr) {
        var rt = pr[0].getBoundingClientRect(), rd = pr[1].getBoundingClientRect();
        return Math.abs(rt.top - rd.top) <= 8 && rd.left >= rt.left + 12;
      });
      if (!anySameRow && dlTracks.length <= 1) {
        for (var si = 0; si < pairs.length; si++) {
          var srt = pairs[si][0].getBoundingClientRect(), srd = pairs[si][1].getBoundingClientRect();
          if (srd.top < srt.top - 2 || srd.left < srt.left - 16) {
            dlKvMisaligned.push({
              code: 'DL_KV_MISALIGNED',
              selector: path(dl),
              pairSelector: path(pairs[si][0]),
              reason: 'stacked-pair-offset',
              dtTop: round(srt.top, 1),
              ddTop: round(srd.top, 1)
            });
            break;
          }
        }
        return;
      }
      for (var pi = 0; pi < pairs.length; pi++) {
        var rt = pairs[pi][0].getBoundingClientRect(), rd = pairs[pi][1].getBoundingClientRect();
        var tolY = Math.max(8, 0.4 * Math.min(rt.height, rd.height));
        if (Math.abs(rt.top - rd.top) > tolY || rd.left < rt.left + 4) {
          dlKvMisaligned.push({
            code: 'DL_KV_MISALIGNED',
            selector: path(dl),
            pairSelector: path(pairs[pi][0]),
            reason: 'dt-dd-row-split',
            tracks: dlTracks.length || null,
            dtTop: round(rt.top, 1),
            ddTop: round(rd.top, 1),
            dtLeft: round(rt.left, 1),
            ddLeft: round(rd.left, 1)
          });
          break;
        }
      }
    });

    // 样式表与根容器反作弊检查：ROOT_OVERFLOW_MASKED（html/body 设 overflow-x:hidden|clip 掩盖横向溢出）与 BLANKET_TEXT_TRUNCATION（裸 button/dd 截断规则）
    var htmlEl = doc.documentElement, bodyEl = doc.body;
    var htmlCs = (htmlEl ? style(htmlEl) : null) || {};
    var bodyCs = (bodyEl ? style(bodyEl) : null) || {};
    var htmlOx = String(htmlCs.overflowX || '').toLowerCase();
    var bodyOx = String(bodyCs.overflowX || '').toLowerCase();
    var htmlOy = String(htmlCs.overflowY || '').toLowerCase();
    var bodyOy = String(bodyCs.overflowY || '').toLowerCase();
    var htmlMasked = htmlOx === 'hidden' || htmlOx === 'clip';
    var bodyMasked = bodyOx === 'hidden' || bodyOx === 'clip';
    var hasOpenModal = everything.some(function (el) {
      var t = el.tagName ? String(el.tagName).toUpperCase() : '';
      var isModalEl = (t === 'DIALOG' && (!el.getAttribute || el.getAttribute('open') !== null || shown(el))) ||
        (el.getAttribute && (el.getAttribute('aria-modal') === 'true' || el.getAttribute('role') === 'dialog'));
      return !!(isModalEl && shown(el));
    });
    var rootModalLocked = hasOpenModal && (htmlOy === 'hidden' || htmlOy === 'clip' || bodyOy === 'hidden' || bodyOy === 'clip');

    var rootOverflowRules = [];
    var bareTruncAgg = {
      button: {clip: false, ellipsis: false, nowrap: false, selectors: [], reported: false},
      dd: {clip: false, ellipsis: false, nowrap: false, selectors: [], reported: false}
    };
    function safeElMatches(el, sel) {
      if (!el || typeof el.matches !== 'function') return false;
      try { return !!el.matches(sel); } catch (e) { return false; }
    }
    walkStyleRules(doc, win, function (rule) {
      var ox = ruleProp(rule, 'overflowX', 'overflow-x');
      var oy = ruleProp(rule, 'overflowY', 'overflow-y');
      var ov = ruleProp(rule, 'overflow', 'overflow');
      var ovParts = ov ? ov.split(/\s+/) : [];
      var ovX = ovParts[0] || '';
      var ovY = ovParts.length > 1 ? ovParts[1] : ovX;
      var tov = ruleProp(rule, 'textOverflow', 'text-overflow');
      var ws = ruleProp(rule, 'whiteSpace', 'white-space');
      var sels = expandTopSelectors(rule.selectorText);

      var explicitXMask = (ox === 'hidden' || ox === 'clip') ||
        ((ovX === 'hidden' || ovX === 'clip') && ((oy && oy !== 'hidden' && oy !== 'clip') || (ovY && ovY !== 'hidden' && ovY !== 'clip')));
      var shorthandBothMask = !explicitXMask && (ovX === 'hidden' || ovX === 'clip') && !rootModalLocked;
      if (explicitXMask || shorthandBothMask) {
        for (var rs = 0; rs < sels.length; rs++) {
          var rSel = sels[rs];
          var isBareRoot = /^(?:html|:root|body|html\s*>\s*body)$/i.test(rSel);
          var isModalSel = /modal|dialog|drawer|scroll-lock/i.test(rSel);
          var matchesRoot = isBareRoot ||
            (explicitXMask && rSel !== '*' && (safeElMatches(htmlEl, rSel) || safeElMatches(bodyEl, rSel))) ||
            (shorthandBothMask && isBareRoot && !isModalSel);
          if (matchesRoot && rootOverflowRules.indexOf(rule.selectorText) < 0) {
            rootOverflowRules.push(rule.selectorText);
          }
        }
      }

      var hasClip = ox === 'hidden' || ox === 'clip' || ovX === 'hidden' || ovX === 'clip';
      var hasEllipsis = tov === 'ellipsis';
      var hasNowrap = ws === 'nowrap';
      if (hasClip || hasEllipsis || hasNowrap) {
        var hitTargets = [];
        for (var bs = 0; bs < sels.length; bs++) {
          var bt = bareTruncationTarget(sels[bs]);
          if (bt && hitTargets.indexOf(bt) < 0) hitTargets.push(bt);
        }
        if (hitTargets.length) {
          if (hasClip && (hasEllipsis || hasNowrap) && blanketTextTruncation.length < LIMIT) {
            blanketTextTruncation.push({
              code: 'BLANKET_TEXT_TRUNCATION',
              reason: 'blanket-stylesheet-rule',
              selector: String(rule.selectorText).trim(),
              target: hitTargets.join(','),
              scrollWidth: null,
              clientWidth: null,
              text: ''
            });
            hitTargets.forEach(function (tName) { bareTruncAgg[tName].reported = true; });
          }
          hitTargets.forEach(function (tName) {
            var entry = bareTruncAgg[tName];
            if (hasClip) entry.clip = true;
            if (hasEllipsis) entry.ellipsis = true;
            if (hasNowrap) entry.nowrap = true;
            if (entry.selectors.indexOf(String(rule.selectorText).trim()) < 0) entry.selectors.push(String(rule.selectorText).trim());
          });
        }
      }
    });
    ['button', 'dd'].forEach(function (tName) {
      var entry = bareTruncAgg[tName];
      if (!entry.reported && entry.clip && (entry.ellipsis || entry.nowrap) && blanketTextTruncation.length < LIMIT) {
        blanketTextTruncation.push({
          code: 'BLANKET_TEXT_TRUNCATION',
          reason: 'blanket-stylesheet-rule',
          selector: entry.selectors.join(' + '),
          target: tName,
          scrollWidth: null,
          clientWidth: null,
          text: ''
        });
      }
    });

    // 检查 html / body 上的内联 style="overflow-x: hidden|clip"
    [{el: htmlEl, tag: 'html'}, {el: bodyEl, tag: 'body'}].forEach(function (pair) {
      if (!pair.el || typeof pair.el.getAttribute !== 'function') return;
      var inlineCss = String(pair.el.getAttribute('style') || '');
      if (!inlineCss) return;
      var inlineOx = /(?:^|[;\s])overflow-x\s*:\s*(hidden|clip)\b/i.test(inlineCss);
      var inlineOv = !rootModalLocked && /(?:^|[;\s])overflow\s*:\s*(hidden|clip)\b/i.test(inlineCss);
      if ((inlineOx || inlineOv) && rootOverflowRules.indexOf(pair.tag + '[style]') < 0) {
        rootOverflowRules.push(pair.tag + '[style]');
      }
    });

    if (htmlMasked || bodyMasked) {
      function hasLocalHorizontalScroller(el) {
        for (var p = el && el.parentElement; p && p !== doc.body && p !== doc.documentElement; p = p.parentElement) {
          var pcs = style(p);
          if (pcs && (pcs.overflowX === 'auto' || pcs.overflowX === 'scroll')) {
            var pr = p.getBoundingClientRect();
            if (pr.left >= -1 && pr.right <= vw + 1) return true;
          }
        }
        return false;
      }
      function hasInViewportClipAncestor(el) {
        for (var p = el && el.parentElement; p && p !== main && p !== doc.body && p !== doc.documentElement; p = p.parentElement) {
          var pcs = style(p);
          if (pcs && (pcs.overflowX === 'hidden' || pcs.overflowX === 'clip')) {
            var pr = p.getBoundingClientRect();
            if (pr.left >= -1 && pr.right <= vw + 1) return true;
          }
        }
        return false;
      }
      var maskedOffenders = [];
      var checkPool = opts.main ? nodes : [main].concat(everything.filter(function (el) { return el !== main; }));
      for (var mi = 0; mi < checkPool.length && maskedOffenders.length < LIMIT; mi++) {
        var mel = checkPool[mi];
        if (!mel || mel === doc.body || mel === doc.documentElement || isNonVisualTag(mel) || excluded(mel)) continue;
        var mcs = style(mel);
        if (!mcs || mcs.position === 'fixed' || !shown(mel, mcs)) continue;
        var mr2 = mel.getBoundingClientRect();
        var boxPast = (mr2.right > vw + 1 || mr2.left < -1) && !hasLocalHorizontalScroller(mel);
        var unclippedSwPast = !boxPast && mcs.overflowX === 'visible' && (mel.scrollWidth || 0) > vw + 1 &&
          !hasLocalHorizontalScroller(mel) && !hasInViewportClipAncestor(mel);
        if (boxPast || unclippedSwPast) {
          maskedOffenders.push({
            selector: path(mel),
            left: round(mr2.left, 1),
            right: round(mr2.right, 1),
            scrollWidth: Math.round(mel.scrollWidth || 0)
          });
        }
      }
      var rootLabel = htmlMasked && bodyMasked ? 'html, body' : (htmlMasked ? 'html' : 'body');
      var rootOxVal = htmlMasked ? htmlOx : bodyOx;
      if (rootOverflowRules.length) {
        rootOverflowMasked.push({
          code: 'ROOT_OVERFLOW_MASKED',
          selector: rootLabel,
          overflowX: rootOxVal,
          reason: maskedOffenders.length ? 'root-overflow-x-hiding-overflow' : 'stylesheet-root-overflow-x',
          ruleSelector: rootOverflowRules[0],
          offenderSelector: maskedOffenders.length ? maskedOffenders[0].selector : null,
          offenderRight: maskedOffenders.length ? maskedOffenders[0].right : null,
          scrollWidth: maskedOffenders.length ? maskedOffenders[0].scrollWidth : null,
          viewportWidth: vw
        });
      } else if (maskedOffenders.length) {
        for (var oi = 0; oi < maskedOffenders.length && rootOverflowMasked.length < LIMIT; oi++) {
          rootOverflowMasked.push({
            code: 'ROOT_OVERFLOW_MASKED',
            selector: maskedOffenders[oi].selector,
            rootSelector: rootLabel,
            overflowX: rootOxVal,
            reason: 'viewport-overflow-masked',
            offenderLeft: maskedOffenders[oi].left,
            offenderRight: maskedOffenders[oi].right,
            scrollWidth: maskedOffenders[oi].scrollWidth,
            viewportWidth: vw
          });
        }
      }
    }

    var growth = [], spacingClasses = 0;
    doc.querySelectorAll('[class]').forEach(function (el) {
      if (growth.length >= LIMIT) return;
      var classes = String(el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
      classes.forEach(function (name) { if (SPACING.test(name)) spacingClasses++; });
      growthOf(classes, resolveVar).forEach(function (g) {
        if (growth.length < LIMIT) growth.push({path: path(el), cls: g.cls, from: g.from, to: g.to});
      });
    });

    var clipped = intervals.map(function (i) { return [Math.max(i[0], avail.left), Math.min(i[1], avail.right)]; });
    var spans = merge(clipped, 2);
    var found = spans.length > 0;
    var first = found ? spans[0][0] : avail.left, last = found ? spans[spans.length - 1][1] : avail.left;
    var interior = 0;
    for (var s = 1; s < spans.length; s++) interior = Math.max(interior, spans[s][0] - spans[s - 1][1]);

    var m = {
      probe: 'density', version: 2, url: String(win.location && win.location.href || ''),
      type: type, contract: c, viewport: {width: vw, height: vh}, mobile: mobile,
      tailwindDetected: spacingClasses > 0,
      d1Reason: mobile ? 'mobile-na' : (NON_PRODUCT_TYPES[type] ? 'non-product-na' : (spacingClasses === 0 ? 'non-tailwind-na' : null)),
      main: path(main), rail: railRect ? {path: path(rail), width: round(railRect.width, 1)} : null,
      avail: {left: round(avail.left, 1), right: round(avail.right, 1), width: round(avail.width, 1)},
      contentFound: found,
      fill: round(found ? (last - first) / avail.width : 0, 3),
      leftGap: round(found ? first - avail.left : avail.width, 1),
      rightGap: round(found ? avail.right - last : avail.width, 1),
      interiorBand: {px: round(interior, 1), ratio: round(interior / avail.width, 3)},
      overflowX: Math.max(0, (doc.documentElement.scrollWidth || 0) - (doc.documentElement.clientWidth || vw)),
      bars: bars.length,
      growth: growth,
      spacingClasses: spacingClasses,
      emptyTracks: emptyTracks.slice(0, LIMIT),
      gapOffenders: gapOffenders.slice(0, LIMIT),
      padOffenders: padOffenders.slice(0, LIMIT),
      sparseBlocks: sparseBlocks.slice(0, LIMIT),
      centeredCaps: centeredCaps.slice(0, LIMIT),
      textOverflowClipRisks: textOverflowClipRisks.slice(0, LIMIT),
      primaryTableHscroll: primaryTableHscroll.slice(0, LIMIT),
      mobileStickyExcess: mobileStickyExcess.slice(0, LIMIT),
      dlKvMisaligned: dlKvMisaligned.slice(0, LIMIT),
      siblingOverlaps: siblingOverlaps.slice(0, LIMIT),
      midViewportSqueeze: midViewportSqueeze.slice(0, LIMIT),
      rowWrapOverload: rowWrapOverload.slice(0, LIMIT),
      rootOverflowMasked: rootOverflowMasked.slice(0, LIMIT),
      blanketTextTruncation: blanketTextTruncation.slice(0, LIMIT),
      layoutIssues: []
        .concat(textOverflowClipRisks.slice(0, LIMIT))
        .concat(primaryTableHscroll.slice(0, LIMIT))
        .concat(mobileStickyExcess.slice(0, LIMIT))
        .concat(dlKvMisaligned.slice(0, LIMIT))
        .concat(siblingOverlaps.slice(0, LIMIT))
        .concat(midViewportSqueeze.slice(0, LIMIT))
        .concat(rowWrapOverload.slice(0, LIMIT))
        .concat(rootOverflowMasked.slice(0, LIMIT))
        .concat(blanketTextTruncation.slice(0, LIMIT)),
      counts: {growth: growth.length, emptyTracks: emptyTracks.length, gapOffenders: gapOffenders.length,
               padOffenders: padOffenders.length, sparseBlocks: sparseBlocks.length, centeredCaps: centeredCaps.length,
               textOverflowClipRisks: textOverflowClipRisks.length, primaryTableHscroll: primaryTableHscroll.length,
               mobileStickyExcess: mobileStickyExcess.length, dlKvMisaligned: dlKvMisaligned.length,
               siblingOverlaps: siblingOverlaps.length, midViewportSqueeze: midViewportSqueeze.length,
               rowWrapOverload: rowWrapOverload.length, rootOverflowMasked: rootOverflowMasked.length,
               blanketTextTruncation: blanketTextTruncation.length}
    };
    m.verdict = verdict(m, type, c, mobile, opts.waive);
    if (m.verdict.waived.length) m.verdict.waiveReason = opts.reason || null;
    return m;
  }

  function resolveWaivers(waiverDoc, pageKey, cliWaive, cliReason) {
    var lines = [], reasons = [];
    if (waiverDoc && typeof waiverDoc === 'object') {
      var map = waiverDoc.densityWaivers && typeof waiverDoc.densityWaivers === 'object' ? waiverDoc.densityWaivers : waiverDoc;
      var entry = pageKey && map[pageKey] ? map[pageKey] : (map['*'] || null);
      if (entry && Array.isArray(entry.lines)) {
        entry.lines.forEach(function (k) { if (WAIVABLE_RE.test(k) && lines.indexOf(k) < 0) lines.push(k); });
        if (entry.reason) reasons.push(String(entry.reason));
      }
    }
    (cliWaive || []).forEach(function (k) { if (WAIVABLE_RE.test(k) && lines.indexOf(k) < 0) lines.push(k); });
    if (cliReason) reasons.push(String(cliReason));
    return {lines: lines, reason: reasons.join('；') || null};
  }

  probe.contract = contract;
  probe.spacingPx = spacingPx;
  probe.growthOf = growthOf;
  probe.merge = merge;
  probe.verdict = verdict;
  probe.resolveWaivers = resolveWaivers;
  probe.NON_PRODUCT_TYPES = NON_PRODUCT_TYPES;
  probe.ALLOWED_TYPES = ALLOWED_TYPES;
  return probe;
})();

if (typeof module !== 'undefined' && module.exports) {
  module.exports = densityProbe;
  if (typeof require === 'function' && require.main === module) {
    (function cli(argv) {
      var fs = require('fs'), path = require('path');
      var USAGE = '用法：node density_probe.js <URL> --type work|form|card|editorial|commerce-grid|brand|landing [--density <4-9>] ' +
        '[--gutter N --gap N --pad N] [--main 选择器] [--rail 选择器] [--wait 选择器] [--settle 毫秒] [--init 脚本] ' +
        '[--viewports 1440x900,1280x800,1024x768,390x844] [--screenshots-dir 目录] [--screens 目录] [--out 文件] ' +
        '[--waive D2,D6 --reason 原因] [--waivers 文件 --page 页面]';
      var args = {viewports: '1440x900,1280x800,1024x768,390x844', settle: '600'}, url = null;
      for (var i = 0; i < argv.length; i++) {
        var a = argv[i];
        if (a.slice(0, 2) === '--') {
          var val = argv[i + 1];
          if (val === undefined || val.slice(0, 2) === '--') { console.error(USAGE); process.exit(2); }
          args[a.slice(2)] = val;
          i++;
        } else if (!url) url = a;
      }
      if (!url) { console.error(USAGE); process.exit(2); }
      var vps = String(args.viewports).split(',').map(function (s) {
        var m = /^(\d+)x(\d+)$/.exec(s.trim());
        return m ? {width: Number(m[1]), height: Number(m[2])} : null;
      });
      if (!vps.length || vps.some(function (v) { return !v; })) { console.error(USAGE); process.exit(2); }
      // A waiver names the lines (D1 to D6) this page may miss, and says why; the reason is recorded with the result.
      var cliWaivable = /^(?:D[1-6]|PRIMARY_TABLE_HSCROLL|MID_VIEWPORT_SQUEEZE|ROW_WRAP_OVERLOAD|DL_KV_MISALIGNED)$/;
      if (args.waive && (!args.reason || !String(args.waive).split(',').every(function (k) { return cliWaivable.test(k); }))) {
        console.error('--waive 写 D1 到 D6（或允许豁免的布局项）里要豁免的几条（逗号分隔），并带 --reason 写明这一页为什么可以不守');
        process.exit(2);
      }
      var waiverDoc = null;
      if (args.waivers) {
        try { waiverDoc = JSON.parse(fs.readFileSync(args.waivers, 'utf8')); } catch (e) {
          console.error('读不到 --waivers 文件：' + args.waivers);
          process.exit(2);
        }
      }
      var resolvedWaivers = densityProbe.resolveWaivers(
        waiverDoc, args.page || null, args.waive ? String(args.waive).split(',') : [], args.reason || null
      );
      if (resolvedWaivers.lines.length && !resolvedWaivers.reason) {
        console.error('豁免条目缺少原因（--reason 或文件内 reason）');
        process.exit(2);
      }
      var init = null;
      if (args.init) {
        try { init = fs.readFileSync(args.init, 'utf8'); } catch (e) {
          console.error('读不到 --init 脚本：' + args.init);
          process.exit(2);
        }
      }
      var moduleName = process.env.DENSITY_PROBE_PLAYWRIGHT || 'playwright';
      var pw;
      try {
        pw = require(require.resolve(moduleName, {paths: [process.cwd(), __dirname]}));
      } catch (e) {
        console.error('找不到 playwright：在项目里装上（npm i -D playwright && npx playwright install chromium），' +
                      '或者改用浏览器工具执行 densityProbe（见文件头）。');
        process.exit(2);
      }
      // 只比源、路径与 hash 路由，不比查询串：页面自己补上的参数、末尾的斜杠都不算跳转
      function routeOf(u) {
        try {
          var x = new URL(u);
          return x.origin + '/' + x.pathname.replace(/^\/+|\/+$/g, '') + '#' +
            x.hash.replace(/^#/, '').split('?')[0].replace(/^\/+|\/+$/g, '');
        } catch (e) {
          return String(u);
        }
      }
      var src = fs.readFileSync(__filename, 'utf8');
      var opts = {type: args.type, density: args.density, gutter: args.gutter, gap: args.gap, pad: args.pad,
                  main: args.main, rail: args.rail, waive: resolvedWaivers.lines, reason: resolvedWaivers.reason};
      (async function () {
        var browser = await pw.chromium.launch();
        var results = [], bad = false, landed = null;
        try {
          for (var j = 0; j < vps.length; j++) {
            var vp = vps[j];
            var ctx = await browser.newContext({viewport: vp, bypassCSP: true});
            if (init) await ctx.addInitScript({content: init});
            var page = await ctx.newPage();
            await page.goto(url, {waitUntil: 'load'});
            var waitError = null;
            if (args.wait) {
              try { await page.waitForSelector(args.wait, {timeout: 15000}); } catch (e) { waitError = e; }
            }
            await page.waitForTimeout(Number(args.settle) || 0);
            // 被登录守卫或路由转走时，量到的是别的页面：不量，按打不开处理
            if (routeOf(page.url()) !== routeOf(url)) {
              landed = page.url();
              await ctx.close();
              break;
            }
            if (waitError) throw waitError;
            var r = await page.evaluate(function (input) {
              (0, eval)(input.src);
              return densityProbe(input.opts);
            }, {src: src, opts: opts});
            var screensDir = args['screenshots-dir'] || args.screens || null;
            if (screensDir) {
              fs.mkdirSync(screensDir, {recursive: true});
              var shotPath = path.join(screensDir, 'density-' + vp.width + 'x' + vp.height + '.png');
              await page.screenshot({path: shotPath});
              r.screenshot = shotPath;
            }
            results.push(r);
            if (!r.verdict.pass) bad = true;
            await ctx.close();
          }
        } finally {
          await browser.close();
        }
        if (landed) {
          console.error('要量的是 ' + url + '，页面停在 ' + landed + '：多半是登录守卫或路由把它转走了，没有量。' +
                        '页面要登录态就加 --init <脚本>（在页面脚本之前执行，比如把令牌写进 sessionStorage）；' +
                        '确实是正常跳转，就直接量跳转后的地址。');
          process.exit(2);
        }
        var text = JSON.stringify(results, null, 2) + '\n';
        if (args.out) fs.writeFileSync(args.out, text); else process.stdout.write(text);
        process.exit(bad ? 1 : 0);
      })().catch(function (e) {
        console.error(String((e && e.stack) || e));
        process.exit(2);
      });
    })(process.argv.slice(2));
  }
}
