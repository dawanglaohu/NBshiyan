var D = window.DOCS || {project:"开发文档", groups:[], index:{edges:{},tasks:{}}, data:{}, pres:{}};
var DT = D.data || {}, PR = D.pres || {};
var docs = [];
D.groups.forEach(function(g){ g.docs.forEach(function(d){ d.group=g.name; docs.push(d); }); });

var esc = function(s){ return String(s==null?"":s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"); };
var cut = function(s, n){ s = String(s||""); return s.length > n ? s.slice(0, n-1) + "…" : s; };

/* ── 极简 markdown 渲染（不引外部库，保证离线可看） ── */
function inline(t){
  return esc(t)
    .replace(/`([^`]+)`/g,"<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g,"<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g,"$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g,'<a href="$2">$1</a>');
}
function cells(line){
  return line.trim().replace(/\\\|/g,"\u0000").replace(/^\|/,"").replace(/\|$/,"").split("|").map(function(c){return c.replace(/\u0000/g,"|").trim();});
}
var FENCE = new RegExp("^" + String.fromCharCode(96,96,96));
var LANG = new RegExp("^" + String.fromCharCode(96,96,96) + "+\\s*([A-Za-z0-9_+-]*)");
function md(src){
  var L = String(src||"").split("\n"), o = [], i = 0;
  while(i < L.length){
    var s = L[i];
    if(FENCE.test(s)){
      var lang = ((s.match(LANG)||[])[1] || "").toLowerCase();
      var buf=[]; i++;
      while(i<L.length && !FENCE.test(L[i])){ buf.push(L[i]); i++; }
      i++;
      var raw = buf.join("\n");
      o.push(lang === "mermaid" ? mermaid(raw) : "<pre><code>"+esc(raw)+"</code></pre>");
      continue;
    }
    if(/^#{1,4}\s/.test(s)){
      var lv = s.match(/^#+/)[0].length;
      o.push("<h"+lv+">"+inline(s.replace(/^#+\s*/,""))+"</h"+lv+">"); i++; continue;
    }
    if(/^\s*(-{3,}|\*{3,})\s*$/.test(s)){ o.push("<hr>"); i++; continue; }
    if(/^\s*\|/.test(s)){
      var rows=[];
      while(i<L.length && /^\s*\|/.test(L[i])){ rows.push(cells(L[i])); i++; }
      var sep = rows[1] && rows[1].every(function(c){ return /^:?-{2,}:?$/.test(c) || c===""; });
      var head = sep ? rows[0] : null, body = sep ? rows.slice(2) : rows;
      var h = '<div class="tw"><table>';
      if(head){
        h += "<thead><tr>" + head.map(function(c){
          return '<th data-sort>'+inline(c)+'<span class="ar">▲</span></th>'; }).join("") + "</tr></thead>";
      }
      h += "<tbody>" + body.map(function(r){
        return "<tr>" + r.map(function(c){ return "<td>"+inline(c)+"</td>"; }).join("") + "</tr>";
      }).join("") + "</tbody></table></div>";
      o.push(h); continue;
    }
    if(/^\s*>/.test(s)){
      var qq=[];
      while(i<L.length && /^\s*>/.test(L[i])){ qq.push(L[i].replace(/^\s*>\s?/,"")); i++; }
      o.push("<blockquote>"+md(qq.join("\n"))+"</blockquote>"); continue;
    }
    if(/^\s*([-*+]|\d+\.)\s/.test(s)){
      var ord = /^\s*\d+\./.test(s), items=[];
      while(i<L.length && /^\s*([-*+]|\d+\.)\s/.test(L[i])){
        items.push(inline(L[i].replace(/^\s*([-*+]|\d+\.)\s+/,""))); i++;
      }
      o.push("<"+(ord?"ol":"ul")+">"+items.map(function(t){return "<li>"+t+"</li>";}).join("")+"</"+(ord?"ol":"ul")+">");
      continue;
    }
    if(!s.trim()){ i++; continue; }
    var p=[];
    while(i<L.length && L[i].trim() && !FENCE.test(L[i]) &&
          !/^(#{1,4}\s|\s*\||\s*>|\s*([-*+]|\d+\.)\s)/.test(L[i])){ p.push(L[i]); i++; }
    o.push("<p>"+inline(p.join(" "))+"</p>");
  }
  return o.join("\n");
}

/* ══════════════════════════════════════════════════
   mermaid：时序图与状态机图就地渲染成 SVG

   不引 mermaid.js——那是 1MB 的依赖，会毁掉「拷进内网断网双击就看」这条底线。
   自带一个只认这两种图的极简解析器，覆盖文档里实际会写的语法；
   **认不出的一律原样退回源码显示**，不报错也不白屏。

   文档约定时序图的参与方用模块 ID（M2 而不是「订单服务」）、步骤上标边界编号，
   所以这两类在图里都挂 data-node，点了走和正文芯片同一条弹卡通路。
   ══════════════════════════════════════════════════ */
function textW(s, px){
  s = String(s||""); var w = 0;
  for(var i = 0; i < s.length; i++){
    var c = s.charCodeAt(i);
    /* CJK 与全角标点按整字宽算，西文按 .55——差一点没关系，
       宁可算宽一点留白，也不要算窄了让文字压到线上 */
    w += (c > 0x2E7F && c < 0xFF61) || c > 0xFFDF ? px : (c === 32 ? px*0.32 : px*0.56);
  }
  return w;
}

/* SVG 文本里的 E-XX / M#-T# 单独拆成可点 tspan。
   chipify 明确跳过 svg（走 DOM 替换会打乱 SVG 布局），所以这里得自己挂 */
var SVGID = /\b(E-\d{2,3}|M\d+-T\d{1,3}|R\d{1,3}-T\d{1,8})\b/g;
function svgTx(s){
  s = String(s==null?"":s);
  var out = "", last = 0, m;
  SVGID.lastIndex = 0;
  while((m = SVGID.exec(s))){
    if(m.index > last) out += "<tspan>" + esc(s.slice(last, m.index)) + "</tspan>";
    out += '<tspan class="mid" data-node="' + esc(m[0]) +
           '" style="fill:var(--accent);cursor:pointer">' + esc(m[0]) + "</tspan>";
    last = m.index + m[0].length;
  }
  if(last < s.length) out += "<tspan>" + esc(s.slice(last)) + "</tspan>";
  return out || esc(s);
}

function mermaid(src){
  var body = String(src||"");
  var head = "";
  body.split("\n").some(function(l){
    var t = l.trim();
    if(!t || t.indexOf("%%") === 0) return false;
    head = t; return true;
  });
  try {
    if(/^sequenceDiagram\b/.test(head)) return mmdSeq(body);
    if(/^stateDiagram(-v2)?\b/.test(head)) return mmdState(body);
  } catch(err){
    /* 解析器盖不住的写法就退回源码。图看不到总好过整节打不开 */
  }
  return "<pre><code>" + esc(body) + "</code></pre>";
}

/* ── 时序图 ── */
var SEQ_MSG = /^\s*([^:]+?)\s*(-{1,2})(>>|>|\)|x)\s*([^:]+?)\s*:\s*([\s\S]*)$/;
var SEQ_PART = /^\s*(participant|actor)\s+(.+)$/i;
var SEQ_NOTE = /^\s*note\s+(over|left of|right of)\s+([^:]+):\s*(.*)$/i;
var SEQ_OPEN = /^\s*(alt|opt|loop|par|critical|break|rect)\b\s*(.*)$/i;
var SEQ_SEP  = /^\s*(else|and|option)\b\s*(.*)$/i;

function mmdSeq(src){
  var acts = [], byId = {}, els = [], stack = [], auto = false;
  function actor(id, name){
    id = String(id||"").trim().replace(/^[+-]/, "");
    if(!id) return null;
    if(!byId[id]){ byId[id] = {id: id, name: name || id, i: acts.length}; acts.push(byId[id]); }
    else if(name) byId[id].name = name;
    return byId[id];
  }
  src.split("\n").forEach(function(line){
    var t = line.trim();
    if(!t || t.indexOf("%%") === 0 || /^sequenceDiagram\b/.test(t)) return;
    if(/^autonumber\b/i.test(t)){ auto = true; return; }
    /* 激活条、分组框、样式指令直接跳过——不画它们不影响读图 */
    if(/^(activate|deactivate|box|link|links|style|classDef|class)\b/i.test(t)) return;
    var m;
    if((m = t.match(SEQ_PART))){
      var d = m[2].split(/\s+as\s+/i);
      actor(d[0], d[1] ? d[1].trim() : null);
      return;
    }
    if((m = t.match(SEQ_NOTE))){
      var who = m[2].split(",").map(function(x){ return actor(x); }).filter(Boolean);
      if(who.length) els.push({k:"note", pos:m[1].toLowerCase(), who:who, text:m[3].trim()});
      return;
    }
    if(/^end\b/i.test(t)){
      var op = stack.pop();
      if(op) els.push({k:"close", open:op});
      return;
    }
    if((m = t.match(SEQ_SEP))){
      els.push({k:"sep", label:(m[2]||"").trim(), word:m[1].toLowerCase()});
      return;
    }
    if((m = t.match(SEQ_OPEN))){
      var o = {k:"open", type:m[1].toLowerCase(), label:(m[2]||"").trim()};
      /* rect rgb(240,240,240) 这种背景框，标签是颜色值，没有阅读价值 */
      if(o.type === "rect") o.label = "";
      els.push(o); stack.push(o);
      return;
    }
    if((m = t.match(SEQ_MSG))){
      var a = actor(m[1]), b = actor(m[4]);
      if(!a || !b) return;
      els.push({k:"msg", a:a, b:b, dash:m[2].length === 2, head:m[3], text:m[5].trim()});
      return;
    }
  });
  if(!acts.length || !els.length) throw new Error("empty");
  while(stack.length){ els.push({k:"close", open:stack.pop()}); }

  /* 列间距：先按参与方名字宽度定底线，再让每条消息的文字都放得下。
     不做第二步，长消息会横穿到隔壁参与方头上 */
  var half = acts.map(function(a){ return Math.max(42, textW(a.name, 11)/2 + 13); });
  var gap = [];
  for(var i = 0; i < acts.length - 1; i++) gap.push(half[i] + half[i+1] + 26);
  els.forEach(function(e){
    if(e.k !== "msg" || e.a.i === e.b.i) return;
    var lo = Math.min(e.a.i, e.b.i), hi = Math.max(e.a.i, e.b.i);
    var need = textW(e.text, 10.5) + 30, cur = 0, k;
    for(k = lo; k < hi; k++) cur += gap[k];
    if(need > cur){
      var add = (need - cur) / (hi - lo);
      for(k = lo; k < hi; k++) gap[k] += add;
    }
  });
  var X = [], PAD = 14;
  acts.forEach(function(a, i){ X[i] = i ? X[i-1] + gap[i-1] : PAD + half[0]; });

  var HEAD = 28, ROW = 30, SELF = 44, GTOP = 23, GSEP = 21, GBOT = 11;
  var y = HEAD + 18, n = 0, depth = 0, maxDepth = 0;
  els.forEach(function(e){
    if(e.k === "msg"){
      e.y = y; e.n = ++n;
      y += (e.a.i === e.b.i) ? SELF : ROW;
    } else if(e.k === "open"){
      e.y0 = y; e.depth = depth++; maxDepth = Math.max(maxDepth, depth); y += GTOP;
    } else if(e.k === "sep"){
      e.y = y + 4; y += GSEP;
    } else if(e.k === "close"){
      depth--; e.open.y1 = y + GBOT - 6; y += GBOT;
    } else if(e.k === "note"){
      e.h = 24 + (e.text.length > 26 ? 12 : 0);
      /* 后面留够 16：下一条消息的文字画在它自己 y 上方 6px 处，
         只留 9 的话文字会贴到 Note 框底边上 */
      e.y = y; y += e.h + 16;
    }
  });
  var BOT = y + 6, H = BOT + HEAD + 6;
  var W = X[X.length-1] + half[half.length-1] + PAD + 16;

  var o = [];
  /* 块框先画，压在最底层。嵌套的往里缩，不然两层框会贴在一起看不出层次 */
  els.forEach(function(e){
    if(e.k !== "open" || e.y1 == null) return;
    var pad = 8 + (e.depth||0) * 7;
    var x0 = PAD - 6 + pad, x1 = W - PAD - 4 - pad;
    var alt = e.type === "alt" || e.type === "critical" || e.type === "break";
    o.push('<rect class="mgrp' + (alt ? " alt" : "") + '" x="'+x0+'" y="'+e.y0+
           '" width="'+(x1-x0)+'" height="'+(e.y1-e.y0)+'" rx="4"/>');
    if(e.type !== "rect"){
      var tw = textW(e.type, 9.5) + 11;
      o.push('<rect class="mgtagbg' + (alt ? " alt" : "") + '" x="'+x0+'" y="'+e.y0+
             '" width="'+tw+'" height="15" rx="3"/>' +
             '<text class="mgtag" x="'+(x0+5)+'" y="'+(e.y0+11)+'">'+esc(e.type)+"</text>");
      if(e.label)
        o.push('<text class="mgcond" x="'+(x0+tw+7)+'" y="'+(e.y0+11)+'">'+svgTx(e.label)+"</text>");
    }
  });
  els.forEach(function(e){
    if(e.k !== "sep") return;
    o.push('<text class="mgcond" x="'+(PAD+10)+'" y="'+e.y+'">'+
           esc(e.word)+(e.label ? " " : "")+svgTx(e.label)+"</text>");
  });

  /* 生命线 */
  acts.forEach(function(a, i){
    o.push('<line class="mln" x1="'+X[i]+'" y1="'+HEAD+'" x2="'+X[i]+'" y2="'+BOT+'"/>');
  });
  /* 参与方框：头尾各一个，图长了也不用回头找哪一列是谁 */
  acts.forEach(function(a, i){
    var w = half[i]*2 - 8, x0 = X[i] - w/2;
    var tag = D.index.modules && D.index.modules[a.id] ? ' data-node="'+esc(a.id)+'"' : "";
    [0, BOT + 6].forEach(function(yy){
      o.push("<g"+tag+">" +
        '<rect class="mact" x="'+x0+'" y="'+yy+'" width="'+w+'" height="26" rx="4"/>' +
        '<text class="mnm" x="'+X[i]+'" y="'+(yy+17)+'" text-anchor="middle">'+esc(a.name)+"</text></g>");
    });
  });

  els.forEach(function(e){
    if(e.k === "msg") o.push(seqArrow(e, X, auto));
    else if(e.k === "note") o.push(seqNote(e, X, half, W, PAD));
  });
  return '<div class="mmd"><svg width="'+Math.round(W)+'" height="'+Math.round(H)+
         '" viewBox="0 0 '+Math.round(W)+' '+Math.round(H)+'">'+o.join("")+"</svg></div>";
}

function seqArrow(e, X, auto){
  var x1 = X[e.a.i], x2 = X[e.b.i], y = e.y, dash = e.dash ? " dash" : "";
  var num = auto ? '<text class="mseq" x="'+(Math.min(x1,x2)+3)+'" y="'+(y-14)+'">'+e.n+"</text>" : "";
  if(e.a.i === e.b.i){
    /* 自消息：向右绕一圈回来。文字放在环右边，不然会盖住生命线 */
    var w = 32, yb = y + 26;
    return num +
      '<path class="marr'+dash+'" d="M'+x1+' '+y+'h'+w+'v'+(yb-y)+'h'+(-w)+'"/>' +
      seqHead(x1 + 9, x1, yb, e.head) +
      '<text class="mmsg" x="'+(x1+w+7)+'" y="'+(y+13)+'">'+svgTx(e.text)+"</text>";
  }
  var dir = x2 > x1 ? 1 : -1, tip = x2 - dir*5;
  return num +
    '<path class="marr'+dash+'" d="M'+x1+' '+y+'H'+tip+'"/>' +
    seqHead(tip, x2, y, e.head) +
    '<text class="mmsg" x="'+((x1+x2)/2)+'" y="'+(y-6)+'" text-anchor="middle">'+svgTx(e.text)+"</text>";
}

function seqHead(from, to, y, kind){
  var dir = to >= from ? 1 : -1, t = to - dir*1;
  if(kind === ">>")
    return '<polygon class="mhead" points="'+t+','+y+' '+(t-dir*8)+','+(y-3.6)+' '+(t-dir*8)+','+(y+3.6)+'"/>';
  if(kind === "x")
    return '<path class="marr" d="M'+(t-dir*6)+' '+(y-5)+'l'+(dir*6)+' 10M'+(t-dir*6)+' '+(y+5)+'l'+(dir*6)+' -10"/>';
  /* > 与 ) 都画开口箭头，) 是异步消息，画得更窄一点以示区别 */
  var len = kind === ")" ? 6 : 8, sp = kind === ")" ? 3 : 4;
  return '<path class="marr" d="M'+(t-dir*len)+' '+(y-sp)+'L'+t+' '+y+'L'+(t-dir*len)+' '+(y+sp)+'"/>';
}

function seqNote(e, X, half, W, PAD){
  var lo = e.who[0].i, hi = e.who[e.who.length-1].i;
  var x0, w, tw = textW(e.text, 10) + 22;
  if(e.pos === "over"){
    /* 跨多个参与方时按两端中点居中：文字比跨度宽的时候，
       从左端起画会让整个框往左偏出去 */
    w = hi > lo ? Math.max(tw, X[hi] - X[lo] + 40) : tw;
    x0 = (X[lo] + X[hi])/2 - w/2;
  } else if(e.pos === "left of"){
    w = tw; x0 = X[lo] - half[lo] - 8 - w;
  } else {
    w = tw; x0 = X[lo] + half[lo] + 8;
  }
  x0 = Math.max(2, Math.min(x0, W - w - 4));
  return '<rect class="mnote" x="'+x0+'" y="'+e.y+'" width="'+w+'" height="'+e.h+'" rx="3"/>' +
    '<text class="mnotetx" x="'+(x0+w/2)+'" y="'+(e.y+e.h/2+4)+'" text-anchor="middle">'+svgTx(e.text)+"</text>";
}

/* ── 状态机图 ── */
var ST_EDGE = /^\s*(\[\*\]|[^\s>-][^->]*?)\s*-{2,}>\s*([^\s:][^:]*?)\s*(?::\s*([\s\S]*))?$/;
var ST_DECL = /^\s*state\s+"([^"]+)"\s+as\s+(\S+)\s*$/i;

function mmdState(src){
  var nodes = [], byId = {}, edges = [], alias = {}, sIdx = 0, eIdx = 0;
  function node(raw){
    var id = String(raw||"").trim();
    if(!id) return null;
    if(id === "[*]") return null;                       /* 起止点单独造，见下 */
    id = id.replace(/\s*:\s*$/, "");
    if(!byId[id]){ byId[id] = {id:id, name: alias[id] || id, kind:"s"}; nodes.push(byId[id]); }
    return byId[id];
  }
  function terminal(kind){
    var id = kind === "start" ? "__s" + (++sIdx) : "__e" + (++eIdx);
    var n = {id:id, name:"", kind:kind};
    byId[id] = n; nodes.push(n); return n;
  }
  var lines = src.split("\n");
  lines.forEach(function(line){
    var m = line.match(ST_DECL);
    if(m) alias[m[2]] = m[1];
  });
  lines.forEach(function(line){
    var t = line.trim();
    if(!t || t.indexOf("%%") === 0 || /^stateDiagram(-v2)?\b/.test(t)) return;
    if(ST_DECL.test(t)) return;
    /* 复合状态的花括号、方向指令、note 都跳过——内部转移仍会按普通转移画出来 */
    if(/^(direction|note|end)\b/i.test(t) || t === "}" || /\{\s*$/.test(t)) return;
    var m = t.match(ST_EDGE);
    if(!m) return;
    var a = m[1].trim() === "[*]" ? terminal("start") : node(m[1]);
    var b = m[2].trim() === "[*]" ? terminal("end") : node(m[2]);
    if(a && b) edges.push({a:a.id, b:b.id, label:(m[3]||"").trim()});
  });
  if(!nodes.length || !edges.length) throw new Error("empty");

  var ids = nodes.map(function(n){ return n.id; });
  var preds = {};
  ids.forEach(function(i){ preds[i] = []; });
  edges.forEach(function(e){ if(preds[e.b].indexOf(e.a) < 0) preds[e.b].push(e.a); });
  var lv = layerOf(ids, function(id){ return preds[id]; });

  nodes.forEach(function(n){
    n.w = n.kind === "s" ? Math.max(64, textW(n.name, 11) + 26) : 22;
    n.h = n.kind === "s" ? 34 : 22;
    n.lay = lv[n.id] || 0;
  });
  /* 边标签太长就截断，完整文本进 <title>。不截的话「拒绝（E-04 非法，须驳回）」
     这种标签会一路横穿到下一个状态框底下，被它盖掉一半 */
  edges.forEach(function(e){
    e.full = e.label;
    if(e.label && textW(e.label, 9.5) > 118){
      var t = e.label;
      while(t.length > 1 && textW(t + "…", 9.5) > 118) t = t.slice(0, -1);
      e.label = t + "…";
    } else { e.full = null; }
  });
  var byLay = {}, maxRow = 0;
  nodes.forEach(function(n){ (byLay[n.lay] = byLay[n.lay] || []).push(n); });
  var layW = {}, keys = Object.keys(byLay).map(Number).sort(function(a,b){ return a-b; });
  keys.forEach(function(k){
    var w = 0;
    byLay[k].forEach(function(n){ w = Math.max(w, n.w); });
    layW[k] = w;
    maxRow = Math.max(maxRow, byLay[k].length);
  });
  /* 层间距要放得下从这一层出发的最宽标签，否则标签压在下一层的状态框上 */
  var need = {};
  edges.forEach(function(e){
    var a = byId[e.a];
    if(a && e.label) need[a.lay] = Math.max(need[a.lay] || 0, textW(e.label, 9.5) + 24);
  });
  /* 每层按「前驱在上一层的平均行号」排一次序（重心排序）。
     不排的话节点顺序就是声明顺序，两条线会毫无必要地交叉成 X */
  var rowOf = {};
  function bary(n){
    var ps = preds[n.id].map(function(p){ return rowOf[p]; })
                        .filter(function(x){ return x != null; });
    return ps.length ? ps.reduce(function(s, x){ return s + x; }, 0) / ps.length : 99;
  }
  keys.forEach(function(k, ki){
    if(ki > 0) byLay[k].sort(function(a, b){ return bary(a) - bary(b); });
    byLay[k].forEach(function(n, r){ rowOf[n.id] = r; });
  });
  var GX = 62, GY = 20, x = 10, gapOf = {};
  keys.forEach(function(k){ gapOf[k] = Math.max(GX, need[k] || 0); });
  /* 跨层边从上方拱、回边从下方绕，两头都要预留出画弧的地方，
     不留就会被 viewBox 裁掉半条线 */
  var hasSkip = false, hasBack = false;
  edges.forEach(function(e){
    var a = byId[e.a], b = byId[e.b];
    if(!a || !b) return;
    if(b.lay <= a.lay) hasBack = true;
    else if(b.lay - a.lay > 1) hasSkip = true;
  });
  var TOP = hasSkip ? 38 : 10;
  keys.forEach(function(k, ki){
    byLay[k].forEach(function(n, r){
      n.x = x + (layW[k] - n.w)/2;
      n.y = TOP + r * (46 + GY) + (46 - n.h)/2;
    });
    x += layW[k] + (ki < keys.length - 1 ? gapOf[k] : GX);
  });
  var W = x - GX + 20, H = TOP + maxRow * (46 + GY) - GY + (hasBack ? 46 : 20);

  var o = [], lbls = [];
  /* 标签位置去重：同一个状态的多条入边，标签中点几乎重合。
     叠在一起两条都读不出来，撞上就往上让一行 */
  function freeY(lx, ly, lw){
    for(var pass = 0; pass < 8; pass++){
      var hit = false;
      for(var i = 0; i < lbls.length; i++){
        var p = lbls[i];
        if(Math.abs(p.x - lx) < (p.w + lw)/2 && Math.abs(p.y - ly) < 14){ hit = true; break; }
      }
      if(!hit) break;
      ly -= 15;
    }
    lbls.push({x: lx, y: ly, w: lw});
    return ly;
  }
  edges.forEach(function(e){
    var a = byId[e.a], b = byId[e.b];
    if(!a || !b) return;
    var x1 = a.x + a.w, y1 = a.y + a.h/2, x2 = b.x, y2 = b.y + b.h/2, back = b.lay <= a.lay;
    var d, lx = (x1+x2)/2, ly;
    if(back){
      /* 回边从底下绕。不绕的话它会直接压在中间那排节点上 */
      var dip = Math.max(a.y + a.h, b.y + b.h) + 22;
      x1 = a.x + a.w/2; x2 = b.x + b.w/2;
      d = "M"+x1+" "+(a.y+a.h)+"C"+x1+" "+dip+","+x2+" "+dip+","+x2+" "+(b.y+b.h);
      lx = (x1+x2)/2; ly = dip - 1;
    } else if(b.lay - a.lay > 1){
      /* 跨层边：直着连过去会从中间那层的状态框上横穿过去，改成从上方拱过去 */
      var top = Math.min(a.y, b.y) - 20;
      d = "M"+x1+" "+y1+"C"+((x1+x2)/2)+" "+top+","+((x1+x2)/2)+" "+top+","+(x2-6)+" "+y2;
      ly = (y1 + top)/2 - 2;
    } else {
      var mx = (x1+x2)/2;
      d = "M"+x1+" "+y1+"C"+mx+" "+y1+","+mx+" "+y2+","+(x2-6)+" "+y2;
      ly = (y1+y2)/2 - 5;
    }
    o.push('<path class="medge" d="'+d+'"/>');
    if(!back)
      o.push('<polygon class="mhead" points="'+x2+','+y2+' '+(x2-8)+','+(y2-3.6)+' '+(x2-8)+','+(y2+3.6)+'"/>');
    if(e.label){
      var lw = textW(e.label, 9.5) + 8;
      ly = freeY(lx, ly, lw);
      o.push('<rect class="melblbg" x="'+(lx-lw/2)+'" y="'+(ly-10)+'" width="'+lw+'" height="13" rx="2"/>' +
             '<text class="melbl" x="'+lx+'" y="'+ly+'" text-anchor="middle">' +
             (e.full ? "<title>"+esc(e.full)+"</title>" : "") + svgTx(e.label) + "</text>");
    }
  });
  nodes.forEach(function(n){
    if(n.kind === "start"){
      o.push('<circle class="mstart" cx="'+(n.x+11)+'" cy="'+(n.y+11)+'" r="8"/>');
    } else if(n.kind === "end"){
      o.push('<circle class="mend" cx="'+(n.x+11)+'" cy="'+(n.y+11)+'" r="9"/>' +
             '<circle class="mstart" cx="'+(n.x+11)+'" cy="'+(n.y+11)+'" r="5"/>');
    } else {
      var tag = D.index.modules && D.index.modules[n.id] ? ' data-node="'+esc(n.id)+'"' : "";
      o.push("<g"+tag+'><rect class="mstate" x="'+n.x+'" y="'+n.y+'" width="'+n.w+
             '" height="'+n.h+'" rx="5"/>' +
             '<text class="mnm" x="'+(n.x+n.w/2)+'" y="'+(n.y+n.h/2+4)+
             '" text-anchor="middle">'+svgTx(n.name)+"</text></g>");
    }
  });
  return '<div class="mmd"><svg width="'+Math.round(W)+'" height="'+Math.round(H)+
         '" viewBox="0 0 '+Math.round(W)+' '+Math.round(H)+'">'+o.join("")+"</svg></div>";
}

/* ── ID 芯片：正文里的 E-01 / M1-T2 变成可点的定义入口 ── */
var IDRE = /\b(E-\d{2,3}|M\d+-T\d{1,3}|R\d{1,3}-T\d{1,8})\b/g;
function chipify(root){
  var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null), hit=[], n;
  while((n = w.nextNode())){
    /* button 也要排除：芯片本身是 button，塞进另一个 button 里会让浏览器
       按嵌套按钮处理，整行布局散架（lane 导出那行就是这么炸的） */
    if(n.parentElement.closest("pre,code,.chip,th,svg,button")) continue;
    IDRE.lastIndex = 0;
    if(IDRE.test(n.nodeValue)) hit.push(n);
  }
  hit.forEach(function(node){
    var box = document.createElement("span");
    box.innerHTML = esc(node.nodeValue).replace(IDRE, function(m){
      return '<button class="chip" data-id="'+m+'">'+m+"</button>";
    });
    node.replaceWith.apply(node, Array.prototype.slice.call(box.childNodes));
  });
}
var card = document.getElementById("card");
function showCardAt(x, y, id){
  var e = (D.index.edges||{})[id], t = (D.index.tasks||{})[id],
      m = (D.index.modules||{})[id], h = '<div class="cid">'+id+"</div>";
  if(e){
    h += "<dl><dt>场景</dt><dd>"+esc(e.scene||"—")+"</dd>"+
         "<dt>触发</dt><dd>"+esc(e.trigger||"—")+"</dd>"+
         "<dt>期望</dt><dd>"+esc(e.expect||"—")+"</dd>"+
         "<dt>模块</dt><dd>"+esc(e.module||"—")+"</dd></dl>";
  } else if(t){
    h += "<dl><dt>任务</dt><dd>"+esc(t.title||"—")+"</dd>"+
         "<dt>依赖</dt><dd>"+esc(t.dep||"无")+"</dd>"+
         "<dt>验收</dt><dd>"+esc(t.accept||"—")+"</dd>"+
         "<dt>预估</dt><dd>"+esc(t.est||"—")+"</dd>"+
         "<dt>状态</dt><dd data-st>"+ST_TEXT[stOf(id)]+"</dd></dl>"+
         '<div class="acts">'+
         /* 卡片里的「实施」和交接台那一行一样受依赖闸门管——否则从正文芯片进来
            就能绕过闸门，把一个前置还没落地的任务推成进行中 */
         '<button class="cp" data-kind="impl" data-task="'+esc(id)+'"'+
           (implLocked(id) ? ' disabled title="' + esc(implLockTitle(id)).replace(/"/g, "&quot;") + '"' : '')+'>复制实施提示词</button>'+
         '<button class="cp" data-kind="review" data-task="'+esc(id)+'"'+roleButtonAttrs('review',id)+'>复制审查提示词</button>'+
         '<button class="cp bug" data-kind="bug" data-task="'+esc(id)+'"'+roleButtonAttrs('bug',id)+'>复制查 bug 提示词</button></div>';
  } else if(m){
    /* 时序图和状态机图上的参与方按约定就是模块 ID，点了要能看到它是干什么的 */
    h += "<dl><dt>职责</dt><dd>"+esc(m.role||"—")+"</dd>"+
         "<dt>依赖</dt><dd>"+esc(m.dep||"无")+"</dd>"+
         "<dt>任务</dt><dd>"+((m.tasks||[]).join("、") || "—")+"</dd></dl>";
  } else {
    h += '<div class="miss">没找到这个编号的定义——可能是引用写错了，或它还没被定义。</div>';
  }
  card.innerHTML = h; card.dataset.id = id; card.hidden = false;
  card.style.top = (y + 7) + "px";
  card.style.left = Math.max(12, Math.min(x, window.innerWidth - 356)) + "px";
}
function showCard(el, id){
  var r = el.getBoundingClientRect();
  showCardAt(r.left + window.scrollX, r.bottom + window.scrollY, id);
}
document.addEventListener("click", function(ev){
  if(typeof bridgeClick === "function" && bridgeClick(ev)){ ev.stopPropagation(); return; }
  if(typeof swimClick === "function" && swimClick(ev)){ ev.stopPropagation(); return; }
  /* 复制按钮要排在最前：它可能长在卡片里，往下走会被当成「点了卡片外面」而关掉卡片 */
  var cp = ev.target.closest(".cp");
  if(cp && cp.dataset.kind){
    if(cp.disabled) { ev.stopPropagation(); return; }
    var kind = cp.dataset.kind, taskId = cp.dataset.task;
    var txt = promptFor(kind, taskId || cp.dataset.batch);
    if(txt) copyText(txt, cp, function(){
      /* 复制成功就是动作本身：「实施」把待派推到进行中，「审查」把进行中推到审查中。
         只往前推一格，且只从对应的前一格推——重复复制、乱序复制都不改状态，
         已落地的更不能被倒退。「查 bug」不是流程节点，不改状态。
         已落地只能来自核验快照；浏览器记录执行意图。 */
      if(!taskId) return;
      var st = stOf(taskId), to = null;
      if(kind === "impl" && st === "todo") to = "doing";
      if(kind === "review" && st === "doing") to = "review";
      if(!to) return;
      setSt(taskId, to);
      if(typeof syncIntentToBridge === "function"){ var im = {}; im[taskId] = to; syncIntentToBridge(im, false); }
      /* 刚派出去的任务所在批要看得见：记为展开（只增不减，不折叠别的批） */
      if(to === "doing"){
        setBatchOpen(batchLayers().lv[taskId], true);
        if(typeof notifyBatchOpenChanged === "function") notifyBatchOpenChanged();
      }
      refreshHand();
      /* 重画把这一行连按钮一起换掉了，「已复制」要补到新按钮上，否则看着像没复制成功 */
      flashBtn(document.querySelector('.htask[data-t="' + taskId + '"] .cp[data-kind="' + kind + '"]'), true);
      var dd = card.querySelector("[data-st]");
      if(!card.hidden && card.dataset.id === taskId && dd) dd.textContent = ST_TEXT[to];
    });
    ev.stopPropagation(); return;
  }
  var bt = ev.target.closest('[data-act="batchtoggle"]');
  if(bt){
    var hb = bt.closest(".hbatch"), body = hb && hb.querySelector(".hbody");
    if(body){
      var openNow = body.hidden;
      body.hidden = !openNow;
      hb.classList.toggle("open", openNow);
      var tri = bt.querySelector(".tri"); if(tri) tri.textContent = openNow ? "▾" : "▸";
      setBatchOpen(bt.dataset.batch, openNow);
      if(typeof notifyBatchOpenChanged === "function") notifyBatchOpenChanged();
    }
    ev.stopPropagation(); return;
  }
  if(ev.target.closest('[data-act="gohand"]')){
    open(-2); ev.stopPropagation(); return;
  }
  var ln = ev.target.closest('[data-act="lanes"]');
  if(ln){
    setLaneCount(+ln.dataset.n);
    refreshHand();
    ev.stopPropagation(); return;
  }
  var lc = ev.target.closest('[data-act="lanecopy"]');
  if(lc){
    copyText(laneSeqText(+lc.dataset.lane), lc.querySelector(".s") || lc);
    ev.stopPropagation(); return;
  }
  var st = ev.target.closest('[data-act="st"]');
  if(st){
    var row = st.closest(".htask");
    if(row){
      var id = row.dataset.t, cur = stOf(id);
      if(ST_NEXT[cur]){
        var nxt = ST_NEXT[cur];
        setSt(id, nxt);
        if(typeof syncIntentToBridge === "function"){ var im2 = {}; im2[id] = nxt; syncIntentToBridge(im2, false); }
        refreshHand();
      }
    }
    ev.stopPropagation(); return;
  }
  if(ev.target.closest('[data-act="reset"]')){
    if(confirm("把本机点出来的状态全部清回「待派」？GitHub核验的落地状态保持原记录，也不动文档和代码。")){
      PG = {};
      try { localStorage.removeItem(PKEY); localStorage.removeItem(PTKEY); } catch(e){}
      if(typeof syncIntentToBridge === "function") syncIntentToBridge({}, true);
      refreshHand();
    }
    ev.stopPropagation(); return;
  }
  var rb = ev.target.closest('[data-act="reasontoggle"]');
  if(rb){
    var rowR = rb.closest(".htask"), det = rowR && rowR.querySelector(".reason-detail");
    if(det) det.hidden = !det.hidden;
    ev.stopPropagation(); return;
  }
  var c = ev.target.closest(".chip");
  if(c){ showCard(c, c.dataset.id); ev.stopPropagation(); return; }
  var g = ev.target.closest("[data-node]");
  if(g){ showCard(g, g.getAttribute("data-node")); ev.stopPropagation(); return; }
  if(!ev.target.closest(".card")) card.hidden = true;
});
document.addEventListener("keydown", function(e){
  if(e.key === "Escape"){
    /* 搜索框里有内容时，Esc 先清搜索——讲解途中最常用的一步 */
    if(document.activeElement === q && q.value){
      q.value = ""; hits.hidden = true; tree.hidden = false; return;
    }
    if(typeof closeGuardrailModal === "function" && closeGuardrailModal()) return;
    if(typeof closeSwimPopover === "function" && closeSwimPopover()) return;
    card.hidden = true; document.body.classList.remove("nav-open");
  }
  var aeTag = (document.activeElement && document.activeElement.tagName) ? String(document.activeElement.tagName).toUpperCase() : "";
  if(aeTag === "INPUT" || aeTag === "SELECT" || aeTag === "TEXTAREA" || aeTag === "BUTTON") return;
  if(typeof handKeyDown === "function" && handKeyDown(e)) return;
  if(e.key === "/"){ e.preventDefault(); q.focus(); }
  if((e.key === "h" || e.key === "H") && !e.ctrlKey && !e.metaKey && !e.altKey){
    if(handBtn){ e.preventDefault(); open(-2); }
  }
});

/* ── 表格排序与宽表分流 ── */
function sortable(root){
  root.querySelectorAll(".doc table").forEach(function(tb){
    tb.querySelectorAll("th[data-sort]").forEach(function(th, idx){
      th.addEventListener("click", function(){
        var body = tb.tBodies[0], rows = Array.prototype.slice.call(body.rows);
        var dir = th.classList.contains("asc") ? -1 : 1;
        tb.querySelectorAll("th").forEach(function(o){ o.classList.remove("asc","desc"); });
        th.classList.add(dir === 1 ? "asc" : "desc");
        rows.sort(function(a,b){
          var x=(a.cells[idx]||{}).innerText||"", y=(b.cells[idx]||{}).innerText||"";
          var nx=parseFloat(x), ny=parseFloat(y);
          if(!isNaN(nx) && !isNaN(ny) && /^[\d.\s]+[dD天]?$/.test(x.trim())) return (nx-ny)*dir;
          return x.localeCompare(y,"zh")*dir;
        });
        rows.forEach(function(r){ body.appendChild(r); });
      });
    });
  });
}
function fitTables(root){
  root.querySelectorAll(".tw").forEach(function(w){
    var t = w.querySelector("table"); if(!t) return;
    w.classList.remove("scroll"); w.style.overflow = "";
    if(t.scrollWidth > w.clientWidth + 1) w.classList.add("scroll");
    else w.style.overflow = "visible";
  });
}

/* ══════════════════════════════════════════════════
   组件库：能力固定，内容全部来自本项目的文档数据
   ══════════════════════════════════════════════════ */
var HI = PR.highlights || {};
function isHi(kind, id){ return (HI[kind]||[]).indexOf(id) >= 0; }

/* 关键路径：按人天加权的最长链 */
function critical(tasks){
  var by = {}, best = {}, from = {};
  tasks.forEach(function(t){ by[t.id] = t; });
  function w(id, stack){
    if(best[id] != null) return best[id];
    if(stack.indexOf(id) >= 0) return 0;
    var t = by[id], m = 0, f = null;
    (t.deps||[]).forEach(function(p){
      if(by[p]){ var v = w(p, stack.concat([id])); if(v > m){ m = v; f = p; } }
    });
    from[id] = f; best[id] = m + (t.est||0);
    return best[id];
  }
  tasks.forEach(function(t){ w(t.id, []); });
  var end = null, mx = -1;
  tasks.forEach(function(t){ if(best[t.id] > mx){ mx = best[t.id]; end = t.id; } });
  var path = [], cur = end;
  while(cur){ path.unshift(cur); cur = from[cur]; }
  return {path: path, total: mx};
}

function svgNodes(items, opt){
  /* items: [{id, line1, line2, layer, deps}] → 分层布局的 SVG */
  var W = opt.w, H = opt.h, gx = 56, gy = 14;
  var byLayer = {}, maxRow = 0;
  items.forEach(function(it){
    (byLayer[it.layer] = byLayer[it.layer] || []).push(it);
  });
  Object.keys(byLayer).forEach(function(k){
    byLayer[k].sort(function(a,b){ return a.id.localeCompare(b.id); });
    byLayer[k].forEach(function(it, r){ it.x = it.layer*(W+gx); it.y = r*(H+gy); });
    maxRow = Math.max(maxRow, byLayer[k].length);
  });
  var pos = {}; items.forEach(function(it){ pos[it.id] = it; });
  var nLayer = Object.keys(byLayer).length;
  var sw = nLayer*(W+gx) - gx + 4, sh = maxRow*(H+gy) - gy + 4;

  var links = [];
  items.forEach(function(it){
    (it.deps||[]).forEach(function(p){
      var a = pos[p]; if(!a) return;
      var x1 = a.x+W, y1 = a.y+H/2, x2 = it.x, y2 = it.y+H/2, mx = (x1+x2)/2;
      var crit = opt.crit && opt.crit.indexOf(p) >= 0 && opt.crit.indexOf(it.id) >= 0 &&
                 Math.abs(opt.crit.indexOf(p) - opt.crit.indexOf(it.id)) === 1;
      links.push('<path class="lk'+(crit?" crit":"")+'" d="M'+x1+' '+y1+'C'+mx+' '+y1+','+mx+' '+y2+','+(x2-5)+' '+y2+'"/>' +
                 '<circle cx="'+(x2-3)+'" cy="'+y2+'" r="2.2" fill="'+(crit?"var(--crit)":"var(--rule-strong)")+'"/>');
    });
  });

  var nodes = items.map(function(it){
    var cls = "node" + (opt.crit && opt.crit.indexOf(it.id) >= 0 ? " crit" : "") +
              (isHi(opt.hiKind, it.id) ? " hi" : "");
    return '<g data-node="'+esc(it.id)+'">' +
      '<rect class="'+cls+'" x="'+it.x+'" y="'+it.y+'" width="'+W+'" height="'+H+'" rx="5"/>' +
      '<text class="id" x="'+(it.x+10)+'" y="'+(it.y+15)+'">'+esc(it.id)+'</text>' +
      '<text class="nm" x="'+(it.x+10)+'" y="'+(it.y+30)+'">'+esc(it.line1)+'</text>' +
      (it.line2 ? '<text class="sub" x="'+(it.x+W-10)+'" y="'+(it.y+15)+'" text-anchor="end">'+esc(it.line2)+'</text>' : '') +
      '</g>';
  });
  return '<svg width="'+sw+'" height="'+sh+'" viewBox="-2 -2 '+sw+' '+sh+'">' +
         links.join("") + nodes.join("") + '</svg>';
}

var C = {};

/* ══════════════════════════════════════════════════
   任务提示词：把文档反编译成能直接派活的指令
   实施提示词给写代码的模型，审查提示词给验收的模型。
   自包含——任务卡、依赖标题、边界定义全内联，不指望对方去翻文档。
   ══════════════════════════════════════════════════ */
/* __WORKFLOW_CORE__ */

C.metrics = function(){
  var t = DT.tasks||[], m = DT.modules||[], e = DT.edges||[], r = DT.risks||[];
  var days = t.reduce(function(s,x){ return s + (x.est||0); }, 0);
  var covered = e.filter(function(x){
    return t.some(function(k){ return (k.edges||[]).indexOf(x.id) >= 0; });
  }).length;
  var rate = e.length ? Math.round(100*covered/e.length) : null;
  var cells = [
    [m.length, "模块"], [t.length, "任务"],
    [(Math.round(days*10)/10) + " 人天", "工作量合计"],
    [e.length, "边界情况"],
    [rate == null ? "—" : rate + "%", "边界被任务覆盖", rate === 100 ? "ok" : (rate != null && rate < 80 ? "bad" : "")],
    [r.length, "已登记风险"]
  ];
  return '<div class="mx">' + cells.map(function(c){
    return '<div><b'+(c[2]?' class="'+c[2]+'"':'')+'>'+esc(c[0])+"</b><span>"+esc(c[1])+"</span></div>";
  }).join("") + "</div>";
};

C.modulemap = function(){
  var mods = DT.modules||[], tasks = DT.tasks||[];
  if(!mods.length) return "";
  var ids = mods.map(function(m){ return m.id; });
  var lv = layerOf(ids, function(id){
    var m = mods.filter(function(x){ return x.id===id; })[0];
    return (m && m.deps) || [];
  });
  var items = mods.map(function(m){
    var mine = tasks.filter(function(t){ return t.module === m.id; });
    var d = mine.reduce(function(s,x){ return s + (x.est||0); }, 0);
    return {id: m.id, line1: cut(m.role.split(/[：:]/)[0], 13), layer: lv[m.id],
            line2: mine.length + "任务·" + (Math.round(d*10)/10) + "d", deps: m.deps||[]};
  });
  return '<div class="pane">' + svgNodes(items, {w:172, h:44, hiKind:"modules"}) + "</div>" +
    '<div class="legend"><span>箭头方向即依赖方向，左边的必须先做完</span></div>';
};

C.taskdag = function(){
  var tasks = DT.tasks||[];
  if(!tasks.length) return "";
  var ids = tasks.map(function(t){ return t.id; });
  var lv = layerOf(ids, function(id){
    var t = tasks.filter(function(x){ return x.id===id; })[0];
    return (t && t.deps) || [];
  });
  var cp = critical(tasks);
  var items = tasks.map(function(t){
    return {id: t.id, line1: cut(t.title.replace(/（.*$/, ""), 11), line2: t.est ? t.est + "d" : "",
            layer: lv[t.id], deps: t.deps||[]};
  });
  var first = tasks.filter(function(t){ return lv[t.id] === 0; }).length;
  return '<div class="pane">' + svgNodes(items, {w:150, h:42, crit: cp.path, hiKind:"tasks"}) + "</div>" +
    '<div class="legend"><span><i class="crit"></i>关键路径 ' + cp.path.length + ' 个任务共 ' +
    (Math.round(cp.total*10)/10) + ' 人天，它决定最短工期</span>' +
    '<span><i></i>最左一层 ' + first + ' 个任务无前置依赖，执行前核验当前准入</span>' +
    '<span>点节点看任务详情</span></div>';
};

C.edgematrix = function(){
  var edges = DT.edges||[], tasks = DT.tasks||[];
  if(!edges.length || !tasks.length) return "";
  var head = '<tr><th class="rw"></th>' + tasks.map(function(t){
    return "<th>" + esc(t.id) + "</th>"; }).join("") + '<th class="cnt">覆盖</th></tr>';
  var rows = edges.map(function(e){
    var hits = tasks.map(function(t){ return (t.edges||[]).indexOf(e.id) >= 0; });
    var n = hits.filter(Boolean).length;
    return '<tr class="' + (n ? "" : "miss") + '"><th class="rw">' + esc(e.id) + "</th>" +
      hits.map(function(h){ return "<td>" + (h ? "<i></i>" : "") + "</td>"; }).join("") +
      '<td class="cnt">' + (n ? n + " 个任务" : "未覆盖") + "</td></tr>";
  });
  var miss = edges.filter(function(e){
    return !tasks.some(function(t){ return (t.edges||[]).indexOf(e.id) >= 0; }); }).length;
  return '<div class="pane"><table class="emx">' + head + rows.join("") + "</table></div>" +
    '<div class="legend"><span>行是边界情况，列是任务。实心点表示该任务的验收标准写明了这条边界</span>' +
    (miss ? '<span style="color:var(--fail)">' + miss + " 条边界没有任务负责</span>"
          : "<span>全部 " + edges.length + " 条边界已有任务负责</span>") + "</div>";
};

C.milestones = function(){
  var ms = DT.milestones||[], tasks = DT.tasks||[];
  if(!ms.length) return "";
  return '<div class="lanes">' + ms.map(function(m){
    var mods = (m.modules||[]).map(function(x){ return '<button class="chip" data-id="' + esc(x) + '">' + esc(x) + "</button>"; }).join(" ");
    var d = m.days;
    if(!d){
      var sum = tasks.filter(function(t){ return (m.modules||[]).indexOf(t.module) >= 0; })
                     .reduce(function(s,x){ return s + (x.est||0); }, 0);
      d = Math.round(sum*10)/10;
    }
    return '<div class="lane"><div class="nm">' + esc(m.name) + "</div>" +
      '<div class="bar"><div class="mods">' + mods + '<span class="d">' + esc(d) + " 人天</span></div>" +
      '<div class="demo">' + esc(m.demo||"") + "</div></div></div>";
  }).join("") + "</div>";
};

C.risks = function(){
  var rs = DT.risks||[];
  if(!rs.length) return "";
  return '<div class="risks">' + rs.map(function(r){
    return '<div class="risk"><b>' + esc(r.risk) + "</b><dl>" +
      "<dt>影响</dt><dd>" + esc(r.impact) + "</dd>" +
      "<dt>缓解</dt><dd>" + esc(r.mitigation) + "</dd>" +
      "<dt>触发</dt><dd>" + esc(r.trigger) + "</dd></dl></div>";
  }).join("") + "</div>";
};

C.terms = function(){
  var ts = DT.terms||[];
  if(!ts.length) return "";
  return '<div class="terms">' + ts.map(function(t){
    return '<div class="term"><b>' + esc(t.term) + "</b>" +
      (t.code ? "<code>" + esc(t.code) + "</code>" : "") +
      "<p>" + esc(t.meaning) + "</p></div>";
  }).join("") + "</div>";
};

C.endpoints = function(){
  var es = DT.endpoints||[];
  if(!es.length) return "";
  return '<div class="tw"><table><thead><tr><th>方法</th><th>路径</th><th>入参</th><th>返回</th><th>权限</th></tr></thead><tbody>' +
    es.map(function(e){
      return "<tr><td>" + esc(e.method) + "</td><td><code>" + esc(e.path) + "</code></td><td>" +
        esc(e.params) + "</td><td>" + esc(e.ret) + "</td><td>" + esc(e.auth) + "</td></tr>";
    }).join("") + "</tbody></table></div>";
};

/* ══════════════════════════════════════════════════
   演进与决策：这个项目是怎么一步步定下来的。
   主干是 23 节的版本，决策按 23 节末列的序号挂到对应版本下。
   被驳回的问题和低置信的决策必须一眼看见——前者说明当初理解有偏差，
   后者是交付后最该复核的那批。埋在一张八列表格里等于没写。
   ══════════════════════════════════════════════════ */
function dnum(s){
  var m = String(s||"").match(/(\d{4})\D{0,2}(\d{1,2})\D{0,2}(\d{1,2})/);
  return m ? (+m[1])*10000 + (+m[2])*100 + (+m[3]) : 0;
}

function decCard(d){
  var cls = "dec" + (d.review === "flawed" ? " flawed" : "") + (d.conf === "low" ? " low" : "");
  var h = '<li class="' + cls + '"><div class="dh">' +
    '<span class="dn">D' + d.n + "</span>" +
    '<span class="dq">' + esc(d.q || "—") + "</span>";
  if(d.review === "flawed")
    h += '<span class="tag st">✗ 问题被驳回</span>';
  else if(d.review === "incomplete")
    h += '<span class="tag st">信息不足</span>';
  if(d.conf === "low") h += '<span class="tag cf">低置信 · 该复核</span>';
  h += "</div>";
  if(d.choice)
    h += '<p class="pick">选定 <b>' + esc(d.choice) + "</b>" +
      (/counter/i.test(d.choice) ? "　（采纳了代理用户的反提案，不是原来给的选项）" : "") + "</p>";
  if(d.why) h += '<p class="why">' + esc(d.why) + "</p>";
  if(d.edges && d.edges.length)
    h += '<p class="why">引入边界　' + d.edges.join(" ") + "</p>";
  if(d.assume && !/^(none|无|—|-)$/i.test(d.assume.trim()))
    h += '<p class="why">隐含假设　' + esc(d.assume) + "</p>";
  return h + "</li>";
}

C.evolution = function(){
  var ds = (DT.decisions||[]).slice(), cs = (DT.changes||[]).slice();
  if(!ds.length && !cs.length) return "";
  var byN = {};
  ds.forEach(function(d){ byN[d.n] = d; });

  /* 变更记录常见两种写法：首版在最上（正序）或最新在最上（倒序）。
     没被任何版本认领的决策要兜到「首版」那一个节点，兜错了整条时间线就反了 */
  var claimed = {};
  cs.forEach(function(c){ (c.decs||[]).forEach(function(n){ claimed[n] = 1; }); });
  var base = 0;
  if(cs.length > 1){
    var a = dnum(cs[0].date), b = dnum(cs[cs.length-1].date);
    if(a && b && a > b) base = cs.length - 1;
  }
  var orphan = ds.filter(function(d){ return !claimed[d.n]; });

  var nodes = cs.length ? cs : [{ver: "首版", date: "", what: "文档成稿", why: "", decs: []}];
  var h = "";
  nodes.forEach(function(c, i){
    var mine = (c.decs||[]).map(function(n){ return byN[n]; }).filter(Boolean);
    if(i === base) mine = orphan.concat(mine);
    mine.sort(function(x, y){ return x.n - y.n; });
    h += '<div class="ver"><h5><span class="vn">' + esc(c.ver || "—") + "</span>" +
      "<span>" + esc(c.what || "") + "</span>" +
      (c.date ? '<span class="vd">' + esc(c.date) + "</span>" : "") + "</h5>";
    if(c.why && !/^(—|-|无)$/.test(c.why.trim()))
      h += "<p><span class=\"k\">因为</span>" + esc(c.why) + "</p>";
    if(mine.length)
      h += '<ul class="decs">' + mine.map(decCard).join("") + "</ul>";
    else if(cs.length && i !== base)
      h += '<div class="none">这一版没有新的决策记录。</div>';
    h += "</div>";
  });

  var flawed = ds.filter(function(d){ return d.review === "flawed"; }).length;
  var low = ds.filter(function(d){ return d.conf === "low"; }).length;
  var stat = "决策 " + ds.length + " 条";
  if(flawed) stat += "　被驳回 " + flawed + " 条（当初的问题不成立，走的是反提案）";
  if(low) stat += "　低置信 " + low + " 条（交付后优先复核这些）";
  if(!flawed && !low && ds.length) stat += "　全部成立且高置信";

  return '<div class="evo">' + h + "</div>" +
    '<div class="legend"><span>' + esc(stat) + "</span>" +
    (ds.length ? "<span>决策里的 E-XX 可以点开看边界定义</span>" : "") +
    (cs.length ? "" : "<span>23 节还没有变更记录，全部决策挂在首版下</span>") + "</div>";
};


/* __CONSOLE_CORE__ */

C.html = function(b){ return b.html || ""; };

var TITLES = {
  metrics:["规模一览","SCALE"], modulemap:["模块地图与依赖方向","ARCHITECTURE"],
  taskdag:["任务依赖与开工顺序","SEQUENCE"], edgematrix:["边界覆盖矩阵","COVERAGE"],
  milestones:["交付批次","MILESTONES"], risks:["风险看板","RISKS"],
  terms:["术语速查","GLOSSARY"], endpoints:["接口速查","API"],
  evolution:["演进与决策","EVOLUTION"], schedule:["并行窗口调度","LANES"],
  handoff:["派活","HANDOFF"], html:["",""]
};

function renderOverview(){
  var blocks = PR.blocks;
  if(!blocks || !blocks.length){
    blocks = ["metrics","modulemap","taskdag","edgematrix","milestones","risks","evolution","handoff"]
      .map(function(t){ return {type:t}; });
  }
  var h = '<div class="eyebrow"><span class="num">00</span><span>概览</span></div>' +
          '<div class="doc"><h1>' + esc(D.project) + "</h1>";
  if(PR.lead) h += '<div class="lead">' + md(PR.lead).replace(/^<p>|<\/p>$/g, "") + "</div>";
  blocks.forEach(function(b){
    var fn = C[b.type]; if(!fn) return;
    var body = fn(b); if(!body) return;
    var ti = b.title || (TITLES[b.type]||["",""])[0], kk = (TITLES[b.type]||["",""])[1];
    h += '<section class="blk">' +
      (ti ? "<h2>" + esc(ti) + (kk ? '<span class="k">' + kk + "</span>" : "") + "</h2>" : "") +
      (b.note ? '<p class="note">' + esc(b.note) + "</p>" : "") + body + "</section>";
  });
  h += "</div>";
  return h;
}

/* ── 导航与渲染 ── */
var app = document.getElementById("app"), tree = document.getElementById("tree"),
    q = document.getElementById("q"), hits = document.getElementById("hits");

document.getElementById("proj").textContent = D.project || "开发文档";
document.getElementById("gen").textContent = D.generated ? "生成于 " + D.generated : "";
(function(){
  var r = D.review, el = document.getElementById("rev");
  if(!r){ el.innerHTML = '<i class="dot"></i><span>未审查</span>'; return; }
  var ok = r.block === 0 && r.current;
  var ready = Object.keys(HC.readiness || {}).filter(function(id){ return !contractPending(id); }).length;
  el.className = "badge " + (ok ? "pass" : "fail");
  el.innerHTML = '<i class="dot"></i><span><b>' + (ok ? "结构检查通过" : (r.current ? r.block + " 项待修" : "检查结果已过期")) +
    "</b>　任务契约已复核 " + ready + "/" + (DT.tasks || []).length + "</span>";
})();

var ovBtn = document.createElement("button");
ovBtn.className = "nav top-item"; ovBtn.dataset.i = "-1";
ovBtn.innerHTML = '<span class="n">00</span><span class="t">概览</span>';
ovBtn.onclick = function(){ open(-1); if(innerWidth<=900) document.body.classList.remove("nav-open"); };
tree.appendChild(ovBtn);

/* 交接台是侧边栏里的一等入口，不是概览页最底下那一块——派活是高频操作，
   每次翻到底再找它不合理。角标显示实时进度，不用点进去也知道剩多少 */
var handBtn = null;
if((DT.tasks||[]).length){
  handBtn = document.createElement("button");
  handBtn.className = "nav top-item"; handBtn.dataset.i = "-2";
  handBtn.title = "按 H 也能过来";
  handBtn.onclick = function(){ open(-2); if(innerWidth<=900) document.body.classList.remove("nav-open"); };
  tree.appendChild(handBtn);
  var sep = document.createElement("div"); sep.className = "navsep";
  tree.appendChild(sep);
}
function navBadge(){
  if(!handBtn) return;
  var tasks = DT.tasks || [];
  var done = tasks.filter(function(t){ return isLanded(t.id); }).length;
  var all = done === tasks.length;
  handBtn.innerHTML = '<span class="n">⚡</span><span class="t">任务交接台</span>' +
    '<span class="c' + (all ? " all" : "") + '">' + done + "/" + tasks.length + "</span>";
}
navBadge();

var issues = D.issues || [];
if (issues.length) {
  var issuesButton = document.createElement('button');
  issuesButton.className = 'nav top-item';
  issuesButton.dataset.i = '-3';
  issuesButton.textContent = '遗留事项 · ' + issues.length;
  issuesButton.onclick = function(){
    open(-3);
    document.body.classList.remove('nav-open');
  };
  tree.appendChild(issuesButton);
}

function renderIssueLedger(){
  var labels = {done:'已落地', todo:'待派', hold:'暂不派', ops:'运维执行', doing:'进行中', merging:'待合入'};
  return '<article class="issue-ledger"><h1>遗留事项</h1><p>本登记独立于开发批次。由 PR 上 bot 审查替代人工派审。</p>' +
    issues.map(function(t){
      var pr = t.pr ? ' · PR #' + esc(t.pr) : '';
      return '<details id="issue-' + esc(t.id) + '"><summary>' + esc(labels[t.ledgerStatus]) + ' · ' +
        esc(t.id) + ' ' + esc(t.title) + pr + '</summary>' +
        [['前置',t.deps.join('、')],['输入',t.input],['产出',t.output],['验收',t.accept],
         ['路径',t.paths.join('、')],['合并提交',t.merged],['备注',t.note]].filter(function(pair){return pair[1];})
        .map(function(pair){return '<p><b>' + pair[0] + '</b> ' + esc(pair[1]) + '</p>';}).join('') +
        '<a href="图谱/任务/' + encodeURIComponent(t.id) + '.md">打开任务笔记</a></details>';
    }).join('') + '</article>';
}

D.groups.forEach(function(g){
  var box = document.createElement("div"); box.className = "grp";
  box.innerHTML = "<h4>" + esc(g.name.replace(/^\d+-/, "")) + "</h4>";
  g.docs.forEach(function(d){
    var b = document.createElement("button");
    b.className = "nav"; b.dataset.i = docs.indexOf(d);
    b.innerHTML = '<span class="n">' + esc(d.num) + '</span><span class="t">' + esc(d.title) + "</span>" +
      (d.count ? '<span class="c">' + d.count + "</span>" : "");
    b.onclick = function(){ open(+b.dataset.i); if(innerWidth<=900) document.body.classList.remove("nav-open"); };
    box.appendChild(b);
  });
  tree.appendChild(box);
});

/* open() 自己改 hash 时会触发 hashchange；记下刚写的值，监听里遇到它就不再渲染第二遍 */
var SELF_HASH = null;
/* i 有三种：-1 概览、-2 任务交接台、>=0 正文第 i 节 */
function open(i, noHash){
  var key;
  if(i === -3){
    app.innerHTML = renderIssueLedger(); key = '遗留事项';
  } else if(i === -2){
    app.innerHTML = renderHandoff(); key = "交接台";
  } else if(i < 0){
    app.innerHTML = renderOverview(); key = "概览";
  } else {
    var d = docs[i];
    app.innerHTML = '<div class="eyebrow"><span class="num">' + esc(d.num) + "</span><span>" +
      esc(d.group.replace(/^\d+-/,"")) + '</span></div><div class="doc"><h1>' + esc(d.title) + "</h1>" +
      md(d.md) + "</div>";
    var pager = document.createElement("div"); pager.className = "pager";
    pager.innerHTML = '<button data-g="' + (i-1) + '"><span class="k">上一节</span>' +
      esc(i > 0 ? docs[i-1].title : "概览") + "</button>";
    if(i < docs.length-1) pager.innerHTML += '<button class="r" data-g="' + (i+1) +
      '"><span class="k">下一节</span>' + esc(docs[i+1].title) + "</button>";
    pager.querySelectorAll("button").forEach(function(b){ b.onclick = function(){ open(+b.dataset.g); }; });
    app.appendChild(pager);
    key = d.num + "-" + d.title;
  }
  chipify(app); sortable(app); fitTables(app);
  document.querySelectorAll(".nav").forEach(function(n){ n.classList.toggle("on", +n.dataset.i === i); });
  if(!noHash){ try{ var want = "#" + encodeURIComponent(key); if(location.hash !== want){ SELF_HASH = want; location.hash = want; } }catch(e){} }
  window.scrollTo(0,0); card.hidden = true;
}

/* ── 搜索：正文之外，任务、边界、接口、模块、术语、风险都能直接搜到 ──
   客户问「退款怎么处理」时，要能一步指到具体任务和边界，而不是只跳到某一章 */
var byNum = {};
docs.forEach(function(d, i){ byNum[parseInt(d.num, 10)] = i; });

function hl(s, v){
  return esc(String(s||"")).replace(
    new RegExp(v.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "ig"),
    function(m){ return "<mark>" + m + "</mark>"; });
}
function hitBtn(kind, key, title, sub, v){
  return '<button class="hit" data-kind="' + kind + '" data-key="' + esc(key) + '">' +
    "<b>" + hl(title, v) + "</b><span>" + hl(sub, v) + "</span></button>";
}

function runSearch(v){
  var low = v.toLowerCase();
  var any = function(){
    for(var i = 0; i < arguments.length; i++)
      if(String(arguments[i]||"").toLowerCase().indexOf(low) >= 0) return true;
    return false;
  };
  var out = [], total = 0;
  var grp = function(label, items, render){
    if(!items.length) return;
    total += items.length;
    out.push('<div class="hgrp"><h6><span>' + label + "</span><span>" + items.length + "</span></h6>" +
      items.slice(0, 6).map(render).join("") +
      (items.length > 6 ? '<div class="more">还有 ' + (items.length - 6) + " 条，再说具体些</div>" : "") +
      "</div>");
  };

  grp("任务", (DT.tasks||[]).filter(function(t){
    return any(t.id, t.title, t.accept, t.input, t.output, t.module);
  }), function(t){
    return hitBtn("task", t.id, t.id + "　" + t.title,
      (t.est ? t.est + "d · " : "") + (t.accept || ""), v);
  });

  grp("遗留事项", issues.filter(function(t){
    return any(t.id, t.title, t.accept, t.module, t.note);
  }), function(t){ return hitBtn('issue', t.id, t.id + ' ' + t.title, t.accept, v); });

  grp("边界情况", (DT.edges||[]).filter(function(e){
    return any(e.id, e.scene, e.trigger, e.expect, e.module);
  }), function(e){
    return hitBtn("edge", e.id, e.id + "　" + e.scene,
      "触发 " + e.trigger + "　期望 " + e.expect, v);
  });

  grp("接口", (DT.endpoints||[]).filter(function(x){
    return any(x.method, x.path, x.params, x.ret, x.auth);
  }), function(x){
    return hitBtn("sec", "10", x.method + " " + x.path,
      "返回 " + x.ret + "　权限 " + x.auth, v);
  });

  grp("模块", (DT.modules||[]).filter(function(m){ return any(m.id, m.role); }), function(m){
    return hitBtn("sec", "6", m.id + "　" + m.role,
      (m.deps||[]).length ? "依赖 " + m.deps.join("、") : "无依赖", v);
  });

  grp("术语", (DT.terms||[]).filter(function(t){ return any(t.term, t.meaning, t.code); }),
    function(t){
      return hitBtn("sec", "3", t.term + (t.code ? "　" + t.code : ""), t.meaning, v);
    });

  grp("风险", (DT.risks||[]).filter(function(r){
    return any(r.risk, r.impact, r.mitigation, r.trigger);
  }), function(r){
    return hitBtn("sec", "21", r.risk, "缓解 " + r.mitigation, v);
  });

  grp("正文", docs.filter(function(d){
    if(d.low == null) d.low = String(d.md||"").toLowerCase();
    return d.low.indexOf(low) >= 0 || String(d.title||"").toLowerCase().indexOf(low) >= 0;
  }), function(d){
    var pos = d.low.indexOf(low);
    var s = pos < 0 ? d.md.slice(0, 90) : d.md.slice(Math.max(0, pos - 42), pos + 78);
    return hitBtn("doc", String(docs.indexOf(d)), d.num + " " + d.title, s, v);
  });

  hits.innerHTML = total ? out.join("")
    : '<div class="none">没搜到「' + esc(v) + "」。换个说法，或者试编号（E-03、M2-T1）、接口路径、术语。</div>";
}

var searchTimer = null;
q.addEventListener("input", function(){
  clearTimeout(searchTimer);
  searchTimer = setTimeout(function(){
    var v = q.value.trim();
    if(!v){ hits.hidden = true; tree.hidden = false; return; }
    tree.hidden = true; hits.hidden = false;
    runSearch(v);
  }, 120);
});

hits.addEventListener("click", function(ev){
  var b = ev.target.closest(".hit");
  if(!b) return;
  var k = b.dataset.kind, key = b.dataset.key;
  if(k === 'issue'){
    open(-3);
    var item = document.getElementById('issue-' + key);
    if(item){ item.open = true; item.scrollIntoView({block:'center'}); }
    document.body.classList.remove('nav-open');
  } else if(k === "doc"){
    open(+key);
    if(innerWidth <= 900) document.body.classList.remove("nav-open");
  } else if(k === "sec"){
    var i = byNum[parseInt(key, 10)];
    if(i != null) open(i);
    if(innerWidth <= 900) document.body.classList.remove("nav-open");
  } else {
    /* 任务和边界直接就地弹定义卡，讲解时不用离开搜索结果 */
    showCard(b, key);
  }
  ev.stopPropagation();  /* 否则全局 click 会把刚弹出来的卡片又关掉 */
});

document.getElementById("menu").onclick = function(){ document.body.classList.toggle("nav-open"); };
/* 卡片是按触发元素的位置算的绝对定位，窗口一改尺寸就错位；
   留着不但没用，在变窄时还会把整页撑出横向滚动条 */
window.addEventListener("resize", function(){ fitTables(app); card.hidden = true; });
document.getElementById("print").onclick = function(){
  var pa = document.getElementById("printall");
  if(!pa.innerHTML){
    pa.innerHTML = '<div class="doc">' + renderOverview() + "</div>" + docs.map(function(d){
      return '<div class="doc"><h1>' + esc(d.num + " " + d.title) + "</h1>" + md(d.md) + "</div>";
    }).join("");
  }
  window.print();
};

/* ── 启动与路由 ── */
function routeTo(hash, noHash){
  var want = decodeURIComponent(String(hash||"").replace(/^#/, ""));
  var i = docs.findIndex(function(d){ return (d.num + "-" + d.title) === want; });
  if(i >= 0) open(i, noHash);
  else if(want === "遗留事项" && issues.length) open(-3, noHash);
  else if(want === "交接台" && handBtn) open(-2, noHash);
  else open(-1, noHash);
}
/* 前进后退要能用。三个视图之间来回切是高频动作，
   浏览器按钮点了没反应比没有按钮更让人困惑 */
window.addEventListener("hashchange", function(){
  var own = SELF_HASH !== null && location.hash === SELF_HASH;
  SELF_HASH = null;
  if(!own) routeTo(location.hash, true);
});
if(typeof bridgeInit === "function") bridgeInit();
routeTo(location.hash, true);
